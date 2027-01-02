"""Small persisted server state: frequency memories, TX/RX coupling, which receivers exist.

One JSON file, written atomically. Without a path (tests) everything stays in memory.
"""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import uuid

logger = logging.getLogger("web_trx.store")

MAX_MEMORIES = 500
NAME_MAX = 40
FREQ_MAX_HZ = 7.5e9


def _number(value, name: str, low: float, high: float) -> float:
    number = float(value)
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(f"{name} out of range")
    return number


def normalize_memory(value: dict) -> dict:
    """A checked copy of a memory entry; raises ValueError."""
    if not isinstance(value, dict):
        raise TypeError("memory must be an object")
    name = str(value.get("name", "")).strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise ValueError(f"memory name: 1 to {NAME_MAX} characters")
    mode = str(value.get("mode", "")).strip()
    if not mode or len(mode) > 16:
        raise ValueError("memory mode missing")
    params = value.get("params") or {}
    if not isinstance(params, dict) or len(json.dumps(params)) > 2000:
        raise ValueError("memory params must be a small object")
    entry = {
        "id": str(value.get("id") or uuid.uuid4().hex[:12])[:32],
        "name": name,
        "freq_hz": _number(value.get("freq_hz"), "frequency", 0, FREQ_MAX_HZ),
        "mode": mode,
        "offset_hz": _number(value.get("offset_hz", 0.0), "offset", -1e9, 1e9),
        "params": params,
    }
    for key in ("rx_device", "tx_device"):
        if value.get(key):
            entry[key] = str(value[key])[:16]
    return entry


class StateStore:
    def __init__(self, path: str | None = None):
        self.path = path
        self.memories: list[dict] = []
        self.coupling = {"configured": False, "coupled": True, "rx": 1, "offset_hz": 0.0}  # TX follows RX 1
        self.receivers: list[int] = [1]
        self._load()

    def _load(self) -> None:
        if not self.path or not os.path.exists(self.path):
            return
        try:
            with open(self.path) as f:
                saved = json.load(f)
            for entry in saved.get("memories", []):
                try:
                    self.memories.append(normalize_memory(entry))
                except (ValueError, TypeError):
                    logger.warning("ignoring an invalid memory entry")
            coupling = saved.get("coupling") or {}
            self.coupling.update({k: coupling[k] for k in self.coupling if k in coupling})
            receivers = [int(n) for n in saved.get("receivers", [1]) if int(n) in (1, 2)]
            self.receivers = sorted({1, *receivers})
        except (OSError, ValueError, TypeError):
            logger.exception("could not read %s", self.path)

    def save(self) -> None:
        if not self.path:
            return
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({"memories": self.memories, "coupling": self.coupling, "receivers": self.receivers}, f,
                          indent=1)
            os.replace(tmp, self.path)
        except OSError:
            logger.exception("could not write %s", self.path)
            if os.path.exists(tmp):
                os.unlink(tmp)

    def save_memory(self, value: dict) -> dict:
        entry = normalize_memory(value)
        for i, existing in enumerate(self.memories):
            if existing["id"] == entry["id"]:
                self.memories[i] = entry
                break
        else:
            if len(self.memories) >= MAX_MEMORIES:
                raise ValueError("too many memories")
            self.memories.append(entry)
        self.save()
        return entry

    def delete_memory(self, memory_id: str) -> None:
        self.memories = [m for m in self.memories if m["id"] != memory_id]
        self.save()
