#!/usr/bin/env bash
# DMR receive and transmit (direct mode), voice included: the decoder of kbeckmann/esp32-multiband-sdr (GPL-3.0-only) and mbelib-neo for AMBE+2,
# built from source in ./dmr_build. Run through ./install.sh. pluto_advanced_rx/dmr_ctypes.py finds
# dmr_build/libplutodmr.so by itself.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
refuse_root

BUILD="$REPO_DIR/dmr_build"
DECODER="$BUILD/esp32-multiband-sdr"
MBE="$BUILD/mbelib-neo"

apt_need git build-essential cmake
mkdir -p "$BUILD"
git_at_commit "$DECODER" "$(lock_get DMR_DECODER_REPO)" "$(lock_get DMR_DECODER_COMMIT)"
git_at_commit "$MBE" "$(lock_get MBELIB_NEO_REPO)" "$(lock_get MBELIB_NEO_COMMIT)"

rm -rf "$MBE/build" "$BUILD/mbelib"
cmake -S "$MBE" -B "$MBE/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$BUILD/mbelib" \
    -DCMAKE_INSTALL_LIBDIR=lib -DMBELIB_BUILD_TESTS=OFF -DMBELIB_BUILD_EXAMPLES=OFF -DMBELIB_WARNINGS_AS_ERRORS=OFF
cmake --build "$MBE/build" -j "$(nproc)"
cmake --install "$MBE/build"

SRC="$DECODER/src"
gcc -O2 -Wall -shared -fPIC -Wl,-z,defs -DHAVE_MBELIB -I "$BUILD/mbelib/include" -I "$SRC" \
    "$INSTALL_DIR/dmr_wrap.c" "$INSTALL_DIR/dmr_testsignal.c" "$INSTALL_DIR/dmr_tx.c" \
    "$SRC"/{dmr_data.c,dmr_fec.c,dmr_test.c,channel.c,packets.c,util.c,voice.c} \
    "$BUILD/mbelib/lib/libmbe-neo.a" -lm -o "$BUILD/libplutodmr.so"

python3 - "$BUILD/libplutodmr.so" <<'PY'
import ctypes
import sys
lib = ctypes.CDLL(sys.argv[1])
if lib.pluto_dmr_selftest() or not lib.pluto_dmr_has_voice():
    sys.exit("libplutodmr.so: self-test failed")
print("libplutodmr.so: self-test passed")
PY

notice "DMR: die Sprache ist AMBE+2, dafuer bestehen ggf. Patente (dmr_build/mbelib-neo/legal/patents.md). Senden nur mit Amateurfunkzulassung und eigener DMR-ID."
