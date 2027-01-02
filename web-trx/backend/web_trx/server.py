"""FastAPI app: auth endpoints (/login, /logout, /session), the TX
activity log (/tx-log), /health, and one /ws endpoint carrying the whole
control/spectrum/audio protocol (see protocol.py). Which SessionBackend is
active is decided once, at process startup, by WEB_TRX_BACKEND (see
backend_for_name()) -- never per-connection: there is only ever one
physical session (see docs/PROJECT_PLAN.md section 3), matching the
single shared-password login below (see auth.py).
"""
from __future__ import annotations

import ipaddress
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Cookie, FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth as auth_module
from .recorder import DEFAULT_MAX_MB, Recorder
from .session import SessionBackend, SessionManager
from .sim_backend import SimBackend
from .store import StateStore
from .txlog import TxLog
from .version import pluto_tx_version

BACKEND_CLASSES = {"sim": "SimBackend", "gnuradio": "GnuRadioBackend"}


def backend_for_name(name: str) -> SessionBackend:
    """The first rig (receiver 1 and the transmitter). It runs in its own process (web_trx/rig/), so this process never
    loads GNU Radio; WEB_TRX_NO_RIG=1 keeps everything in one process (debugging)."""
    if name not in BACKEND_CLASSES:
        raise ValueError(f"unknown WEB_TRX_BACKEND '{name}' (expected 'sim' or 'gnuradio')")
    if os.environ.get("WEB_TRX_NO_RIG") == "1":
        return _in_process_backend(name)
    from .rig.proxy import RigBackend

    rig = RigBackend(name, name="rx1")
    rig.backend_label = BACKEND_CLASSES[name]  # what /health and hello report
    return rig


def _in_process_backend(name: str) -> SessionBackend:
    if name == "sim":
        return SimBackend()
    # Deferred import: only touches the pluto-tx packages (and therefore GNU Radio/libiio) when actually selected --
    # keeps `sim` usable in environments without those installed (the cloud dev container, CI).
    from .radio_backend import GnuRadioBackend

    return GnuRadioBackend()


def rig_factory_for(backend: SessionBackend):
    """How further receivers are made, matching how the first one was."""
    from .rig.proxy import RigBackend

    if isinstance(backend, RigBackend):
        def factory(number: int) -> SessionBackend:
            env = {}
            settings = os.environ.get("WEB_TRX_SETTINGS_PATH")
            if settings:
                base, ext = os.path.splitext(settings)
                env["WEB_TRX_SETTINGS_PATH"] = f"{base}-rx{number}{ext or '.json'}"
            rig = RigBackend(backend.backend_kind, name=f"rx{number}", env=env)
            rig.backend_label = backend.backend_label
            return rig
        return factory
    return lambda number: type(backend)()


class LoginRequest(BaseModel):
    password: str


class _HealthAccessFilter(logging.Filter):
    """Keeps GET /health out of uvicorn's access log: the TX/RX apps poll it
    every few seconds (pluto_tx/webtrx_control.py)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            return str(args[2]).split("?", 1)[0] != "/health"
        return True


def _install_health_access_filter() -> None:
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _HealthAccessFilter) for f in access_logger.filters):
        access_logger.addFilter(_HealthAccessFilter())


def _is_loopback(host: str | None) -> bool:
    try:
        return host is not None and ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def device_summary(backend: SessionBackend) -> dict:
    """{"rx": {"connected", "device_type"}, "tx": {...}} for /health. A
    direction the server is still re-opening after a restart counts as
    connected already."""
    snapshot = backend.snapshot()
    restoring = getattr(backend, "restoring", lambda: set())()
    out = {}
    for direction in ("rx", "tx"):
        d = snapshot.get(direction) or {}
        out[direction] = {
            "connected": d.get("connection") is not None or direction in restoring,
            "device_type": d.get("device_type"),
        }
    return out


class _Frontend(StaticFiles):
    """The built frontend. Without Cache-Control a browser may keep index.html for a while and go on loading the
    assets of the previous build; only the files with a content hash in their name may be kept."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        hashed = os.path.basename(os.path.dirname(os.fspath(full_path))) == "assets"
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if hashed else "no-cache"
        return response


