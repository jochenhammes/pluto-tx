#!/usr/bin/env bash
# rade_c 2.0, RADE V2 digital voice: built from source in ./rade_c. It builds its own copy of Opus (the LPCNet/FARGAN
# vocoder) from the official release tarball, which cmake downloads and checks against its SHA-256. Run through
# ./install.sh.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
refuse_root

SRC="$REPO_DIR/rade_c"

apt_need cmake make git build-essential
git_at_commit "$SRC" "$(lock_get RADE_C_REPO)" "$(lock_get RADE_C_COMMIT)"

# A build directory made from another commit is started over: cmake does not cope with the older Opus set-up in it.
built="$SRC/build/.built-commit"
if [ -d "$SRC/build" ] && [ "$(cat "$built" 2>/dev/null)" != "$(lock_get RADE_C_COMMIT)" ]; then
    rm -rf "$SRC/build"
fi
mkdir -p "$SRC/build"
cd "$SRC/build"
cmake -DCMAKE_BUILD_TYPE=Release ..
make -j"$(nproc)"
lock_get RADE_C_COMMIT >"$built"

LIBDIR="$SRC/build/src"
if [ ! -f "$LIBDIR/librade.so" ] || [ ! -x "$LIBDIR/lpcnet_demo" ]; then
    echo "FEHLER: librade.so oder lpcnet_demo fehlt in $LIBDIR." >&2
    exit 1
fi
LD_LIBRARY_PATH="$LIBDIR:${LD_LIBRARY_PATH:-}" python3 - <<'PY'
import ctypes
lib = ctypes.CDLL("librade.so")
for fn in ("rade_open", "rade_tx", "rade_rx", "rade_close"):
    getattr(lib, fn)
assert (lib.rade_version(), lib.rade_version_minor()) >= (2, 5), "librade.so is older than rade_c 2.0"
print("librade.so loads, rade_api.h surface present")
PY
