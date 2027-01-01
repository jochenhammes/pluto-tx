#!/usr/bin/env bash
# Digital voice: DMR (direct mode), D-STAR and C4FM/System Fusion (DN), one library, dv_build/libplutodv.so:
#   DMR     the decoder of kbeckmann/esp32-multiband-sdr (GPL-3.0-only) with dmr_wrap.c, dmr_tx.c
#   speech  mbelib-neo (AMBE+2 and AMBE 3600x2400), for D-STAR and C4FM through dv_voice.c
# The framing and modulation of D-STAR and C4FM are Python (pluto_tx/dstar_codec.py, ysf_codec.py) and need this
# library only for the speech. Built from source. Run through ./install.sh digital (or dmr, the former name).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
refuse_root

BUILD="$REPO_DIR/dv_build"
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
    "$INSTALL_DIR/dmr_wrap.c" "$INSTALL_DIR/dmr_testsignal.c" "$INSTALL_DIR/dmr_tx.c" "$INSTALL_DIR/dv_voice.c" \
    "$SRC"/{dmr_data.c,dmr_fec.c,dmr_test.c,channel.c,packets.c,util.c,voice.c} \
    "$BUILD/mbelib/lib/libmbe-neo.a" -lm -o "$BUILD/libplutodv.so"

python3 - "$BUILD/libplutodv.so" <<'PY'
import ctypes
import sys
lib = ctypes.CDLL(sys.argv[1])
if lib.pluto_dmr_selftest() or not lib.pluto_dmr_has_voice():
    sys.exit("libplutodv.so: self-test of the DMR part failed")
lib.pluto_dv_encoder_new.restype = lib.pluto_dv_decoder_new.restype = ctypes.c_void_p
for codec in (0, 1):  # D-STAR, C4FM
    encoder, decoder = lib.pluto_dv_encoder_new(codec), lib.pluto_dv_decoder_new(codec)
    pcm = (ctypes.c_int16 * 160)(*[3000 if i % 40 < 20 else -3000 for i in range(160)])
    bits = (ctypes.c_uint8 * 72)()
    if lib.pluto_dv_encode(ctypes.c_void_p(encoder), pcm, bits) or lib.pluto_dv_decode(ctypes.c_void_p(decoder), bits, pcm):
        sys.exit("libplutodv.so: self-test of the vocoder failed")
print("libplutodv.so: self-test passed")
PY

notice "Digitale Sprache: DMR und C4FM nutzen AMBE+2, dafuer bestehen ggf. Patente (dv_build/mbelib-neo/legal/patents.md). Senden nur mit Amateurfunkzulassung, DMR nur mit eigener DMR-ID."
