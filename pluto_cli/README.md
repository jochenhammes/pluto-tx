# pluto-cli

A headless command-line interface to `pluto_tx` and `pluto_advanced_rx` --
built for scripting, automation, and integrating this project's TX/RX
capabilities into other workflows (cron-style unattended jobs, other
scripts, CI-style smoke tests, headless boxes with no display at all).

## 1. Overview & philosophy

`pluto_cli` is a **separate top-level package** that **imports and reuses**
`pluto_tx`'s and `pluto_advanced_rx`'s existing flowgraph/device/audio code
directly -- it does not fork, copy, or reimplement any of it. Every TX mode
here is `pluto_tx.flowgraph.PlutoTxFlowgraph` under the hood; every RX mode
is `pluto_advanced_rx.flowgraph.AdvancedRxFlowgraph`. If a bug is fixed or a
mode gains a feature in either GUI app, `pluto-cli` picks it up automatically
-- there is nothing mode-specific to keep in sync by hand.

**Process isolation, not shared runtime state.** `pluto-cli` runs as its own
plain Python process, entirely separate from the `pluto-tx`/`pluto-advanced-rx`
GUI apps. Launching a CLI command never reaches into, disturbs, or shares any
state with a running GUI instance. This does **not** mean you can run two
things against the same radio at once: a Pluto/HackRF/RTL-SDR device can only
be opened by one process at a time (a `libiio`/USB exclusivity fact, not a
`pluto_cli` design choice) -- if the GUI app has a device open, `pluto-cli`
commands targeting that same device will fail to connect, and vice versa.
Two different physical devices (e.g. the GUI driving a Pluto for TX while
`pluto-cli` drives an RTL-SDR for RX), or a `soundcard`/`audio` backend
alongside a GUI using real RF hardware, work fine simultaneously.

**A note on Qt.** `pluto_tx.flowgraph`/`pluto_advanced_rx.flowgraph`
themselves have zero direct PyQt5 imports. However, importing them
transitively imports `gnuradio.qtgui` (used only when a GUI app passes
`enable_waterfall=True`, which `pluto_cli` never does), and `gnuradio.qtgui`'s
own Python bindings load the full PyQt5 module tree as a side effect of that
import. In practice this is harmless: **no `QApplication` is ever constructed**
and no event loop, display-server connection, or window is ever created --
verified with `QtWidgets.QApplication.instance() is None` after importing
any `pluto_cli` module. `pluto-cli` is fully usable over SSH, in a cron job,
or on a machine with no display server at all. The precise claim is "no Qt
runtime is ever activated," not "PyQt5 is never imported."