def create_app(
    backend: SessionBackend | None = None,
    *,
    auth: auth_module.AuthManager | None = None,
    tx_log_path: str | None = None,
) -> FastAPI:
    backend = backend or backend_for_name(os.environ.get("WEB_TRX_BACKEND", "sim"))
    auth = auth or auth_module.AuthManager(sessions_path=os.environ.get("WEB_TRX_SESSIONS_PATH"))
    tx_log = TxLog(tx_log_path or os.environ.get("WEB_TRX_TX_LOG_PATH", "web_trx_tx_log.sqlite3"))
    # False by default for frictionless local/dev use over plain http; set
    # WEB_TRX_COOKIE_SECURE=true once deployed behind TLS (see README).
    cookie_secure = os.environ.get("WEB_TRX_COOKIE_SECURE", "false").lower() == "true"
    run_dir = os.environ.get("WEB_TRX_RUN_DIR")
    store = StateStore(os.environ.get("WEB_TRX_STATE_PATH") or (os.path.join(run_dir, "state.json") if run_dir else None))
    recordings = os.environ.get("WEB_TRX_RECORDINGS_DIR") or (os.path.join(run_dir, "recordings") if run_dir else None)
    recorder = Recorder(recordings, float(os.environ.get("WEB_TRX_RECORDINGS_MAX_MB", DEFAULT_MAX_MB)))
    manager = SessionManager(backend, tx_log=tx_log, rig_factory=rig_factory_for(backend), store=store,
                             recorder=recorder)
    ca_path = os.environ.get("WEB_TRX_CA_CERT")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        start = getattr(manager.backend, "start_background_tasks", None)
        if start is not None:
            start()
        manager.start()
        yield
        await manager.stop()
        await manager.shutdown_rigs()
        tx_log.close()

    _install_health_access_filter()
    app = FastAPI(title="Web-TRX", lifespan=lifespan)
    app.state.manager = manager
    app.state.auth = auth
    app.state.tx_log = tx_log

    @app.get("/health")
    async def health(request: Request) -> dict:
        out = {"status": "ok", "backend": manager.backend_name, "version": pluto_tx_version()}
        # Which SDRs the server holds: only for the local TX/RX apps, which must
        # never open a device Web-TRX has open (pluto_tx/webtrx_control.py) --
        # not something to tell the network without a login.
        if _is_loopback(request.client.host if request.client else None):
            out["devices"] = device_summary(manager.backend)
        return out

    @app.post("/login")
    async def login(body: LoginRequest, response: Response) -> dict:
        if not auth.check_password(body.password):
            raise HTTPException(status_code=401, detail="wrong password")
        token = auth.issue_token()
        response.set_cookie(
            auth_module.COOKIE_NAME, token, max_age=int(auth.token_ttl_s),
            httponly=True, samesite="lax", secure=cookie_secure,
        )
        return {"ok": True}

    @app.post("/logout")
    async def logout(response: Response, web_trx_token: str | None = Cookie(default=None)) -> dict:
        auth.revoke(web_trx_token)
        response.delete_cookie(auth_module.COOKIE_NAME)
        return {"ok": True}

    @app.get("/session")
    async def session_status(web_trx_token: str | None = Cookie(default=None)) -> dict:
        return {"authenticated": auth.validate(web_trx_token)}

    @app.get("/tx-log")
    async def tx_log_endpoint(limit: int = 50, web_trx_token: str | None = Cookie(default=None)) -> list:
        if not auth.validate(web_trx_token):
            raise HTTPException(status_code=401, detail="not authenticated")
        return tx_log.recent(limit=limit)

    @app.get("/clips/{name}")
    async def clip(name: str, web_trx_token: str | None = Cookie(default=None)) -> FileResponse:
        if not auth.validate(web_trx_token):
            raise HTTPException(status_code=401, detail="not authenticated")
        path = manager.recorder.path(name)
        if path is None:
            raise HTTPException(status_code=404, detail="no such recording")
        return FileResponse(path, media_type="audio/mpeg" if name.endswith(".mp3") else "audio/wav", filename=name)

    @app.get("/ca.crt")
    async def ca_certificate() -> FileResponse:
        """The public certificate of the server's own CA, to install on phones and tablets (no login: it is public,
        and a device needs it before it can trust the login page)."""
        if not ca_path or not os.path.isfile(ca_path):
            raise HTTPException(status_code=404, detail="this server has no own CA certificate")
        return FileResponse(ca_path, media_type="application/x-x509-ca-cert", filename="web-trx-ca.crt")

    @app.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket) -> None:
        token = websocket.cookies.get(auth_module.COOKIE_NAME)
        if not auth.validate(token):
            # Rejecting before accept() -> the ASGI server turns this into
            # an HTTP 403 handshake response rather than an accepted-then-
            # immediately-closed connection (see RFC-of-record: the ASGI
            # websocket spec). Verified in test_server_ws.py.
            await websocket.close(code=4401)
            return
        await manager.handle_connection(websocket)

    # The built frontend (npm run build), so one process serves everything
    # -- see scripts/start.sh. Mounted last: API routes above take precedence.
    static_dir = os.environ.get("WEB_TRX_STATIC_DIR")
    if static_dir and os.path.isdir(static_dir):
        app.mount("/", _Frontend(directory=static_dir, html=True), name="frontend")

    return app


# Deliberately NO module-level `app = create_app()` here: that would run
# create_app()'s side effects (opening/creating the TX-log SQLite file,
# possibly generating and printing a password) on every import of this
# module -- including every test collection, and every `from
# web_trx.server import create_app` elsewhere. Run with uvicorn's factory
# mode instead: `uvicorn web_trx.server:create_app --factory`.