**Output philosophy.** Every command supports `--json`, which switches from
human-readable text to one JSON object per line on stdout -- a documented,
stable event schema (see [section 6](#6-json-output-schema)) rather than
something a downstream script has to scrape by regex. This is what actually
makes `pluto-cli` easy to plug into another workflow.

## 2. Installation

`pluto-cli` is installed by the same `install.sh` that sets up `pluto-tx`/
`pluto-advanced-rx` -- there is no separate install step:

```bash
./install.sh
```

This creates a `pluto-cli` launcher in `~/.local/bin` alongside `pluto-tx`
and `pluto-advanced-rx` (add `~/.local/bin` to your `PATH` if `install.sh`
tells you to).

If you also want the optional M17 and/or RADE digital-voice modes, run
`./install.sh m17` and/or `./install.sh rade` same as for the GUI apps -- both
scripts now also regenerate the `pluto-cli` launcher with the right
`LD_LIBRARY_PATH` so `gnuradio.m17`/`librade.so` are found. Without those,
`pluto-cli tx m17`/`rx m17`/`tx rade`/`rx rade` print a clear error (not a
traceback) and exit with status 1 -- the same grey-out condition the GUI
apps show as a disabled combo entry, in text form.

Without a launcher on `PATH`, run everything as a module from the repo root
instead: `python3 -m pluto_cli.app ...`.

## 3. Quick start

```bash
# What hardware is connected right now?
pluto-cli devices scan --tx --device pluto
pluto-cli devices scan --rx --device rtlsdr

# RTL-SDR on another machine (there: rtl_tcp -a 0.0.0.0 -p 1234):
pluto-cli rx fm --device rtlsdr --uri 192.168.178.34:1234 --freq 100000000 --duration 10

# Transmit 3 seconds of FM voice from the default mic, at -20 dB (Pluto's
# safe default power ceiling), asking for confirmation before keying:
pluto-cli tx fm --freq 432150000

# Same, but skip the confirmation prompt and get machine-readable output:
pluto-cli tx fm --freq 432150000 --yes --json

# FM with a CTCSS sub-audible tone (or --dcs 023 for a DCS code), and LSB voice:
pluto-cli tx fm --freq 432150000 --ctcss 88.5
pluto-cli tx lsb --freq 7100000

# Receive FM at the same frequency to the default speaker, for 10 seconds:
pluto-cli rx fm --freq 432150000 --duration 10
```

Every level of the command tree documents itself -- `pluto-cli --help`,
`pluto-cli tx --help`, `pluto-cli tx m17 --help`, etc. always reflect the
current, authoritative set of flags; the tables below are a fast reference,
not the source of truth.

## 4. Full command reference

### `pluto-cli tx <mode> [common flags] [mode flags]`

Common flags (every mode):

| flag | meaning |
|---|---|
| `--device {pluto,hackrf,soundcard,aioc,espdr,x6200}` | TX hardware backend (default: `pluto`). `x6200`: `--uri '<serial or rigctld://host:port>\|<ALSA device or monitor:node>'`, blank to find it; `--power` in % of its maximum, default ceiling 10 % |
| `--uri URI` | Connection string (libiio URI for pluto, serial for hackrf, ignored for soundcard, `<serial port>|<ALSA device>` for aioc -- e.g. `/dev/ttyACM0|plughw:CARD=AllInOneCable,DEV=0`) |
| `--freq HZ` | Transmit frequency in Hz |
| `--freq-correction-ppm PPM` | Oscillator error of the device in ppm (default 0; positive = the device transmits too high, the hardware is tuned lower; scales with `--freq`; ignored for soundcard/aioc) |
| `--power-ceiling DB` | Max TX power/attenuation (device-specific meaning); omit for the device's own safe default |
| `--power DB` | Target power within `--power-ceiling` (default: equal to the ceiling) |
| `--source {mic,file}` | Audio source for voice/analog modes (default: `mic`); ignored for digitext/psk31/rtty/pocsag/ft8/filebroadcast |
| `--wav-file PATH` | WAV file, when `--source file` |
| `--audio-device STR` | Mic device string, from `pluto-cli devices list-audio-inputs` |
| `--duration SECONDS` | Seconds to stay keyed (default: 3.0); ignored for digitext/psk31/rtty (see below) and `--interactive` |
| `--repeat-count N`, `--repeat-interval SECONDS` | One-shot modes only (digitext, psk31, rtty, pocsag, meshtastic, meshcore): transmit N times in total (1-999, default 1) with the given pause (default 10 s, transmitter off in between) between the end of one transmission and the start of the next; Ctrl-C ends the series safely; a refusal (e.g. Meshtastic duty cycle) ends it too |
| `--interactive` | Enter to key, Enter again to unkey, repeatedly; Ctrl-C to quit |
| `--yes` | Skip the `Type YES to key up` confirmation prompt |
| `--json` | One JSON object per line instead of text |

| mode | extra flags | notes |
|---|---|---|
| `fm` | `--ctcss HZ` or `--dcs CODE[N\|I]`, `--tone-level PCT`, `--deviation 2500\|5000`, `--no-preemphasis` | analog voice; optional CTCSS tone (50 standard tones, e.g. `88.5`) or DCS code (83 standard octal codes, `N` normal / `I` inverted, e.g. `023`, `754I`); tone level in % of the deviation (default 12, 5-25), the voice is reduced by the same amount; the tone starts with PTT; peak deviation ±2.5 kHz (default, narrow) or ±5 kHz (wide, what many 2m repeaters expect); 750 µs pre-emphasis is on by default |
| `ssb`, `lsb` | -- | analog voice, upper / lower sideband |
| `m17` | `--src-callsign`, `--dst-callsign` | requires `./install.sh m17`; holds keyed briefly after unkey to send the EOT frame |
| `freedv` | `--variant {2020,2020b}`, `--callsign` | digital voice |
| `dstar` | `--callsign` (required), `--suffix`, `--ur` (CQCQCQ), `--rpt1`, `--rpt2` (DIRECT), `--text` | D-STAR digital voice (DV), experimental; requires `./install.sh digital`; RF devices only; after unkey the rest of the speech and the end pattern are still sent |
| `c4fm` | `--callsign` (required), `--destination` (ALL), `--downlink`, `--uplink`, `--dgid` (0), `--narrow` | System Fusion digital narrow (V/D mode 2), experimental; requires `./install.sh digital`; RF devices only; after unkey the rest of the speech and the terminator are still sent |
| `dmr` | `--src-id` (required), `--dst-id` (9), `--private`, `--color-code` (1), `--callsign` | direct mode (simplex) voice, experimental; requires `./install.sh digital`; RF devices only; the callsign is sent as talker alias; after unkey the superframe and the terminator are still sent |
| `rade` | `--eoo` | requires `./install.sh rade`; `--eoo` sends an End-Of-Over marker after unkey and waits for it to finish |
| `digitext` | `--text` (required), `--layout {horizontal,vertical}`, `--zoom`, `--min-freq-hz` | waterfall-drawn text; `--duration` is ignored -- the transmission runs exactly once for however long the rendered text takes |
| `psk31` | `--text` (required), `--tone-hz` | BPSK31 chat; `--duration` ignored, same reason as digitext |
| `rtty` | `--text` (required), `--mark-hz`, `--shift-hz`, `--baud-rate`, `--reverse` | 2-tone FSK Baudot; `--duration` ignored, same reason as digitext |
| `pocsag` | `--ric`, `--kind {alpha,numeric,tone}`, `--text`, `--function 0-3`, `--baud {512,1200,2400}`, `--charset {ascii,de}` | POCSAG paging call (ITU-R M.584, direct FM +-4.5 kHz; with `--device soundcard` the NRZ audio goes to the sound card for an external FM radio); `--duration` ignored; emits a `pocsag_message` event before keying |
| `ft8` | `--call`, `--locator`, `--kind {cq,reply,report,r_report,rrr,rr73,73,free}`, `--dx`, `--report dB`, `--message TEXT`, `--offset-hz` (default 1500), `--slot {any,even,odd}`, `--no-drift-comp` | FT8 message (needs `./install.sh ft8`). Waits for the next matching 15 s UTC slot and starts 0.5 s into it (keyed 3 s early, the gap is filled with silence so the start is exact); `--message` overrides the composed text. `--repeat-count N` repeats every 30 s in the same slot parity (`--repeat-interval`, `--duration` ignored). Emits `ft8_message`, then `ft8_waiting` (`slot_utc`, `seconds`) before each transmission |
| `jtty` | `--text TEXT` (required, at most 80 characters), `--tone-hz` (default 1500), `--freq` (required: the USB dial), `--no-drift-comp` | One JTTY message (docs/jtty/SPEC.md) through WSJT-X's `wsjt-codec`, needs `./install.sh jtty`. Refused before any RF action if empty, too long, more than one line or outside the amateur bands. With `--device soundcard`/`aioc` the audio goes to the radio, which must be on USB. Emits `jtty_message` (`text`, `frames`, `substituted`, `tone_hz`, `duration_s`) |
| `js8` | `--mycall` (required), `--mygrid`, `--kind {cq,hb,allcall,directed,snr_query,snr_reply,ack,free}`, `--to CALL`, `--text TEXT`, `--snr dB`, `--submode {normal,fast,turbo,slow}` (default normal), `--offset-hz` (default 1500), `--no-drift-comp` | JS8 (JS8Call) message, built exactly as JS8Call does (docs/js8/SPEC.md). Its frames go out in consecutive periods of the speed (15/10/6/30 s), each keyed on its own (the first 3 s early, the rest 0.5 s early; dark in between). Refused before any RF action if the whole signal (dial + offset + 8 tones) isn't inside one amateur band. No automatic replies (JS8 automation exists only in the Web-TRX, which has RX and TX in one process). Ctrl-C aborts the rest safely. Free text in fast/turbo/slow needs `./install.sh js8` (JSC word lists). Emits `js8_message`, `js8_waiting`, per frame `keyed` (with `drift_comp_hz_s`)/`unkeyed`/`js8_frame_sent`, then `js8_done` or `js8_cancelled`. The drift pre-compensation carries over from run to run: the end of the last JS8 transmission per device is kept in `$XDG_STATE_HOME/pluto-tx/js8_drift.json` (default `~/.local/state/…`), and a run within 5 min of it treats the device as warm instead of freshly started |
| `meshcore` | `--kind {advert,group,direct}`, `--to-key HEX64` (addressee of `direct`), `--name`, `--route {flood,direct}`, `--role {chat,repeater,room,sensor}`, `--position LAT LON`, `--text`, `--channel-name`, `--channel-key HEX32`, `--preset NAME` | One MeshCore (LoRa) frame: a signed advert of this app's own node identity (`~/.config/pluto-tx/meshcore_identity.json`) an encrypted group text (Public channel unless `--channel-key`) or an encrypted direct message to `--to-key`; carrier from the preset, `--freq`/`--duration` ignored; 10 % duty cycle enforced; on amateur-band frequencies only adverts with a name (callsign) are allowed. Requires gr-lora_sdr + cryptography |
| `meshtastic` | `--text` (required), `--region {eu433,eu868}`, `--modem-preset NAME`, `--callsign`, `--node-id HEX`, `--channel`, `--psk`, `--hop-limit` | One Meshtastic (LoRa) broadcast frame; `--freq`/`--duration` ignored (carrier from the preset, hold time from the frame's airtime). carrier and default channel name follow the preset (firmware slot formula); `eu433` = Ham Mode (callsign required, unencrypted); `eu868` = ISM/SRD, 10 % duty cycle enforced. Requires gr-lora_sdr, see `./install.sh lora` |
| `filebroadcast` | `--file PATH` (repeatable, >=1 required) | round-robin file broadcast; each `--file` is read from disk once at startup |
| `wfm` | `--source device\|file\|stdin\|tone`, `--mono`, `--deviation-hz`, `--preemphasis` | wideband FM stereo -- see [Recipes](#7-recipes) |
| `baseband` | `--deviation-hz` | raw wideband FM passthrough, no audio processing -- see [Recipes](#7-recipes) |

Example:

```bash
pluto-cli tx m17 --freq 432150000 --src-callsign DA2JH --dst-callsign @ALL --power-ceiling -30 --yes
```

### `pluto-cli rx <mode> [common flags] [mode flags]`

Common flags (every mode):

| flag | meaning |
|---|---|
| `--device {pluto,hackrf,rtlsdr,audio,x6200}` | RX hardware backend (default: `pluto`) |
| `--freq-correction-ppm PPM` | Oscillator error of the device in ppm (default 0; positive = the device runs too high, the hardware is tuned lower; scales with `--freq`) |
| `--direct-sampling {off,i,q}` | RTL-SDR only: bypass the tuner and sample the antenna input directly (HF up to 28.8 MHz, aliased above 14.4 MHz; `q` for the RTL-SDR Blog V3). Default `off` |
| `--uri URI` | Connection string; ignored for `audio`. For `--device rtlsdr`: a USB serial, or `host[:port]` of an `rtl_tcp` server (e.g. `192.168.178.34:1234`, port default 1234) to use a dongle on another machine |
| `--freq HZ` | Receive frequency in Hz |
| `--bandwidth HZ` | Device sample rate ("zoom" span), one the `--device` offers: Pluto `1000000/2500000/5000000/8000000/10000000`, RTL-SDR `960000/1024000/1200000/1400000/1800000/1920000/2048000/2400000/2560000/3200000`, HackRF `1000000/2000000/4000000/5000000/8000000/10000000`; omit for the device default |
| `--gain-mode {manual,slow_attack,fast_attack,hybrid}` | AGC mode; refused on a device without AGC (HackRF) |
| `--gain DB` | Manual gain, used when `--gain-mode manual`; refused on a device without one single gain (HackRF) |
| `--lna-gain DB`, `--vga-gain DB`, `--rf-amp` | HackRF's own stages: LNA 0-40 dB in steps of 8, VGA 0-62 dB in steps of 2 (both default 16), RF amplifier +14 dB (default off). Refused on other devices. For digimodes on the HackRF also give `--bandwidth 2000000`: at its default of 4 MS/s JTTY lost frames and about 10 dB on this machine |
| `--audio-out STR` | Output device string, from `pluto-cli devices list-audio-outputs`; empty = system default |
| `--duration SECONDS` | Omit to run until Ctrl-C |
| `--digimode {psk31,rtty,meshtastic,meshcore,pocsag,ft8,js8,jtty,adsl,adsb,aprs}` | Also decode this digimode in parallel and print characters as they arrive (see below). Omit to disable digimode decoding entirely |
| `--psk31-tone-hz HZ` | PSK31 tone-filter center frequency, used with `--digimode psk31` |
| `--rtty-mark-hz HZ` | RTTY mark tone frequency, used with `--digimode rtty` |
| `--rtty-shift-hz HZ` | RTTY mark/space shift, used with `--digimode rtty` (presets: 170/425/850) |
| `--rtty-baud-rate BAUD` | RTTY baud rate, used with `--digimode rtty` (presets: 45.45/50/75/100) |
| `--rtty-reverse` | Swap which tone is Mark vs. Space, used with `--digimode rtty` |
| `--pocsag-show-damaged` | Also report POCSAG calls with unrecoverable codewords (default: only clean calls) |
| `--pocsag-charset {ascii,de}` | Text charset for `--digimode pocsag` (`de` = DIN 66003 umlaut mapping) |
| `--ft8-decoder {auto,jt9,ft8lib}` | Decoder for `--digimode ft8`: WSJT-X's `jt9` (default when installed, finds the most) or ft8_lib. Tune `--freq` to the USB dial frequency (e.g. 14074000) |
| `--ft8-mycall CALL`, `--ft8-mygrid LOC` | Your call/locator for `--digimode ft8` with jt9: replies to you are decoded with a-priori knowledge |
| `--jtty-freq-hz`, `--jtty-tolerance-hz` | Where `--digimode jtty` searches (default 1500 +- 50 Hz), besides two fixed channels at 1200-1800 Hz; it does not search the whole band. Tune `--freq` to the USB dial frequency. With `--device audio` omit `--freq`: a sound card has none, and the option would only shift its audio band |
| `--js8-submode {normal,fast,turbo,slow,all}`, `--js8-decoder {auto,js8,own}` | Speed(s) for `--digimode js8` (default normal; `all` decodes the four at once) and the decoder: JS8Call's own (`tools/js8ref`, built by `./install.sh js8`, default when present) or the built-in numpy one. Tune `--freq` to the USB dial frequency (e.g. 7078000) |
| `--meshtastic-region {eu433,eu868}` / `--meshtastic-modem-preset NAME` | Region (default `eu868`) and Meshtastic modem preset (LongFast, LongModerate, LongSlow, MediumFast, MediumSlow, ShortFast, ShortSlow, ShortTurbo, LongTurbo; default LongFast, the only one verified against real hardware) for `--digimode meshtastic`; retunes to the preset's carrier, `--freq` is ignored; RX `--bandwidth` must be at least twice the preset's LoRa bandwidth. Requires gr-lora_sdr, see `./install.sh lora` |
| `--adsb-locator LOCATOR` | With `--digimode adsb`: Maidenhead locator of the receiver, for surface positions and a range check |
| `--meshcore-decrypt-dm` | With `--digimode meshcore`: also decrypt direct messages addressed to this app's node identity (created if missing; emits `meshcore_identity`); senders must have advertised first |
| `--meshcore-preset NAME` / `--meshcore-channel NAME:HEX32` | MeshCore preset (default `MeshCore EU/UK Narrow`, retunes to its carrier, `--freq` is ignored) and extra group channels to decrypt (repeatable; the Public channel is always decoded) for `--digimode meshcore`. Requires gr-lora_sdr + cryptography |
| `--meshtastic-channel NAME` / `--meshtastic-psk B64` | Channel name (default `LongFast`) and key (default `AQ==` = stock channel; empty = unencrypted) used to read frames |
| `--filebroadcast-save-dir DIR` | Also watch for File Broadcast files in parallel and save each as soon as it's complete (see below) |
| `--json` | One JSON object per line instead of text |

**File Broadcast is an always-on parallel branch** inside
`AdvancedRxFlowgraph`, independent of the primary demod mode -- this mirrors
the real flowgraph exactly, not a `pluto_cli` simplification. That means
`pluto-cli rx m17 --filebroadcast-save-dir ./received` decodes M17 audio to
the chosen output *and* saves any File Broadcast files seen in the same
band, at the same time.

**Digimodes are different: only ONE can ever be active at a
time**, selected via `--digimode`. This is a real GNU Radio limitation, not
a `pluto_cli`-specific restriction: a block with a required input can't be
left disconnected while a flowgraph is running, so switching which digimode
decodes means rebuilding the whole flowgraph -- the GUI apps hit the exact
same constraint (see `pluto_advanced_rx/flowgraph.py`'s own comments) and
handle it by rebuilding whenever the Digimodes tab/selection changes.
`pluto-cli` sidesteps the "switching" case entirely by fixing the digimode
for the whole process lifetime via `--digimode` at startup.

| mode | extra flags | notes |
|---|---|---|
| `fm`, `ssb`, `lsb`, `baseband` | `--width-hz` | demod filter width |
| `fm` | `--no-deemphasis` | turn off the 750 µs de-emphasis (on by default, like a real FM receiver) |
| `rade` | `--no-auto-fine-tune` | requires `./install.sh rade` (RADE V2, not compatible with V1); a signal up to 600 Hz beside `--freq` is found and shifted into place digitally, this option turns that off (the modem itself only takes ±31 Hz) |
| `m17` | -- | requires `./install.sh m17`; each decoded frame is emitted as an `m17_fields` event |
| `dmr` | -- | receive only, experimental; requires `./install.sh digital`; speech goes to `--audio-out`, everything else is emitted as `dmr_message` events; tune to within about 3 kHz |
| `dstar` | -- | receive, experimental; requires `./install.sh digital`; speech goes to `--audio-out`, header (with the measured `offset_hz`), text and positions are emitted as `dstar_message` events; tune to within about 2 kHz |
| `c4fm` | -- | receive, experimental; requires `./install.sh digital`; decodes digital narrow (DN), names VW and the other modes; callsigns are emitted as `c4fm_message` events |
| `wfm` | `--mono`, `--deemphasis {0,50,75}`, `--volume DB`, `--channel-width-hz`, `--lo-offset-hz`, `--status-interval S` | wideband FM broadcast, mono or stereo (pluto, hackrf, rtlsdr only; takes its own options, not the digimode and filebroadcast ones above) -- see [Recipes](#7-recipes) |

Example:

```bash
pluto-cli rx m17 --freq 432150000 --filebroadcast-save-dir ./received --json
```

### `pluto-cli devices <subcommand>`

| subcommand | purpose |
|---|---|
| `scan --tx\|--rx --device TYPE [--timeout S] [--json]` | Find connected hardware for one backend (the same scan the GUI's Scan button runs) |
| `probe --tx\|--rx --device TYPE --connection STR [--timeout S]` | Check one specific connection string is reachable right now |
| `list-audio-inputs [--json]` | Real ALSA input (microphone) devices |
| `list-audio-outputs [--json]` | Real ALSA output (speaker) devices |
| `list-audio-monitors [--json]` | PipeWire sink monitors -- capture whatever's *playing* on a sink, without an acoustic loopback |
| `ensure-loopback --tx-input\|--tx-output\|--rx-input\|--rx-output [--name NAME]` | Create (if missing) one of the four persistent qpwgraph loopback nodes and print its device string |

`--device` for `scan`/`probe` accepts whatever `pluto-cli tx --help`/
`pluto-cli rx --help` list under `--device` for that direction (`pluto`,
`hackrf`, `soundcard`, `aioc` for TX; `pluto`, `hackrf`, `rtlsdr`, `audio` for RX).

Example:

```bash
pluto-cli devices ensure-loopback --tx-input --name my-fldigi-link
```

## 5. Safety model

- **Power ceiling.** Every device backend has its own safe default
  `--power-ceiling` (e.g. Pluto's is -20 dB attenuation) applied when the
  flag is omitted -- the same default the GUI apps start with. `--power`
  (target power) is always clamped between the device minimum and whatever
  ceiling is in effect.
- **Confirmation prompt.** By default, every `tx` command prints `Type YES
  to key up: ` and waits for exactly `YES` before transmitting anything.
  Pass `--yes` to skip this for scripted/unattended use -- doing so is an
  explicit choice to bypass the safety pause, not a default.
- **Ctrl-C / SIGTERM.** Every command installs a signal handler that always
  calls the flowgraph's safe-shutdown path (`shutdown_safe()` on TX, which
  also unkeys if still keyed and forces the device to its safe idle state;
  `shutdown()` on RX) before exiting -- interrupting a `pluto-cli tx`
  command never leaves the radio transmitting.
- **Uncaught exceptions** are also routed through the same safe-shutdown
  path via a `sys.excepthook`, so a crash mid-transmission still unkeys the
  radio before the process exits. Both shutdown paths are idempotent --
  safe to reach from more than one of these converging code paths.
- **M17/RADE end-of-transmission tails.** M17 holds keyed briefly after
  `unkey_ptt()` to send its End-Of-Transmission frame; RADE does the same
  for its End-Of-Over marker when `--eoo` is given. Both waits happen
  automatically before shutdown, matching the GUI apps' own behavior.
- **Connection errors are caught, not thrown.** Before building any
  flowgraph, every `tx`/`rx` command first probes the resolved `--device`/
  `--uri` with a bounded timeout (the same `probe_with_timeout()` check the
  GUI apps' own Connect button runs), and the flowgraph construction itself
  is also wrapped -- an unreachable Pluto IP, a wrong/stale mDNS hit, a
  missing HackRF/RTL-SDR, or a busy audio device all print one `error` line
  (`could not connect to <device> (<connection>): <reason>`) and exit with
  status 1, instead of a raw multi-frame Python traceback. **A real,
  recurring gotcha this surfaces clearly**: the Pluto+'s default connection
  (`ip:plutoplus.local`) is resolved via mDNS, which can intermittently
  return the device's WiFi-interface IP instead of its actual USB-network
  address (`192.168.2.1` in a typical direct-USB setup) -- if you see this
  error for a Pluto+ that's definitely powered on and connected, pass
  `--uri ip:192.168.2.1` (or whatever `pluto-cli devices scan --tx --device
  pluto` reports) explicitly instead of relying on the mDNS name.

## 6. JSON output schema

With `--json`, every line on stdout is exactly one JSON object with an
`"event"` key (marks such as `U` or `O` from GNU Radio and the device
libraries go to stderr, so read the two streams separately). Fields beyond `event` vary per event type:

| event | when | fields |
|---|---|---|
| `keyed` | TX: just keyed up | `mode` (int, the flowgraph's `MODE_*` value) |
| `unkeyed` | TX: just unkeyed | `mode` |
| `interactive_ready` | TX `--interactive`: ready for input | `hint` |
| `shutdown` | TX or RX: safe shutdown has completed | -- |
| `started` | RX: flowgraph is running and unmuted (`--digimode adsl`/`adsb` stay muted: data only) | -- |
| `wfm_listen` | RX `wfm`: once at startup | `device`, `freq_hz`, `sample_rate_hz`, `stereo` (decoder switched on), `deemphasis_us`, `channel_width_hz`, `lo_offset_hz` (250000: the device is always tuned this far below `freq_hz`, to keep its LO leakage out of the channel) |
| `wfm_stereo` | RX `wfm`: the stereo decoder switched on or off, because the 19 kHz pilot appeared or went away (not with `--mono`) | `stereo` (bool), `pilot_khz` (the pilot's peak deviation, about 7.5 on a broadcast signal) |
| `wfm_level` | RX `wfm` with `--status-interval`: every that many seconds | `channel_dbfs` (power in the channel filter, relative to full scale), `pilot_khz`, `stereo` |
| `repeat_wait` | TX with `--repeat-count` > 1: pause before the next transmission (`keyed` then also carries `repetition` and `of`) | `seconds`, `next`, `of` |
| `psk31_char` | RX `--digimode psk31`: one decoded character (RX-only; TX `psk31` prints nothing) | `char` (single character string) |
| `adsb_listen` | RX `--digimode adsb`: once at startup (`--freq` is ignored, needs an RF device and at least 2.4 MS/s) | `freq_hz`, `sample_rate_hz` |
| `adsb_aircraft` | RX `--digimode adsb`: an aircraft that changed, at most once per second each, after its second valid message. Monitoring only, not for navigation or collision avoidance | `icao`, `messages`, `time`, `lat`, `lon`, `position_time`, and as far as received `callsign`, `alt_ft`, `alt_type` (`baro`/`gnss`), `speed_kt`, `speed_type`, `track_deg`, `heading_deg`, `vrate_fpm`, `on_ground`, `emergency`, `squawk` |
| `adsl_listen` | RX `--digimode adsl`: once at startup (`--freq` is ignored, needs an RF device and at least 1.8 MS/s) | `channels_hz`, `freq_hz`, `sample_rate_hz` |
| `adsl_packet` | RX `--digimode adsl`: one packet that passed its CRC. Monitoring only, not for navigation or collision avoidance | `channel_hz`, `kind`, `version`, `key_index`, `raw`, `correlation`, `frequency_offset_hz`, `address`, `address_label`, `address_table_name`, `relayed`, `payload_type`; `kind` = `traffic` also `lat`, `lon`, `alt_m` (above the WGS-84 ellipsoid), `speed_mps`, `climb_mps`, `track_deg` (each null if the sender marks it invalid), `timestamp_s`, `category`, `flight_state`, `emergency` and the integrity fields |
| `meshcore_identity` | RX `--meshcore-decrypt-dm`: once at startup | `public_key` |
| `meshcore_listen` | RX `--digimode meshcore`: once at startup | `preset`, `freq_hz` |
| `meshcore_packet` | TX `meshcore`: the frame about to be sent (`kind`, `route`, `bytes`, `airtime_s`, `freq_hz`, `name`/`text`/`channel`). RX: one received frame | RX: `kind` (`advert`/`group_text`/`other`), `route`, `type`, `hops`, `verified`, `raw_len`, plus `name`, `role`, `public_key`, `latitude`, `longitude`, `timestamp` (adverts) or `channel`, `sender`, `text` (group texts) |
| `meshtastic_listen` | RX `--digimode meshtastic`: once at startup | `preset`, `freq_hz`, `regulatory` |
| `meshtastic_frame` | TX `meshtastic`: the frame about to be sent (`preset`, `freq_hz`, `text`, `bytes`, `airtime_s`). RX: one received frame | RX: `kind`, `bytes`, and for decodable frames `from`, `to` (hex), `id`, `hop_limit`, `hop_start`, `text` |
| `pocsag_message` | TX `pocsag`: the call about to be sent (`ric`, `function`, `kind`, `baud`, `text`, `duration_s`). RX `--digimode pocsag`: one decoded call | RX: `baud`, `ric`, `function`, `text`, `corrected` (bit errors fixed), `uncorrectable` (codewords lost) |
| `ft8_message` / `ft8_waiting` | TX `ft8`: the message (`text`, `offset_hz`, `duration_s`); before each transmission the slot it goes out in | `slot_utc` (HH:MM:SS), `seconds` until keying, `repetition`/`of` in a series |
| `ft8_missed` | TX `ft8`: the transmitter was ready too late (slow Pluto connection), nothing was sent; with `retry` true it is sent in the next slot of the same parity instead (once) | `late_s` after the start time, `retry` |
| `ft8_decode` / `ft8_slot` | RX `--digimode ft8`: one decoded message; then one summary per decoded slot | `utc` (HHMMSS slot start), `snr_db`, `dt_s`, `freq_hz` (audio offset), `text`; summary: `decodes` |
| `jtty_message` (RX) | RX `--digimode jtty`: every state of a message, the text grows from line to line and the last line of a message is final | `utc`, `freq_hz`, `snr_db`, `text`, `state` (`growing`, `complete`, `expired`, `ended`), `gaps` (offsets of `...` for lost frames) |
| `js8_message` / `js8_waiting` (TX) | TX `js8`: the message as a receiver shows it (`text`, `frames`, `speed`, `offset_hz`, `duration_s`); then the period the first frame goes out in | `slot_utc`, `seconds` until the first frame, `frames` |
| `js8_frame_sent` / `js8_done` / `js8_cancelled` | TX `js8`: after each frame; at the end; on Ctrl-C/abort | `frame_no`/`of`, `frame` (12 characters), `flags`; `frames`; `sent`/`of` |
| `js8_frame` / `js8_message` / `js8_slot` (RX) | RX `--digimode js8`: every decoded frame; every finished (or timed-out) multi-frame message; one summary per decoded period | `utc`, `speed`, `snr_db`, `dt_s`, `freq_hz`, `text`, `frame`, `flags`; message: `sender`, `to`, `text`, `complete`; summary: `decodes` |
| `rtty_char` | RX `--digimode rtty`: one decoded character (RX-only; TX `rtty` prints nothing) | `char` (single character string) |
| `m17_fields` | RX `m17` mode: one decoded M17 frame | the decoded LSF fields dict as reported by `gr-m17` (`dst`, `src`, `type`, `meta`, ...; numpy arrays are converted to plain lists) |
| `dmr_message` | RX `dmr` mode: a call started or ended, a talker alias, a text message, a position, a control message | `at` (Unix time), `khz` (tuned frequency plus the measured offset), `info` (color code, slot, call IDs), `text`, `crc_ok`, `lat`/`lon` if it carries a position |
| `rade_sync` | RX `rade` mode: a RADE signal was locked or lost | `locked`, `offset_hz` (where the signal is, relative to the tuned frequency), `snr_db` (the modem's estimate) |
| `filebroadcast_added` | TX `filebroadcast`: a `--file` was registered at startup | `file_id`, `filename`, `bytes` |
| `filebroadcast_progress` | RX: a watched file's received-byte count changed | `file_id`, `filename`, `bytes_received`, `total_size`, `is_complete` |
| `filebroadcast_saved` | RX: a complete file was written to `--filebroadcast-save-dir` | `file_id`, `filename`, `path` |
| `signal` | a SIGINT/SIGTERM was caught | `signum` |
| `aborted` | TX: confirmation prompt was declined | `reason` |
| `error` | M17/RADE unavailable, an uncaught exception, or a scan/probe failure | `message` |

Without `--json`, the same events print as plain `event key=value ...` lines
(e.g. `keyed mode=2`), and PSK31/RTTY characters print as a raw, unframed
text stream instead of one `psk31_char`/`rtty_char` event per character.

## 7. Recipes

### fldigi (or any digimode app) over the Baseband mode

Baseband mode does no audio processing at all -- signals pass through as
unfiltered/undeviated as the RF chain allows, and can be wider than typical
3 kHz SSB audio (configurable via `--deviation-hz` on TX / `--width-hz` on
RX). Route fldigi's audio through the persistent qpwgraph loopback nodes
instead of real speakers/microphones:

```bash
# One-time: create the loopback nodes (both apps also do this automatically
# at their own startup, but pluto-cli can provision them standalone).
pluto-cli devices ensure-loopback --tx-input
pluto-cli devices ensure-loopback --rx-output

# In fldigi: set Audio > Devices > Capture to the "pluto-tx-input" monitor,
# and Playback to a device patched from "pluto-advanced-rx-output".
# (Use qpwgraph, or `pluto-cli devices list-audio-monitors`, to patch them.)

pluto-cli tx baseband --freq 432150000 --audio-device "monitor:output.pluto-tx-input" \
    --duration 30 --yes
pluto-cli rx baseband --freq 432150000 --audio-out "pluto-advanced-rx-output" \
    --duration 30
```

### WFM (mono or stereo, CLI only)

`tx wfm` is a wideband FM transmitter for `--device pluto` or `hackrf`: peak deviation 75 kHz, audio up to 15 kHz,
50 us pre-emphasis, stereo with 19 kHz pilot and 38 kHz difference signal (`--mono` to switch it off). There is no
RDS, and no WFM transmitter in the apps. `pluto-cli tx wfm --help` lists all options. `rx wfm` is the receiver, see
[Receiving](#receiving-wfm).

#### Sending audio files

The simplest way for any format is `--source stdin`: ffmpeg decodes and resamples, `pluto-cli` expects raw
**16 bit little-endian, 48000 Hz, 2 channels** (`-f s16le -ac 2 -ar 48000`). The data has no header, so a wrong rate
or channel count plays at the wrong speed instead of giving an error. The transmitter unkeys when the input ends.
`--yes` is required because stdin is not available for the confirmation prompt.

```bash
TX="pluto-cli tx wfm --device hackrf --freq 433000000 --power 10 --source stdin --yes"

# MP3 (also FLAC, OGG, M4A, WAV, a video's sound track: only the file name changes)
ffmpeg -v error -i take.mp3 -f s16le -ac 2 -ar 48000 - | $TX

# only 30 seconds, starting at 1:00
ffmpeg -v error -ss 60 -t 30 -i take.mp3 -f s16le -ac 2 -ar 48000 - | $TX

# quiet recording: level it first (--audio-gain DB is the alternative without ffmpeg filters)
ffmpeg -v error -i take.mp3 -af loudnorm=I=-16:TP=-1.5 -f s16le -ac 2 -ar 48000 - | $TX

# mono file: ffmpeg duplicates it to both channels; add --mono to send without the stereo pilot
ffmpeg -v error -i speech.wav -f s16le -ac 2 -ar 48000 - | $TX --mono

# all files of a folder in one transmission
for f in "$PWD"/takes/*.mp3; do
    ffmpeg -v error -nostdin -i "$f" -f s16le -ac 2 -ar 48000 -
done | $TX

# endless repetition until Ctrl-C
ffmpeg -v error -stream_loop -1 -i take.mp3 -f s16le -ac 2 -ar 48000 - | $TX

# sox instead of ffmpeg
sox take.mp3 -t raw -e signed -b 16 -L -c 2 -r 48000 - | $TX
```

`--duration N` caps a stdin transmission at N seconds.

A WAV file can also be read directly (any sample rate, mono or stereo, resampled internally). It is **looped**, so
give its length as `--duration` to send it once. Use an absolute path: the launcher of a checkout install changes
into the repository before it starts.

```bash
ffmpeg -i take.mp3 -c:a pcm_s16le "$PWD/take.wav"
pluto-cli tx wfm --device hackrf --freq 433000000 --power 10 --source file --wav-file "$PWD/take.wav" \
    --duration "$(ffprobe -v error -show_entries format=duration -of csv=p=0 take.wav)"
```

#### Live audio and test tones

```bash
# test tones (left 1 kHz, right 400 Hz)
pluto-cli tx wfm --device hackrf --freq 433000000 --power 10 --source tone --duration 5
# whatever other programs play into the loopback node (connect them to input.pluto-tx-input in qpwgraph)
pluto-cli devices ensure-loopback --tx-input
pluto-cli tx wfm --device hackrf --freq 433000000 --power 10 --audio-device "monitor:output.pluto-tx-input" --duration 0
```

`--freq` has no default. The command does not check the frequency against any band: the signal is about
+-130 kHz wide, keeping it inside what your licence allows is up to you (on 2 m and below it is too wide),
and amateur radio does not allow broadcasting music.

#### Receiving WFM

`rx wfm` receives broadcast-style wideband FM with `--device pluto`, `hackrf` or `rtlsdr` and plays it on the default
audio output (or `--audio-out`, e.g. a PipeWire loopback node). It decodes the stereo multiplex by itself:
the 19 kHz pilot is tracked with a PLL, the 38 kHz difference signal is mixed down, and L/R are matrixed from it.
Stereo is switched in while the pilot stands out of the noise and out again when it goes (the `wfm_stereo` event
says when); `--mono` decodes the sum signal only. De-emphasis is 50 us (`--deemphasis 75` for the Americas).
There is no RDS, no automatic blend and no search or scan: `--freq` is required. The decoder
(`pluto_advanced_rx/wfm.py`) is the one of pluto-advanced-rx and Web-TRX, which have WFM as a receive mode, too.

```bash
pluto-cli rx wfm --device rtlsdr --freq 100000000 --duration 30
pluto-cli rx wfm --device hackrf --freq 99900000 --lna-gain 24 --vga-gain 20 --status-interval 1 --json
# a test round trip, one device sends and another receives (dummy load or a short cable, 70 cm band)
pluto-cli tx wfm --device pluto --freq 433000000 --power -40 --source tone --duration 15 --yes &
pluto-cli rx wfm --device rtlsdr --freq 433000000 --status-interval 1 --duration 10
```

The default `--bandwidth` (device sample rate) is 2.5 MS/s for the Pluto, 2 MS/s for the HackRF and 2.4 MS/s for the
RTL-SDR; any rate the device offers from 960 kS/s up works, a lower one is cheaper for the CPU. The channel
filter is flat to +-120 kHz and 53 dB down from +-200 kHz on (`--channel-width-hz` changes the width): a neighbour on
the next 200 kHz channel is rejected, the sidebands of a strong stereo signal are not cut. The device is always tuned `--lo-offset-hz` (250 kHz) below the station and the signal mixed back digitally, so that the device's own LO leakage, which the HackRF cannot remove and which is stronger than a weak station, stays outside the channel; 0 switches this off. Gain options are those of
the other `rx` modes (`--gain-mode`/`--gain` on the Pluto and RTL-SDR, `--lna-gain`/`--vga-gain`/`--rf-amp` on the
HackRF); too much gain on a strong local station overloads the front end and sounds like distortion.


### File Broadcast round-trip

```bash
pluto-cli tx filebroadcast --freq 432150000 --file report.pdf --duration 20 --yes &
pluto-cli rx filebroadcast --freq 432150000 --filebroadcast-save-dir ./received --duration 25
```

Note there's no `rx filebroadcast` mode by itself -- File Broadcast RX is
always-on in parallel with whichever primary mode you pick (`fm` works
fine as a no-op placeholder primary mode if you only care about the file).

### M17 TX -> RX test

```bash
pluto-cli tx m17 --freq 432150000 --src-callsign DA2JH --power-ceiling -50 --yes &
pluto-cli rx m17 --freq 432150000 --device rtlsdr --duration 15 --json
```

(`--power-ceiling -50` here is a deliberately deep attenuation for a
close-range/attended test -- pick a level appropriate to your own setup and
license conditions.)

### RTTY TX -> RX test

```bash
pluto-cli tx rtty --freq 432150000 --text "DE DA2JH PSE K" --power-ceiling -20 --yes &
pluto-cli rx fm --freq 432150000 --device rtlsdr --digimode rtty --duration 15 --json
```

Defaults are the classic HF-RTTY tone pair (Mark 2125Hz, 170Hz shift,
45.45 baud) -- override with `--mark-hz`/`--shift-hz`/`--baud-rate` on TX
and the matching `--rtty-mark-hz`/`--rtty-shift-hz`/`--rtty-baud-rate` on
RX. Any RX mode works alongside `--digimode rtty` (`fm` above is just a
placeholder primary mode -- RTTY decodes from the IF stage independently
of it, same as PSK31).

### APRS

```bash
pluto-cli rx fm --device rtlsdr --digimode aprs --json          # starts on 144.800 MHz; --freq wins if given
pluto-cli tx aprs --freq 144800000 --call DA2JH-9 --locator JO43 --comment "Hello" --yes --json
pluto-cli tx aprs --freq 144800000 --call DA2JH --kind message --to DL1ABC --text "Hello" --message-id 1 --yes
```

Receiving stays muted and prints `aprs_listen` once and `aprs_packet` per packet. `tx aprs` sends one packet per call and has no
default frequency on purpose. `--path` takes `WIDE1-1,WIDE2-1` (default), `WIDE2-1` or `none`. It refuses before keying without a
valid callsign, outside the amateur bands or with text that is too long. There is no minimum interval here; the channel is shared,
so a shell loop should keep a pause of about 30 s. Nothing has been sent on 144.800 MHz yet; see `docs/aprs/SPEC.md`.

### ADS-B reception (aircraft, 1090 MHz)

```bash
pluto-cli rx fm --device rtlsdr --digimode adsb --adsb-locator JO43 --json
```

Receive only: this project never transmits on 1090 MHz, not even for testing. The tuning is fixed at 1090 MHz (`--freq` is
ignored) and the audio stays muted; `fm` is only a placeholder primary mode. `--bandwidth` must be at least 2400000. A locator
is optional: positions on the ground need it, and it lets impossible positions be rejected. Monitoring only, not for
navigation or collision avoidance.

### ADS-L reception (aircraft, 868 MHz)

```bash
pluto-cli rx fm --device rtlsdr --digimode adsl --json
pluto-cli rx fm --device pluto --uri ip:plutoplus.local --digimode adsl --json
```

Receives 868.2 and 868.4 MHz at the same time and emits one `adsl_packet` per packet that passes its
CRC. The tuning is fixed at 868.85 MHz (`--freq` is ignored) and the audio stays muted; `fm` is only a
placeholder primary mode. `--bandwidth` must be at least 1800000; the device defaults all fit, and more
does not improve reception. Receive only: this project has no ADS-L transmitter. Monitoring only, not
for navigation or collision avoidance. Not yet confirmed on real air traffic and not yet tested on a
real HackRF, see `docs/adsl/SPEC.md`.

## 8. Exit codes & known limitations

- Exit code `0`: success. `1`: a handled error (bad device, unreachable
  connection, M17/RADE unavailable, declined confirmation). `130`: Ctrl-C.
- **No live waterfall/spectrum display.** `pluto-cli` is headless by
  design -- for spectrum visualization, PSK31 waterfall tuning, or visual
  digitext composition, use the GUI apps (`pluto-tx`, `pluto-advanced-rx`).
- **One process per physical device at a time** -- see the hardware-
  exclusivity note in [section 1](#1-overview--philosophy).
- `tx digitext`/`tx psk31`/`tx rtty`/`tx pocsag` ignore `--duration`: their transmission
  length is computed from the rendered text and cannot be shortened or
  extended.
- **Only one digimode can decode at a time** (`--digimode`) -- see
  section 4's own note on why this is a real GNU Radio limitation, not a
  `pluto_cli` restriction.
