"""PyQt5 GUI for the PlutoSDR TX app (stage 3+).

Deliberately PyQt5, not PyQt6: libgnuradio-qtgui on this system is linked
against Qt5, and mixing two Qt runtimes in one process is a crash risk.
"""
import os
import signal
import subprocess
import sys
import time

from PyQt5 import QtCore, QtGui, QtWidgets, sip

from . import audio_devices
from . import config
from . import dcs
from . import devices
from . import digitext
from . import dmr_codec
from . import dstar_codec
from . import ysf_codec
from . import filebroadcast
from . import pocsag
from . import aprs_codec
from . import jtty_codec
from . import pocsag_codec
from . import ft8
from . import js8, js8_message, js8_phy
from . import freq_correction
from .devices import pluto as pluto_device
from .flowgraph import (
    PlutoTxFlowgraph, DMR_AVAILABLE, DSTAR_AVAILABLE, C4FM_AVAILABLE, M17_AVAILABLE, FREEDV_AVAILABLE, RADE_AVAILABLE, LORA_AVAILABLE, MESHCORE_AVAILABLE,
    FT8_AVAILABLE,
    _default_wav_path,
)
if LORA_AVAILABLE:
    from . import meshtastic_codec
if MESHCORE_AVAILABLE:
    from . import meshcore_codec
from .freedv_ctypes import FREEDV_MODE_2020, FREEDV_MODE_2020B


# Right-hand waterfall column: about half of the width the waterfall had when it spanned the single-column window.
WATERFALL_PANEL_MIN_WIDTH_PX = 400


def _ntp_synchronized():
    """True if systemd reports the clock as NTP-synchronised (or if that can't be determined)."""
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                             capture_output=True, text=True, timeout=2).stdout.strip()
        return out != "no"
    except Exception:
        return True


# PlutoTxFlowgraph's arguments for the DMR row, in the order of set_dmr_call()
_DMR_ARGS = ("dmr_source_id", "dmr_destination_id", "dmr_color_code", "dmr_group", "dmr_callsign")
# likewise the D-STAR and C4FM rows, in the order of set_dstar_call() and set_c4fm_call()
_DSTAR_ARGS = ("dstar_callsign", "dstar_ur", "dstar_rpt1", "dstar_rpt2", "dstar_suffix", "dstar_text")
_C4FM_ARGS = ("c4fm_callsign", "c4fm_destination", "c4fm_downlink", "c4fm_uplink", "c4fm_dgid", "c4fm_narrow")


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, uri, frequency_hz=config.DEFAULT_FREQUENCY,
                 atten_ceiling_db=pluto_device.DEFAULT_ATTEN_CEILING, mode=PlutoTxFlowgraph.MODE_FM,
                 source=PlutoTxFlowgraph.SRC_MIC, wav_path=None, m17_src_callsign="",
                 m17_dst_callsign=config.M17_DEFAULT_DST_CALLSIGN,
                 freedv_variant=config.FREEDV_DEFAULT_MODE, freedv_callsign="",
                 digitext_text=config.DIGITEXT_DEFAULT_TEXT, digitext_layout=digitext.LAYOUT_HORIZONTAL,
                 digitext_zoom=1, digitext_min_freq_hz=config.DIGITEXT_MIN_FREQ_HZ,
                 psk31_text="", psk31_tone_hz=config.PSK31_DEFAULT_TONE_HZ,
                 rtty_text="", rtty_mark_hz=config.RTTY_MARK_HZ_DEFAULT,
                 rtty_shift_hz=config.RTTY_SHIFT_HZ_DEFAULT, rtty_baud_rate=config.RTTY_BAUD_RATE_DEFAULT,
                 rtty_reverse=False,
                 meshtastic_preset_index=0, meshtastic_text="", meshtastic_callsign=""):
        """Builds the window in a disconnected/default state using the given
        initial settings (mirrors PlutoTxFlowgraph's own constructor
        defaults), then immediately attempts one real connection via
        _rebuild() -- the exact same bounded-timeout, exception-safe path
        already used for every later reconnect. If the device isn't
        reachable at startup, __init__ finishes with the window in exactly
        the state a manual Disconnect leaves it in (self.tb is None,
        controls disabled, status message explaining why) instead of
        crashing or hanging the whole app before a window ever appears."""
        super().__init__()
        self.tb = None
        self.setWindowTitle("PlutoSDR TX")
        self._armed = True  # False after emergency stop, until re-armed
        # Single source of truth for "what mode is actually active right
        # now" -- decoupled from either combo box's own currentData(),
        # since mode_combo (Audio tab: FM/SSB/M17/FreeDV/RADE/File
        # Broadcast) and digimode_combo (Digimodes tab: Waterfall Writer/
        # PSK31, its own dedicated combo, per explicit request to pull
        # these two out of mode_combo/the Audio tab) are two separate
        # widgets that can't both represent the live mode at once. Kept in
        # sync by _activate_mode(), called from both combos' own change
        # handlers and from _on_mode_tab_changed() when landing on a tab
        # makes its own combo (or File-Transfer's fixed mode) active again.
        self._current_mode = mode
        # The last Audio-tab mode actually selected -- restored when the
        # operator clicks back to the "Audio" tab (see
        # _on_mode_tab_changed() below). Defaults to FM if the app was
        # started directly in File Broadcast or a Digimodes-tab mode.
        self._last_audio_mode = (
            mode if mode not in (PlutoTxFlowgraph.MODE_FILEBROADCAST, PlutoTxFlowgraph.MODE_DIGITEXT,
                                  PlutoTxFlowgraph.MODE_PSK31, PlutoTxFlowgraph.MODE_RTTY,
                                  PlutoTxFlowgraph.MODE_MESHTASTIC, PlutoTxFlowgraph.MODE_MESHCORE,
                                  PlutoTxFlowgraph.MODE_POCSAG, PlutoTxFlowgraph.MODE_FT8,
                                  PlutoTxFlowgraph.MODE_JS8, PlutoTxFlowgraph.MODE_APRS, PlutoTxFlowgraph.MODE_JTTY)
            else PlutoTxFlowgraph.MODE_FM
        )
        # Bumped on every Digitext PTT press -- see _schedule_digitext_auto_unkey()
        # for why this exists (real bug: repeated sends of the same text cut
        # off early).
        self._digitext_ptt_epoch = 0
        # Same per-press staleness guard as Digitext's, for PSK31's own
        # auto-unkey timers (see _schedule_psk31_auto_unkey()).
        self._psk31_ptt_epoch = 0
        # Same per-press staleness guard, for RTTY's own auto-unkey timers
        # (see _schedule_rtty_auto_unkey()).
        self._rtty_ptt_epoch = 0
        # Same per-press staleness guard for Meshtastic's one-shot frame timers.
        self._meshtastic_ptt_epoch = 0
        # Same per-press staleness guard for POCSAG's one-shot call timers.
        self._pocsag_ptt_epoch = 0
        self._meshcore_ptt_epoch = 0
        # FT8: a PTT press arms a transmission for the next matching UTC slot; bumping this epoch
        # cancels a pending one (and makes its auto-unkey timers stale, same guard as the others).
        self._ft8_ptt_epoch = 0
        self._ft8_waiting = False
        self._ft8_tx_at = 0.0
        self._ft8_start_at = 0.0
        self._ft8_tick_timer = QtCore.QTimer(self)
        self._ft8_tick_timer.setInterval(500)
        self._ft8_tick_timer.timeout.connect(self._ft8_tick)
        # JS8: a PTT press arms a whole message (its frames in consecutive periods); every frame is keyed
        # and unkeyed on its own by timers. Bumping the epoch makes all pending frame timers stale.
        self._js8_epoch = 0
        self._js8_active = False
        self._js8_plan = []
        self._js8_next = 0
        self._js8_frame_end_at = 0.0
        self._js8_tick_timer = QtCore.QTimer(self)
        self._js8_tick_timer.setInterval(500)
        self._js8_tick_timer.timeout.connect(self._js8_tick)
        # Repeat series state, see _repeat_begin()/_finish_one_shot().
        self._repeat_active = False
        self._repeat_total = 1
        self._repeat_sent = 0
        self._repeat_epoch = 0
        self._repeat_next_time = 0.0
        self._repeat_tick_timer = QtCore.QTimer(self)
        self._repeat_tick_timer.setInterval(1000)
        self._repeat_tick_timer.timeout.connect(self._repeat_update_button)
        # Carrier frequency (MHz) to restore when leaving Meshtastic mode, whose
        # presets retune the device to 433.5/869.525 MHz.
        self._freq_before_lora = None
        self._meshtastic_node_id = meshtastic_codec.random_node_id() if LORA_AVAILABLE else 0
        self._meshtastic_default_channel = ""  # set once the preset combo exists
        self._atten_ceiling_db = atten_ceiling_db  # fixed for the session, carried across reconnects
        self._wav_path = wav_path or _default_wav_path()  # carried across reconnects; updated on a file pick
        self._audio_device = ""  # carried across reconnects; updated when source_combo picks a different mic

        # Two columns like pluto_advanced_rx: the left column holds every control tab/section exactly as before
        # (natural width), the right column the TX baseband waterfall (about half as wide as it used to be when
        # it spanned the whole window, and it takes any extra width when the window is enlarged).
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        columns_layout = QtWidgets.QHBoxLayout(central)
        layout = QtWidgets.QVBoxLayout()          # the left column: all sections below are added to this name
        columns_layout.addLayout(layout, 0)

        # --- 4-section top-level layout: every widget below is constructed
        # in its usual place (unchanged) but added to one of these section
        # containers instead of `layout` directly -- Qt layouts are live, so
        # it doesn't matter that e.g. audio_tab_layout gets its actual
        # content (mode_row etc.) appended further down in this method; only
        # the ORDER these few statements install section1/mode_tab_widget
        # into `layout` itself matters for the top-to-bottom visual order.
        # See _section_title()/_hline() below.
        layout.addWidget(self._section_title("Device & TX Power"))
        section1 = QtWidgets.QVBoxLayout()
        layout.addLayout(section1)
        layout.addWidget(self._hline())

        layout.addWidget(self._section_title("Mode"))
        self.mode_tab_widget = QtWidgets.QTabWidget()
        audio_tab = QtWidgets.QWidget()
        audio_tab_layout = QtWidgets.QVBoxLayout(audio_tab)
        self.mode_tab_widget.addTab(audio_tab, "Audio")
        # Digimodes now hosts real content (Digitext, below) -- the first of
        # several planned digimodes, per explicit request. File-Transfer
        # stays a future-work placeholder, disabled with a tooltip, same
        # "show it exists, explain why it's off" convention already used
        # for the M17/FreeDV/RADE mode-combo entries below.
        digimodes_tab = QtWidgets.QWidget()
        digimodes_tab_layout = QtWidgets.QVBoxLayout(digimodes_tab)
        self.mode_tab_widget.addTab(digimodes_tab, "Digimodes")
        # File-Transfer: Phase 1 minimal UI (file picker + status label) --
        # the full multi-file directory table is Phase 4 scope (see the
        # plan). Enabled now, mirroring Digimodes' own tab.
        filetransfer_tab = QtWidgets.QWidget()
        filetransfer_tab_layout = QtWidgets.QVBoxLayout(filetransfer_tab)
        self.mode_tab_widget.addTab(filetransfer_tab, "File-Transfer")
        layout.addWidget(self.mode_tab_widget)
        layout.addWidget(self._hline())

        layout.addWidget(self._section_title("PTT / Control"))

        # --- Device type + connection ------------------------------------
        # One connection combo shared by every backend (holds a libiio URI
        # for PlutoSDR, a HackRF serial -- or blank for "the only attached
        # one" -- for HackRF): both are just a connection string with an
        # optional Scan-populated dropdown, so a second widget pair per
        # backend would only duplicate this row, not add real capability.
        # Relabelled/retooltipped by _on_device_type_changed() below.
        device_row = QtWidgets.QHBoxLayout()
        device_row.addWidget(QtWidgets.QLabel("Device Type:"))
        self.device_type_combo = QtWidgets.QComboBox()
        for device_type, device_cls in devices.DEVICE_REGISTRY.items():
            self.device_type_combo.addItem(device_cls.display_name, device_type)
        # Soundcard used to be greyed out here whenever RADE_AVAILABLE was False
        # ("Soundcard output is RADE-only") -- stale even before AIOC: FM/Digitext/
        # PSK31/RTTY/POCSAG have all had their own Soundcard-output branch for a
        # while (see _AUDIO_ONLY_CAPABLE_MODES), none of them needing RADE at all,
        # so Soundcard is useful regardless of RADE_AVAILABLE. No mode-combo-style
        # graying needed for either audio-only device type.
        self.device_type_combo.currentIndexChanged.connect(self._on_device_type_changed)
        device_row.addWidget(self.device_type_combo)
        self.device_label = QtWidgets.QLabel("Device (hostname or IP):")
        device_row.addWidget(self.device_label)
        self.uri_combo = QtWidgets.QComboBox()
        self.uri_combo.setEditable(True)
        self.uri_combo.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self.uri_combo.addItem(uri)
        self.uri_combo.setEnabled(False)  # editable only while disconnected
        device_row.addWidget(self.uri_combo, 1)
        self.scan_button = QtWidgets.QPushButton("Scan")
        self.scan_button.clicked.connect(self._on_scan_clicked)
        device_row.addWidget(self.scan_button)
        self.connect_button = QtWidgets.QPushButton("Disconnect")
        self.connect_button.clicked.connect(self._on_connect_clicked)
        device_row.addWidget(self.connect_button)
        section1.addLayout(device_row)

        # AIOC only: a real serial port (PTT) AND a real ALSA device are two
        # genuinely separate things (unlike every other backend here, where one
        # opaque connection string is enough) -- uri_combo above becomes the ALSA
        # device field for AIOC (see _update_device_connection_labels()), and this
        # extra row carries the serial port. Hidden for every other device type
        # (_sync_device_dependent_widgets()); Scan (the same button above) fills
        # both at once for AIOC, see _on_scan_clicked().
        self.aioc_serial_row = QtWidgets.QHBoxLayout()
        self.aioc_serial_label = QtWidgets.QLabel("Serial Port (PTT):")
        self.aioc_serial_row.addWidget(self.aioc_serial_label)
        self.aioc_serial_combo = QtWidgets.QComboBox()
        self.aioc_serial_combo.setEditable(True)
        self.aioc_serial_combo.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self.aioc_serial_combo.setEnabled(False)  # editable only while disconnected, like uri_combo
        self.aioc_serial_row.addWidget(self.aioc_serial_combo, 1)
        section1.addLayout(self.aioc_serial_row)

        # --- Web-TRX row: state of the browser UI's server + Start/Stop/Open
        # (pluto_tx/webtrx_widget.py). Built defensively: whatever goes wrong
        # here, the app itself still starts -- the row then only says why.
        # Built here (the device handlers below refer to it), shown in its own
        # section at the bottom of the column (see the end of this layout).
        try:
            from .webtrx_widget import WebTrxRow
            self.webtrx_row = WebTrxRow(
                has_device=lambda: self.tb is not None,
                release_device=lambda: self._disconnect() if self.tb is not None else None,
                device_type=lambda: self.device_type_combo.currentData(),
                show_message=lambda text: self.status_label.setText(text),
            )
            webtrx_widget = self.webtrx_row
        except Exception as e:
            self.webtrx_row = None
            webtrx_widget = QtWidgets.QLabel(f"Web-TRX: not available ({e})")

        self._update_device_connection_labels()

        # --- Frequency + fine tune ---------------------------------
        freq_row = QtWidgets.QHBoxLayout()
        freq_row.addWidget(QtWidgets.QLabel("Frequency (MHz):"))
        self.freq_spin = QtWidgets.QDoubleSpinBox()
        self.freq_spin.setDecimals(4)
        self.freq_spin.setRange(47.0, 6000.0)
        self.freq_spin.setSingleStep(0.001)
        self.freq_spin.setValue(frequency_hz / 1e6)
        self.freq_spin.valueChanged.connect(self._on_freq_changed)
        freq_font = self.freq_spin.font()
        freq_font.setPointSize(freq_font.pointSize() + 6)
        self.freq_spin.setFont(freq_font)
        freq_row.addWidget(self.freq_spin)

        freq_row.addWidget(QtWidgets.QLabel("Fine tune (Hz):"))
        self.fine_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.fine_slider.setRange(-config.FINE_TUNE_RANGE_HZ, config.FINE_TUNE_RANGE_HZ)
        self.fine_slider.setValue(0)
        self.fine_slider.valueChanged.connect(self._on_fine_changed)
        freq_row.addWidget(self.fine_slider)
        self.fine_label = QtWidgets.QLabel("0 Hz")
        self.fine_label.setMinimumWidth(70)
        freq_row.addWidget(self.fine_label)

        # Manual oscillator correction in ppm (a ratio, so a known error scales
        # with the tuned frequency) -- shown for every RF backend
        # (supports_frequency_correction), default 0. Sign convention: see
        # pluto_tx/freq_correction.py (the device's error; positive = runs high).
        self.freq_correction_label = QtWidgets.QLabel("Freq. correction (ppm):")
        self.freq_correction_label.setVisible(False)
        freq_row.addWidget(self.freq_correction_label)
        self.freq_correction_spin = QtWidgets.QDoubleSpinBox()
        self.freq_correction_spin.setDecimals(2)
        self.freq_correction_spin.setRange(*freq_correction.PPM_RANGE)
        self.freq_correction_spin.setSingleStep(0.1)
        self.freq_correction_spin.setValue(0.0)
        self.freq_correction_spin.setToolTip(
            "Oscillator error of this device in ppm, scaling with the tuned frequency. "
            "Positive = the device runs too HIGH (it transmits above the frequency shown); "
            "the app tunes the hardware lower to compensate. Example: a receiver shows your "
            "432.150 MHz carrier at 432.125 MHz -> the device is ~58 ppm low -> enter -58. "
            "Default 0 (use it once a TCXO is fitted or the error is measured)."
        )
        self.freq_correction_spin.valueChanged.connect(self._on_freq_correction_changed)
        self.freq_correction_spin.setVisible(False)
        freq_row.addWidget(self.freq_correction_spin)
        section1.addLayout(freq_row)

        # --- Mode + source -------------------------------------------
        mode_row = QtWidgets.QHBoxLayout()
        mode_row.addWidget(QtWidgets.QLabel("Mode:"))
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItem("FM", PlutoTxFlowgraph.MODE_FM)
        self.mode_combo.addItem("SSB (USB)", PlutoTxFlowgraph.MODE_SSB)
        self.mode_combo.addItem("SSB (LSB)", PlutoTxFlowgraph.MODE_LSB)
        self.mode_combo.addItem("M17", PlutoTxFlowgraph.MODE_M17)
        if not M17_AVAILABLE:
            # gr-m17 is an optional, from-source dependency (see
            # ./install.sh m17) -- grey out rather than hide, so the operator
            # can see the mode exists and why it's unavailable.
            m17_item_idx = self.mode_combo.findData(PlutoTxFlowgraph.MODE_M17)
            item = self.mode_combo.model().item(m17_item_idx)
            item.setEnabled(False)
            self.mode_combo.setItemData(
                m17_item_idx, "gr-m17 is not installed -- see ./install.sh m17 / README", QtCore.Qt.ToolTipRole
            )
        self.mode_combo.addItem("DMR (Direct Mode)", PlutoTxFlowgraph.MODE_DMR)
        if not DMR_AVAILABLE:
            dmr_item_idx = self.mode_combo.findData(PlutoTxFlowgraph.MODE_DMR)
            self.mode_combo.model().item(dmr_item_idx).setEnabled(False)
            self.mode_combo.setItemData(
                dmr_item_idx, "DMR is not built -- see ./install.sh digital / README", QtCore.Qt.ToolTipRole
            )
        for label, dv_mode, available in (("D-STAR", PlutoTxFlowgraph.MODE_DSTAR, DSTAR_AVAILABLE),
                                          ("C4FM (System Fusion)", PlutoTxFlowgraph.MODE_C4FM, C4FM_AVAILABLE)):
            self.mode_combo.addItem(label, dv_mode)  # not "mode": that is the constructor's argument
            if not available:
                idx = self.mode_combo.findData(dv_mode)
                self.mode_combo.model().item(idx).setEnabled(False)
                self.mode_combo.setItemData(idx, f"{label} is not built -- see ./install.sh digital / README",
                                            QtCore.Qt.ToolTipRole)
        self.mode_combo.addItem("FreeDV", PlutoTxFlowgraph.MODE_FREEDV)
        if not FREEDV_AVAILABLE:
            # Unlike M17, this normally shouldn't trigger -- libcodec2 with
            # 2020/2020B support is already a transitive dependency of the
            # `gnuradio` apt package (see config.py's FreeDV comment).
            # Still grey out defensively for an older libcodec2 build.
            freedv_item_idx = self.mode_combo.findData(PlutoTxFlowgraph.MODE_FREEDV)
            item = self.mode_combo.model().item(freedv_item_idx)
            item.setEnabled(False)
            self.mode_combo.setItemData(
                freedv_item_idx, "libcodec2 on this system lacks FreeDV 2020/2020B support", QtCore.Qt.ToolTipRole
            )
        self.mode_combo.addItem("RADE", PlutoTxFlowgraph.MODE_RADE)
        if not RADE_AVAILABLE:
            # rade_c is an optional, from-source dependency (see
            # ./install.sh rade) -- grey out rather than hide, same as M17.
            rade_item_idx = self.mode_combo.findData(PlutoTxFlowgraph.MODE_RADE)
            item = self.mode_combo.model().item(rade_item_idx)
            item.setEnabled(False)
            self.mode_combo.setItemData(
                rade_item_idx, "librade.so/lpcnet_demo not found -- see ./install.sh rade / README",
                QtCore.Qt.ToolTipRole,
            )
        # File Broadcast: always available, no gating block (pure Python/
        # NumPy encoder, no external from-source dependency).
        #
        # Waterfall Writer/PSK31 are deliberately NOT entries here -- per
        # explicit request, the two Digimodes-tab modes get their OWN
        # dedicated combo (digimode_combo, built below with the rest of
        # the Digimodes tab's content) instead of living in this Audio-tab
        # combo alongside FM/SSB/M17/FreeDV/RADE. self._current_mode (not
        # mode_combo.currentData()) is the actual source of truth for
        # "which mode is active" everywhere in this file -- see its own
        # comment above and _activate_mode() below.
        self.mode_combo.addItem("File Broadcast", PlutoTxFlowgraph.MODE_FILEBROADCAST)
        # Baseband: always available, same reasoning as File Broadcast --
        # pure GNU Radio blocks, no optional/from-source dependency to gate.
        self.mode_combo.addItem("Baseband", PlutoTxFlowgraph.MODE_BASEBAND)
        # Sync to the flowgraph's ACTUAL mode before wiring the change
        # signal -- otherwise the combo always shows "FM" regardless of
        # what mode tb was actually constructed with (e.g. --mode ssb, or
        # M17 passed in directly), and connecting the signal first would
        # fire _on_mode_changed() -> tb.set_mode() before tb.start() has
        # run, which raises (blocks.selector's ninputs isn't known yet).
        initial_idx = self.mode_combo.findData(mode)
        if initial_idx >= 0:
            self.mode_combo.setCurrentIndex(initial_idx)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_row.addWidget(self.mode_combo)

        mode_row.addWidget(QtWidgets.QLabel("Source:"))
        self.source_combo = QtWidgets.QComboBox()
        # One entry per real input device (System Default first, so a
        # fresh install/first launch behaves exactly like before this
        # device list existed), each tagged SRC_MIC on Qt.UserRole (kept
        # identical to the old 2-item combo's contract, so findData(source)
        # below and set_source()'s SRC_MIC/SRC_FILE check both still work
        # unmodified) plus the actual ALSA device string on a second,
        # custom role -- see _on_source_changed() for why a second role
        # instead of just switching on label text.
        for device_str, label in audio_devices.list_input_devices().items():
            idx = self.source_combo.count()
            self.source_combo.addItem(label, PlutoTxFlowgraph.SRC_MIC)
            self.source_combo.setItemData(idx, device_str, QtCore.Qt.UserRole + 1)
        # PipeWire sink monitors (capture whatever's PLAYING on a sink,
        # e.g. another app's audio, as if it were a mic) -- same SRC_MIC/
        # device-string role scheme as real input devices above; the
        # "monitor:..." device string is a convention private to
        # audio_devices.py (see open_input_device()), so nothing here or
        # in _on_source_changed()/_rebuild() needs to treat it specially.
        for device_str, label in audio_devices.list_monitor_devices().items():
            idx = self.source_combo.count()
            self.source_combo.addItem(label, PlutoTxFlowgraph.SRC_MIC)
            self.source_combo.setItemData(idx, device_str, QtCore.Qt.UserRole + 1)
        # A persistent, always-visible PipeWire node (a named pw-loopback
        # pair, ensure_persistent_input_node() spawns/finds it) -- unlike
        # the two categories above, this one exists independent of
        # whether pluto-tx is even running, so it's a stable patch point
        # in qpwgraph an operator can wire once (e.g. from a softphone or
        # a voice synth) rather than something ephemeral tied to this
        # app's own connection lifecycle. Same SRC_MIC/device-string role
        # scheme -- it's just another "monitor:..." string as far as
        # _on_source_changed()/_rebuild() are concerned. None (PipeWire
        # tooling unavailable) simply omits this entry.
        persistent_device_str = audio_devices.ensure_persistent_input_node()
        if persistent_device_str is not None:
            idx = self.source_combo.count()
            self.source_combo.addItem("pluto-tx Input (qpwgraph)", PlutoTxFlowgraph.SRC_MIC)
            self.source_combo.setItemData(idx, persistent_device_str, QtCore.Qt.UserRole + 1)
        # The OUTPUT-side persistent node (see devices/soundcard.py's
        # SoundcardDevice.scan_devices_with_timeout()) is normally only
        # ensured when the operator switches to Soundcard mode and clicks
        # Scan -- create/verify it here too, unconditionally, so BOTH
        # persistent nodes are already up and qpwgraph-visible right after
        # launch (e.g. after a crash took them down) rather than only
        # after that specific combo is first opened. Idempotent/cheap if
        # it already exists (see ensure_persistent_output_node()); the
        # returned string itself isn't needed here.
        audio_devices.ensure_persistent_output_node()
        self.source_combo.addItem("Audio File", PlutoTxFlowgraph.SRC_FILE)
        initial_source_idx = self.source_combo.findData(source)
        if initial_source_idx >= 0:
            self.source_combo.setCurrentIndex(initial_source_idx)
            if source == PlutoTxFlowgraph.SRC_MIC:
                self._audio_device = self.source_combo.currentData(QtCore.Qt.UserRole + 1)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        mode_row.addWidget(self.source_combo)

        self.file_button = QtWidgets.QPushButton(self._file_button_text(self._wav_path))
        self.file_button.setEnabled(False)
        self.file_button.clicked.connect(self._on_pick_file)
        mode_row.addWidget(self.file_button)
        audio_tab_layout.addLayout(mode_row)
        audio_tab_layout.addSpacing(12)

        # --- M17 callsigns -- only VISIBLE in M17 mode (not just enabled/
        # disabled like the other controls), per explicit request: these
        # settings are meaningless outside M17 mode, so hide the whole row
        # rather than just greying it out. Wrapped in a QWidget because
        # QLayout itself has no setVisible() -- only widgets do.
        m17_row = QtWidgets.QHBoxLayout()
        m17_row.addWidget(QtWidgets.QLabel("M17 Src Callsign:"))
        self.m17_src_edit = QtWidgets.QLineEdit(m17_src_callsign)
        self.m17_src_edit.setMaxLength(config.M17_CALLSIGN_MAX_LEN)
        self.m17_src_edit.setPlaceholderText("e.g. DA2JH")
        self.m17_src_edit.textChanged.connect(self._on_m17_src_callsign_changed)
        m17_row.addWidget(self.m17_src_edit)
        m17_row.addWidget(QtWidgets.QLabel("Dst Callsign:"))
        self.m17_dst_edit = QtWidgets.QLineEdit(m17_dst_callsign)
        self.m17_dst_edit.setMaxLength(config.M17_CALLSIGN_MAX_LEN)
        self.m17_dst_edit.textChanged.connect(self._on_m17_dst_callsign_changed)
        m17_row.addWidget(self.m17_dst_edit)
        m17_row.addStretch(1)
        self.m17_row_widget = QtWidgets.QWidget()
        self.m17_row_widget.setLayout(m17_row)
        audio_tab_layout.addWidget(self.m17_row_widget)

        # --- DMR (direct mode) -- visible in DMR mode only, like M17's row. The operator's own ID and callsign are
        # remembered, they are the same every time.
        dmr_settings = QtCore.QSettings("pluto-tx", "dmr")
        dmr_row = QtWidgets.QHBoxLayout()
        dmr_row.addWidget(QtWidgets.QLabel("My DMR ID:"))
        self.dmr_id_edit = QtWidgets.QLineEdit(str(dmr_settings.value("id", "") or ""))
        self.dmr_id_edit.setPlaceholderText("radioid.net")
        self.dmr_id_edit.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression("[0-9]{0,8}")))
        dmr_row.addWidget(self.dmr_id_edit)
        dmr_row.addWidget(QtWidgets.QLabel("Callsign:"))
        self.dmr_callsign_edit = QtWidgets.QLineEdit(str(dmr_settings.value("callsign", "") or ""))
        self.dmr_callsign_edit.setMaxLength(dmr_codec.ALIAS_MAX)
        self.dmr_callsign_edit.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression("[ -~]*")))
        dmr_row.addWidget(self.dmr_callsign_edit)
        dmr_row.addWidget(QtWidgets.QLabel("To:"))
        self.dmr_destination_spin = QtWidgets.QSpinBox()
        self.dmr_destination_spin.setRange(1, dmr_codec.ID_MAX)
        self.dmr_destination_spin.setValue(dmr_codec.DEFAULT_TALKGROUP)
        dmr_row.addWidget(self.dmr_destination_spin)
        self.dmr_private_check = QtWidgets.QCheckBox("Private call")
        self.dmr_private_check.setToolTip("\"To\" is a single station, not a talkgroup")
        dmr_row.addWidget(self.dmr_private_check)
        dmr_row.addWidget(QtWidgets.QLabel("CC:"))
        self.dmr_color_spin = QtWidgets.QSpinBox()
        self.dmr_color_spin.setRange(0, 15)
        self.dmr_color_spin.setValue(dmr_codec.DEFAULT_COLOR_CODE)
        dmr_row.addWidget(self.dmr_color_spin)
        dmr_row.addStretch(1)
        for signal in (self.dmr_id_edit.textChanged, self.dmr_callsign_edit.textChanged,
                       self.dmr_destination_spin.valueChanged, self.dmr_private_check.toggled,
                       self.dmr_color_spin.valueChanged):
            signal.connect(self._on_dmr_changed)
        self.dmr_row_widget = QtWidgets.QWidget()
        self.dmr_row_widget.setLayout(dmr_row)
        audio_tab_layout.addWidget(self.dmr_row_widget)
        self._build_dstar_row(audio_tab_layout)
        self._build_c4fm_row(audio_tab_layout)

        # Baseband deviation -- same "hide the whole row outside its mode"
        # pattern as M17's row above. No existing adjustable-width control
        # to reuse on the TX side (nf_filter's width is a fixed preset, not
        # a slider) -- mirrors RX's own width_slider construction instead.
        baseband_row = QtWidgets.QHBoxLayout()
        baseband_row.addWidget(QtWidgets.QLabel("Deviation (Hz):"))
        self.baseband_deviation_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        bd_lo, bd_hi = config.BASEBAND_DEVIATION_RANGE_HZ
        self.baseband_deviation_slider.setRange(int(bd_lo), int(bd_hi))
        self.baseband_deviation_slider.setValue(int(config.BASEBAND_DEVIATION_HZ))
        self.baseband_deviation_slider.valueChanged.connect(self._on_baseband_deviation_changed)
        baseband_row.addWidget(self.baseband_deviation_slider)
        self.baseband_deviation_label = QtWidgets.QLabel(f"{int(config.BASEBAND_DEVIATION_HZ)} Hz")
        self.baseband_deviation_label.setMinimumWidth(60)
        baseband_row.addWidget(self.baseband_deviation_label)
        self.baseband_row_widget = QtWidgets.QWidget()
        self.baseband_row_widget.setLayout(baseband_row)
        audio_tab_layout.addWidget(self.baseband_row_widget)

        # Sub-audible tone (CTCSS/DCS) -- FM only, same "hide the row outside its mode" pattern.
        subtone_row = QtWidgets.QHBoxLayout()
        subtone_row.addWidget(QtWidgets.QLabel("Sub-audible tone:"))
        self.subtone_kind_combo = QtWidgets.QComboBox()
        self.subtone_kind_combo.addItem("Off", "off")
        self.subtone_kind_combo.addItem("CTCSS", "ctcss")
        self.subtone_kind_combo.addItem("DCS", "dcs")
        subtone_row.addWidget(self.subtone_kind_combo)
        self.subtone_value_combo = QtWidgets.QComboBox()
        self.subtone_value_combo.setMinimumWidth(90)
        subtone_row.addWidget(self.subtone_value_combo)
        subtone_row.addWidget(QtWidgets.QLabel("Level:"))
        self.subtone_level_spin = QtWidgets.QSpinBox()
        self.subtone_level_spin.setRange(*config.SUBTONE_LEVEL_RANGE_PCT)
        self.subtone_level_spin.setValue(config.SUBTONE_LEVEL_DEFAULT_PCT)
        self.subtone_level_spin.setSuffix(" %")
        self.subtone_level_spin.setToolTip(
            "Tone deviation as a percentage of the FM deviation; the voice is turned down by the same "
            "amount while a tone is active, so the total deviation stays the same.\n"
            "The tone starts with PTT -- give the receiver ~0.3 s before talking.")
        subtone_row.addWidget(self.subtone_level_spin)
        subtone_row.addStretch(1)
        self.subtone_row_widget = QtWidgets.QWidget()
        self.subtone_row_widget.setLayout(subtone_row)
        audio_tab_layout.addWidget(self.subtone_row_widget)
        self._fill_subtone_values()
        self.subtone_kind_combo.currentIndexChanged.connect(self._on_subtone_kind_changed)
        self.subtone_value_combo.currentIndexChanged.connect(self._on_subtone_changed)
        self.subtone_level_spin.valueChanged.connect(self._on_subtone_changed)

        # FM deviation + pre-emphasis -- FM with an RF device only (an audio-only
        # device's radio sets both itself).
        fm_voice_row = QtWidgets.QHBoxLayout()
        fm_voice_row.addWidget(QtWidgets.QLabel("FM deviation:"))
        self.fm_deviation_combo = QtWidgets.QComboBox()
        for hz in config.FM_DEVIATION_CHOICES_HZ:
            kind = "narrow, 12.5 kHz channel" if hz < 4000 else "wide, 25 kHz channel"
            self.fm_deviation_combo.addItem(f"±{hz / 1000:g} kHz ({kind})", hz)
        self.fm_deviation_combo.setCurrentIndex(self.fm_deviation_combo.findData(config.FM_DEVIATION_HZ))
        self.fm_deviation_combo.setToolTip(
            "Peak deviation. Many 2m repeaters and rigs still expect ±5 kHz; ±2.5 kHz into a wide "
            "receiver arrives 6 dB quieter.")
        fm_voice_row.addWidget(self.fm_deviation_combo)
        self.fm_preemph_check = QtWidgets.QCheckBox("Pre-emphasis")
        self.fm_preemph_check.setChecked(config.FM_PREEMPH_DEFAULT)
        self.fm_preemph_check.setToolTip(
            "6 dB/octave treble boost (750 µs) that every FM receiver/repeater undoes with its "
            "de-emphasis. Without it the highs arrive ~20 dB too quiet (muffled, hard to understand).")
        fm_voice_row.addWidget(self.fm_preemph_check)
        fm_voice_row.addStretch(1)
        self.fm_voice_row_widget = QtWidgets.QWidget()
        self.fm_voice_row_widget.setLayout(fm_voice_row)
        audio_tab_layout.addWidget(self.fm_voice_row_widget)
        self.fm_deviation_combo.currentIndexChanged.connect(self._on_fm_voice_changed)
        self.fm_preemph_check.toggled.connect(self._on_fm_voice_changed)
        self._update_subtone_controls_enabled()
        self._update_m17_controls_enabled()

        # --- FreeDV variant + callsign row -- only VISIBLE in FreeDV mode,
        # same reasoning as the M17 row above (settings meaningless outside
        # that mode). The callsign field itself is separately PERMANENTLY
        # DISABLED whenever the row IS visible (not wired to
        # _update_freedv_controls_enabled like the variant combo): linking
        # FreeDV's reliable_text station-ID sideband (which this field would
        # feed) crashes the packaged libcodec2 (1.2.0-4) with a confirmed,
        # deterministic SIGFPE inside freedv_comptx_2020() -- see
        # pluto_tx/freedv_ctypes.py's FreeDVSession docstring and the FreeDV
        # section of README.md for the full writeup. Kept visible-but-
        # disabled (not hidden) so the operator can see the feature exists
        # and why it's off, rather than silently doing nothing -- station ID
        # must be handled some other way (e.g. voice ID before/after a
        # FreeDV transmission) until this is resolved upstream.
        freedv_row = QtWidgets.QHBoxLayout()
        freedv_row.addWidget(QtWidgets.QLabel("FreeDV Variant:"))
        self.freedv_variant_combo = QtWidgets.QComboBox()
        self.freedv_variant_combo.addItem("2020", FREEDV_MODE_2020)
        self.freedv_variant_combo.addItem("2020B", FREEDV_MODE_2020B)
        initial_variant_idx = self.freedv_variant_combo.findData(freedv_variant)
        if initial_variant_idx >= 0:
            self.freedv_variant_combo.setCurrentIndex(initial_variant_idx)
        self.freedv_variant_combo.currentIndexChanged.connect(self._on_freedv_variant_changed)
        freedv_row.addWidget(self.freedv_variant_combo)
        freedv_row.addWidget(QtWidgets.QLabel("Callsign:"))
        self.freedv_callsign_edit = QtWidgets.QLineEdit(freedv_callsign)
        self.freedv_callsign_edit.setMaxLength(config.FREEDV_CALLSIGN_MAX_LEN)
        self.freedv_callsign_edit.setPlaceholderText("disabled -- libcodec2 bug, see README")
        self.freedv_callsign_edit.setToolTip(
            "Disabled: linking FreeDV's station-ID text sideband crashes this system's "
            "libcodec2 (confirmed upstream bug). ID by voice before/after instead."
        )
        self.freedv_callsign_edit.setEnabled(False)
        freedv_row.addWidget(self.freedv_callsign_edit)
        freedv_row.addStretch(1)
        self.freedv_row_widget = QtWidgets.QWidget()
        self.freedv_row_widget.setLayout(freedv_row)
        audio_tab_layout.addWidget(self.freedv_row_widget)
        self._update_freedv_controls_enabled()

        # --- RADE EOO (End-of-Over) row -- only VISIBLE in RADE mode, same
        # "hide the whole row" reasoning as M17/FreeDV above. Off by default
        # and needs its own isolated real-hardware verification (Phase I2 of
        # the RADE integration plan, not done yet this session) before being
        # a safe default to turn on -- see flowgraph.py's
        # rade_eoo_enabled docstring. The "SDR vs. Soundcard" output choice
        # that used to live in this row is now the "Soundcard (RADE only)"
        # entry in the Device Type combo above (devices/soundcard.py) --
        # a hint label here points operators back to it.
        rade_row = QtWidgets.QHBoxLayout()
        rade_row.addWidget(QtWidgets.QLabel(
            "(To transmit via an external radio's audio input instead of an SDR, "
            "select \"Soundcard (RADE only)\" as Device Type above.)"
        ))
        self.rade_eoo_checkbox = QtWidgets.QCheckBox("Send EOO tail on unkey")
        self.rade_eoo_checkbox.setChecked(False)
        self.rade_eoo_checkbox.setToolTip(
            "Transmits a brief (144ms) End-of-Over IQ tail after PTT release, "
            "so a receiver gets a clean end-of-stream instead of a hard cutoff. "
            "Off by default -- not yet verified on real hardware."
        )
        self.rade_eoo_checkbox.toggled.connect(self._on_rade_eoo_changed)
        rade_row.addWidget(self.rade_eoo_checkbox)
        rade_row.addStretch(1)
        self.rade_row_widget = QtWidgets.QWidget()
        self.rade_row_widget.setLayout(rade_row)
        audio_tab_layout.addWidget(self.rade_row_widget)
        self._update_rade_controls_enabled()

        # --- Digimode selector -- its OWN dedicated combo (per explicit
        # request, pulled out of mode_combo/the Audio tab entirely), choosing
        # between the Digimodes tab's two members. Selecting either activates
        # it immediately (mirrors mode_combo's own currentIndexChanged ->
        # _on_mode_changed() wiring) via _on_digimode_changed() below.
        digimode_row = QtWidgets.QHBoxLayout()
        digimode_row.addWidget(QtWidgets.QLabel("Digimode:"))
        self.digimode_combo = QtWidgets.QComboBox()
        self.digimode_combo.addItem("Waterfall Writer", PlutoTxFlowgraph.MODE_DIGITEXT)
        self.digimode_combo.addItem("PSK31 (BPSK31 Chat)", PlutoTxFlowgraph.MODE_PSK31)
        self.digimode_combo.addItem("RTTY", PlutoTxFlowgraph.MODE_RTTY)
        self.digimode_combo.addItem("POCSAG (Paging)", PlutoTxFlowgraph.MODE_POCSAG)
        self.digimode_combo.addItem("APRS", PlutoTxFlowgraph.MODE_APRS)
        self.digimode_combo.addItem("FT8", PlutoTxFlowgraph.MODE_FT8)
        if not FT8_AVAILABLE:
            ft8_item = self.digimode_combo.model().item(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_FT8))
            ft8_item.setEnabled(False)
            ft8_item.setToolTip("ft8_lib is not built -- run ./install.sh ft8")
        self.digimode_combo.addItem("JS8 (JS8Call)", PlutoTxFlowgraph.MODE_JS8)
        self.digimode_combo.addItem("JTTY (WSJT-X)", PlutoTxFlowgraph.MODE_JTTY)
        if not jtty_codec.available():
            jtty_item = self.digimode_combo.model().item(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_JTTY))
            jtty_item.setEnabled(False)
            jtty_item.setToolTip("wsjt-codec is not installed -- run ./install.sh jtty")
        self.digimode_combo.addItem("Meshtastic (LoRa)", PlutoTxFlowgraph.MODE_MESHTASTIC)
        self.digimode_combo.addItem("MeshCore (LoRa)", PlutoTxFlowgraph.MODE_MESHCORE)
        if not MESHCORE_AVAILABLE:
            mc_item = self.digimode_combo.model().item(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_MESHCORE))
            mc_item.setEnabled(False)
            mc_item.setToolTip("gr-lora_sdr / the cryptography package is not installed -- see ./install.sh lora / README")
        if not LORA_AVAILABLE:
            lora_item = self.digimode_combo.model().item(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_MESHTASTIC))
            lora_item.setEnabled(False)
            lora_item.setToolTip("gr-lora_sdr / the meshtastic package is not installed -- see ./install.sh lora / README")
        # Sync to the flowgraph's actual mode BEFORE wiring the change
        # signal, same reasoning/ordering as mode_combo's own identical
        # comment above -- avoids firing _on_digimode_changed() ->
        # tb.set_mode() during construction, before tb.start() has run.
        initial_digimode_idx = self.digimode_combo.findData(mode)
        if initial_digimode_idx >= 0:
            self.digimode_combo.setCurrentIndex(initial_digimode_idx)
        self.digimode_combo.currentIndexChanged.connect(self._on_digimode_changed)
        digimode_row.addWidget(self.digimode_combo)
        digimode_row.addStretch(1)
        digimodes_tab_layout.addLayout(digimode_row)

        # Repeat: applies to every one-shot digimode on this tab (Waterfall Writer, PSK31, RTTY, POCSAG,
        # Meshtastic). PTT starts the series; clicking PTT again ends it (also during the pauses).
        repeat_row = QtWidgets.QHBoxLayout()
        repeat_row.addWidget(QtWidgets.QLabel("Repeat:"))
        self.repeat_count_spin = QtWidgets.QSpinBox()
        self.repeat_count_spin.setRange(1, config.REPEAT_COUNT_MAX)
        self.repeat_count_spin.setValue(1)
        self.repeat_count_spin.setSuffix(" \u00d7")
        self.repeat_count_spin.setToolTip(
            f"Number of transmissions per PTT press (1-{config.REPEAT_COUNT_MAX}); 1 = send once. "
            "Click PTT again to stop the series at any time.")
        repeat_row.addWidget(self.repeat_count_spin)
        repeat_row.addWidget(QtWidgets.QLabel("Interval:"))
        self.repeat_interval_spin = QtWidgets.QDoubleSpinBox()
        self.repeat_interval_spin.setRange(*config.REPEAT_INTERVAL_RANGE_S)
        self.repeat_interval_spin.setDecimals(1)
        self.repeat_interval_spin.setValue(config.REPEAT_INTERVAL_DEFAULT_S)
        self.repeat_interval_spin.setSuffix(" s")
        self.repeat_interval_spin.setToolTip(
            "Pause between the end of one transmission and the start of the next (transmitter is off in between).")
        repeat_row.addWidget(self.repeat_interval_spin)
        repeat_row.addStretch(1)
        digimodes_tab_layout.addLayout(repeat_row)

        # --- Digitext controls -- live in the "Digimodes" tab (not
        # audio_tab_layout like every mode above), per explicit request
        # ("Textfeld im Mode-Tab"). Now wrapped in self.digitext_group_widget
        # (a QWidget, same wrap-in-a-QWidget pattern already proven for the
        # M17/FreeDV/RADE rows in the Audio tab) since the Digimodes tab
        # hosts a SECOND mode (PSK31) as of this session -- both groups'
        # visibility is toggled by _update_digitext_controls_enabled()/
        # _update_psk31_controls_enabled() (see below), not by tab
        # selection alone anymore (that only decides WHICH tab is showing,
        # not which of the two groups within it).
        digitext_group = QtWidgets.QWidget()
        digitext_group_layout = QtWidgets.QVBoxLayout(digitext_group)
        digitext_group_layout.setContentsMargins(0, 0, 0, 0)
        digitext_row = QtWidgets.QHBoxLayout()
        digitext_row.addWidget(QtWidgets.QLabel("Text:"))
        self.digitext_text_edit = QtWidgets.QLineEdit(digitext_text)
        self.digitext_text_edit.setMaxLength(config.DIGITEXT_MAX_TEXT_LEN)
        self.digitext_text_edit.setPlaceholderText(config.DIGITEXT_DEFAULT_TEXT)
        self.digitext_text_edit.textChanged.connect(self._on_digitext_text_changed)
        # Enlarged by explicit request -- the default QLineEdit width made a
        # 40-character message barely fit/scroll within the visible box.
        self.digitext_text_edit.setMinimumWidth(420)
        self.digitext_text_edit.setStyleSheet("font-size: 13pt;")
        digitext_row.addWidget(self.digitext_text_edit)
        digitext_row.addWidget(QtWidgets.QLabel("Layout:"))
        self.digitext_layout_combo = QtWidgets.QComboBox()
        self.digitext_layout_combo.addItem("Horizontal (breiter, schneller)", digitext.LAYOUT_HORIZONTAL)
        self.digitext_layout_combo.addItem("Vertikal (schmalbandig, langsamer)", digitext.LAYOUT_VERTICAL)
        initial_layout_idx = self.digitext_layout_combo.findData(digitext_layout)
        if initial_layout_idx >= 0:
            self.digitext_layout_combo.setCurrentIndex(initial_layout_idx)
        self.digitext_layout_combo.currentIndexChanged.connect(self._on_digitext_layout_changed)
        digitext_row.addWidget(self.digitext_layout_combo)
        digitext_row.addWidget(QtWidgets.QLabel("Zoom:"))
        self.digitext_zoom_spin = QtWidgets.QSpinBox()
        # Variable zoom factor, by explicit request ("Buchstaben auch
        # doppelt und dreimal so groß") -- scales the rendered bitmap by
        # this integer factor in BOTH axes (see digitext._apply_zoom), so a
        # letter's proportions stay correct; costs bandwidth (more columns)
        # and time (more rows) linearly, same trade-off the operator already
        # sees in the estimate label below. Capped at 8x, a sanity ceiling
        # only -- "variabel", not literally unbounded.
        self.digitext_zoom_spin.setRange(1, 8)
        self.digitext_zoom_spin.setValue(1)
        self.digitext_zoom_spin.setSuffix("x")
        self.digitext_zoom_spin.valueChanged.connect(self._on_digitext_zoom_changed)
        digitext_row.addWidget(self.digitext_zoom_spin)
        digitext_row.addStretch(1)
        digitext_group_layout.addLayout(digitext_row)

        # --- Offset slider -- by explicit request ("Slider... 4000Hz soll das
        # Maximum sein, ich würde gerne kleinere Werte probieren"): lets the
        # operator trade off against the AD9361 mirror-image finding
        # themselves on their own receiver (see config.py's
        # DIGITEXT_MIN_FREQ_HZ comment and README's Digitext bug 5) instead of
        # only the one fixed 4000Hz default this app ships with. Floor is
        # DIGITEXT_MIN_FREQ_HZ_FLOOR (300Hz, the lowest value already found
        # safe from the OTHER real bug this session -- the Hilbert DC dead
        # zone, README's bug 1); ceiling is DIGITEXT_MIN_FREQ_HZ (4000Hz, the
        # current default and the most-tested/verified value).
        digitext_offset_row = QtWidgets.QHBoxLayout()
        digitext_offset_row.addWidget(QtWidgets.QLabel("Offset zum Traeger:"))
        self.digitext_offset_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.digitext_offset_slider.setRange(
            int(config.DIGITEXT_MIN_FREQ_HZ_FLOOR), int(config.DIGITEXT_MIN_FREQ_HZ)
        )
        self.digitext_offset_slider.setSingleStep(50)
        self.digitext_offset_slider.setPageStep(250)
        self.digitext_offset_slider.setValue(int(digitext_min_freq_hz))
        self.digitext_offset_slider.setToolTip(
            "Frequenzabstand zwischen Traeger und Signalanfang. Weiter unten (naeher "
            "an 300Hz) bedeutet: das reale Spiegelsignal (AD9361-IQ-Imbalance, siehe "
            "README) liegt naeher am eigentlichen Signal und kann auf manchen "
            "Empfaengern wieder sichtbar/stoerend werden -- 4000Hz ist der bisher real "
            "verifizierte Wert, alles darunter ist bewusst zum Ausprobieren."
        )
        self.digitext_offset_slider.valueChanged.connect(self._on_digitext_offset_changed)
        digitext_offset_row.addWidget(self.digitext_offset_slider)
        self.digitext_offset_label = QtWidgets.QLabel(f"{int(digitext_min_freq_hz)} Hz")
        self.digitext_offset_label.setMinimumWidth(60)
        digitext_offset_row.addWidget(self.digitext_offset_label)
        digitext_group_layout.addLayout(digitext_offset_row)

        self.digitext_estimate_label = QtWidgets.QLabel()
        self.digitext_estimate_label.setToolTip(
            "Geschätzte belegte Bandbreite und Sendedauer -- reine Vorschauberechnung "
            "aus den Schriftmetriken, kein tatsächliches Rendern/Encodieren (das passiert "
            "erst beim Senden). Keine feste Obergrenze/Warnung mehr (per Nutzerwunsch "
            "abgeschaltet) -- die Zahl bleibt als Orientierungshilfe stehen, begrenzt aber "
            "nichts."
        )
        digitext_group_layout.addWidget(self.digitext_estimate_label)
        digimodes_tab_layout.addWidget(digitext_group)
        self.digitext_group_widget = digitext_group

        # --- PSK31 controls -- own group widget, same pattern as
        # digitext_group above, coexisting in the same "Digimodes" tab.
        psk31_group = QtWidgets.QWidget()
        psk31_group_layout = QtWidgets.QVBoxLayout(psk31_group)
        psk31_group_layout.setContentsMargins(0, 0, 0, 0)
        psk31_text_row = QtWidgets.QHBoxLayout()
        psk31_text_row.addWidget(QtWidgets.QLabel("Text:"))
        self.psk31_text_edit = QtWidgets.QLineEdit(psk31_text)
        self.psk31_text_edit.setMaxLength(config.PSK31_MAX_TEXT_LEN)
        self.psk31_text_edit.setPlaceholderText("Type a line, then press PTT to send it")
        self.psk31_text_edit.textChanged.connect(self._on_psk31_text_changed)
        self.psk31_text_edit.setMinimumWidth(420)
        self.psk31_text_edit.setStyleSheet("font-size: 13pt;")
        psk31_text_row.addWidget(self.psk31_text_edit)
        psk31_group_layout.addLayout(psk31_text_row)

        psk31_tone_row = QtWidgets.QHBoxLayout()
        psk31_tone_row.addWidget(QtWidgets.QLabel("Tone (Hz):"))
        self.psk31_tone_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.psk31_tone_slider.setRange(int(config.PSK31_TONE_RANGE_HZ[0]), int(config.PSK31_TONE_RANGE_HZ[1]))
        self.psk31_tone_slider.setSingleStep(10)
        self.psk31_tone_slider.setPageStep(100)
        self.psk31_tone_slider.setValue(int(psk31_tone_hz))
        self.psk31_tone_slider.setToolTip(
            "Audio tone offset from the carrier -- the receiving operator needs to "
            "tune (or auto-tune) to this same tone. Real hardware testing found a "
            "substantial, continuously DRIFTING frequency offset can appear between "
            "independent TX/RX devices -- if the other station reports not "
            "decoding, this is the first thing worth double-checking/re-tuning."
        )
        self.psk31_tone_slider.valueChanged.connect(self._on_psk31_tone_changed)
        psk31_tone_row.addWidget(self.psk31_tone_slider)
        self.psk31_tone_label = QtWidgets.QLabel(f"{int(psk31_tone_hz)} Hz")
        self.psk31_tone_label.setMinimumWidth(60)
        psk31_tone_row.addWidget(self.psk31_tone_label)
        psk31_group_layout.addLayout(psk31_tone_row)

        self.psk31_sent_log = QtWidgets.QTextEdit()
        self.psk31_sent_log.setReadOnly(True)
        self.psk31_sent_log.setMaximumHeight(120)
        self.psk31_sent_log.setToolTip(
            "Local echo of what THIS station has sent -- pluto_tx has no receive "
            "capability at all, so this can never show what was received; that "
            "only ever appears in a separately-running pluto_advanced_rx instance."
        )
        psk31_group_layout.addWidget(self.psk31_sent_log)
        digimodes_tab_layout.addWidget(psk31_group)
        self.psk31_group_widget = psk31_group

        # --- RTTY controls -- own group widget, same pattern as psk31_group
        # above. Unlike PSK31 (fixed 31.25 baud, single tone), RTTY exposes
        # mark frequency, shift, baud rate and Normal/Reverse -- all real,
        # user-adjustable settings (per explicit request).
        rtty_group = QtWidgets.QWidget()
        rtty_group_layout = QtWidgets.QVBoxLayout(rtty_group)
        rtty_group_layout.setContentsMargins(0, 0, 0, 0)
        rtty_text_row = QtWidgets.QHBoxLayout()
        rtty_text_row.addWidget(QtWidgets.QLabel("Text:"))
        self.rtty_text_edit = QtWidgets.QLineEdit(rtty_text)
        self.rtty_text_edit.setMaxLength(config.RTTY_MAX_TEXT_LEN)
        self.rtty_text_edit.setPlaceholderText("Type a line, then press PTT to send it")
        self.rtty_text_edit.textChanged.connect(self._on_rtty_text_changed)
        self.rtty_text_edit.setMinimumWidth(420)
        self.rtty_text_edit.setStyleSheet("font-size: 13pt;")
        rtty_text_row.addWidget(self.rtty_text_edit)
        rtty_group_layout.addLayout(rtty_text_row)

        rtty_settings_row = QtWidgets.QHBoxLayout()
        rtty_settings_row.addWidget(QtWidgets.QLabel("Mark (Hz):"))
        self.rtty_mark_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.rtty_mark_slider.setRange(int(config.RTTY_MARK_HZ_RANGE[0]), int(config.RTTY_MARK_HZ_RANGE[1]))
        self.rtty_mark_slider.setSingleStep(5)
        self.rtty_mark_slider.setPageStep(50)
        self.rtty_mark_slider.setValue(int(rtty_mark_hz))
        self.rtty_mark_slider.valueChanged.connect(self._on_rtty_mark_changed)
        rtty_settings_row.addWidget(self.rtty_mark_slider)
        self.rtty_mark_label = QtWidgets.QLabel(f"{int(rtty_mark_hz)} Hz")
        self.rtty_mark_label.setMinimumWidth(60)
        rtty_settings_row.addWidget(self.rtty_mark_label)

        rtty_settings_row.addWidget(QtWidgets.QLabel("Shift:"))
        self.rtty_shift_combo = QtWidgets.QComboBox()
        for shift in config.RTTY_SHIFT_HZ_PRESETS:
            self.rtty_shift_combo.addItem(f"{shift:g} Hz", shift)
        initial_shift_idx = self.rtty_shift_combo.findData(rtty_shift_hz)
        self.rtty_shift_combo.setCurrentIndex(initial_shift_idx if initial_shift_idx >= 0 else 0)
        self.rtty_shift_combo.currentIndexChanged.connect(self._on_rtty_shift_changed)
        rtty_settings_row.addWidget(self.rtty_shift_combo)

        rtty_settings_row.addWidget(QtWidgets.QLabel("Baud:"))
        self.rtty_baud_combo = QtWidgets.QComboBox()
        for baud in config.RTTY_BAUD_RATE_PRESETS:
            self.rtty_baud_combo.addItem(f"{baud:g}", baud)
        initial_baud_idx = self.rtty_baud_combo.findData(rtty_baud_rate)
        self.rtty_baud_combo.setCurrentIndex(initial_baud_idx if initial_baud_idx >= 0 else 0)
        self.rtty_baud_combo.currentIndexChanged.connect(self._on_rtty_baud_changed)
        rtty_settings_row.addWidget(self.rtty_baud_combo)

        self.rtty_reverse_checkbox = QtWidgets.QCheckBox("Reverse")
        self.rtty_reverse_checkbox.setChecked(rtty_reverse)
        self.rtty_reverse_checkbox.setToolTip(
            "Swaps which audio tone plays Mark vs. Space -- use this if a "
            "counterpart station/rig's tone assignment is flipped relative "
            "to this one, not a change to which frequency is higher."
        )
        self.rtty_reverse_checkbox.toggled.connect(self._on_rtty_reverse_changed)
        rtty_settings_row.addWidget(self.rtty_reverse_checkbox)
        rtty_settings_row.addStretch(1)
        rtty_group_layout.addLayout(rtty_settings_row)

        self.rtty_sent_log = QtWidgets.QTextEdit()
        self.rtty_sent_log.setReadOnly(True)
        self.rtty_sent_log.setMaximumHeight(120)
        self.rtty_sent_log.setToolTip(
            "Local echo of what THIS station has sent -- pluto_tx has no receive "
            "capability at all, so this can never show what was received; that "
            "only ever appears in a separately-running pluto_advanced_rx instance."
        )
        rtty_group_layout.addWidget(self.rtty_sent_log)
        digimodes_tab_layout.addWidget(rtty_group)
        self.rtty_group_widget = rtty_group

        # --- POCSAG (paging) controls -- own group widget, same pattern as rtty_group above.
        # One-shot: PTT builds one paging call from the fields below, sends it (direct FM,
        # +-4.5 kHz) and auto-unkeys after its duration.
        pocsag_group = QtWidgets.QWidget()
        pocsag_layout = QtWidgets.QVBoxLayout(pocsag_group)
        pocsag_layout.setContentsMargins(0, 0, 0, 0)
        pocsag_row1 = QtWidgets.QHBoxLayout()
        pocsag_row1.addWidget(QtWidgets.QLabel("RIC:"))
        self.pocsag_ric_spin = QtWidgets.QSpinBox()
        self.pocsag_ric_spin.setRange(0, pocsag_codec.RIC_MAX)
        self.pocsag_ric_spin.setValue(config.POCSAG_DEFAULT_RIC)
        self.pocsag_ric_spin.setToolTip("Pager address 0-2097151. The default is a test RIC, not a real subscriber.")
        pocsag_row1.addWidget(self.pocsag_ric_spin)
        pocsag_row1.addWidget(QtWidgets.QLabel("Type:"))
        self.pocsag_kind_combo = QtWidgets.QComboBox()
        self.pocsag_kind_combo.addItem("Alphanumeric", "alpha")
        self.pocsag_kind_combo.addItem("Numeric", "numeric")
        self.pocsag_kind_combo.addItem("Tone only", "tone")
        pocsag_row1.addWidget(self.pocsag_kind_combo)
        pocsag_row1.addWidget(QtWidgets.QLabel("Function:"))
        self.pocsag_function_combo = QtWidgets.QComboBox()
        for fn in range(4):
            self.pocsag_function_combo.addItem(str(fn), fn)
        self.pocsag_function_combo.setCurrentIndex(3)
        self.pocsag_function_combo.setToolTip(
            "Two function bits in the address codeword. Networks usually use 3 for text and 0 for numeric.")
        pocsag_row1.addWidget(self.pocsag_function_combo)
        pocsag_row1.addWidget(QtWidgets.QLabel("Baud:"))
        self.pocsag_baud_combo = QtWidgets.QComboBox()
        for baud in config.POCSAG_BAUD_PRESETS:
            self.pocsag_baud_combo.addItem(str(baud), baud)
        self.pocsag_baud_combo.setCurrentIndex(self.pocsag_baud_combo.findData(config.POCSAG_BAUD_DEFAULT))
        pocsag_row1.addWidget(self.pocsag_baud_combo)
        self.pocsag_charset_checkbox = QtWidgets.QCheckBox("German charset")
        self.pocsag_charset_checkbox.setToolTip(
            "DIN 66003 mapping used by German paging networks: [ \\ ] { | } ~ carry \u00c4 \u00d6 \u00dc \u00e4 \u00f6 \u00fc \u00df. "
            "Off = plain 7-bit ASCII.")
        pocsag_row1.addWidget(self.pocsag_charset_checkbox)
        pocsag_row1.addStretch(1)
        pocsag_layout.addLayout(pocsag_row1)
        pocsag_row2 = QtWidgets.QHBoxLayout()
        pocsag_row2.addWidget(QtWidgets.QLabel("Text:"))
        self.pocsag_text_edit = QtWidgets.QLineEdit()
        self.pocsag_text_edit.setMaxLength(config.POCSAG_MAX_TEXT_LEN)
        self.pocsag_text_edit.setPlaceholderText("Message text, then press PTT to send the call")
        self.pocsag_text_edit.setMinimumWidth(420)
        self.pocsag_text_edit.setStyleSheet("font-size: 13pt;")
        pocsag_row2.addWidget(self.pocsag_text_edit)
        pocsag_layout.addLayout(pocsag_row2)
        self.pocsag_info_label = QtWidgets.QLabel("")
        pocsag_layout.addWidget(self.pocsag_info_label)
        self.pocsag_sent_log = QtWidgets.QTextEdit()
        self.pocsag_sent_log.setReadOnly(True)
        self.pocsag_sent_log.setMaximumHeight(120)
        self.pocsag_sent_log.setToolTip("Local echo of the calls THIS station has sent.")
        pocsag_layout.addWidget(self.pocsag_sent_log)
        digimodes_tab_layout.addWidget(pocsag_group)
        self.pocsag_group_widget = pocsag_group
        # --- APRS: one position beacon or text message per PTT press; nothing here repeats by itself.
        aprs_group = QtWidgets.QWidget()
        aprs_layout = QtWidgets.QVBoxLayout(aprs_group)
        aprs_layout.setContentsMargins(0, 0, 0, 0)
        aprs_row1 = QtWidgets.QHBoxLayout()
        aprs_row1.addWidget(QtWidgets.QLabel("Call:"))
        self.aprs_call_edit = QtWidgets.QLineEdit(self._ft8_setting("my_call"))
        self.aprs_call_edit.setMaxLength(9)
        self.aprs_call_edit.setFixedWidth(90)
        aprs_row1.addWidget(self.aprs_call_edit)
        aprs_row1.addWidget(QtWidgets.QLabel("Send:"))
        self.aprs_kind_combo = QtWidgets.QComboBox()
        self.aprs_kind_combo.addItem("Position beacon", "beacon")
        self.aprs_kind_combo.addItem("Message", "message")
        aprs_row1.addWidget(self.aprs_kind_combo)
        aprs_row1.addWidget(QtWidgets.QLabel("Path:"))
        self.aprs_path_combo = QtWidgets.QComboBox()
        for path in config.APRS_PATHS:
            self.aprs_path_combo.addItem(",".join(path) or "none", path)
        aprs_row1.addWidget(self.aprs_path_combo)
        self.aprs_channel_button = QtWidgets.QPushButton(f"Tune {config.APRS_FREQ_HZ / 1e6:.3f} MHz")
        self.aprs_channel_button.setToolTip("Sets the frequency only; nothing is sent until you press PTT.")
        self.aprs_channel_button.clicked.connect(lambda: self.freq_spin.setValue(config.APRS_FREQ_HZ / 1e6))
        aprs_row1.addWidget(self.aprs_channel_button)
        aprs_row1.addStretch(1)
        aprs_layout.addLayout(aprs_row1)
        self.aprs_beacon_widget = QtWidgets.QWidget()
        aprs_row2 = QtWidgets.QHBoxLayout(self.aprs_beacon_widget)
        aprs_row2.setContentsMargins(0, 0, 0, 0)
        aprs_row2.addWidget(QtWidgets.QLabel("Locator:"))
        self.aprs_locator_edit = QtWidgets.QLineEdit(self._ft8_setting("locator"))
        self.aprs_locator_edit.setMaxLength(6)
        self.aprs_locator_edit.setFixedWidth(70)
        self.aprs_locator_edit.setToolTip("The beacon reports the middle of this square, deliberately not your exact position.")
        aprs_row2.addWidget(self.aprs_locator_edit)
        aprs_row2.addWidget(QtWidgets.QLabel("Symbol:"))
        self.aprs_symbol_edit = QtWidgets.QLineEdit(config.APRS_DEFAULT_SYMBOL)
        self.aprs_symbol_edit.setMaxLength(2)
        self.aprs_symbol_edit.setFixedWidth(40)
        aprs_row2.addWidget(self.aprs_symbol_edit)
        aprs_row2.addWidget(QtWidgets.QLabel("Comment:"))
        self.aprs_comment_edit = QtWidgets.QLineEdit()
        self.aprs_comment_edit.setMaxLength(43)
        aprs_row2.addWidget(self.aprs_comment_edit, 1)
        aprs_layout.addWidget(self.aprs_beacon_widget)
        self.aprs_message_widget = QtWidgets.QWidget()
        aprs_row3 = QtWidgets.QHBoxLayout(self.aprs_message_widget)
        aprs_row3.setContentsMargins(0, 0, 0, 0)
        aprs_row3.addWidget(QtWidgets.QLabel("To:"))
        self.aprs_to_edit = QtWidgets.QLineEdit()
        self.aprs_to_edit.setMaxLength(9)
        self.aprs_to_edit.setFixedWidth(90)
        aprs_row3.addWidget(self.aprs_to_edit)
        aprs_row3.addWidget(QtWidgets.QLabel("Text:"))
        self.aprs_text_edit = QtWidgets.QLineEdit()
        self.aprs_text_edit.setMaxLength(aprs_codec.MAX_MESSAGE_TEXT)
        aprs_row3.addWidget(self.aprs_text_edit, 1)
        aprs_layout.addWidget(self.aprs_message_widget)
        self.aprs_info_label = QtWidgets.QLabel("")
        self.aprs_info_label.setWordWrap(True)
        self.aprs_info_label.setTextFormat(QtCore.Qt.PlainText)
        aprs_layout.addWidget(self.aprs_info_label)
        self.aprs_sent_log = QtWidgets.QTextEdit()
        self.aprs_sent_log.setReadOnly(True)
        self.aprs_sent_log.setMaximumHeight(90)
        aprs_layout.addWidget(self.aprs_sent_log)
        digimodes_tab_layout.addWidget(aprs_group)
        self.aprs_group_widget = aprs_group
        self._aprs_message_number = 0
        self._aprs_ptt_epoch = 0
        for signal_ in (self.aprs_call_edit.textChanged, self.aprs_kind_combo.currentIndexChanged, self.aprs_path_combo.currentIndexChanged,
                        self.aprs_locator_edit.textChanged, self.aprs_symbol_edit.textChanged, self.aprs_comment_edit.textChanged,
                        self.aprs_to_edit.textChanged, self.aprs_text_edit.textChanged):
            signal_.connect(self._on_aprs_changed)
        # --- JTTY: one whole message per PTT press; the receiver's text grows as the frames arrive.
        jtty_group = QtWidgets.QWidget()
        jtty_layout = QtWidgets.QVBoxLayout(jtty_group)
        jtty_layout.setContentsMargins(0, 0, 0, 0)
        jtty_row = QtWidgets.QHBoxLayout()
        jtty_row.addWidget(QtWidgets.QLabel("Text:"))
        self.jtty_text_edit = QtWidgets.QLineEdit()
        self.jtty_text_edit.setMaxLength(config.JTTY_MAX_TEXT_LEN)
        self.jtty_text_edit.setPlaceholderText("CQ DA2JH CQ")
        jtty_row.addWidget(self.jtty_text_edit, 1)
        jtty_row.addWidget(QtWidgets.QLabel("Audio:"))
        self.jtty_tone_spin = QtWidgets.QSpinBox()
        self.jtty_tone_spin.setRange(int(config.JTTY_TONE_RANGE_HZ[0]), int(config.JTTY_TONE_RANGE_HZ[1]))
        self.jtty_tone_spin.setValue(int(config.JTTY_DEFAULT_TONE_HZ))
        self.jtty_tone_spin.setSuffix(" Hz")
        self.jtty_tone_spin.setToolTip("The lowest tone; a sound card sends this as audio into the radio, which must be on USB.")
        jtty_row.addWidget(self.jtty_tone_spin)
        self.jtty_drift_check = QtWidgets.QCheckBox("Drift comp.")
        self.jtty_drift_check.setChecked(True)
        self.jtty_drift_check.setToolTip("Pre-compensate the device's oscillator drift during the transmission (matters most on 23 cm).")
        jtty_row.addWidget(self.jtty_drift_check)
        jtty_layout.addLayout(jtty_row)
        self.jtty_info_label = QtWidgets.QLabel("")
        self.jtty_info_label.setWordWrap(True)
        self.jtty_info_label.setTextFormat(QtCore.Qt.PlainText)
        jtty_layout.addWidget(self.jtty_info_label)
        self.jtty_sent_log = QtWidgets.QTextEdit()
        self.jtty_sent_log.setReadOnly(True)
        self.jtty_sent_log.setMaximumHeight(90)
        jtty_layout.addWidget(self.jtty_sent_log)
        digimodes_tab_layout.addWidget(jtty_group)
        self.jtty_group_widget = jtty_group
        self._jtty_ptt_epoch = 0
        self.jtty_text_edit.textChanged.connect(self._on_jtty_changed)
        self.jtty_tone_spin.valueChanged.connect(self._on_jtty_changed)
        self.pocsag_kind_combo.currentIndexChanged.connect(self._on_pocsag_kind_changed)
        for signal_ in (self.pocsag_function_combo.currentIndexChanged, self.pocsag_baud_combo.currentIndexChanged,
                        self.pocsag_ric_spin.valueChanged, self.pocsag_text_edit.textChanged,
                        self.pocsag_charset_checkbox.toggled):
            signal_.connect(self._on_pocsag_changed)

        # --- FT8 controls. Manual sequencing: the operator picks the message for the next slot
        # (CQ, reply, report, RR73, ...), PTT arms it for the next matching 15 s UTC slot.
        ft8_group = QtWidgets.QWidget()
        ft8_layout = QtWidgets.QVBoxLayout(ft8_group)
        ft8_layout.setContentsMargins(0, 0, 0, 0)
        ft8_row1 = QtWidgets.QHBoxLayout()
        ft8_row1.addWidget(QtWidgets.QLabel("My call:"))
        self.ft8_mycall_edit = QtWidgets.QLineEdit(self._ft8_setting("my_call"))
        self.ft8_mycall_edit.setMaxLength(11)
        self.ft8_mycall_edit.setFixedWidth(100)
        ft8_row1.addWidget(self.ft8_mycall_edit)
        ft8_row1.addWidget(QtWidgets.QLabel("Locator:"))
        self.ft8_locator_edit = QtWidgets.QLineEdit(self._ft8_setting("locator"))
        self.ft8_locator_edit.setMaxLength(6)
        self.ft8_locator_edit.setFixedWidth(70)
        self.ft8_locator_edit.setToolTip("Maidenhead locator; FT8 carries the first 4 characters")
        ft8_row1.addWidget(self.ft8_locator_edit)
        ft8_row1.addWidget(QtWidgets.QLabel("DX call:"))
        self.ft8_dxcall_edit = QtWidgets.QLineEdit()
        self.ft8_dxcall_edit.setMaxLength(11)
        self.ft8_dxcall_edit.setFixedWidth(100)
        ft8_row1.addWidget(self.ft8_dxcall_edit)
        ft8_row1.addWidget(QtWidgets.QLabel("Report:"))
        self.ft8_report_spin = QtWidgets.QSpinBox()
        self.ft8_report_spin.setRange(-30, 30)
        self.ft8_report_spin.setValue(-10)
        self.ft8_report_spin.setSuffix(" dB")
        self.ft8_report_spin.setToolTip("The SNR you received the DX station with (the RX app shows it)")
        ft8_row1.addWidget(self.ft8_report_spin)
        ft8_row1.addStretch(1)
        ft8_layout.addLayout(ft8_row1)
        ft8_row2 = QtWidgets.QHBoxLayout()
        ft8_row2.addWidget(QtWidgets.QLabel("Send:"))
        self.ft8_kind_combo = QtWidgets.QComboBox()
        for kind, label in ft8.MESSAGE_KINDS:
            self.ft8_kind_combo.addItem(label, kind)
        ft8_row2.addWidget(self.ft8_kind_combo)
        self.ft8_message_edit = QtWidgets.QLineEdit()
        self.ft8_message_edit.setMaxLength(37)
        self.ft8_message_edit.setMinimumWidth(300)
        self.ft8_message_edit.setStyleSheet("font-size: 13pt; font-family: monospace;")
        self.ft8_message_edit.setToolTip("The message that goes out -- generated from the fields, "
                                         "or type a free text (max. 13 characters)")
        ft8_row2.addWidget(self.ft8_message_edit)
        ft8_row2.addStretch(1)
        ft8_layout.addLayout(ft8_row2)
        ft8_row3 = QtWidgets.QHBoxLayout()
        ft8_row3.addWidget(QtWidgets.QLabel("Audio offset:"))
        self.ft8_offset_spin = QtWidgets.QSpinBox()
        self.ft8_offset_spin.setRange(int(config.FT8_TONE_RANGE_HZ[0]), int(config.FT8_TONE_RANGE_HZ[1]))
        self.ft8_offset_spin.setSingleStep(10)
        self.ft8_offset_spin.setValue(int(config.FT8_DEFAULT_TONE_HZ))
        self.ft8_offset_spin.setSuffix(" Hz")
        self.ft8_offset_spin.setToolTip("Audio frequency of the lowest tone above the USB dial frequency "
                                        "(the signal is 50 Hz wide). Pick a free spot in the RX app's waterfall.")
        ft8_row3.addWidget(self.ft8_offset_spin)
        ft8_row3.addWidget(QtWidgets.QLabel("Slot:"))
        self.ft8_slot_combo = QtWidgets.QComboBox()
        self.ft8_slot_combo.addItem("Next", "any")
        self.ft8_slot_combo.addItem("1st (:00/:30)", "even")
        self.ft8_slot_combo.addItem("2nd (:15/:45)", "odd")
        self.ft8_slot_combo.setToolTip("Transmit in the even or odd 15 s period; answer a station in the "
                                       "opposite period to the one it transmits in. Repeats go every 30 s.")
        ft8_row3.addWidget(self.ft8_slot_combo)
        self.ft8_drift_check = QtWidgets.QCheckBox("Drift comp.")
        self.ft8_drift_check.setChecked(True)
        self.ft8_drift_check.setToolTip(
            "Pre-compensate the Pluto's oscillator drift while transmitting (measured model, "
            "config.FT8_DRIFT_MODEL): without it a Pluto+ drifts ~1-4 Hz/s on 23 cm within a frame, "
            "enough to make it undecodable. Only shown for devices with a drift model.")
        self.ft8_drift_check.toggled.connect(self._on_ft8_drift_toggled)
        ft8_row3.addWidget(self.ft8_drift_check)
        self.ft8_clock_label = QtWidgets.QLabel("")
        self.ft8_clock_label.setStyleSheet("font-family: monospace;")
        ft8_row3.addWidget(self.ft8_clock_label)
        ft8_row3.addStretch(1)
        ft8_layout.addLayout(ft8_row3)
        self.ft8_info_label = QtWidgets.QLabel("")
        ft8_layout.addWidget(self.ft8_info_label)
        self.ft8_sent_log = QtWidgets.QTextEdit()
        self.ft8_sent_log.setReadOnly(True)
        self.ft8_sent_log.setMaximumHeight(120)
        self.ft8_sent_log.setToolTip("Local echo of the FT8 messages THIS station has sent (UTC).")
        ft8_layout.addWidget(self.ft8_sent_log)
        digimodes_tab_layout.addWidget(ft8_group)
        self.ft8_group_widget = ft8_group
        self._ft8_clock_ok = _ntp_synchronized()
        for signal_ in (self.ft8_mycall_edit.textChanged, self.ft8_locator_edit.textChanged,
                        self.ft8_dxcall_edit.textChanged, self.ft8_report_spin.valueChanged,
                        self.ft8_kind_combo.currentIndexChanged):
            signal_.connect(self._on_ft8_fields_changed)
        self.ft8_message_edit.textChanged.connect(self._on_ft8_message_changed)
        self.ft8_offset_spin.valueChanged.connect(self._on_ft8_offset_changed)
        self._ft8_clock_timer = QtCore.QTimer(self)
        self._ft8_clock_timer.setInterval(250)
        self._ft8_clock_timer.timeout.connect(self._update_ft8_clock)
        self._ft8_clock_timer.start()

        # --- JS8 controls (docs/js8/SPEC.md). The message is built exactly as JS8Call builds it
        # (js8_message.build_frames); its frames go out in consecutive periods of the chosen speed, each
        # keyed on its own (see _js8_arm()). No automatic replies.
        js8_group = QtWidgets.QWidget()
        js8_layout = QtWidgets.QVBoxLayout(js8_group)
        js8_layout.setContentsMargins(0, 0, 0, 0)
        js8_row1 = QtWidgets.QHBoxLayout()
        js8_row1.addWidget(QtWidgets.QLabel("My call:"))
        self.js8_mycall_edit = QtWidgets.QLineEdit(self._ft8_setting("my_call"))
        self.js8_mycall_edit.setMaxLength(11)
        self.js8_mycall_edit.setFixedWidth(100)
        self.js8_mycall_edit.setToolTip("Your callsign -- the same setting as in the FT8 group")
        js8_row1.addWidget(self.js8_mycall_edit)
        js8_row1.addWidget(QtWidgets.QLabel("Locator:"))
        self.js8_grid_edit = QtWidgets.QLineEdit(self._ft8_setting("locator"))
        self.js8_grid_edit.setMaxLength(6)
        self.js8_grid_edit.setFixedWidth(70)
        self.js8_grid_edit.setToolTip("Maidenhead locator; CQ and heartbeat carry the first 4 characters")
        js8_row1.addWidget(self.js8_grid_edit)
        js8_row1.addWidget(QtWidgets.QLabel("To:"))
        self.js8_to_edit = QtWidgets.QLineEdit()
        self.js8_to_edit.setMaxLength(12)
        self.js8_to_edit.setFixedWidth(110)
        self.js8_to_edit.setPlaceholderText("CALL")
        self.js8_to_edit.setToolTip("The station you address (directed text, SNR?, SNR report, ACK); the RX "
                                    "app copies a callsign to the clipboard on double-click")
        js8_row1.addWidget(self.js8_to_edit)
        js8_row1.addWidget(QtWidgets.QLabel("Report:"))
        self.js8_snr_spin = QtWidgets.QSpinBox()
        self.js8_snr_spin.setRange(-30, 30)
        self.js8_snr_spin.setValue(-10)
        self.js8_snr_spin.setSuffix(" dB")
        js8_row1.addWidget(self.js8_snr_spin)
        js8_row1.addStretch(1)
        js8_layout.addLayout(js8_row1)
        js8_row2 = QtWidgets.QHBoxLayout()
        js8_row2.addWidget(QtWidgets.QLabel("Send:"))
        self.js8_kind_combo = QtWidgets.QComboBox()
        for kind, label in js8_message.MESSAGE_KINDS:
            self.js8_kind_combo.addItem(label, kind)
        js8_row2.addWidget(self.js8_kind_combo)
        self.js8_text_edit = QtWidgets.QLineEdit()
        self.js8_text_edit.setMinimumWidth(300)
        self.js8_text_edit.setStyleSheet("font-size: 13pt; font-family: monospace;")
        self.js8_text_edit.setPlaceholderText("text (@ALLCALL, to a station, free)")
        js8_row2.addWidget(self.js8_text_edit, 1)
        js8_layout.addLayout(js8_row2)
        js8_row3 = QtWidgets.QHBoxLayout()
        js8_row3.addWidget(QtWidgets.QLabel("Speed:"))
        self.js8_speed_combo = QtWidgets.QComboBox()
        for name, sm in (("Normal (15 s)", js8_phy.NORMAL), ("Fast (10 s)", js8_phy.FAST),
                         ("Turbo (6 s)", js8_phy.TURBO), ("Slow (30 s)", js8_phy.SLOW)):
            self.js8_speed_combo.addItem(name, sm)
        js8_row3.addWidget(self.js8_speed_combo)
        js8_row3.addWidget(QtWidgets.QLabel("Audio offset:"))
        self.js8_offset_spin = QtWidgets.QSpinBox()
        self.js8_offset_spin.setRange(int(config.JS8_TONE_RANGE_HZ[0]), int(config.JS8_TONE_RANGE_HZ[1]) - 160)
        self.js8_offset_spin.setSingleStep(10)
        self.js8_offset_spin.setValue(int(config.JS8_DEFAULT_TONE_HZ))
        self.js8_offset_spin.setSuffix(" Hz")
        self.js8_offset_spin.setToolTip("Audio frequency of the lowest tone above the USB dial frequency "
                                        "(heartbeats: 500-1000 Hz by convention)")
        js8_row3.addWidget(self.js8_offset_spin)
        self.js8_drift_check = QtWidgets.QCheckBox("Drift comp.")
        self.js8_drift_check.setChecked(True)
        self.js8_drift_check.setToolTip("Pre-compensate the device's oscillator drift during each frame "
                                        "(same measured model as FT8)")
        js8_row3.addWidget(self.js8_drift_check)
        self.js8_clock_label = QtWidgets.QLabel("")
        self.js8_clock_label.setStyleSheet("font-family: monospace;")
        js8_row3.addWidget(self.js8_clock_label)
        js8_row3.addStretch(1)
        js8_layout.addLayout(js8_row3)
        self.js8_preview_label = QtWidgets.QLabel("")
        self.js8_preview_label.setWordWrap(True)
        self.js8_preview_label.setStyleSheet("font-family: monospace;")
        js8_layout.addWidget(self.js8_preview_label)
        self.js8_sent_log = QtWidgets.QTextEdit()
        self.js8_sent_log.setReadOnly(True)
        self.js8_sent_log.setMaximumHeight(120)
        self.js8_sent_log.setToolTip("Local echo of the JS8 frames THIS station has sent (UTC).")
        js8_layout.addWidget(self.js8_sent_log)
        digimodes_tab_layout.addWidget(js8_group)
        self.js8_group_widget = js8_group
        for signal_ in (self.js8_mycall_edit.textChanged, self.js8_grid_edit.textChanged,
                        self.js8_to_edit.textChanged, self.js8_snr_spin.valueChanged,
                        self.js8_kind_combo.currentIndexChanged, self.js8_text_edit.textChanged,
                        self.js8_speed_combo.currentIndexChanged, self.js8_offset_spin.valueChanged):
            signal_.connect(self._update_js8_preview)
        self._update_js8_preview()

        # --- Meshtastic (LoRa) controls -- own group widget, same pattern as
        # rtty_group above. One-shot: PTT builds one real Meshtastic packet from
        # the fields below, sends it, and auto-unkeys after its airtime.
        meshtastic_group = QtWidgets.QWidget()
        meshtastic_group_layout = QtWidgets.QVBoxLayout(meshtastic_group)
        meshtastic_group_layout.setContentsMargins(0, 0, 0, 0)

        meshtastic_preset_row = QtWidgets.QHBoxLayout()
        meshtastic_preset_row.addWidget(QtWidgets.QLabel("Preset:"))
        self.meshtastic_preset_combo = QtWidgets.QComboBox()
        for i, preset in enumerate(config.MESHTASTIC_PRESETS):
            self.meshtastic_preset_combo.addItem(preset.name, i)
        self.meshtastic_preset_combo.setCurrentIndex(
            max(0, min(int(meshtastic_preset_index), len(config.MESHTASTIC_PRESETS) - 1)))
        self._meshtastic_default_channel = self._meshtastic_selected_preset().default_channel_name
        self.meshtastic_preset_combo.currentIndexChanged.connect(self._on_meshtastic_preset_changed)
        meshtastic_preset_row.addWidget(self.meshtastic_preset_combo)
        meshtastic_preset_row.addStretch(1)
        meshtastic_group_layout.addLayout(meshtastic_preset_row)

        self.meshtastic_regulatory_label = QtWidgets.QLabel()
        self.meshtastic_regulatory_label.setWordWrap(True)
        meshtastic_group_layout.addWidget(self.meshtastic_regulatory_label)

        meshtastic_text_row = QtWidgets.QHBoxLayout()
        meshtastic_text_row.addWidget(QtWidgets.QLabel("Text:"))
        self.meshtastic_text_edit = QtWidgets.QLineEdit(meshtastic_text)
        self.meshtastic_text_edit.setMaxLength(config.MESHTASTIC_TEXT_MAX_BYTES)
        self.meshtastic_text_edit.setPlaceholderText("Type a message, then press PTT to send it (broadcast)")
        self.meshtastic_text_edit.textChanged.connect(self._on_meshtastic_text_changed)
        self.meshtastic_text_edit.setMinimumWidth(420)
        self.meshtastic_text_edit.setStyleSheet("font-size: 13pt;")
        meshtastic_text_row.addWidget(self.meshtastic_text_edit)
        meshtastic_group_layout.addLayout(meshtastic_text_row)

        meshtastic_settings_row = QtWidgets.QHBoxLayout()
        meshtastic_settings_row.addWidget(QtWidgets.QLabel("Channel:"))
        self.meshtastic_channel_edit = QtWidgets.QLineEdit(self._meshtastic_default_channel)
        self.meshtastic_channel_edit.setMaximumWidth(110)
        self.meshtastic_channel_edit.setToolTip(
            "Channel name -- only feeds the header's channel-hash byte. The stock channel is \"LongFast\".")
        self.meshtastic_channel_edit.textChanged.connect(self._on_meshtastic_channel_changed)
        meshtastic_settings_row.addWidget(self.meshtastic_channel_edit)
        meshtastic_settings_row.addWidget(QtWidgets.QLabel("PSK:"))
        self.meshtastic_psk_edit = QtWidgets.QLineEdit(config.MESHTASTIC_DEFAULT_PSK_B64)
        self.meshtastic_psk_edit.setMaximumWidth(260)
        self.meshtastic_psk_edit.setToolTip(
            "Base64 channel key as shown in the Meshtastic apps. \"AQ==\" is the default "
            "channel key; empty = no encryption. Forced off on Ham-Mode presets (433 MHz).")
        self.meshtastic_psk_edit.textChanged.connect(self._on_meshtastic_channel_changed)
        meshtastic_settings_row.addWidget(self.meshtastic_psk_edit)
        meshtastic_settings_row.addWidget(QtWidgets.QLabel("Hops:"))
        self.meshtastic_hop_spin = QtWidgets.QSpinBox()
        self.meshtastic_hop_spin.setRange(0, config.MESHTASTIC_MAX_HOP_LIMIT)
        self.meshtastic_hop_spin.setValue(config.MESHTASTIC_DEFAULT_HOP_LIMIT)
        self.meshtastic_hop_spin.setToolTip(
            "Hop limit: how many times neighbouring nodes may rebroadcast this packet. "
            "0 = only nodes that hear you directly. Keep it low to not load the mesh.")
        self.meshtastic_hop_spin.valueChanged.connect(self._on_meshtastic_hop_changed)
        meshtastic_settings_row.addWidget(self.meshtastic_hop_spin)
        meshtastic_settings_row.addStretch(1)
        meshtastic_group_layout.addLayout(meshtastic_settings_row)

        meshtastic_id_row = QtWidgets.QHBoxLayout()
        meshtastic_id_row.addWidget(QtWidgets.QLabel("Node ID:"))
        self.meshtastic_node_edit = QtWidgets.QLineEdit(self._format_node_id(self._meshtastic_node_id))
        self.meshtastic_node_edit.setMaximumWidth(110)
        self.meshtastic_node_edit.setToolTip(
            "Your node number on the mesh (8 hex digits). Random per session; "
            "other nodes list you under this ID.")
        self.meshtastic_node_edit.editingFinished.connect(self._on_meshtastic_node_edited)
        meshtastic_id_row.addWidget(self.meshtastic_node_edit)
        self.meshtastic_node_new_button = QtWidgets.QPushButton("New")
        self.meshtastic_node_new_button.clicked.connect(self._on_meshtastic_node_new)
        meshtastic_id_row.addWidget(self.meshtastic_node_new_button)
        meshtastic_id_row.addWidget(QtWidgets.QLabel("Callsign:"))
        self.meshtastic_callsign_edit = QtWidgets.QLineEdit(meshtastic_callsign)
        self.meshtastic_callsign_edit.setMaximumWidth(110)
        self.meshtastic_callsign_edit.setMaxLength(12)
        self.meshtastic_callsign_edit.setToolTip(
            "Required on Ham-Mode presets (433 MHz): appended to every message as the station ID.")
        self.meshtastic_callsign_edit.textChanged.connect(self._on_meshtastic_callsign_changed)
        meshtastic_id_row.addWidget(self.meshtastic_callsign_edit)
        meshtastic_id_row.addStretch(1)
        meshtastic_group_layout.addLayout(meshtastic_id_row)

        self.meshtastic_info_label = QtWidgets.QLabel()
        self.meshtastic_info_label.setWordWrap(True)
        meshtastic_group_layout.addWidget(self.meshtastic_info_label)

        self.meshtastic_sent_log = QtWidgets.QTextEdit()
        self.meshtastic_sent_log.setReadOnly(True)
        self.meshtastic_sent_log.setMaximumHeight(120)
        self.meshtastic_sent_log.setToolTip(
            "Local echo of what THIS station has sent -- what other nodes send "
            "appears in pluto_advanced_rx's Meshtastic mode.")
        meshtastic_group_layout.addWidget(self.meshtastic_sent_log)
        digimodes_tab_layout.addWidget(meshtastic_group)
        self.meshtastic_group_widget = meshtastic_group

        # --- MeshCore (LoRa) controls -- one-shot like Meshtastic: PTT builds one advert or group text and sends it.
        meshcore_group = QtWidgets.QWidget()
        mc_layout = QtWidgets.QVBoxLayout(meshcore_group)
        mc_layout.setContentsMargins(0, 0, 0, 0)
        mc_row1 = QtWidgets.QHBoxLayout()
        mc_row1.addWidget(QtWidgets.QLabel("Preset:"))
        self.meshcore_preset_combo = QtWidgets.QComboBox()
        for i, preset in enumerate(config.MESHCORE_PRESETS):
            self.meshcore_preset_combo.addItem(preset.name, i)
        mc_row1.addWidget(self.meshcore_preset_combo)
        mc_row1.addWidget(QtWidgets.QLabel("Send:"))
        self.meshcore_kind_combo = QtWidgets.QComboBox()
        self.meshcore_kind_combo.addItem("Advert (announce this node)", "advert")
        self.meshcore_kind_combo.addItem("Group text", "group")
        self.meshcore_kind_combo.addItem("Direct message", "direct")
        mc_row1.addWidget(self.meshcore_kind_combo)
        mc_row1.addWidget(QtWidgets.QLabel("Route:"))
        self.meshcore_route_combo = QtWidgets.QComboBox()
        self.meshcore_route_combo.addItem("Flood", "flood")
        self.meshcore_route_combo.addItem("Direct (zero hop)", "direct")
        mc_row1.addWidget(self.meshcore_route_combo)
        mc_row1.addStretch(1)
        mc_layout.addLayout(mc_row1)
        self.meshcore_regulatory_label = QtWidgets.QLabel()
        self.meshcore_regulatory_label.setWordWrap(True)
        mc_layout.addWidget(self.meshcore_regulatory_label)
        mc_row2 = QtWidgets.QHBoxLayout()
        mc_row2.addWidget(QtWidgets.QLabel("Name:"))
        self.meshcore_name_edit = QtWidgets.QLineEdit()
        self.meshcore_name_edit.setMaxLength(meshcore_codec.NAME_MAX_BYTES if MESHCORE_AVAILABLE else 32)
        self.meshcore_name_edit.setMaximumWidth(220)
        self.meshcore_name_edit.setToolTip("Node name in the advert / sender name in a group text. On amateur bands: your callsign.")
        mc_row2.addWidget(self.meshcore_name_edit)
        mc_row2.addWidget(QtWidgets.QLabel("Role:"))
        self.meshcore_role_combo = QtWidgets.QComboBox()
        for role, label in ((1, "Chat"), (2, "Repeater"), (3, "Room server"), (4, "Sensor")):
            self.meshcore_role_combo.addItem(label, role)
        mc_row2.addWidget(self.meshcore_role_combo)
        self.meshcore_position_checkbox = QtWidgets.QCheckBox("Position:")
        mc_row2.addWidget(self.meshcore_position_checkbox)
        self.meshcore_lat_spin = QtWidgets.QDoubleSpinBox()
        self.meshcore_lat_spin.setRange(-90.0, 90.0)
        self.meshcore_lat_spin.setDecimals(5)
        self.meshcore_lat_spin.setValue(51.0)
        self.meshcore_lon_spin = QtWidgets.QDoubleSpinBox()
        self.meshcore_lon_spin.setRange(-180.0, 180.0)
        self.meshcore_lon_spin.setDecimals(5)
        self.meshcore_lon_spin.setValue(10.0)
        mc_row2.addWidget(self.meshcore_lat_spin)
        mc_row2.addWidget(self.meshcore_lon_spin)
        mc_row2.addStretch(1)
        mc_layout.addLayout(mc_row2)
        mc_row3 = QtWidgets.QHBoxLayout()
        mc_row3.addWidget(QtWidgets.QLabel("Channel:"))
        self.meshcore_channel_name_edit = QtWidgets.QLineEdit("Public")
        self.meshcore_channel_name_edit.setMaximumWidth(110)
        mc_row3.addWidget(self.meshcore_channel_name_edit)
        mc_row3.addWidget(QtWidgets.QLabel("Key (32 hex, empty = Public):"))
        self.meshcore_channel_key_edit = QtWidgets.QLineEdit()
        self.meshcore_channel_key_edit.setMaximumWidth(300)
        self.meshcore_channel_key_edit.setPlaceholderText("Public channel")
        mc_row3.addWidget(self.meshcore_channel_key_edit)
        mc_row3.addStretch(1)
        mc_layout.addLayout(mc_row3)
        mc_row3b = QtWidgets.QHBoxLayout()
        mc_row3b.addWidget(QtWidgets.QLabel("To (public key, 64 hex):"))
        self.meshcore_recipient_edit = QtWidgets.QLineEdit()
        self.meshcore_recipient_edit.setPlaceholderText("public key of the addressee (copy it from the RX app's node list)")
        self.meshcore_recipient_edit.setMinimumWidth(480)
        mc_row3b.addWidget(self.meshcore_recipient_edit)
        mc_layout.addLayout(mc_row3b)
        mc_row4 = QtWidgets.QHBoxLayout()
        mc_row4.addWidget(QtWidgets.QLabel("Text:"))
        self.meshcore_text_edit = QtWidgets.QLineEdit()
        self.meshcore_text_edit.setMinimumWidth(420)
        self.meshcore_text_edit.setPlaceholderText("Message, then press PTT")
        mc_row4.addWidget(self.meshcore_text_edit)
        mc_layout.addLayout(mc_row4)
        self.meshcore_identity_label = QtWidgets.QLabel("")
        self.meshcore_identity_label.setToolTip(
            "This app is its own MeshCore node: an Ed25519 key created on first use in ~/.config/pluto-tx/.")
        mc_layout.addWidget(self.meshcore_identity_label)
        self.meshcore_info_label = QtWidgets.QLabel()
        self.meshcore_info_label.setWordWrap(True)
        mc_layout.addWidget(self.meshcore_info_label)
        self.meshcore_sent_log = QtWidgets.QTextEdit()
        self.meshcore_sent_log.setReadOnly(True)
        self.meshcore_sent_log.setMaximumHeight(120)
        self.meshcore_sent_log.setToolTip("Local echo of what THIS station has sent.")
        mc_layout.addWidget(self.meshcore_sent_log)
        digimodes_tab_layout.addWidget(meshcore_group)
        self.meshcore_group_widget = meshcore_group
        self.meshcore_preset_combo.currentIndexChanged.connect(self._on_meshcore_preset_changed)
        for signal_ in (self.meshcore_kind_combo.currentIndexChanged, self.meshcore_route_combo.currentIndexChanged,
                        self.meshcore_name_edit.textChanged, self.meshcore_role_combo.currentIndexChanged,
                        self.meshcore_position_checkbox.toggled, self.meshcore_lat_spin.valueChanged,
                        self.meshcore_lon_spin.valueChanged, self.meshcore_channel_name_edit.textChanged,
                        self.meshcore_channel_key_edit.textChanged, self.meshcore_text_edit.textChanged,
                        self.meshcore_recipient_edit.textChanged):
            signal_.connect(self._on_meshcore_changed)

        digimodes_tab_layout.addStretch(1)
        self._update_digitext_estimate()
        self._update_digitext_controls_enabled()
        self._update_psk31_controls_enabled()
        self._update_rtty_controls_enabled()
        self._update_pocsag_controls_enabled()
        self._update_aprs_controls()
        self._update_jtty_controls()
        self._update_pocsag_info()
        self._on_ft8_fields_changed()
        self._update_ft8_controls_enabled()
        self._update_js8_controls_enabled()
        self._update_meshcore_controls_enabled()
        self._update_meshcore_regulatory_label()
        self._update_meshtastic_controls_enabled()

        # --- File Broadcast rotation list -- lives in the "File-Transfer"
        # tab, same "own tab" convention as Digitext's Digimodes tab.
        # Multi-file UI (a plain list + Add/Remove, live-editable even
        # while broadcasting -- see FileBroadcastSource.request_rebuild()).
        # Start/Stop is deliberately just the existing generic PTT button
        # in its already-supported click-toggle mode (see
        # _configure_ptt_button), not a separate dedicated button: File
        # Broadcast is a Start/Stop hold-to-transmit TX mode exactly like
        # FM/SSB, so it reuses the same E-STOP/armed-state/hardware-
        # readback machinery already built around that one button rather
        # than duplicating any of it.
        self.filebroadcast_list = QtWidgets.QListWidget()
        filetransfer_tab_layout.addWidget(self.filebroadcast_list)
        filebroadcast_btn_row = QtWidgets.QHBoxLayout()
        self.filebroadcast_add_button = QtWidgets.QPushButton("Add File...")
        self.filebroadcast_add_button.clicked.connect(self._on_filebroadcast_add_file)
        filebroadcast_btn_row.addWidget(self.filebroadcast_add_button)
        self.filebroadcast_remove_button = QtWidgets.QPushButton("Remove Selected")
        self.filebroadcast_remove_button.clicked.connect(self._on_filebroadcast_remove_file)
        filebroadcast_btn_row.addWidget(self.filebroadcast_remove_button)
        filebroadcast_btn_row.addStretch(1)
        filetransfer_tab_layout.addLayout(filebroadcast_btn_row)
        # Rotation status: total on-air bytes (framing overhead included)
        # and the estimated time for ONE full rotation cycle at
        # FILEBROADCAST_SYMBOL_RATE_HZ -- directly relevant "per-file
        # status" info (Phase 4 scope): tells the operator roughly how
        # often each file's directory frame (and therefore each of its
        # chunks) repeats, which is exactly what governs how fast a
        # receiver can expect to complete a file (see Phase 3's real
        # gap-fill timing). Computed via a throwaway FileBroadcastPlanner
        # mirroring self._filebroadcast_entries, not tb.filebroadcast_planner
        # directly -- stays informative even while disconnected, same
        # reasoning as Digitext's own estimate label.
        self.filebroadcast_estimate_label = QtWidgets.QLabel()
        filetransfer_tab_layout.addWidget(self.filebroadcast_estimate_label)
        filetransfer_tab_layout.addStretch(1)
        # (filename, data) per entry, indexed the same as the list widget's
        # rows -- carried across reconnects (see _rebuild()) since a fresh
        # PlutoTxFlowgraph's filebroadcast_planner always starts empty.
        # Keeping the actual bytes here (not just paths) means a reconnect
        # doesn't need to re-read files from disk, and survives a file
        # being added from a path that later becomes unavailable.
        self._filebroadcast_entries = []
        self._update_filebroadcast_estimate()
        self._update_filebroadcast_controls_enabled()

        # --- Power / attenuation ---------------------------------------
        # power_slider is reused across backends (relabelled/reranged by
        # _on_device_type_changed()) rather than one slider per device --
        # every backend's primary power stage is a single continuous value,
        # so a second widget would only duplicate this row. amp_checkbox is
        # the one backend-specific extra so far (HackRF's coarse +14dB amp,
        # a non-primary stage with no Pluto equivalent) -- hidden outside
        # HackRF mode, same "hide the whole control, don't just greatly it"
        # reasoning as the M17/FreeDV rows above.
        power_row = QtWidgets.QHBoxLayout()
        self.power_row_label = QtWidgets.QLabel("TX Power (Attenuation, dB):")
        power_row.addWidget(self.power_row_label)
        self.power_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.unlock_full_power = QtWidgets.QCheckBox("Unlock full power")
        self._refresh_power_slider_range()
        self.power_slider.valueChanged.connect(self._on_power_changed)
        self.unlock_full_power.stateChanged.connect(self._on_unlock_changed)
        power_row.addWidget(self.power_slider)
        self.power_label = QtWidgets.QLabel()
        power_row.addWidget(self.power_label)
        power_row.addWidget(self.unlock_full_power)
        self.amp_checkbox = QtWidgets.QCheckBox("TX Amp (+14dB)")
        self.amp_checkbox.setChecked(False)
        self.amp_checkbox.setVisible(False)
        self.amp_checkbox.toggled.connect(self._on_amp_changed)
        power_row.addWidget(self.amp_checkbox)
        section1.addLayout(power_row)
        section1.addSpacing(8)
        self.power_slider.setValue(int(round(atten_ceiling_db)))

        # --- NF (audio) gain -------------------------------------------
        nf_row = QtWidgets.QHBoxLayout()
        nf_row.addWidget(QtWidgets.QLabel("Audio Gain:"))
        self.nf_gain_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.nf_gain_slider.setRange(0, 300)  # percent
        self.nf_gain_slider.setValue(int(config.DEFAULT_NF_GAIN * 100))
        self.nf_gain_slider.valueChanged.connect(self._on_nf_gain_changed)
        nf_row.addWidget(self.nf_gain_slider)
        self.nf_gain_label = QtWidgets.QLabel(f"{int(config.DEFAULT_NF_GAIN * 100)} %")
        self.nf_gain_label.setMinimumWidth(50)
        nf_row.addWidget(self.nf_gain_label)
        audio_tab_layout.addLayout(nf_row)

        # --- NF dynamics processing: noise gate, compressor, limiter -------
        # Attack/release/knee stay fixed (config.py) at all three stages --
        # exposing threshold (+ ratio for the compressor) is the "medium"
        # control depth the operator asked for; the limiter is enable-only
        # (a fixed, tuned safety/quality stage, not a session knob).
        gate_row = QtWidgets.QHBoxLayout()
        self.gate_enable = QtWidgets.QCheckBox("Noise Gate")
        self.gate_enable.setChecked(True)
        self.gate_enable.toggled.connect(self._on_gate_enabled_changed)
        gate_row.addWidget(self.gate_enable)
        gate_row.addWidget(QtWidgets.QLabel("Threshold (dB):"))
        self.gate_threshold_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.gate_threshold_slider.setRange(-80, -20)
        self.gate_threshold_slider.setValue(int(config.GATE_THRESHOLD_DB))
        self.gate_threshold_slider.valueChanged.connect(self._on_gate_threshold_changed)
        gate_row.addWidget(self.gate_threshold_slider)
        self.gate_threshold_label = QtWidgets.QLabel(f"{int(config.GATE_THRESHOLD_DB)} dB")
        self.gate_threshold_label.setMinimumWidth(50)
        gate_row.addWidget(self.gate_threshold_label)
        audio_tab_layout.addLayout(gate_row)

        comp_row = QtWidgets.QHBoxLayout()
        self.compressor_enable = QtWidgets.QCheckBox("Compressor")
        self.compressor_enable.setChecked(True)
        self.compressor_enable.toggled.connect(self._on_compressor_enabled_changed)
        comp_row.addWidget(self.compressor_enable)
        comp_row.addWidget(QtWidgets.QLabel("Threshold (dB):"))
        self.compressor_threshold_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.compressor_threshold_slider.setRange(-40, 0)
        self.compressor_threshold_slider.setValue(int(config.COMPRESSOR_THRESHOLD_DB))
        self.compressor_threshold_slider.valueChanged.connect(self._on_compressor_threshold_changed)
        comp_row.addWidget(self.compressor_threshold_slider)
        self.compressor_threshold_label = QtWidgets.QLabel(f"{int(config.COMPRESSOR_THRESHOLD_DB)} dB")
        self.compressor_threshold_label.setMinimumWidth(50)
        comp_row.addWidget(self.compressor_threshold_label)
        comp_row.addWidget(QtWidgets.QLabel("Ratio:"))
        self.compressor_ratio_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.compressor_ratio_slider.setRange(1, 10)
        self.compressor_ratio_slider.setValue(int(config.COMPRESSOR_RATIO))
        self.compressor_ratio_slider.valueChanged.connect(self._on_compressor_ratio_changed)
        comp_row.addWidget(self.compressor_ratio_slider)
        self.compressor_ratio_label = QtWidgets.QLabel(f"{int(config.COMPRESSOR_RATIO)}:1")
        self.compressor_ratio_label.setMinimumWidth(40)
        comp_row.addWidget(self.compressor_ratio_label)
        self.compressor_gr_label = QtWidgets.QLabel("GR: 0.0 dB")
        self.compressor_gr_label.setMinimumWidth(70)
        comp_row.addWidget(self.compressor_gr_label)
        audio_tab_layout.addLayout(comp_row)

        limiter_row = QtWidgets.QHBoxLayout()
        self.limiter_enable = QtWidgets.QCheckBox("Smooth Limiter (before the hard safety clip)")
        self.limiter_enable.setChecked(True)
        self.limiter_enable.toggled.connect(self._on_limiter_enabled_changed)
        limiter_row.addWidget(self.limiter_enable)
        limiter_row.addStretch(1)
        audio_tab_layout.addLayout(limiter_row)
        audio_tab_layout.addStretch(1)

        # --- PTT + emergency stop + status -------------------------------
        btn_row = QtWidgets.QHBoxLayout()
        self.ptt_button = QtWidgets.QPushButton()
        self.ptt_button.setMinimumHeight(60)
        self.ptt_button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        btn_row.addWidget(self.ptt_button, 3)

        btn_row.addStretch(1)

        # Plain action button, not a persistent toggle -- the PTT button's
        # own label already reflects the current mode (see
        # _reset_ptt_button_visual), so this one doesn't need to.
        self.ptt_mode_button = QtWidgets.QPushButton("Toggle PTT Mode")
        self.ptt_mode_button.setMinimumHeight(60)
        self.ptt_mode_button.clicked.connect(self._on_ptt_mode_toggle_clicked)
        btn_row.addWidget(self.ptt_mode_button)

        # Toggle: one button covers both E-STOP (unchecked -> checked) and
        # re-arm (checked -> unchecked) -- see _on_estop_toggled.
        self.estop_button = QtWidgets.QPushButton("E-STOP")
        self.estop_button.setMinimumHeight(60)
        self.estop_button.setCheckable(True)
        self.estop_button.toggled.connect(self._on_estop_toggled)
        self._style_estop_button(locked=False)
        btn_row.addWidget(self.estop_button)
        layout.addLayout(btn_row)

        # Wires up the PTT button's signals for the default mode (click-toggle).
        self._configure_ptt_button(hold_mode=False)

        self.tx_indicator = QtWidgets.QLabel("READY")
        self.tx_indicator.setAlignment(QtCore.Qt.AlignCenter)
        self.tx_indicator.setMinimumHeight(40)
        self._set_indicator_idle()
        layout.addWidget(self.tx_indicator)

        self.status_label = QtWidgets.QLabel()
        layout.addWidget(self.status_label)

        # Separate from status_label on purpose: this is overwritten every
        # 500ms by _tick()'s HW readback, which would otherwise clobber a
        # connect/disconnect/scan message before the operator ever sees it
        # (that's exactly what happened -- the message was there, just
        # invisible, making Connect look like it silently did nothing). Lives
        # in section1 (Device & TX Power), not here next to status_label --
        # it's a live readback of the connected device's hardware registers.
        self.hw_status_label = QtWidgets.QLabel()
        section1.addWidget(self.hw_status_label)

        layout.addStretch(1)  # extra window height stays below the controls instead of spreading them out

        # --- Web-TRX section, pinned to the bottom edge of the column.
        layout.addWidget(self._hline())
        layout.addWidget(self._section_title("Web-TRX"))
        layout.addWidget(webtrx_widget)

        # --- Live TX waterfall, right column (own sub-layout so it can be swapped out on
        # a device reconnect, which rebuilds the flowgraph) -----------------
        waterfall_panel = QtWidgets.QWidget()
        waterfall_panel.setMinimumWidth(WATERFALL_PANEL_MIN_WIDTH_PX)
        waterfall_panel_layout = QtWidgets.QVBoxLayout(waterfall_panel)
        waterfall_panel_layout.setContentsMargins(0, 0, 0, 0)
        waterfall_panel_layout.addWidget(self._section_title("TX Baseband"))
        self.waterfall_container = QtWidgets.QVBoxLayout()
        waterfall_panel_layout.addLayout(self.waterfall_container, 1)
        columns_layout.addWidget(waterfall_panel, 1)
        self._embed_waterfall(None)

        # --- Lifecycle: periodic tick doubles as (a) Ctrl-C responsiveness
        # for Qt's event loop and (b) a live hardware-state readback, so the
        # GUI can never silently disagree with what's actually on the AD9361
        # (the exact failure mode we hit with SDRangel earlier).
        self._timer = QtCore.QTimer()
        self._timer.timeout.connect(self._tick)
        self._timer.start(500)

        # Everything above builds the window with widgets in their normal
        # (enabled, "Disconnect"-labelled) construction defaults, which only
        # makes sense once actually connected. Put it into the disconnected
        # default presentation first (redundant with what _rebuild()'s own
        # failure branches already do, but matches pluto_advanced_rx's
        # identical setup and doesn't rely on that), then attempt the
        # actual initial connection through the exact same
        # bounded-timeout, exception-safe path a later Connect/reconnect
        # uses. If the device isn't reachable, these defaults are what's
        # left on screen, with an explanatory status message, instead of
        # raising -- so the app always ends up with a window on screen,
        # connected or not.
        self._set_connected_controls_enabled(False)
        self.connect_button.setText("Connect")
        self.uri_combo.setEnabled(True)
        self.aioc_serial_combo.setEnabled(True)
        self.device_type_combo.setEnabled(True)
        self._sync_device_dependent_widgets()  # sync freq range/power label/amp visibility to "PlutoSDR"
        # Show whichever tab actually matches the flowgraph's starting mode
        # (e.g. --mode psk31/filebroadcast) -- mode_combo/digimode_combo's
        # own initial sync (both done before their own change signals were
        # connected, so neither fired _on_mode_changed()/_on_digimode_changed()
        # to do this automatically) only set the COMBO values, not which tab
        # is showing. Done before connecting currentChanged just below, same
        # "sync before wiring the signal" ordering as both combos.
        if self._current_mode == PlutoTxFlowgraph.MODE_FILEBROADCAST:
            self.mode_tab_widget.setCurrentIndex(2)
        elif self._current_mode in (PlutoTxFlowgraph.MODE_DIGITEXT, PlutoTxFlowgraph.MODE_PSK31,
                                    PlutoTxFlowgraph.MODE_RTTY, PlutoTxFlowgraph.MODE_POCSAG,
                                    PlutoTxFlowgraph.MODE_MESHCORE, PlutoTxFlowgraph.MODE_FT8,
                                    PlutoTxFlowgraph.MODE_MESHTASTIC, PlutoTxFlowgraph.MODE_JS8, PlutoTxFlowgraph.MODE_APRS,
                                    PlutoTxFlowgraph.MODE_JTTY):
            self.mode_tab_widget.setCurrentIndex(1)
        # Connected AFTER the initial sync above (and after every widget it
        # touches exists) -- bidirectional counterpart to _on_mode_changed()/
        # _on_digimode_changed()'s own setCurrentIndex() on this same tab
        # widget, fixed after a real regression report: manually clicking the
        # "Audio" tab used to be pure navigation that left mode_combo (and
        # the actual flowgraph mode) on Digitext, with no way back to FM/SSB
        # short of noticing the still-selectable-but-unobvious combo
        # underneath. Now each tab is a real, two-way choice: "Audio" <->
        # the last-used audio mode, "Digimodes" <-> digimode_combo's own
        # selection, "File-Transfer" <-> File Broadcast (see
        # _on_mode_tab_changed()).
        self.mode_tab_widget.currentChanged.connect(self._on_mode_tab_changed)
        self._webtrx_startup = True  # see the Web-TRX check at the top of _rebuild()
        self._rebuild(uri, self._wav_path)
        self._webtrx_startup = False

    # --- helpers ------------------------------------------------------
    @staticmethod
    def _section_title(text):
        label = QtWidgets.QLabel(text)
        font = label.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 1)
        label.setFont(font)
        return label

    @staticmethod
    def _hline():
        frame = QtWidgets.QFrame()
        frame.setFrameShape(QtWidgets.QFrame.HLine)
        frame.setFrameShadow(QtWidgets.QFrame.Sunken)
        return frame

    @staticmethod
    def _file_button_text(wav_path):
        from .flowgraph import _PLACEHOLDER_WAV
        if os.path.abspath(wav_path) == os.path.abspath(_PLACEHOLDER_WAV):
            return "Choose File"
        return os.path.basename(wav_path)

    def _embed_waterfall(self, tb):
        # Only detach the old widget from our layout, never delete it: the
        # underlying Qt widget is owned by its gr-qtgui sink block (part of
        # the OLD flowgraph object), not by this sip.wrapinstance() wrapper --
        # deleteLater() here would race the old flowgraph's own C++ teardown
        # (a real SIGSEGV verified this way once in a predecessor app --
        # never call deleteLater() on this widget, only setParent(None)).
        while self.waterfall_container.count():
            item = self.waterfall_container.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        if tb is not None and tb.waterfall is not None:
            widget = sip.wrapinstance(tb.waterfall.qwidget(), QtWidgets.QWidget)
            widget.setMinimumHeight(300)
            self.waterfall_container.addWidget(widget)

    def _set_connected_controls_enabled(self, enabled: bool):
        for w in (self.freq_spin, self.fine_slider, self.mode_combo, self.digimode_combo, self.source_combo,
                  self.power_slider, self.unlock_full_power, self.amp_checkbox, self.nf_gain_slider,
                  self.gate_enable, self.compressor_enable, self.limiter_enable,
                  self.ptt_button, self.ptt_mode_button, self.estop_button):
            w.setEnabled(enabled)
        # Threshold/ratio sliders additionally depend on their own stage's
        # checkbox -- no point leaving them interactive while that stage is
        # bypassed.
        self.gate_threshold_slider.setEnabled(enabled and self.gate_enable.isChecked())
        self.compressor_threshold_slider.setEnabled(enabled and self.compressor_enable.isChecked())
        self.compressor_ratio_slider.setEnabled(enabled and self.compressor_enable.isChecked())
        self.file_button.setEnabled(enabled and self.source_combo.currentData() == PlutoTxFlowgraph.SRC_FILE)
        self._m17_connected = enabled
        self._update_m17_controls_enabled()
        self._update_dmr_controls_enabled()
        self._freedv_connected = enabled
        self._update_freedv_controls_enabled()
        self._rade_connected = enabled
        self._update_rade_controls_enabled()
        self._digitext_connected = enabled
        self._update_digitext_controls_enabled()
        self._psk31_connected = enabled
        self._update_psk31_controls_enabled()
        self._meshtastic_connected = enabled
        self._update_meshtastic_controls_enabled()
        self._pocsag_connected = enabled
        self._update_pocsag_controls_enabled()
        self._update_aprs_controls()
        self._update_jtty_controls()
        self._ft8_connected = enabled
        self._update_ft8_controls_enabled()
        self._update_js8_controls_enabled()
        self._meshcore_connected = enabled
        self._update_meshcore_controls_enabled()
        self._filebroadcast_connected = enabled
        self._update_filebroadcast_controls_enabled()
        self._baseband_connected = enabled
        self._update_baseband_controls_enabled()
        self._subtone_connected = enabled
        self._update_subtone_controls_enabled()
        self._repeat_connected = enabled
        if not enabled:
            self._repeat_cancel()
        self._repeat_update_controls()

    def _update_subtone_controls_enabled(self):
        is_fm_mode = self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_FM
        self.subtone_row_widget.setVisible(is_fm_mode)
        connected = getattr(self, "_subtone_connected", True)
        kind = self.subtone_kind_combo.currentData()
        self.subtone_kind_combo.setEnabled(connected)
        self.subtone_value_combo.setEnabled(connected and kind != "off")
        self.subtone_level_spin.setEnabled(connected and kind != "off")
        device_cls = devices.DEVICE_REGISTRY[self.device_type_combo.currentData()]
        self.fm_voice_row_widget.setVisible(is_fm_mode and not device_cls.is_audio_only())
        self.fm_deviation_combo.setEnabled(connected)
        self.fm_preemph_check.setEnabled(connected)

    def _apply_fm_voice(self, tb):
        tb.set_fm_deviation(self.fm_deviation_combo.currentData())
        tb.set_fm_preemphasis(self.fm_preemph_check.isChecked())

    def _on_fm_voice_changed(self, *_):
        if self.tb is not None:
            self._apply_fm_voice(self.tb)

    def _fill_subtone_values(self):
        kind = self.subtone_kind_combo.currentData()
        self.subtone_value_combo.blockSignals(True)
        self.subtone_value_combo.clear()
        if kind == "ctcss":
            for hz in config.CTCSS_TONES_HZ:
                self.subtone_value_combo.addItem(f"{hz:.1f} Hz", hz)
            self.subtone_value_combo.setCurrentIndex(self.subtone_value_combo.findData(88.5))
        elif kind == "dcs":
            for code in dcs.STANDARD_CODES:
                for polarity in dcs.POLARITIES:
                    self.subtone_value_combo.addItem(f"{dcs.code_label(code)} {polarity}", (code, polarity))
        self.subtone_value_combo.blockSignals(False)

    def _apply_subtone(self, tb):
        kind = self.subtone_kind_combo.currentData()
        tb.set_subtone_level(self.subtone_level_spin.value())
        tb.set_subtone(kind, None if kind == "off" else self.subtone_value_combo.currentData())

    def _on_subtone_kind_changed(self, _idx):
        self._fill_subtone_values()
        self._update_subtone_controls_enabled()
        self._on_subtone_changed()

    def _on_subtone_changed(self, *_):
        if self.tb is not None:
            self._apply_subtone(self.tb)

    def _update_m17_controls_enabled(self):
        # Visibility follows the selected mode (row hidden entirely outside
        # M17); enabled state within a visible row still follows connection
        # state, same as every other control in the app.
        is_m17_mode = self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_M17
        self.m17_row_widget.setVisible(is_m17_mode)
        connected = getattr(self, "_m17_connected", True)
        self.m17_src_edit.setEnabled(connected)
        self.m17_dst_edit.setEnabled(connected)

    def _update_dmr_controls_enabled(self):
        self.dmr_row_widget.setVisible(self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_DMR)
        self.dstar_row_widget.setVisible(self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_DSTAR)
        self.c4fm_row_widget.setVisible(self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_C4FM)
        # Taken over at the next PTT press, so they need no connected device.

    def _dmr_call(self):
        """The DMR row as the flowgraph's arguments (set_dmr_call's order)."""
        return (int(self.dmr_id_edit.text() or 0), self.dmr_destination_spin.value(), self.dmr_color_spin.value(),
                not self.dmr_private_check.isChecked(), self.dmr_callsign_edit.text())

    def _on_dmr_changed(self, *_):
        settings = QtCore.QSettings("pluto-tx", "dmr")
        settings.setValue("id", self.dmr_id_edit.text())
        settings.setValue("callsign", self.dmr_callsign_edit.text())
        if self.tb is not None:
            try:
                self.tb.set_dmr_call(*self._dmr_call())
            except ValueError as e:
                self.status_label.setText(str(e))

    # --- D-STAR and C4FM -- rows visible in their mode only, like DMR's. Taken over at the next PTT press.

    def _dv_edit(self, settings, key, length, default="", width=None):
        edit = QtWidgets.QLineEdit(str(settings.value(key, default) or default))
        edit.setMaxLength(length)
        edit.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression("[ -~]*")))
        if width:
            edit.setMaximumWidth(width)
        edit.textChanged.connect(self._on_dv_changed)
        return edit

    def _build_dstar_row(self, layout):
        settings = QtCore.QSettings("pluto-tx", "dstar")
        self.dstar_callsign_edit = self._dv_edit(settings, "callsign", dstar_codec.CALL_LENGTH)
        self.dstar_suffix_edit = self._dv_edit(settings, "suffix", dstar_codec.SUFFIX_LENGTH, width=70)
        self.dstar_ur_edit = self._dv_edit(settings, "ur", dstar_codec.CALL_LENGTH, dstar_codec.CQ)
        self.dstar_rpt1_edit = self._dv_edit(settings, "rpt1", dstar_codec.CALL_LENGTH)
        self.dstar_rpt2_edit = self._dv_edit(settings, "rpt2", dstar_codec.CALL_LENGTH)
        self.dstar_text_edit = self._dv_edit(settings, "text", dstar_codec.TEXT_LENGTH)
        for edit in (self.dstar_rpt1_edit, self.dstar_rpt2_edit):
            edit.setPlaceholderText(dstar_codec.DIRECT)
        grid = QtWidgets.QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        for row, fields in enumerate(((("My callsign:", self.dstar_callsign_edit), ("/", self.dstar_suffix_edit),
                                       ("To:", self.dstar_ur_edit)),
                                      (("RPT1:", self.dstar_rpt1_edit), ("RPT2:", self.dstar_rpt2_edit),
                                       ("Text:", self.dstar_text_edit)))):
            for column, (label, edit) in enumerate(fields):
                grid.addWidget(QtWidgets.QLabel(label), row, 2 * column)
                grid.addWidget(edit, row, 2 * column + 1)
        self.dstar_row_widget = QtWidgets.QWidget()
        self.dstar_row_widget.setLayout(grid)
        layout.addWidget(self.dstar_row_widget)

    def _build_c4fm_row(self, layout):
        settings = QtCore.QSettings("pluto-tx", "c4fm")
        self.c4fm_callsign_edit = self._dv_edit(settings, "callsign", ysf_codec.CALL_LENGTH)
        self.c4fm_destination_edit = self._dv_edit(settings, "destination", ysf_codec.CALL_LENGTH,
                                                   ysf_codec.DEFAULT_DESTINATION)
        self.c4fm_downlink_edit = self._dv_edit(settings, "downlink", ysf_codec.CALL_LENGTH)
        self.c4fm_uplink_edit = self._dv_edit(settings, "uplink", ysf_codec.CALL_LENGTH)
        self.c4fm_dgid_spin = QtWidgets.QSpinBox()
        self.c4fm_dgid_spin.setRange(0, 99)
        self.c4fm_dgid_spin.setValue(int(settings.value("dgid", 0) or 0))
        self.c4fm_narrow_check = QtWidgets.QCheckBox("Narrow (half deviation)")
        self.c4fm_narrow_check.setChecked(str(settings.value("narrow", "false")).lower() == "true")
        self.c4fm_dgid_spin.valueChanged.connect(self._on_dv_changed)
        self.c4fm_narrow_check.toggled.connect(self._on_dv_changed)
        grid = QtWidgets.QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        for row, fields in enumerate(((("My callsign:", self.c4fm_callsign_edit), ("To:", self.c4fm_destination_edit),
                                       ("DG-ID:", self.c4fm_dgid_spin)),
                                      (("Downlink:", self.c4fm_downlink_edit), ("Uplink:", self.c4fm_uplink_edit),
                                       ("", self.c4fm_narrow_check)))):
            for column, (label, widget) in enumerate(fields):
                grid.addWidget(QtWidgets.QLabel(label), row, 2 * column)
                grid.addWidget(widget, row, 2 * column + 1)
        self.c4fm_row_widget = QtWidgets.QWidget()
        self.c4fm_row_widget.setLayout(grid)
        layout.addWidget(self.c4fm_row_widget)

    def _dstar_call(self):
        """The D-STAR rows in the order of set_dstar_call()."""
        return (self.dstar_callsign_edit.text(), self.dstar_ur_edit.text(), self.dstar_rpt1_edit.text(),
                self.dstar_rpt2_edit.text(), self.dstar_suffix_edit.text(), self.dstar_text_edit.text())

    def _c4fm_call(self):
        """The C4FM rows in the order of set_c4fm_call()."""
        return (self.c4fm_callsign_edit.text(), self.c4fm_destination_edit.text(), self.c4fm_downlink_edit.text(),
                self.c4fm_uplink_edit.text(), self.c4fm_dgid_spin.value(), self.c4fm_narrow_check.isChecked())

    def _dv_args(self):
        """The same as PlutoTxFlowgraph's constructor arguments."""
        return {**dict(zip(_DSTAR_ARGS, self._dstar_call())), **dict(zip(_C4FM_ARGS, self._c4fm_call()))}

    def _on_dv_changed(self, *_):
        for group, names, values in (("dstar", _DSTAR_ARGS, self._dstar_call()), ("c4fm", _C4FM_ARGS, self._c4fm_call())):
            settings = QtCore.QSettings("pluto-tx", group)
            for name, value in zip(names, values):
                settings.setValue(name.removeprefix(group + "_"), value)
        if self.tb is not None:
            try:
                self.tb.set_dstar_call(*self._dstar_call())
                self.tb.set_c4fm_call(*self._c4fm_call())
            except ValueError as e:
                self.status_label.setText(str(e))

    def _update_baseband_controls_enabled(self):
        # Visibility follows the selected mode (row hidden entirely outside
        # Baseband); enabled state within a visible row still follows
        # connection state, same as every other control in the app.
        is_baseband_mode = self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_BASEBAND
        self.baseband_row_widget.setVisible(is_baseband_mode)
        connected = getattr(self, "_baseband_connected", True)
        self.baseband_deviation_slider.setEnabled(connected)

    def _update_freedv_controls_enabled(self):
        # Visibility follows the selected mode (row hidden entirely outside
        # FreeDV); enabled state within a visible row still follows
        # connection state, same as every other control in the app.
        is_freedv_mode = self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_FREEDV
        self.freedv_row_widget.setVisible(is_freedv_mode)
        connected = getattr(self, "_freedv_connected", True)
        self.freedv_variant_combo.setEnabled(connected)

    def _update_rade_controls_enabled(self):
        # Visibility follows the selected mode (row hidden entirely outside
        # RADE); enabled state within a visible row still follows connection
        # state, same as every other control in the app.
        is_rade_mode = self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_RADE
        self.rade_row_widget.setVisible(is_rade_mode)
        connected = getattr(self, "_rade_connected", True)
        self.rade_eoo_checkbox.setEnabled(connected)
        # freedv_callsign_edit is NOT touched here -- it's permanently
        # disabled at construction (see the comment above its creation):
        # linking FreeDV's reliable_text station-ID sideband crashes this
        # system's libcodec2.

    def _update_digitext_controls_enabled(self):
        # Visibility toggle needed since the "Digimodes" tab hosts TWO
        # modes (via digimode_combo), so tab selection alone doesn't
        # disambiguate which group's controls should show -- mirrors
        # _update_m17_controls_enabled()'s own reasoning exactly. Checks
        # self._current_mode (not mode_combo, which no longer has a
        # Digitext entry at all -- see digimode_combo's own comment).
        is_digitext_mode = self._current_mode == PlutoTxFlowgraph.MODE_DIGITEXT
        self.digitext_group_widget.setVisible(is_digitext_mode)
        connected = getattr(self, "_digitext_connected", True)
        self.digitext_text_edit.setEnabled(connected)
        self.digitext_layout_combo.setEnabled(connected)
        self.digitext_zoom_spin.setEnabled(connected)
        self.digitext_offset_slider.setEnabled(connected)

    def _update_psk31_controls_enabled(self):
        # Structural mirror of _update_digitext_controls_enabled() above.
        is_psk31_mode = self._current_mode == PlutoTxFlowgraph.MODE_PSK31
        self.psk31_group_widget.setVisible(is_psk31_mode)
        connected = getattr(self, "_psk31_connected", True)
        self.psk31_text_edit.setEnabled(connected)
        self.psk31_tone_slider.setEnabled(connected)

    # --- MeshCore ----------------------------------------------------------

    def _meshcore_selected_preset(self):
        return config.MESHCORE_PRESETS[max(0, self.meshcore_preset_combo.currentData() or 0)]

    def _lora_phy_matches_mode(self, mode):
        """True if the built flowgraph's LoRa encoder already has the PHY the selected LoRa mode needs."""
        if mode == PlutoTxFlowgraph.MODE_MESHCORE:
            return self.tb.meshcore_phy_matches(self.meshcore_preset_combo.currentData() or 0)
        return self.tb.meshtastic_phy_matches(max(0, self.meshtastic_preset_combo.currentData() or 0))

    def _update_meshcore_controls_enabled(self):
        self.meshcore_group_widget.setVisible(self._current_mode == PlutoTxFlowgraph.MODE_MESHCORE)
        connected = getattr(self, "_meshcore_connected", True)
        kind = self.meshcore_kind_combo.currentData()
        group = kind in ("group", "direct")
        for w in (self.meshcore_preset_combo, self.meshcore_kind_combo, self.meshcore_route_combo,
                  self.meshcore_name_edit, self.meshcore_role_combo, self.meshcore_position_checkbox):
            w.setEnabled(connected)
        position = self.meshcore_position_checkbox.isChecked()
        self.meshcore_lat_spin.setEnabled(connected and position and not group)
        self.meshcore_lon_spin.setEnabled(connected and position and not group)
        self.meshcore_role_combo.setEnabled(connected and not group)
        self.meshcore_position_checkbox.setEnabled(connected and not group)
        for w in (self.meshcore_channel_name_edit, self.meshcore_channel_key_edit):
            w.setEnabled(connected and kind == "group")
        self.meshcore_recipient_edit.setEnabled(connected and kind == "direct")
        self.meshcore_text_edit.setEnabled(connected and group)

    def _update_meshcore_regulatory_label(self):
        preset = self._meshcore_selected_preset()
        self.meshcore_regulatory_label.setText(
            f"<b>{preset.frequency_hz / 1e6:.3f} MHz, SF{preset.spreading_factor}, "
            f"{preset.bandwidth_hz / 1e3:g} kHz, CR {preset.coding_rate}</b> -- {preset.regulatory_label}"
            + ("" if preset.phy_verified else "<br><i>PHY parameters not yet verified against a real node.</i>"))
        self.meshcore_regulatory_label.setStyleSheet("color: #b9770e;")

    def _meshcore_location(self):
        if self.meshcore_kind_combo.currentData() == "advert" and self.meshcore_position_checkbox.isChecked():
            return (self.meshcore_lat_spin.value(), self.meshcore_lon_spin.value())
        return None

    def _apply_meshcore(self, tb):
        tb.set_meshcore_message(
            kind=self.meshcore_kind_combo.currentData(), name=self.meshcore_name_edit.text(),
            text=self.meshcore_text_edit.text(), route=self.meshcore_route_combo.currentData(),
            role=self.meshcore_role_combo.currentData(), location=self._meshcore_location(),
            channel_name=self.meshcore_channel_name_edit.text(),
            channel_secret_hex=self.meshcore_channel_key_edit.text(),
            recipient_hex=self.meshcore_recipient_edit.text())

    def _on_meshcore_changed(self, *_):
        self._update_meshcore_controls_enabled()
        if self.tb is not None:
            self._apply_meshcore(self.tb)
        self._update_meshcore_info()

    def _on_meshcore_preset_changed(self, _idx):
        self._update_meshcore_regulatory_label()
        if self.tb is not None:
            idx = self.meshcore_preset_combo.currentData() or 0
            if self.tb.meshcore_phy_matches(idx):
                self.tb.set_meshcore_preset(idx)
                if self._current_mode == PlutoTxFlowgraph.MODE_MESHCORE:
                    self.freq_spin.setValue(self.tb.nominal_freq_hz / 1e6)
            elif self._current_mode == PlutoTxFlowgraph.MODE_MESHCORE:
                self._rebuild(self.tb.device.connection, self._wav_path)
                return
        self._update_meshcore_info()

    def _update_meshcore_info(self, message=None, error=False):
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_MESHCORE:
            self.meshcore_info_label.setText("")
            return
        self.meshcore_identity_label.setText(f"Node key: {self.tb.meshcore_identity.public_key.hex()[:16]}...")
        if message is None:
            ok, message, _info = self.tb.prepare_meshcore_tx()
            error = not ok and (self.meshcore_kind_combo.currentData() == "advert"
                                or bool(self.meshcore_text_edit.text().strip()))
            if self.meshcore_kind_combo.currentData() == "direct" and not self.meshcore_recipient_edit.text().strip():
                error = False
            if not ok and not error:
                message = ""
        used_s, budget_s = self.tb.meshcore_duty_status()
        duty = f"  |  duty cycle: {used_s:.1f} s of {budget_s:.0f} s per hour" if budget_s else ""
        self.meshcore_info_label.setText(f"{message}{duty}" if message else duty.lstrip(" |"))
        self.meshcore_info_label.setStyleSheet("color: #c0392b;" if error else "")

    def _meshcore_ptt_allowed(self):
        """Pre-flight for a MeshCore PTT press (True outside MeshCore mode): refuses BEFORE any RF action."""
        if self._current_mode != PlutoTxFlowgraph.MODE_MESHCORE:
            return True
        ok, message, info = self.tb.prepare_meshcore_tx()
        self._meshcore_last_info = info
        if not ok:
            self._update_meshcore_info(message, error=True)
            self.status_label.setText(f"Not sent: {message}")
        return ok

    def _log_meshcore_sent(self):
        info = getattr(self, "_meshcore_last_info", None)
        if self._current_mode != PlutoTxFlowgraph.MODE_MESHCORE or not info:
            return
        summary = info["summary"]
        if summary["kind"] == "advert":
            what = f"advert '{summary.get('name', '')}'"
        elif summary["kind"] == "direct_text":
            what = f"direct to {summary.get('recipient', '')}...: {summary.get('text', '')}"
        else:
            what = f"{summary.get('channel', 'group')}: {summary.get('text', '')}"
        self.meshcore_sent_log.append(f"[{time.strftime('%H:%M:%S')}] {summary.get('route', '')}, {what}  ({info['airtime_s']:.2f} s)")
        self._update_meshcore_info(f"Sending {len(info['packet'])} B, {info['airtime_s']:.2f} s airtime")

    def _schedule_meshcore_auto_unkey(self):
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_MESHCORE:
            return
        token = self.tb
        self._meshcore_ptt_epoch += 1
        epoch = self._meshcore_ptt_epoch
        hold_s = self.tb.meshcore_hold_s
        QtCore.QTimer.singleShot(int(hold_s * 1000), lambda: self._finish_meshcore_auto_unkey(token, epoch))
        QtCore.QTimer.singleShot(int((hold_s + config.MESHTASTIC_TX_WATCHDOG_MARGIN_S) * 1000),
                                 lambda: self._finish_meshcore_auto_unkey(token, epoch))

    def _finish_meshcore_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._meshcore_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()
        QtCore.QTimer.singleShot(300, self._update_meshcore_info)

    def _update_aprs_controls(self):
        self.aprs_group_widget.setVisible(self._current_mode == PlutoTxFlowgraph.MODE_APRS)
        beacon = self.aprs_kind_combo.currentData() == "beacon"
        self.aprs_beacon_widget.setVisible(beacon)
        self.aprs_message_widget.setVisible(not beacon)
        self._update_aprs_info()

    def _aprs_settings(self):
        center = aprs_codec.locator_center(self.aprs_locator_edit.text())
        return dict(kind=self.aprs_kind_combo.currentData(), callsign=self.aprs_call_edit.text().strip().upper(),
                    path=self.aprs_path_combo.currentData(), lat=center[0] if center else None, lon=center[1] if center else None,
                    symbol=self.aprs_symbol_edit.text(), comment=self.aprs_comment_edit.text(),
                    to=self.aprs_to_edit.text().strip().upper(), text=self.aprs_text_edit.text(),
                    message_id=str(self._aprs_message_number + 1))

    def _apply_aprs(self, tb):
        tb.set_aprs(**self._aprs_settings())

    def _on_aprs_changed(self, *_):
        if self.tb is not None:
            self._apply_aprs(self.tb)
        self._update_aprs_controls()

    def _update_aprs_info(self):
        """Exactly what the next press would send, and to whom, before it is pressed."""
        if self.tb is None:
            self.aprs_info_label.setText("")
            return
        try:
            frame = aprs_codec.parse_frame(self.tb._aprs_build_frame())
            path = ",".join(frame["path"]) or "no digipeaters"
            self.aprs_info_label.setText(f"{frame['source']} via {path}: {frame['info'].decode('ascii')}")
        except ValueError as e:
            self.aprs_info_label.setText(f"Not ready: {e}")

    def _aprs_ptt_allowed(self):
        """Pre-flight for an APRS PTT press (True outside APRS mode): refuses BEFORE any RF action."""
        if self._current_mode != PlutoTxFlowgraph.MODE_APRS:
            return True
        self._apply_aprs(self.tb)
        problem = self.tb.aprs_problem()
        if problem:
            self.status_label.setText(f"Not sent: {problem}")
        return problem is None

    def _log_aprs_sent(self):
        if self._current_mode != PlutoTxFlowgraph.MODE_APRS or self.tb is None or self.tb.aprs_frame is None:
            return
        frame = aprs_codec.parse_frame(self.tb.aprs_frame)
        early = self.tb.aprs_sent_early_s
        warning = f"  -- sent {config.APRS_MIN_INTERVAL_S - early:.0f} s after the last one; the channel is shared" if early > 0 else ""
        self.aprs_sent_log.append(f"[{time.strftime('%H:%M:%S')}] {frame['info'].decode('ascii')}{warning}")
        if self.aprs_kind_combo.currentData() == "message":
            self._aprs_message_number += 1
            self._on_aprs_changed()

    def _schedule_aprs_auto_unkey(self):
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_APRS:
            return
        token = self.tb
        self._aprs_ptt_epoch += 1
        epoch = self._aprs_ptt_epoch
        hold_s = self.tb.aprs_hold_s
        QtCore.QTimer.singleShot(int(hold_s * 1000), lambda: self._finish_aprs_auto_unkey(token, epoch))
        QtCore.QTimer.singleShot(int((hold_s + config.POCSAG_AUTO_UNKEY_WATCHDOG_S) * 1000),
                                 lambda: self._finish_aprs_auto_unkey(token, epoch))

    def _finish_aprs_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._aprs_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()

    def _update_jtty_controls(self):
        self.jtty_group_widget.setVisible(self._current_mode == PlutoTxFlowgraph.MODE_JTTY)
        self.jtty_drift_check.setVisible(self.device_type_combo.currentData() in config.FT8_DRIFT_MODEL)
        self._update_jtty_info()

    def _on_jtty_changed(self, *_):
        if self.tb is not None:
            self.tb.set_jtty(self.jtty_text_edit.text(), self.jtty_tone_spin.value())
        self._update_jtty_controls()

    def _update_jtty_info(self):
        """Exactly what the next press would send, before it is pressed."""
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_JTTY:
            self.jtty_info_label.setText("")
            return
        problem = self.tb.jtty_problem()
        if problem:
            self.jtty_info_label.setText(f"Not ready: {problem}")
            return
        r = self.tb.jtty_rendered
        replaced = "  -- characters JTTY lacks are sent as #" if r.substituted else ""
        self.jtty_info_label.setText(f"{r.text}  ({len(r.frames)} frame(s), {r.duration_s:.1f} s){replaced}")

    def _jtty_ptt_allowed(self):
        """Pre-flight for a JTTY PTT press (True outside JTTY mode): refuses BEFORE any RF action."""
        if self._current_mode != PlutoTxFlowgraph.MODE_JTTY:
            return True
        self.tb.set_jtty(self.jtty_text_edit.text(), self.jtty_tone_spin.value())
        self.tb.ft8_drift_comp_enabled = self.jtty_drift_check.isChecked()
        problem = self.tb.jtty_problem()
        if problem:
            self.status_label.setText(f"Not sent: {problem}")
        return problem is None

    def _log_jtty_sent(self):
        if self._current_mode != PlutoTxFlowgraph.MODE_JTTY or self.tb is None or self.tb.jtty_rendered is None:
            return
        self.jtty_sent_log.append(f"[{time.strftime('%H:%M:%S')}] {self.tb.jtty_rendered.text}")

    def _schedule_jtty_auto_unkey(self):
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_JTTY:
            return
        token = self.tb
        self._jtty_ptt_epoch += 1
        epoch = self._jtty_ptt_epoch
        hold_s = self.tb.jtty_hold_s
        QtCore.QTimer.singleShot(int(hold_s * 1000), lambda: self._finish_jtty_auto_unkey(token, epoch))
        QtCore.QTimer.singleShot(int((hold_s + config.POCSAG_AUTO_UNKEY_WATCHDOG_S) * 1000),
                                 lambda: self._finish_jtty_auto_unkey(token, epoch))

    def _finish_jtty_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._jtty_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()

    def _update_pocsag_controls_enabled(self):
        self.pocsag_group_widget.setVisible(self._current_mode == PlutoTxFlowgraph.MODE_POCSAG)
        connected = getattr(self, "_pocsag_connected", True)
        kind = self.pocsag_kind_combo.currentData()
        for w in (self.pocsag_ric_spin, self.pocsag_kind_combo, self.pocsag_function_combo,
                  self.pocsag_baud_combo, self.pocsag_charset_checkbox):
            w.setEnabled(connected)
        self.pocsag_text_edit.setEnabled(connected and kind != "tone")

    def _pocsag_settings(self):
        return (self.pocsag_ric_spin.value(), self.pocsag_function_combo.currentData(),
                self.pocsag_kind_combo.currentData(), self.pocsag_text_edit.text(),
                self.pocsag_baud_combo.currentData(),
                "de" if self.pocsag_charset_checkbox.isChecked() else "ascii")

    def _apply_pocsag(self, tb):
        ric, function, kind, text, baud, charset = self._pocsag_settings()
        tb.set_pocsag_ric(ric)
        tb.set_pocsag_function(function)
        tb.set_pocsag_kind(kind)
        tb.set_pocsag_text(text)
        tb.set_pocsag_baud(baud)
        tb.set_pocsag_charset(charset)

    def _update_pocsag_info(self):
        ric, function, kind, text, baud, charset = self._pocsag_settings()
        if kind != "tone" and not text.strip():
            self.pocsag_info_label.setText("Enter a message text to send.")
            return
        seconds = pocsag.estimate_duration(ric, function, kind, text, baud, charset)
        self.pocsag_info_label.setText(f"Call to RIC {ric}, {baud} baud: {seconds:.2f} s on air")

    def _on_pocsag_kind_changed(self, _idx):
        kind = self.pocsag_kind_combo.currentData()
        self.pocsag_function_combo.blockSignals(True)
        self.pocsag_function_combo.setCurrentIndex(0 if kind == "numeric" else 3 if kind == "alpha" else 0)
        self.pocsag_function_combo.blockSignals(False)
        self._update_pocsag_controls_enabled()
        self._update_aprs_controls()
        self._on_pocsag_changed()

    def _on_pocsag_changed(self, *_):
        self._update_pocsag_info()
        if self.tb is not None:
            self._apply_pocsag(self.tb)

    def _pocsag_ptt_allowed(self):
        """Pre-flight for a POCSAG PTT press (True outside POCSAG mode): refuses BEFORE any RF action."""
        if self._current_mode != PlutoTxFlowgraph.MODE_POCSAG:
            return True
        problem = self.tb.pocsag_problem()
        if problem:
            self.status_label.setText(f"Not sent: {problem}")
        return problem is None

    def _log_pocsag_sent(self):
        if self._current_mode != PlutoTxFlowgraph.MODE_POCSAG:
            return
        ric, function, kind, text, baud, _charset = self._pocsag_settings()
        what = "tone" if kind == "tone" else text
        self.pocsag_sent_log.append(f"[{time.strftime('%H:%M:%S')}] RIC {ric} f{function} {baud} Bd: {what}")

    def _schedule_pocsag_auto_unkey(self):
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_POCSAG:
            return
        token = self.tb
        self._pocsag_ptt_epoch += 1
        epoch = self._pocsag_ptt_epoch
        hold_s = self.tb.pocsag_hold_s
        QtCore.QTimer.singleShot(int(hold_s * 1000), lambda: self._finish_pocsag_auto_unkey(token, epoch))
        QtCore.QTimer.singleShot(int((hold_s + config.POCSAG_AUTO_UNKEY_WATCHDOG_S) * 1000),
                                 lambda: self._finish_pocsag_auto_unkey(token, epoch))

    def _finish_pocsag_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._pocsag_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()

    # --- FT8 -------------------------------------------------------------
    @staticmethod
    def _ft8_setting(key):
        try:
            return str(QtCore.QSettings("pluto-tx", "ft8").value(key, "") or "")
        except Exception:
            return ""

    def _update_ft8_controls_enabled(self):
        self.ft8_group_widget.setVisible(self._current_mode == PlutoTxFlowgraph.MODE_FT8)
        connected = getattr(self, "_ft8_connected", True)
        for w in (self.ft8_mycall_edit, self.ft8_locator_edit, self.ft8_dxcall_edit, self.ft8_report_spin,
                  self.ft8_kind_combo, self.ft8_message_edit, self.ft8_offset_spin, self.ft8_slot_combo,
                  self.ft8_drift_check):
            w.setEnabled(connected)
        self.ft8_drift_check.setVisible(self.device_type_combo.currentData() in config.FT8_DRIFT_MODEL)

    def _on_ft8_fields_changed(self, *_):
        for key, edit in (("my_call", self.ft8_mycall_edit), ("locator", self.ft8_locator_edit)):
            try:
                QtCore.QSettings("pluto-tx", "ft8").setValue(key, edit.text().strip().upper())
            except Exception:
                pass
        kind = self.ft8_kind_combo.currentData()
        if kind == "free":
            self.ft8_message_edit.setPlaceholderText(f"free text, max. {ft8.FREE_TEXT_MAX} characters")
            self._on_ft8_message_changed(self.ft8_message_edit.text())
            return
        self.ft8_message_edit.setText(ft8.compose(
            kind, self.ft8_mycall_edit.text(), self.ft8_locator_edit.text(), self.ft8_dxcall_edit.text(),
            self.ft8_report_spin.value()))

    def _on_ft8_message_changed(self, text):
        if self.tb is not None:
            self.tb.set_ft8_text(text)
        self._update_ft8_info()

    def _on_ft8_drift_toggled(self, on):
        if self.tb is not None:
            self.tb.ft8_drift_comp_enabled = bool(on)

    def _on_ft8_offset_changed(self, value):
        if self.tb is not None:
            self.tb.set_ft8_tone_hz(float(value))

    def _update_ft8_info(self):
        text = self.ft8_message_edit.text().strip()
        if not text:
            msg = "Enter your call (and the DX call) to build a message."
        elif not ft8.can_encode(text):
            msg = "This message can't be sent as FT8 (check callsigns, locator, report)."
        else:
            msg = f"Ready: \"{text.upper()}\" -- 12.6 s on air, starts 0.5 s into the slot."
        if not self._ft8_clock_ok:
            msg += "  WARNING: system clock not NTP-synchronised -- FT8 needs UTC within ~1 s."
        self.ft8_info_label.setText(msg)

    def _update_ft8_clock(self):
        if self._current_mode != PlutoTxFlowgraph.MODE_FT8:
            return
        now = time.time()
        sec = now % ft8.FT8_SLOT_TIME
        parity = "1st" if ft8.slot_parity(now) == "even" else "2nd"
        self.ft8_clock_label.setText(f"UTC {time.strftime('%H:%M:%S', time.gmtime(now))}  "
                                     f"{parity} slot +{sec:4.1f} s")

    def _ft8_ptt_allowed(self):
        """Pre-flight for an FT8 PTT press (True outside FT8 mode): refuses BEFORE any RF action."""
        if self._current_mode != PlutoTxFlowgraph.MODE_FT8:
            return True
        problem = self.tb.ft8_problem()
        if problem:
            self.status_label.setText(f"Not sent: {problem}")
        return problem is None

    def _ft8_arm(self):
        """Arm the next FT8 transmission: synthesize it now, key FT8_KEY_EARLY_S before its start and
        let the flowgraph pad the gap with silence (PlutoTxFlowgraph.ft8_start_at), so the signal
        starts FT8_START_IN_SLOT_S into the slot however long the graph lock takes. A matching slot
        that started at most FT8_LATE_START_MAX_S ago is still used (larger DT at the receiver).
        Repeats of a series stay in the parity of its first transmission (every 30 s, as in FT8)."""
        self.tb.prepare_ft8()
        now = time.time()
        parity = self.ft8_slot_combo.currentData()
        if parity == "any" and self._repeat_active and getattr(self, "_ft8_series_parity", None):
            parity = self._ft8_series_parity
        at, start = ft8.plan_transmission(now, parity, config.FT8_KEY_EARLY_S, config.FT8_START_IN_SLOT_S,
                                          config.FT8_LATE_START_MAX_S)
        if not self._repeat_active:
            self._ft8_series_parity = ft8.slot_parity(start)
        self._ft8_ptt_epoch += 1
        epoch, token = self._ft8_ptt_epoch, self.tb
        self._ft8_waiting = True
        self._ft8_tx_at = at
        self._ft8_start_at = start
        self._repeat_next_time = time.monotonic() + max(0.0, start - now)
        QtCore.QTimer.singleShot(max(0, int((at - time.time()) * 1000)), lambda: self._ft8_fire(token, epoch))
        self._ft8_tick_timer.start()
        self.tx_indicator.setText("FT8 WAIT")
        self.tx_indicator.setStyleSheet(
            "background-color: #e67e22; color: white; font-size: 18pt; font-weight: bold;")
        self._ft8_tick()

    def _ft8_tick(self):
        if not self._ft8_waiting:
            self._ft8_tick_timer.stop()
            return
        if self._repeat_active:
            self._repeat_update_button()
            return
        wait = max(0, int(round(self._ft8_start_at - time.time())))
        at = time.strftime("%H:%M:%S", time.gmtime(self._ft8_start_at))
        self.ptt_button.setText(f"FT8 at {at} UTC, in {wait} s (click to cancel)")

    def _ft8_fire(self, token, epoch):
        if self.tb is not token or epoch != self._ft8_ptt_epoch or not self._ft8_waiting:
            return
        self._ft8_waiting = False
        self._ft8_tick_timer.stop()
        try:
            self.tb.ft8_start_at = self._ft8_start_at
            self.tb.key_ptt()
        except Exception as e:
            self.status_label.setText(f"FT8 not sent: {e}")
            self._repeat_cancel()
            self._reset_digitext_ptt_visual()
            self._set_indicator_idle()
            return
        self._set_indicator_on_air()
        if self._repeat_active:
            self._repeat_update_button()
        else:
            self.ptt_button.setText("FT8 sending (click to stop)")
        if self.tb.ft8_late_s is not None:
            self.status_label.setText(f"FT8 not sent: the transmitter was only ready {self.tb.ft8_late_s:.1f} s "
                                      "after the start time. Try again.")
        else:
            slot = ft8.current_slot_start(self._ft8_start_at)
            self.ft8_sent_log.append(f"{time.strftime('%H%M%S', time.gmtime(slot))}  "
                                     f"{self.ft8_offset_spin.value():4d} Hz  "
                                     f"{self.ft8_message_edit.text().strip().upper()}")
        hold_s = self.tb.ft8_hold_s
        QtCore.QTimer.singleShot(int(hold_s * 1000), lambda: self._finish_ft8_auto_unkey(token, epoch))
        QtCore.QTimer.singleShot(int((hold_s + config.FT8_AUTO_UNKEY_WATCHDOG_S) * 1000),
                                 lambda: self._finish_ft8_auto_unkey(token, epoch))

    def _finish_ft8_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._ft8_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()

    def _ft8_cancel_wait(self):
        """Drop a transmission armed for a later slot (no-op if none is pending)."""
        if not self._ft8_waiting:
            return
        self._ft8_waiting = False
        self._ft8_ptt_epoch += 1
        self._ft8_tick_timer.stop()
        if self.tb is None or not self.tb.keyed:
            self._set_indicator_idle()

    # --- JS8 -------------------------------------------------------------
    def _update_js8_controls_enabled(self):
        is_js8 = self._current_mode == PlutoTxFlowgraph.MODE_JS8
        self.js8_group_widget.setVisible(is_js8)
        if not is_js8 and self._js8_active:
            self._js8_cancel_sequence()
        connected = getattr(self, "_js8_connected", True)
        for w in (self.js8_mycall_edit, self.js8_grid_edit, self.js8_to_edit, self.js8_snr_spin,
                  self.js8_kind_combo, self.js8_text_edit, self.js8_speed_combo, self.js8_offset_spin,
                  self.js8_drift_check):
            w.setEnabled(connected and not self._js8_active)
        self.js8_drift_check.setVisible(self.device_type_combo.currentData() in config.FT8_DRIFT_MODEL)

    def _js8_build(self):
        """-> (frames, submode, text) from the fields, or raises ValueError with a readable reason."""
        submode = self.js8_speed_combo.currentData()
        my = self.js8_mycall_edit.text().strip().upper()
        if not my:
            raise ValueError("enter your callsign")
        text = js8_message.compose(self.js8_kind_combo.currentData(), my, self.js8_grid_edit.text(),
                                   self.js8_to_edit.text(), self.js8_text_edit.text(), self.js8_snr_spin.value())
        if not text:
            raise ValueError("enter the station to address (To:) and/or a text")
        frames = js8_message.build_frames(my, self.js8_grid_edit.text(), text, submode)
        if len(frames) > js8.MAX_FRAMES:
            raise ValueError(f"message too long ({len(frames)} frames, max {js8.MAX_FRAMES})")
        return frames, submode, text

    def _update_js8_preview(self, *_):
        for key, edit in (("my_call", self.js8_mycall_edit), ("locator", self.js8_grid_edit)):
            try:
                QtCore.QSettings("pluto-tx", "ft8").setValue(key, edit.text().strip().upper())
            except Exception:
                pass
        try:
            frames, submode, _text = self._js8_build()
        except ValueError as e:
            self.js8_preview_label.setText(f"Not sendable: {e}")
            return
        info = js8_phy.submode_info(submode)
        shown = js8_message.frames_text(frames, submode)
        head = js8_message.decode_frame(*frames[0], submode)["message"].strip()
        self.js8_preview_label.setText(
            f"{len(frames)} frame{'s' if len(frames) != 1 else ''} ~ {js8.transmission_time_s(len(frames), submode):.0f} s "
            f"({info['bandwidth_hz']:.0f} Hz wide)   header: {head}\nReceivers show: {shown.strip()}")

    def _js8_ptt_allowed(self):
        """Pre-flight for a JS8 PTT press (True outside JS8 mode): refuses BEFORE any RF action."""
        if self._current_mode != PlutoTxFlowgraph.MODE_JS8:
            return True
        try:
            frames, submode, _text = self._js8_build()
        except ValueError as e:
            self.status_label.setText(f"Not sent: {e}")
            return False
        self.tb.set_js8_message(frames, submode, float(self.js8_offset_spin.value()))
        problem = self.tb.js8_problem()
        if problem:
            self.status_label.setText(f"Not sent: {problem}")
        return problem is None

    def _js8_arm(self):
        """Arm the message: the first frame is keyed JS8_KEY_EARLY_S before its period (one source swap in
        the flowgraph), every later one JS8_REKEY_EARLY_S before its own; each is unkeyed after its hold
        time (plus a watchdog). Stopping, E-STOP, a mode change or a disconnect cancel the rest."""
        frames, submode, _text = self._js8_build()
        self.tb.set_js8_message(frames, submode, float(self.js8_offset_spin.value()))
        self.tb.ft8_drift_comp_enabled = self.js8_drift_check.isChecked()
        self.tb.prepare_js8()
        self._js8_plan = js8.plan_frames(time.time(), submode, len(frames), key_early_s=config.JS8_KEY_EARLY_S,
                                         late_max_s=config.JS8_LATE_START_MAX_S,
                                         rekey_early_s=config.JS8_REKEY_EARLY_S)
        self.tb.js8_start_at = self._js8_plan[0][1]
        self._js8_epoch += 1
        self._js8_active = True
        self._js8_next = 0
        self._update_js8_controls_enabled()
        self._js8_schedule(0, self.tb, self._js8_epoch)
        self._js8_tick_timer.start()
        self.tx_indicator.setText("JS8 WAIT")
        self.tx_indicator.setStyleSheet(
            "background-color: #e67e22; color: white; font-size: 18pt; font-weight: bold;")
        self._js8_tick()

    def _js8_schedule(self, i, token, epoch):
        # PreciseTimer throughout: Qt's default CoarseTimer may fire up to 5 % of the interval EARLY, and an
        # unkey before a frame's end aborts the whole message (J7 on the Pluto: 0.64 s early after 14.7 s)
        key_at = self._js8_plan[i][0]
        QtCore.QTimer.singleShot(max(0, int((key_at - time.time()) * 1000)), QtCore.Qt.PreciseTimer,
                                 lambda: self._js8_fire(i, token, epoch))

    def _js8_stale(self, token, epoch):
        return self.tb is not token or epoch != self._js8_epoch or not self._js8_active

    def _js8_fire(self, i, token, epoch):
        if self._js8_stale(token, epoch) or self._js8_next != i:
            return
        if not self._armed:
            self._js8_cancel_sequence()
            return
        try:
            self.tb.key_ptt()
        except Exception as e:
            self.status_label.setText(f"JS8 not sent: {e}")
            self._js8_cancel_sequence()
            self._reset_digitext_ptt_visual()
            self._set_indicator_idle()
            return
        self._set_indicator_on_air()
        self._js8_tick()
        frame, flags = self.tb.js8_frames[i]
        start = self._js8_plan[i][1]
        slot = ft8.current_slot_start(start, js8_phy.SUBMODES[self.tb.js8_submode]["period_s"])
        self.js8_sent_log.append(
            f"{time.strftime('%H%M%S', time.gmtime(slot))}  {self.js8_offset_spin.value():4d} Hz  "
            f"{i + 1}/{len(self._js8_plan)}  {js8_message.decode_frame(frame, flags, self.tb.js8_submode)['message']}")
        hold_s = self.tb.js8_hold_s
        self._js8_frame_end_at = time.time() + hold_s
        QtCore.QTimer.singleShot(int(hold_s * 1000), QtCore.Qt.PreciseTimer,
                                 lambda: self._js8_frame_done(i, token, epoch))
        QtCore.QTimer.singleShot(int((hold_s + config.JS8_AUTO_UNKEY_WATCHDOG_S) * 1000), QtCore.Qt.PreciseTimer,
                                 lambda: self._js8_frame_done(i, token, epoch))

    def _js8_frame_done(self, i, token, epoch):
        if self._js8_stale(token, epoch) or self._js8_next != i:
            return
        early_s = self._js8_frame_end_at - time.time()
        if early_s > 0.005:                         # a timer fired early: never cut the frame short
            QtCore.QTimer.singleShot(int(early_s * 1000) + 1, QtCore.Qt.PreciseTimer,
                                     lambda: self._js8_frame_done(i, token, epoch))
            return
        self._js8_next = i + 1
        if self.tb.keyed:
            self.tb.unkey_ptt()                     # the regular end of frame i
        if self._js8_next < len(self._js8_plan):
            self.tx_indicator.setText("JS8 WAIT")
            self.tx_indicator.setStyleSheet(
                "background-color: #e67e22; color: white; font-size: 18pt; font-weight: bold;")
            self._js8_schedule(self._js8_next, token, epoch)
            self._js8_tick()
            return
        n = len(self._js8_plan)
        self._js8_active = False
        self._js8_tick_timer.stop()
        self._update_js8_controls_enabled()
        self._reset_digitext_ptt_visual()
        self._set_indicator_idle()
        self.status_label.setText(f"JS8 message sent ({n} frame{'s' if n != 1 else ''}).")

    def _js8_cancel_sequence(self):
        """Drop the rest of a running JS8 message (no-op if none). The flowgraph never sends another
        frame of it (PlutoTxFlowgraph.js8_cancel())."""
        if not self._js8_active:
            return
        self._js8_active = False
        self._js8_epoch += 1
        self._js8_tick_timer.stop()
        if self.tb is not None:
            self.tb.js8_cancel()
        self._update_js8_controls_enabled()
        if self.tb is None or not self.tb.keyed:
            self._set_indicator_idle()

    def _js8_tick(self):
        if not self._js8_active:
            self._js8_tick_timer.stop()
            return
        n = len(self._js8_plan)
        i = min(self._js8_next, n - 1)
        start = self._js8_plan[i][1]
        if self.tb is not None and self.tb.keyed:
            self.ptt_button.setText(f"JS8 frame {i + 1}/{n} on air (click to stop)")
        else:
            wait = max(0, int(round(start - time.time())))
            at = time.strftime("%H:%M:%S", time.gmtime(start))
            self.ptt_button.setText(f"JS8 frame {i + 1}/{n} at {at} UTC, in {wait} s (click to cancel)")
        now = time.time()
        period = js8_phy.SUBMODES[self.js8_speed_combo.currentData()]["period_s"]
        self.js8_clock_label.setText(f"UTC {time.strftime('%H:%M:%S', time.gmtime(now))}  "
                                     f"period +{now % period:4.1f} s")

    def _update_rtty_controls_enabled(self):
        # Structural mirror of _update_psk31_controls_enabled() above.
        is_rtty_mode = self._current_mode == PlutoTxFlowgraph.MODE_RTTY
        self.rtty_group_widget.setVisible(is_rtty_mode)
        connected = getattr(self, "_rtty_connected", True)
        self.rtty_text_edit.setEnabled(connected)
        self.rtty_mark_slider.setEnabled(connected)
        self.rtty_shift_combo.setEnabled(connected)
        self.rtty_baud_combo.setEnabled(connected)
        self.rtty_reverse_checkbox.setEnabled(connected)

    def _update_meshtastic_controls_enabled(self):
        is_mesh_mode = self._current_mode == PlutoTxFlowgraph.MODE_MESHTASTIC
        self.meshtastic_group_widget.setVisible(is_mesh_mode)
        connected = getattr(self, "_meshtastic_connected", True)
        preset = self._meshtastic_selected_preset()
        for w in (self.meshtastic_preset_combo, self.meshtastic_text_edit, self.meshtastic_channel_edit,
                  self.meshtastic_hop_spin, self.meshtastic_node_edit, self.meshtastic_node_new_button,
                  self.meshtastic_callsign_edit):
            w.setEnabled(connected)
        # Ham-Mode presets send unencrypted, so the key field is moot there.
        self.meshtastic_psk_edit.setEnabled(connected and not preset.ham_mode_required)
        self._update_meshtastic_regulatory_label()

    @staticmethod
    def _format_node_id(node_id):
        return f"!{node_id:08x}"

    def _meshtastic_selected_preset(self):
        idx = self.meshtastic_preset_combo.currentData()
        return config.MESHTASTIC_PRESETS[idx if idx is not None and idx >= 0 else 0]

    def _update_meshtastic_regulatory_label(self):
        # Permanent, per-preset, always visible while the mode is active -- the
        # 868 MHz certification risk must stay in front of the operator, not
        # be a one-time notice (see the LoRa mesh plan's regulatory section).
        preset = self._meshtastic_selected_preset()
        colour = "#1f6fb2" if preset.ham_mode_required else "#b9770e"
        self.meshtastic_regulatory_label.setText(
            f"<b>{preset.frequency_hz / 1e6:.3f} MHz, SF{preset.spreading_factor}, "
            f"{preset.bandwidth_hz / 1e3:g} kHz, CR {preset.coding_rate}</b> -- {preset.regulatory_label}"
            + ("" if preset.phy_verified else
               "<br><i>PHY parameters from the firmware table, not yet verified against a real node.</i>"))
        self.meshtastic_regulatory_label.setStyleSheet(f"color: {colour};")

    def _update_meshtastic_info(self, message=None, error=False):
        """Info line under the fields: the pre-flight verdict for the CURRENT
        settings (size/airtime, or why sending is refused) plus the duty-cycle
        budget used so far."""
        if self.tb is None:
            self.meshtastic_info_label.setText("")
            return
        if message is None:
            ok, message, _info = self.tb.prepare_meshtastic_tx()
            error = not ok and bool(self.meshtastic_text_edit.text().strip())
            if not ok and not self.meshtastic_text_edit.text().strip():
                message = ""
        used_s, budget_s = self.tb.meshtastic_duty_status()
        duty = f"  |  duty cycle: {used_s:.1f} s of {budget_s:.0f} s per hour" if budget_s else ""
        self.meshtastic_info_label.setText(f"{message}{duty}" if message else duty.lstrip(" |"))
        self.meshtastic_info_label.setStyleSheet("color: #c0392b;" if error else "")

    def _on_meshtastic_preset_changed(self, idx):
        preset = self._meshtastic_selected_preset()
        # the channel name follows the preset (its display name is the default
        # primary channel name) unless the operator typed a custom one
        if self.meshtastic_channel_edit.text() in ("", self._meshtastic_default_channel):
            self.meshtastic_channel_edit.setText(preset.default_channel_name)
        self._meshtastic_default_channel = preset.default_channel_name
        preset_index = self.meshtastic_preset_combo.currentData()
        if self.tb is not None:
            if self.tb.meshtastic_phy_matches(preset_index):
                self.tb.set_meshtastic_preset(preset_index)
                if self._current_mode == PlutoTxFlowgraph.MODE_MESHTASTIC:
                    self.freq_spin.setValue(self.tb.nominal_freq_hz / 1e6)
            else:
                # another SF/BW/CR: the LoRa encoder is built per PHY, so rebuild
                # the flowgraph with the new preset (same path as a WAV file swap)
                self._update_meshtastic_controls_enabled()
                self._rebuild(self.tb.device.connection, self._wav_path)
                return
        self._update_meshtastic_controls_enabled()
        self._update_meshtastic_info()

    def _on_meshtastic_text_changed(self, text):
        if self.tb is not None:
            self.tb.set_meshtastic_text(text)
        self._update_meshtastic_info()

    def _on_meshtastic_channel_changed(self, _text=None):
        name = self.meshtastic_channel_edit.text().strip() or None
        psk = self.meshtastic_psk_edit.text()
        if self.tb is not None:
            self.tb.set_meshtastic_channel(name, psk)
        self._update_meshtastic_info()

    def _on_meshtastic_hop_changed(self, value):
        if self.tb is not None:
            self.tb.set_meshtastic_hop_limit(value)

    def _on_meshtastic_callsign_changed(self, text):
        if self.tb is not None:
            self.tb.set_meshtastic_callsign(text)
        self._update_meshtastic_info()

    def _on_meshtastic_node_edited(self):
        text = self.meshtastic_node_edit.text().strip().lstrip("!")
        if text.lower().startswith("0x"):
            text = text[2:]
        try:
            node_id = int(text, 16)
            if not 4 <= node_id < meshtastic_codec.BROADCAST_ADDR:
                raise ValueError
        except ValueError:
            node_id = self._meshtastic_node_id  # reject, keep the previous ID
        self._meshtastic_node_id = node_id
        self.meshtastic_node_edit.setText(self._format_node_id(node_id))
        if self.tb is not None:
            self.tb.set_meshtastic_node_id(node_id)

    def _on_meshtastic_node_new(self):
        self._meshtastic_node_id = meshtastic_codec.random_node_id()
        self.meshtastic_node_edit.setText(self._format_node_id(self._meshtastic_node_id))
        if self.tb is not None:
            self.tb.set_meshtastic_node_id(self._meshtastic_node_id)

    def _dmr_ptt_allowed(self):
        """A DMR call carries the operator's own ID, D-STAR and C4FM the callsign: no transmission without it."""
        for mode, edit in ((PlutoTxFlowgraph.MODE_DSTAR, self.dstar_callsign_edit),
                           (PlutoTxFlowgraph.MODE_C4FM, self.c4fm_callsign_edit)):
            if self._current_mode == mode and not edit.text().strip():
                self.status_label.setText("Not sent: enter your callsign")
                return False
        if self._current_mode != PlutoTxFlowgraph.MODE_DMR or int(self.dmr_id_edit.text() or 0):
            return True
        self.status_label.setText(f"Not sent: {dmr_codec.NO_ID}")
        return False

    def _meshtastic_ptt_allowed(self):
        """Pre-flight for a Meshtastic PTT press (True outside Meshtastic mode):
        refuses BEFORE any RF action -- empty text, bad PSK, missing Ham-Mode
        callsign, previous frame still draining, duty-cycle budget used up."""
        if self._current_mode != PlutoTxFlowgraph.MODE_MESHTASTIC:
            return True
        ok, message, info = self.tb.prepare_meshtastic_tx()
        self._meshtastic_last_info = info
        if not ok:
            self._update_meshtastic_info(message, error=True)
            self.status_label.setText(f"Not sent: {message}")
        return ok

    def _log_meshtastic_sent(self):
        if self._current_mode != PlutoTxFlowgraph.MODE_MESHTASTIC:
            return
        info = getattr(self, "_meshtastic_last_info", None)
        if not info:
            return
        self.meshtastic_sent_log.append(
            f"[{time.strftime('%H:%M:%S')}] {info['preset'].name}: {info['text']}  ({info['airtime_s']:.2f} s)")
        self._update_meshtastic_info(f"Sending {len(info['packet'])} B, {info['airtime_s']:.2f} s airtime")

    def _schedule_meshtastic_auto_unkey(self):
        """Structural mirror of _schedule_rtty_auto_unkey(): unkey after the
        frame's airtime + tail, with a hard watchdog behind it."""
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_MESHTASTIC:
            return
        token = self.tb
        self._meshtastic_ptt_epoch += 1
        epoch = self._meshtastic_ptt_epoch
        hold_s = self.tb.meshtastic_hold_s
        QtCore.QTimer.singleShot(int(hold_s * 1000), lambda: self._finish_meshtastic_auto_unkey(token, epoch))
        QtCore.QTimer.singleShot(
            int((hold_s + config.MESHTASTIC_TX_WATCHDOG_MARGIN_S) * 1000),
            lambda: self._finish_meshtastic_auto_unkey(token, epoch),
        )

    def _finish_meshtastic_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._meshtastic_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()
        # a moment later, once the busy window has closed, refresh the verdict
        QtCore.QTimer.singleShot(300, self._update_meshtastic_info)

    def _update_filebroadcast_controls_enabled(self):
        # No visibility toggle -- lives in its own "File-Transfer" tab
        # (mirrors _update_digitext_controls_enabled()'s reasoning exactly).
        connected = getattr(self, "_filebroadcast_connected", True)
        self.filebroadcast_add_button.setEnabled(connected)
        self.filebroadcast_remove_button.setEnabled(connected)

    def _style_estop_button(self, locked: bool):
        self.estop_button.setText("Re-arm" if locked else "E-STOP")
        color = "#7f8c8d" if locked else "#c0392b"
        self.estop_button.setStyleSheet(f"background-color: {color}; color: white; font-weight: bold;")

    def _refresh_power_slider_range(self):
        device_cls = devices.DEVICE_REGISTRY[self.device_type_combo.currentData()]
        stage = devices.primary_power_stage(device_cls.device_type)
        # Deliberately device_cls.default_power_ceiling here, not
        # self._atten_ceiling_db (the value actually passed to the
        # flowgraph's power_ceiling) -- a pre-existing inconsistency carried
        # forward unchanged into this generalized version, see the device-
        # abstraction plan.
        ceiling = stage.max_value if self.unlock_full_power.isChecked() else device_cls.default_power_ceiling
        self.power_slider.setRange(int(round(stage.min_value)), int(round(ceiling)))

    def _update_device_connection_labels(self):
        device_cls = devices.DEVICE_REGISTRY[self.device_type_combo.currentData()]
        if device_cls.connection_kind == "uri":
            self.device_label.setText("Device (hostname or IP):")
            self.uri_combo.setToolTip(
                "libiio context URI, e.g. plutoplus.local, 192.168.1.50, or a full "
                "URI like usb:1.5.5 to pick a specific device when more than one "
                "Pluto is reachable. A bare hostname/IP gets 'ip:' prefixed "
                "automatically. Use Scan to discover devices on the network/USB."
            )
        elif device_cls.connection_kind == "audio_device":
            self.device_label.setText("Audio Device (blank = system default):")
            self.uri_combo.setToolTip(
                "ALSA device name, or leave blank to use the system's default "
                "audio output -- the FM/RADE/Digitext/PSK31/RTTY/POCSAG signal is "
                "written there for an externally-connected FM/SSB transceiver to "
                "transmit. Use Scan to list available output devices."
            )
        elif device_cls.connection_kind == "aioc":
            self.device_label.setText("Audio Device (AIOC):")
            self.uri_combo.setToolTip(
                "ALSA device carrying the audio (FM/RADE/Digitext/PSK31/RTTY/POCSAG), "
                "e.g. plughw:CARD=AllInOneCable,DEV=0. Use Scan to auto-detect an "
                "attached AIOC -- fills this AND the Serial Port field below."
            )
        elif device_cls.connection_kind == "rig":
            self.device_label.setText("Radio (CAT|audio, blank = find it):")
            self.uri_combo.setToolTip(
                "Serial port or rigctld://host:port, then | and the sound card: /dev/ttyACM1|monitor:<PipeWire node>. "
                "Use Scan to find an attached X6200. Starts rigctld unless one is already running on port 4532."
            )
        elif device_cls.device_type == "espdr":
            self.device_label.setText("ESP32-S3 (blank = find the board):")
            self.uri_combo.setToolTip(
                "Leave blank to find the ESP32-S3 board by its USB ports. Otherwise the board's own USB "
                "port, optionally followed by its USB-UART port that loads the firmware: "
                "/dev/ttyACM1,/dev/ttyACM0. Use Scan to list attached boards. The firmware is loaded "
                "into the board's RAM when needed (nothing is written to its flash). The carrier drifts by "
                "some hundred Hz: the receiver needs AFC, above all for RTTY and PSK31."
            )
        else:
            self.device_label.setText("HackRF Serial (blank = auto):")
            self.uri_combo.setToolTip(
                "HackRF serial number, or leave blank to use the only attached "
                "HackRF. Use Scan to discover attached HackRF devices (needs "
                "python3-soapysdr, see install.sh)."
            )
        is_aioc = device_cls.connection_kind == "aioc"
        self.aioc_serial_label.setVisible(is_aioc)
        self.aioc_serial_combo.setVisible(is_aioc)
        if is_aioc:
            self.aioc_serial_combo.setToolTip(
                "AIOC serial/CDC-ACM device used for PTT (DTR/RTS), e.g. /dev/ttyACM0. "
                "Use Scan (above) to auto-detect it."
            )

    def _on_device_type_changed(self, idx):
        """Only takes effect on the next Connect -- device_type_combo (like
        uri_combo) is only editable while disconnected. Also clears the
        connection field: a Pluto URI left behind after switching to
        HackRF (or vice versa) looks like a valid value but isn't -- the
        operator has to notice and clear it manually otherwise (real bug
        report)."""
        self.uri_combo.blockSignals(True)
        self.uri_combo.clear()
        self.uri_combo.clearEditText()
        self.uri_combo.blockSignals(False)
        self.aioc_serial_combo.blockSignals(True)
        self.aioc_serial_combo.clear()
        self.aioc_serial_combo.clearEditText()
        self.aioc_serial_combo.blockSignals(False)
        self._sync_device_dependent_widgets()

    def _sync_device_dependent_widgets(self):
        """Cosmetic/range updates only, never touches self.tb. Called both
        by _on_device_type_changed() above and once at the end of __init__
        to sync the initial (PlutoSDR) selection -- split out from that
        handler so the initial call doesn't also wipe the uri_combo value
        the constructor was given."""
        if hasattr(self, "ft8_drift_check"):
            self.ft8_drift_check.setVisible(self.device_type_combo.currentData() in config.FT8_DRIFT_MODEL)
        self._update_device_connection_labels()
        device_cls = devices.DEVICE_REGISTRY[self.device_type_combo.currentData()]
        is_rf = device_cls.has_frequency_control()  # includes a transceiver on CAT: its signal is audio, its frequency real
        lo_hz, hi_hz = device_cls.frequency_range_hz
        self.freq_spin.setRange(lo_hz / 1e6, hi_hz / 1e6)
        self.freq_spin.setDecimals(6 if is_rf and device_cls.is_audio_only() else 4)  # a transceiver's dial goes to 1 Hz
        self.freq_spin.setVisible(is_rf)
        self.fine_slider.setVisible(is_rf)
        self.fine_label.setVisible(is_rf)
        self._atten_ceiling_db = device_cls.default_power_ceiling
        stage = devices.primary_power_stage(device_cls.device_type)
        self.power_row_label.setText(f"TX Power ({stage.label}, {stage.unit}):" if stage.unit
                                      else f"TX Power ({stage.label}):")
        self.power_row_label.setVisible(is_rf)
        self.power_slider.setVisible(is_rf)
        self.power_label.setVisible(is_rf)
        self.unlock_full_power.setVisible(is_rf)
        self._refresh_power_slider_range()
        secondary_stages = [s for s in device_cls.power_stages if not s.is_primary]
        if is_rf and secondary_stages:
            self.amp_checkbox.setText(secondary_stages[0].label)
            self.amp_checkbox.setVisible(True)
        else:
            self.amp_checkbox.setVisible(False)
        self.freq_correction_label.setVisible(device_cls.supports_frequency_correction)
        self._update_subtone_controls_enabled()
        self.freq_correction_spin.setVisible(device_cls.supports_frequency_correction)
        # Reset to this device type's default correction -- safe to do
        # unconditionally here: this method only runs on an actual device-
        # type switch (see _on_device_type_changed()) or once at startup,
        # never on a plain reconnect within the same type, so it never
        # clobbers a value the operator already tuned this session.
        self.freq_correction_spin.setValue(0.0)
        self._sync_mode_combo_availability()

    # Modes with their own dedicated audio-only output branch in flowgraph.py, so
    # they make sense with an audio-only device (Soundcard or AIOC, see
    # devices/soundcard.py, devices/aioc.py) instead of this app's own SDR --
    # RADE's raw IQ real part, Digitext's/PSK31's/RTTY's own audio (already a
    # plain SSB-injectable tone, see digitext.py/psk31.py/rtty.py), POCSAG's AFSK
    # audio, and FM's own modulating audio (voice + CTCSS/DCS, subtone_adder's
    # output -- fm_audio_sink -- the connected radio does the FM modulation
    # itself, e.g. a UV-K5 via AIOC or an external FM/SSB rig via Soundcard).
    _AUDIO_ONLY_CAPABLE_MODES = (
        PlutoTxFlowgraph.MODE_FM, PlutoTxFlowgraph.MODE_RADE, PlutoTxFlowgraph.MODE_DIGITEXT,
        PlutoTxFlowgraph.MODE_PSK31, PlutoTxFlowgraph.MODE_RTTY, PlutoTxFlowgraph.MODE_POCSAG,
        PlutoTxFlowgraph.MODE_FT8, PlutoTxFlowgraph.MODE_JS8, PlutoTxFlowgraph.MODE_APRS, PlutoTxFlowgraph.MODE_JTTY,
    )
    _LORA_MODES = (PlutoTxFlowgraph.MODE_MESHTASTIC, PlutoTxFlowgraph.MODE_MESHCORE)

    def _sync_mode_combo_availability(self):
        """Greys out every mode_combo entry except RADE (the only
        audio-only-capable mode still IN mode_combo -- Digitext/PSK31 live
        in digimode_combo now, always available there regardless of
        device, no gating needed) when an audio-only device (Soundcard) is
        selected. Composes with the module-availability graying already
        applied once at construction time (M17_AVAILABLE/FREEDV_AVAILABLE/
        RADE_AVAILABLE) -- an item stays disabled if EITHER reason
        applies. Forces a switch away from mode_combo's current selection
        when it needs real RF but the device just became audio-only:
        prefers RADE (stays on the Audio tab) if available, otherwise
        falls back to the Digimodes tab (always available, no external
        dependency, unlike RADE) -- never forces a selection back on
        switching away (the operator picks freely again once everything
        is re-enabled)."""
        device_cls = devices.DEVICE_REGISTRY[self.device_type_combo.currentData()]
        is_rf = device_cls.has_frequency_control()  # a transceiver: what it cannot send, _apply_device_mode_support() greys out
        module_available = {
            PlutoTxFlowgraph.MODE_FM: True,
            PlutoTxFlowgraph.MODE_SSB: True,
            PlutoTxFlowgraph.MODE_LSB: True,
            PlutoTxFlowgraph.MODE_M17: M17_AVAILABLE,
            PlutoTxFlowgraph.MODE_DMR: DMR_AVAILABLE,
            PlutoTxFlowgraph.MODE_DSTAR: DSTAR_AVAILABLE,
            PlutoTxFlowgraph.MODE_C4FM: C4FM_AVAILABLE,
            PlutoTxFlowgraph.MODE_FREEDV: FREEDV_AVAILABLE,
            PlutoTxFlowgraph.MODE_RADE: RADE_AVAILABLE,
        }
        for mode, available in module_available.items():
            idx = self.mode_combo.findData(mode)
            enabled = available and (is_rf or mode in self._AUDIO_ONLY_CAPABLE_MODES)
            self.mode_combo.model().item(idx).setEnabled(enabled)
        lora_item = self.digimode_combo.model().item(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_MESHTASTIC))
        lora_item.setEnabled(LORA_AVAILABLE and is_rf)
        if LORA_AVAILABLE and not is_rf:
            lora_item.setToolTip("LoRa needs an RF device -- a 48 kHz soundcard cannot carry it")
            if self.digimode_combo.currentData() == PlutoTxFlowgraph.MODE_MESHTASTIC:
                self.digimode_combo.setCurrentIndex(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_DIGITEXT))
        mc_item = self.digimode_combo.model().item(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_MESHCORE))
        mc_item.setEnabled(MESHCORE_AVAILABLE and is_rf)
        if MESHCORE_AVAILABLE and not is_rf:
            mc_item.setToolTip("LoRa needs an RF device -- a 48 kHz soundcard cannot carry it")
            if self.digimode_combo.currentData() == PlutoTxFlowgraph.MODE_MESHCORE:
                self.digimode_combo.setCurrentIndex(self.digimode_combo.findData(PlutoTxFlowgraph.MODE_DIGITEXT))
        if not is_rf and self._current_mode not in self._AUDIO_ONLY_CAPABLE_MODES:
            if RADE_AVAILABLE:
                self.mode_combo.setCurrentIndex(self.mode_combo.findData(PlutoTxFlowgraph.MODE_RADE))
            else:
                self.mode_tab_widget.setCurrentIndex(1)
        self._apply_device_mode_support(device_cls)

    # Modes whose enabled state _sync_mode_combo_availability computes itself on every call (module availability, LoRa): not restored here.
    _MODES_SYNCED_ELSEWHERE = (
        PlutoTxFlowgraph.MODE_SSB, PlutoTxFlowgraph.MODE_LSB, PlutoTxFlowgraph.MODE_M17, PlutoTxFlowgraph.MODE_FREEDV,
        PlutoTxFlowgraph.MODE_DMR, PlutoTxFlowgraph.MODE_DSTAR, PlutoTxFlowgraph.MODE_C4FM,
        PlutoTxFlowgraph.MODE_RADE, PlutoTxFlowgraph.MODE_MESHTASTIC, PlutoTxFlowgraph.MODE_MESHCORE,
    )

    def _apply_device_mode_support(self, device_cls):
        """Greys out every mode the selected device cannot carry (TxDevice.supported_modes; the ESP32-S3 sends only the frequency of a
        constant-envelope signal) and brings back, when the device changes again, what this method had greyed out. Forces a switch to FM
        when the current mode just became impossible."""
        was_enabled = self.__dict__.setdefault("_device_mode_disabled", {})     # (combo name, index) -> enabled state before this method
        for name, combo in (("mode", self.mode_combo), ("digimode", self.digimode_combo)):
            model = combo.model()
            for idx in range(combo.count()):
                mode = combo.itemData(idx)
                item = model.item(idx)
                key = (name, idx)
                if not device_cls.supports_mode(PlutoTxFlowgraph.MODE_NAMES.get(mode, "")):
                    was_enabled.setdefault(key, item.isEnabled())
                    item.setEnabled(False)
                    item.setToolTip(f"{device_cls.display_name} cannot send this: it carries only "
                                    f"{', '.join(sorted(device_cls.supported_modes)).upper()} ({device_cls.supported_modes_reason})")
                elif key in was_enabled:
                    before = was_enabled.pop(key)
                    item.setToolTip("")
                    if mode not in self._MODES_SYNCED_ELSEWHERE:
                        item.setEnabled(before)
        if not device_cls.supports_mode(PlutoTxFlowgraph.MODE_NAMES.get(self._current_mode, "")):
            self.mode_tab_widget.setCurrentIndex(0)
            fallback = PlutoTxFlowgraph.MODE_FM if device_cls.supports_mode("fm") else PlutoTxFlowgraph.MODE_SSB
            self.mode_combo.setCurrentIndex(self.mode_combo.findData(fallback))

    def _set_indicator_idle(self):
        self.tx_indicator.setText("READY" if self._armed else "E-STOP - LOCKED")
        color = "#27ae60" if self._armed else "#7f8c8d"
        self.tx_indicator.setStyleSheet(f"background-color: {color}; color: white; font-size: 18pt; font-weight: bold;")

    def _set_indicator_on_air(self):
        self.tx_indicator.setText("ON AIR")
        self.tx_indicator.setStyleSheet("background-color: #c0392b; color: white; font-size: 18pt; font-weight: bold;")

    def _set_indicator_ending(self):
        # M17, digital voice, RADE: shown during the tail after PTT release, while
        # RF is intentionally still up so the receiver gets a clean end-of-
        # stream instead of a hard cutoff.
        self.tx_indicator.setText("ENDING...")
        self.tx_indicator.setStyleSheet("background-color: #e67e22; color: white; font-size: 18pt; font-weight: bold;")

    # --- slots ------------------------------------------------------
    # self.tb is None while disconnected (including the brief window during
    # __init__ before the initial _rebuild() attempt resolves) -- normally
    # that's harmless because these controls are also disabled then, and a
    # disabled widget can't fire a signal from user interaction, but a
    # *programmatic* setValue()/setChecked() during initial construction
    # still fires it. So every handler that touches self.tb guards it, same
    # as the M17/FreeDV callsign handlers already did before this.
    def _on_freq_changed(self, mhz):
        if self.tb is not None:
            self.tb.set_frequency(mhz * 1e6)

    def _on_fine_changed(self, value):
        if self.tb is not None:
            self.tb.set_fine_offset(float(value))
        self.fine_label.setText(f"{value} Hz")

    def _on_freq_correction_changed(self, value):
        if self.tb is not None:
            self.tb.device.set_frequency_correction_ppm(float(value))

    def _on_nf_gain_changed(self, value):
        if self.tb is not None:
            self.tb.set_nf_gain(value / 100.0)
        self.nf_gain_label.setText(f"{value} %")

    def _on_gate_enabled_changed(self, checked):
        if self.tb is not None:
            self.tb.set_gate_enabled(checked)
        self.gate_threshold_slider.setEnabled(checked and self.gate_enable.isEnabled())

    def _on_gate_threshold_changed(self, value):
        if self.tb is not None:
            self.tb.set_gate_threshold(float(value))
        self.gate_threshold_label.setText(f"{value} dB")

    def _on_compressor_enabled_changed(self, checked):
        if self.tb is not None:
            self.tb.set_compressor_enabled(checked)
        enabled = checked and self.compressor_enable.isEnabled()
        self.compressor_threshold_slider.setEnabled(enabled)
        self.compressor_ratio_slider.setEnabled(enabled)

    def _on_compressor_threshold_changed(self, value):
        if self.tb is not None:
            self.tb.set_compressor_threshold(float(value))
        self.compressor_threshold_label.setText(f"{value} dB")

    def _on_compressor_ratio_changed(self, value):
        if self.tb is not None:
            self.tb.set_compressor_ratio(float(value))
        self.compressor_ratio_label.setText(f"{value}:1")

    def _on_limiter_enabled_changed(self, checked):
        if self.tb is not None:
            self.tb.set_limiter_enabled(checked)

    def _activate_mode(self, mode):
        """Single point where a mode actually BECOMES the live one --
        updates self._current_mode (see its own comment in __init__),
        pushes it to the flowgraph if connected, and refreshes every
        mode-dependent control's visibility. Called from both combos' own
        change handlers (_on_mode_changed()/_on_digimode_changed()) AND
        from _on_mode_tab_changed() when landing on a tab makes its own
        combo (or File-Transfer's fixed mode) live again without that
        combo's own value having changed."""
        self._repeat_cancel()
        was_lora = self._current_mode in self._LORA_MODES
        self._current_mode = mode
        is_lora = mode in self._LORA_MODES
        if is_lora and not was_lora:
            self._freq_before_lora = self.freq_spin.value()
        if self.tb is not None and is_lora and not self._lora_phy_matches_mode(mode):
            # Meshtastic <-> MeshCore (or another preset PHY): the LoRa encoder is built per PHY -> rebuild
            self._rebuild(self.tb.device.connection, self._wav_path)
            return
        if self.tb is not None:
            self.tb.set_mode(mode)
            if is_lora:
                # the preset retuned the device; show the real carrier
                self.freq_spin.setValue(self.tb.nominal_freq_hz / 1e6)
            elif was_lora and self._freq_before_lora is not None:
                self.freq_spin.setValue(self._freq_before_lora)  # tb.set_frequency() via _on_freq_changed
                self._freq_before_lora = None
        self._update_meshtastic_controls_enabled()
        self._update_meshcore_controls_enabled()
        if mode == PlutoTxFlowgraph.MODE_MESHTASTIC:
            self._update_meshtastic_info()
        elif mode == PlutoTxFlowgraph.MODE_MESHCORE:
            self._update_meshcore_info()
        self._update_m17_controls_enabled()
        self._update_dmr_controls_enabled()
        self._update_freedv_controls_enabled()
        self._update_rade_controls_enabled()
        self._update_digitext_controls_enabled()
        self._update_psk31_controls_enabled()
        self._update_rtty_controls_enabled()
        self._update_pocsag_controls_enabled()
        self._update_aprs_controls()
        self._update_jtty_controls()
        self._update_ft8_controls_enabled()
        self._update_js8_controls_enabled()
        self._update_baseband_controls_enabled()
        self._update_subtone_controls_enabled()

    def _on_mode_changed(self, idx):
        mode = self.mode_combo.currentData()
        if mode == PlutoTxFlowgraph.MODE_FILEBROADCAST:
            target_tab = 2
        else:
            self._last_audio_mode = mode  # see _on_mode_tab_changed()
            target_tab = 0
        self._activate_mode(mode)
        # Bidirectional with _on_mode_tab_changed() below: selecting File
        # Broadcast here reveals its home tab; clicking the tab itself also
        # drives mode selection the other way. setCurrentIndex() is a
        # no-op (no signal) if already on the target tab, so this never
        # fights that handler.
        self.mode_tab_widget.setCurrentIndex(target_tab)

    def _on_digimode_changed(self, idx):
        """digimode_combo's own change handler -- the Digimodes-tab
        counterpart to _on_mode_changed() above, kept separate since the
        two combos are now fully independent widgets (see digimode_combo's
        own construction comment for why they were split)."""
        mode = self.digimode_combo.currentData()
        self._activate_mode(mode)
        self.mode_tab_widget.setCurrentIndex(1)

    def _on_mode_tab_changed(self, tab_idx):
        """Reverse direction of _on_mode_changed()/_on_digimode_changed()'s
        own tab auto-switch: the operator clicking a tab directly is a real
        mode choice, not just navigation -- a real bug report on real
        hardware ("FM/SSB kaputt") was exactly this being one-directional
        for Digitext's own tab, back when it still lived in mode_combo:
        after selecting Digitext, mode_combo (the only control that
        actually changed self.tb.mode) was hidden away in the Audio tab
        with no visible prompt to look for it there, and the operator had
        no way back to FM/SSB from the Digimodes tab.

        Digimodes (tab 1) needs no "remember which mode" bookkeeping of
        its own -- digimode_combo is a normal Qt widget that already keeps
        its own currentIndex when its tab isn't visible, so simply reading
        it here is enough."""
        if tab_idx == 1:  # Digimodes
            self._activate_mode(self.digimode_combo.currentData())
            return
        if tab_idx == 2:  # File-Transfer
            if self.mode_combo.currentData() != PlutoTxFlowgraph.MODE_FILEBROADCAST:
                idx = self.mode_combo.findData(PlutoTxFlowgraph.MODE_FILEBROADCAST)
                if idx >= 0 and self.mode_combo.model().item(idx).isEnabled():
                    self.mode_combo.setCurrentIndex(idx)  # fires _on_mode_changed() -> activates
                    return
            self._activate_mode(PlutoTxFlowgraph.MODE_FILEBROADCAST)
            return
        # tab_idx == 0 (Audio): only act if mode_combo is currently showing
        # File Broadcast -- leave it alone if it's already a plain audio
        # mode (its value never changes while a different tab is showing,
        # so it's already correct in that case; only the FLOWGRAPH's own
        # active mode might be stale, coming from Digimodes/File-Transfer).
        if self.mode_combo.currentData() != PlutoTxFlowgraph.MODE_FILEBROADCAST:
            self._activate_mode(self.mode_combo.currentData())
            return
        target_idx = self.mode_combo.findData(self._last_audio_mode)
        if target_idx < 0 or not self.mode_combo.model().item(target_idx).isEnabled():
            # Last-used audio mode isn't selectable right now (e.g. an
            # audio-only Soundcard device is connected, which greys out
            # everything except RADE) -- fall back to the first other
            # enabled, non-File-Broadcast entry, or give up silently
            # rather than force an invalid selection.
            target_idx = -1
            for i in range(self.mode_combo.count()):
                if (self.mode_combo.itemData(i) != PlutoTxFlowgraph.MODE_FILEBROADCAST
                        and self.mode_combo.model().item(i).isEnabled()):
                    target_idx = i
                    break
        if target_idx >= 0:
            self.mode_combo.setCurrentIndex(target_idx)  # fires _on_mode_changed() -> activates

    def _on_digitext_text_changed(self, text):
        if self.tb is not None:
            self.tb.set_digitext_text(text)
        self._update_digitext_estimate()

    def _on_digitext_layout_changed(self, idx):
        if self.tb is not None:
            self.tb.set_digitext_layout(self.digitext_layout_combo.currentData())
        self._update_digitext_estimate()

    def _on_digitext_zoom_changed(self, value):
        if self.tb is not None:
            self.tb.set_digitext_zoom(value)
        self._update_digitext_estimate()

    def _on_digitext_offset_changed(self, value):
        self.digitext_offset_label.setText(f"{value} Hz")
        if self.tb is not None:
            self.tb.set_digitext_min_freq_hz(float(value))
        self._update_digitext_estimate()

    def _on_psk31_text_changed(self, text):
        if self.tb is not None:
            self.tb.set_psk31_text(text)

    def _on_psk31_tone_changed(self, value):
        self.psk31_tone_label.setText(f"{value} Hz")
        if self.tb is not None:
            self.tb.set_psk31_tone_hz(float(value))

    def _on_rtty_text_changed(self, text):
        if self.tb is not None:
            self.tb.set_rtty_text(text)

    def _on_rtty_mark_changed(self, value):
        self.rtty_mark_label.setText(f"{value} Hz")
        if self.tb is not None:
            self.tb.set_rtty_mark_hz(float(value))

    def _on_rtty_shift_changed(self, idx):
        if self.tb is not None:
            self.tb.set_rtty_shift_hz(float(self.rtty_shift_combo.currentData()))

    def _on_rtty_baud_changed(self, idx):
        if self.tb is not None:
            self.tb.set_rtty_baud_rate(float(self.rtty_baud_combo.currentData()))

    def _on_rtty_reverse_changed(self, checked):
        if self.tb is not None:
            self.tb.set_rtty_reverse(checked)

    def _update_digitext_estimate(self):
        text = self.digitext_text_edit.text()
        layout = self.digitext_layout_combo.currentData()
        zoom = self.digitext_zoom_spin.value()
        bw, duration_s = digitext.estimate_bandwidth_and_duration(
            text, layout, config.DIGITEXT_FONT_SIZE_PX, config.DIGITEXT_SAMPLE_RATE,
            config.DIGITEXT_HZ_PER_COL, config.DIGITEXT_ROW_DWELL_S,
            tail_s=config.DIGITEXT_TAIL_S, col_downsample=config.DIGITEXT_COL_DOWNSAMPLE, zoom=zoom,
        )
        # Real bug found on real hardware this session: the label used to
        # show only a bandwidth number, not WHERE the signal actually sits
        # relative to the dialed-in carrier -- easy to miss on a receiver's
        # waterfall if its view is zoomed tight around the carrier itself,
        # especially since the offset (now operator-adjustable, see the
        # offset slider above) moves the signal away from DC to dodge the
        # AD9361's mirror image. Spelling out the actual +Hz offset range
        # here lets the operator point their receiver's span at the right
        # place. No more bandwidth warning/red styling -- removed by
        # explicit request (the number itself stays, nothing gates sending
        # on it any more).
        lo_hz = self.digitext_offset_slider.value()
        hi_hz = lo_hz + bw
        self.digitext_estimate_label.setText(
            f"~{bw:.0f} Hz bei Traeger +{lo_hz:.0f} bis +{hi_hz:.0f} Hz, ~{duration_s:.1f}s"
        )

    def _on_rade_eoo_changed(self, checked):
        if self.tb is not None:
            self.tb.set_rade_eoo_enabled(checked)

    def _on_m17_src_callsign_changed(self, text):
        if self.tb is not None:
            self.tb.set_m17_src_callsign(text)

    def _on_m17_dst_callsign_changed(self, text):
        if self.tb is not None:
            self.tb.set_m17_dst_callsign(text)

    def _on_baseband_deviation_changed(self, value):
        self.baseband_deviation_label.setText(f"{value} Hz")
        if self.tb is not None:
            self.tb.set_baseband_deviation(float(value))

    def _on_freedv_variant_changed(self, idx):
        if self.tb is not None:
            self.tb.set_freedv_variant(self.freedv_variant_combo.currentData())

    def _on_freedv_callsign_changed(self, text):
        if self.tb is not None:
            self.tb.set_freedv_callsign(text)

    def _on_filebroadcast_add_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Add File to Broadcast Rotation", "", "All files (*)")
        if not path:
            return
        with open(path, "rb") as f:
            data = f.read()
        filename = os.path.basename(path)
        self._filebroadcast_entries.append((filename, data))
        self._refresh_filebroadcast_list()
        if self.tb is not None:
            # Live add -- takes effect at the end of the current rotation
            # cycle (see FileBroadcastSource.request_rebuild()), whether
            # currently keyed or not; no PTT/flowgraph interruption either way.
            self.tb.add_filebroadcast_file(filename, data)

    def _on_filebroadcast_remove_file(self):
        row = self.filebroadcast_list.currentRow()
        if not (0 <= row < len(self._filebroadcast_entries)):
            return
        self._filebroadcast_entries.pop(row)
        self._refresh_filebroadcast_list()
        if self.tb is not None:
            self._reload_all_filebroadcast_files(self.tb)

    def _refresh_filebroadcast_list(self):
        self.filebroadcast_list.clear()
        for filename, data in self._filebroadcast_entries:
            self.filebroadcast_list.addItem(f"{filename} ({len(data) / 1024:.1f} KB)")
        self._update_filebroadcast_estimate()

    def _update_filebroadcast_estimate(self):
        if not self._filebroadcast_entries:
            self.filebroadcast_estimate_label.setText("No files loaded.")
            return
        planner = filebroadcast.FileBroadcastPlanner()
        for filename, data in self._filebroadcast_entries:
            planner.add_file(filename, data)
        rotation_bytes = len(planner.build_rotation_bytes(config.FILEBROADCAST_CHUNK_SIZE))
        cycle_s = rotation_bytes * 8 / config.FILEBROADCAST_SYMBOL_RATE_HZ
        total_kb = sum(len(data) for _, data in self._filebroadcast_entries) / 1024
        self.filebroadcast_estimate_label.setText(
            f"{len(self._filebroadcast_entries)} file(s), {total_kb:.1f} KB total -- "
            f"one full rotation cycle takes ~{cycle_s:.1f}s on air ({rotation_bytes} bytes incl. framing)."
        )

    def _reload_all_filebroadcast_files(self, tb):
        """Full resync of tb's rotation to match self._filebroadcast_entries
        exactly -- used after a remove (no per-file remove-by-identity
        exists on the flowgraph side beyond remove_filebroadcast_file(),
        which needs the file_id the CURRENT tb assigned, not something this
        GUI-side list tracks) and after a reconnect (see _rebuild()), where
        the fresh tb's planner is empty regardless. Simpler and safer than
        trying to keep GUI-side entries and flowgraph-side file_ids in
        lockstep through arbitrary add/remove sequences."""
        tb.clear_filebroadcast_files()
        for filename, data in self._filebroadcast_entries:
            tb.add_filebroadcast_file(filename, data)

    def _on_source_changed(self, idx):
        """Mic<->File toggling (or reselecting the mic device that's
        already built into the running flowgraph) stays the existing
        instant runtime switch via set_source(). Picking a DIFFERENT
        physical mic device needs a full rebuild -- audio.source()'s
        device is baked in at construction, same reason _on_pick_file()
        below already rebuilds for a new WAV file.

        Real bug found on real hardware: rebuilding straight away tears
        the CURRENT (working) flowgraph down before the new device is
        even known to work -- picking a busy/unavailable mic (e.g. one
        PipeWire already holds exclusively) didn't just fail to switch,
        it silently dropped the otherwise-healthy Pluto connection too
        (PTT greyed out, RF link gone, status showing a misleading
        "Could not connect to PlutoSDR" even though the Pluto itself was
        never the problem). Probe the device FIRST; only rebuild if it's
        actually usable, and revert the combo selection otherwise so the
        UI doesn't show a device that was never actually switched to."""
        source = self.source_combo.currentData()
        self.file_button.setEnabled(source == PlutoTxFlowgraph.SRC_FILE)
        if source == PlutoTxFlowgraph.SRC_MIC:
            new_device = self.source_combo.currentData(QtCore.Qt.UserRole + 1)
            if new_device != self._audio_device:
                error = audio_devices.probe_device("input", new_device)
                if error is not None:
                    self.status_label.setText(f"Could not open audio input device: {error}")
                    self.source_combo.blockSignals(True)
                    prev_idx = self.source_combo.findData(PlutoTxFlowgraph.SRC_MIC)
                    for i in range(self.source_combo.count()):
                        if (self.source_combo.itemData(i) == PlutoTxFlowgraph.SRC_MIC
                                and self.source_combo.itemData(i, QtCore.Qt.UserRole + 1) == self._audio_device):
                            prev_idx = i
                            break
                    self.source_combo.setCurrentIndex(prev_idx)
                    self.source_combo.blockSignals(False)
                    return
                self._audio_device = new_device
                if self.tb is not None:
                    self._rebuild(self.tb.device.connection, self._wav_path)
                return
        if self.tb is not None:
            self.tb.set_source(source)

    def _on_pick_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose Audio File", "", "WAV files (*.wav)")
        if not path or self.tb is None:
            return
        # blocks.wavfile_source has no runtime file-swap API in this GNU
        # Radio build, so loading a different file needs a full flowgraph
        # rebuild -- exactly the same rebuild _rebuild() already does for a
        # device reconnect, just keeping the current uri and swapping the
        # wav_path instead.
        self._rebuild(self.tb.device.connection, path)

    def _on_power_changed(self, value):
        if self.tb is not None:
            self.tb.set_target_power(float(value))
        stage = devices.primary_power_stage(self.device_type_combo.currentData())
        self.power_label.setText(f"{value} {stage.unit}".strip())

    def _on_unlock_changed(self, _state):
        self._refresh_power_slider_range()

    def _on_amp_changed(self, checked):
        if self.tb is not None:
            self.tb.set_secondary_power("AMP", checked)

    def _on_ptt_mode_toggle_clicked(self):
        self._configure_ptt_button(hold_mode=not self._ptt_hold_mode)

    def _configure_ptt_button(self, hold_mode: bool):
        """Rewire the PTT button between click-toggle and press-and-hold
        semantics. Switching modes while keyed would leave the RF on with no
        way to release it under the new mode's signals -- always unkey first."""
        self._repeat_cancel()
        if self.tb is not None and self.tb.keyed:
            self._release_ptt()

        for signal in (self.ptt_button.toggled, self.ptt_button.pressed, self.ptt_button.released):
            try:
                signal.disconnect()
            except TypeError:
                pass  # nothing was connected yet

        self._ptt_hold_mode = hold_mode
        self.ptt_button.setCheckable(not hold_mode)
        self._reset_ptt_button_visual()

        if hold_mode:
            self.ptt_button.pressed.connect(self._on_ptt_pressed)
            self.ptt_button.released.connect(self._on_ptt_released)
        else:
            self.ptt_button.toggled.connect(self._on_ptt_toggled)

    def _reset_ptt_button_visual(self):
        self.ptt_button.blockSignals(True)
        if self._ptt_hold_mode:
            self.ptt_button.setText("PTT (hold to send)")
        else:
            self.ptt_button.setChecked(False)
            self.ptt_button.setText("PTT (click to send)")
        self.ptt_button.blockSignals(False)

    def _on_ptt_toggled(self, checked):
        if checked and (not self._armed or self.tb is None):
            self.ptt_button.blockSignals(True)
            self.ptt_button.setChecked(False)
            self.ptt_button.blockSignals(False)
            return
        if checked and not self._all_ptt_allowed():
            self._reset_digitext_ptt_visual()
            return
        if checked:
            self._key_and_schedule()
            self.ptt_button.setText("PTT (click to stop)")
            self._repeat_begin()
            if self._ft8_waiting:
                self._ft8_tick()
            if self._js8_active:
                self._js8_tick()
        else:
            self._repeat_cancel("Repeat stopped.")
            self.ptt_button.setText("PTT (click to send)")
            self._release_ptt()

    def _on_ptt_pressed(self):
        if self._repeat_active:  # a further press ends the series
            self._repeat_cancel("Repeat stopped.")
            if self.tb is not None and self.tb.keyed:
                self._release_ptt()
            self._reset_ptt_button_visual()
            return
        if not self._armed or self.tb is None:
            return
        if not self._all_ptt_allowed():
            return
        self._key_and_schedule()
        self._repeat_begin()

    def _on_ptt_released(self):
        if self._repeat_active:  # the series keeps running after the button is let go
            return
        if self._ft8_waiting:  # let go before the slot came: nothing is sent
            self._ft8_cancel_wait()
            return
        if self._js8_active:  # let go during a JS8 message: the rest is not sent
            self._release_ptt()
            return
        if self.tb is None or not self.tb.keyed:
            return
        self._release_ptt()

    def _all_ptt_allowed(self):
        return (self._meshtastic_ptt_allowed() and self._pocsag_ptt_allowed() and self._aprs_ptt_allowed() and self._jtty_ptt_allowed() and self._meshcore_ptt_allowed()
                and self._ft8_ptt_allowed() and self._js8_ptt_allowed() and self._dmr_ptt_allowed())

    def _key_and_schedule(self):
        """Key the transmitter and start the per-mode auto-unkey timers/logs (one-shot modes).
        FT8 instead arms the transmission for its next UTC slot (see _ft8_arm())."""
        if self._current_mode == PlutoTxFlowgraph.MODE_FT8:
            self._ft8_arm()
            return
        if self._current_mode == PlutoTxFlowgraph.MODE_JS8:
            self._js8_arm()
            return
        self.tb.key_ptt()
        self._set_indicator_on_air()
        self._schedule_digitext_auto_unkey()
        self._schedule_psk31_auto_unkey()
        self._log_psk31_sent()
        self._schedule_rtty_auto_unkey()
        self._log_rtty_sent()
        self._schedule_meshtastic_auto_unkey()
        self._log_meshtastic_sent()
        self._schedule_pocsag_auto_unkey()
        self._schedule_aprs_auto_unkey()
        self._schedule_jtty_auto_unkey()
        self._log_pocsag_sent()
        self._log_aprs_sent()
        self._log_jtty_sent()
        self._schedule_meshcore_auto_unkey()
        self._log_meshcore_sent()

    # --- Repeat series (one-shot digimodes) ------------------------------
    _ONE_SHOT_MODES = (PlutoTxFlowgraph.MODE_DIGITEXT, PlutoTxFlowgraph.MODE_PSK31, PlutoTxFlowgraph.MODE_RTTY,
                       PlutoTxFlowgraph.MODE_MESHTASTIC, PlutoTxFlowgraph.MODE_MESHCORE, PlutoTxFlowgraph.MODE_POCSAG,
                       PlutoTxFlowgraph.MODE_FT8)

    def _repeat_begin(self):
        """Called right after a user PTT press keyed the first transmission."""
        count = self.repeat_count_spin.value()
        if self._current_mode not in self._ONE_SHOT_MODES or count < 2:
            return
        self._repeat_epoch += 1
        self._repeat_active = True
        self._repeat_total = count
        self._repeat_sent = 1
        self._repeat_update_controls()
        self._repeat_update_button()

    def _repeat_cancel(self, message=None):
        """End a running series (no-op if none): timers become stale via the epoch, controls unlock."""
        was_active = getattr(self, "_repeat_active", False)
        self._repeat_active = False
        if hasattr(self, "_repeat_epoch"):
            self._repeat_epoch += 1
            self._repeat_tick_timer.stop()
            self._repeat_update_controls()
        if was_active and message:
            self.status_label.setText(f"{message} ({self._repeat_sent} of {self._repeat_total} sent)")

    def _repeat_update_controls(self):
        enabled = getattr(self, "_repeat_connected", True) and not self._repeat_active
        self.repeat_count_spin.setEnabled(enabled)
        self.repeat_interval_spin.setEnabled(enabled)

    def _repeat_update_button(self):
        if not self._repeat_active:
            return
        if self.tb is not None and self.tb.keyed:
            text = f"Sending {self._repeat_sent}/{self._repeat_total} (click to stop)"
        else:
            wait = max(0, int(round(self._repeat_next_time - time.monotonic())))
            text = f"Repeat {self._repeat_sent}/{self._repeat_total}, next in {wait} s (click to stop)"
        self.ptt_button.setText(text)

    def _finish_one_shot(self):
        """A one-shot transmission has ended (normal end or watchdog): unkey, then either wait for the
        next repetition or return the PTT button to idle."""
        if self._repeat_active and self._repeat_sent < self._repeat_total:
            self._release_ptt()
            interval = self.repeat_interval_spin.value()
            self._repeat_next_time = time.monotonic() + interval
            epoch, token = self._repeat_epoch, self.tb
            QtCore.QTimer.singleShot(int(interval * 1000), lambda: self._repeat_fire(token, epoch))
            self._repeat_tick_timer.start()
            self._repeat_update_button()
            return
        finished_series = self._repeat_active
        total = self._repeat_total
        self._repeat_cancel()
        self._reset_digitext_ptt_visual()
        self._release_ptt()
        if finished_series:
            self.status_label.setText(f"Repeat finished ({total} sent).")

    def _repeat_fire(self, token, epoch):
        if not self._repeat_active or epoch != self._repeat_epoch or self.tb is not token or self.tb is None:
            return
        self._repeat_tick_timer.stop()
        problem = None
        if not self._armed:
            problem = "not armed"
        elif not self._all_ptt_allowed():
            problem = self.status_label.text() or "refused"
        else:
            try:
                self._key_and_schedule()
            except Exception as e:  # e.g. a refusal raised by key_ptt() itself
                problem = str(e)
        if problem is not None:
            self._repeat_cancel()
            self._reset_digitext_ptt_visual()
            self.status_label.setText(f"Repeat stopped after {self._repeat_sent} of {self._repeat_total}: {problem}")
            return
        self._repeat_sent += 1
        self._repeat_update_button()

    def _release_ptt(self):
        """Shared PTT-release handling (both PTT interaction modes, plus the
        safety-unkey when switching between them). M17 can't cut RF
        instantly: unkey_ptt() sends EOT but deliberately leaves attenuation
        up for its tail (see flowgraph.py's unkey_ptt() docstring), so the
        indicator shows an intermediate state instead of jumping straight
        back to READY, and a bounded timer finishes the job. E-STOP is
        NOT routed through here -- it calls tb.emergency_stop()
        directly, an unconditional override of any pending M17 tail."""
        self._ft8_cancel_wait()
        self._js8_cancel_sequence()
        if self.tb is None:
            return
        self.tb.unkey_ptt()
        if self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_M17:
            self._set_indicator_ending()
            QtCore.QTimer.singleShot(int(config.M17_EOT_HOLD_S * 1000), self._finish_m17_unkey)
        elif self.tb.dv_ending:
            self._set_indicator_ending()
            self._poll_dv_tail(self.tb, self.tb.dv_tail_id, time.monotonic() + config.DV_TAIL_TIMEOUT_S)
        elif self.mode_combo.currentData() == PlutoTxFlowgraph.MODE_RADE and self.tb.rade_eoo_enabled:
            self._set_indicator_ending()
            QtCore.QTimer.singleShot(int(self.tb.rade_eoo_hold_s * 1000), self._finish_rade_unkey)
        else:
            self._set_indicator_idle()

    def _finish_m17_unkey(self):
        if self.tb is not None:
            self.tb.finish_unkey_m17()
        self._set_indicator_idle()

    def _poll_dv_tail(self, tb, tail, deadline):
        """Waits for the terminator, then for the buffers, then turns the transmitter down. A newer press or
        release, or another flowgraph, makes this one void."""
        if self.tb is not tb or tb.dv_tail_id != tail:
            return
        if not tb.dv_done and time.monotonic() < deadline:
            QtCore.QTimer.singleShot(20, lambda: self._poll_dv_tail(tb, tail, deadline))
        else:
            QtCore.QTimer.singleShot(int(config.DV_DRAIN_S * 1000), lambda: self._finish_dv_unkey(tb, tail))

    def _finish_dv_unkey(self, tb, tail):
        if self.tb is not tb or tb.dv_tail_id != tail or tb.keyed and not tb.dv_ending:
            return
        tb.finish_unkey_dv()
        self._set_indicator_idle()

    def _finish_rade_unkey(self):
        if self.tb is not None:
            self.tb.finish_unkey_rade()
        self._set_indicator_idle()

    def _schedule_digitext_auto_unkey(self):
        """Digitext is a one-shot mode (send the whole image once, then
        stop) rather than hold-to-transmit like FM/SSB -- the operator
        presses PTT once, and this schedules the release for them once the
        precomputed waveform has fully played out, reusing _release_ptt()
        (the exact same method a manual click/release already calls) rather
        than any new flowgraph-level tail machinery, unlike M17/RADE's EOT/
        EOO tails. Applies in BOTH PTT interaction modes -- even in
        press-and-hold mode, once the message is done there's nothing left
        to transmit, so holding the button any longer would just leave RF
        up with silence; a later manual release then finds tb.keyed already
        False and no-ops (see _on_ptt_released()).

        Real bug found on real hardware this session: repeated sends of the
        SAME text cut off early, at a reproducible point partway through.
        Cause: token used to be just `self.tb` -- but self.tb is the same
        flowgraph instance across repeated presses (only its internal
        digitext_source gets rebuilt per key_ptt()), so it can never tell
        "a timer from an EARLIER press" apart from "a timer for THIS press".
        With identical repeated text, digitext_duration_s is identical too,
        so pressing again right as the previous transmission's own auto-
        unkey fires lines its stale watchdog (DIGITEXT_AUTO_UNKEY_WATCHDOG_S
        later) up almost exactly WATCHDOG_S into the new transmission --
        which then gets forcibly unkeyed mid-message, every time, by a timer
        that belongs to the PREVIOUS press. Fixed by additionally stamping
        an incrementing per-press epoch and having both callbacks bail out
        if a newer press has started in the meantime -- the tb-identity
        check alone stays too (still needed for the torn-down/rebuilt-
        flowgraph case, which the epoch doesn't cover)."""
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_DIGITEXT:
            return
        token = self.tb
        self._digitext_ptt_epoch += 1
        epoch = self._digitext_ptt_epoch
        QtCore.QTimer.singleShot(
            int(self.tb.digitext_duration_s * 1000),
            lambda: self._finish_digitext_auto_unkey(token, epoch),
        )
        # Unconditional backstop, in addition to the primary timer above --
        # a real bug found on real hardware this session: RF kept
        # transmitting well past when the message should have ended.
        # Mirrors the already-established M17_EOT_HOLD_WATCHDOG_S pattern
        # ("a hard ceiling in case something goes wrong") -- fires later
        # than the primary timer and forces RF off if tb.keyed AND this is
        # still the current press (epoch match) -- calling unkey_ptt() again
        # when already unkeyed is a harmless no-op regardless.
        QtCore.QTimer.singleShot(
            int((self.tb.digitext_duration_s + config.DIGITEXT_AUTO_UNKEY_WATCHDOG_S) * 1000),
            lambda: self._digitext_watchdog_unkey(token, epoch),
        )

    def _finish_digitext_auto_unkey(self, token, epoch):
        # Staleness guard: no-op if the flowgraph was torn down/rebuilt
        # (token is the old tb instance, self.tb now a different one or
        # None), if a NEWER Digitext press has started since this timer was
        # scheduled (epoch mismatch -- see _schedule_digitext_auto_unkey()'s
        # docstring for the real bug this fixes), or if the operator already
        # released/re-keyed manually in the meantime (tb.keyed already False).
        if self.tb is not token or epoch != self._digitext_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()

    def _digitext_watchdog_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._digitext_ptt_epoch:
            return
        if self.tb.keyed:
            self._finish_one_shot()

    def _log_psk31_sent(self):
        # Local echo only -- pluto_tx can never show what was received, see
        # psk31_sent_log's own tooltip/docstring context.
        if self._current_mode != PlutoTxFlowgraph.MODE_PSK31:
            return
        text = self.psk31_text_edit.text()
        if text:
            self.psk31_sent_log.append(text)

    def _schedule_psk31_auto_unkey(self):
        """Structural mirror of _schedule_digitext_auto_unkey() -- see that
        method's docstring for the real per-press-epoch bug this same
        pattern was built to fix (repeated identical sends cutting off
        early because a stale timer from an earlier press fired mid-way
        through a new one)."""
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_PSK31:
            return
        token = self.tb
        self._psk31_ptt_epoch += 1
        epoch = self._psk31_ptt_epoch
        QtCore.QTimer.singleShot(
            int(self.tb.psk31_duration_s * 1000),
            lambda: self._finish_psk31_auto_unkey(token, epoch),
        )
        QtCore.QTimer.singleShot(
            int((self.tb.psk31_duration_s + config.PSK31_AUTO_UNKEY_WATCHDOG_S) * 1000),
            lambda: self._psk31_watchdog_unkey(token, epoch),
        )

    def _finish_psk31_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._psk31_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()

    def _psk31_watchdog_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._psk31_ptt_epoch:
            return
        if self.tb.keyed:
            self._finish_one_shot()

    def _log_rtty_sent(self):
        # Local echo only -- mirrors _log_psk31_sent()'s own reasoning.
        if self._current_mode != PlutoTxFlowgraph.MODE_RTTY:
            return
        text = self.rtty_text_edit.text()
        if text:
            self.rtty_sent_log.append(text)

    def _schedule_rtty_auto_unkey(self):
        """Structural mirror of _schedule_psk31_auto_unkey()/
        _schedule_digitext_auto_unkey() -- see those methods' docstrings
        for the real per-press-epoch bug this same pattern was built to
        fix."""
        if self.tb is None or self._current_mode != PlutoTxFlowgraph.MODE_RTTY:
            return
        token = self.tb
        self._rtty_ptt_epoch += 1
        epoch = self._rtty_ptt_epoch
        QtCore.QTimer.singleShot(
            int(self.tb.rtty_duration_s * 1000),
            lambda: self._finish_rtty_auto_unkey(token, epoch),
        )
        QtCore.QTimer.singleShot(
            int((self.tb.rtty_duration_s + config.RTTY_AUTO_UNKEY_WATCHDOG_S) * 1000),
            lambda: self._rtty_watchdog_unkey(token, epoch),
        )

    def _finish_rtty_auto_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._rtty_ptt_epoch or not self.tb.keyed:
            return
        self._finish_one_shot()

    def _rtty_watchdog_unkey(self, token, epoch):
        if self.tb is not token or epoch != self._rtty_ptt_epoch:
            return
        if self.tb.keyed:
            self._finish_one_shot()

    def _reset_digitext_ptt_visual(self):
        if self._ptt_hold_mode:
            self._reset_ptt_button_visual()
        else:
            self.ptt_button.blockSignals(True)
            self.ptt_button.setChecked(False)
            self.ptt_button.blockSignals(False)
            self.ptt_button.setText("PTT (click to send)")

    def _on_connect_clicked(self):
        # Web-TRX guard: ask before opening a device type the Web-TRX server
        # is known to hold (pluto_tx/webtrx_widget.py confirm_connect()).
        if self.tb is None and getattr(self, "webtrx_row", None) is not None \
                and not self.webtrx_row.confirm_connect(self.device_type_combo.currentData()):
            return
        if self.tb is not None:
            self._disconnect()
        else:
            self._connect(self.uri_combo.currentText())

    def _on_scan_clicked(self):
        device_type = self.device_type_combo.currentData()
        device_cls = devices.DEVICE_REGISTRY[device_type]
        self.status_label.setText(f"Scanning for {device_cls.display_name} devices...")
        QtWidgets.QApplication.processEvents()
        found, error = device_cls.scan_devices_with_timeout()
        if error is not None:
            self.status_label.setText(f"Scan failed: {error}")
            return
        found.pop("local:", None)  # libiio's local-context artifact, never a Pluto (harmless no-op for HackRF)
        if device_type == "aioc":
            # AiocDevice.scan_devices_with_timeout() still returns one composite
            # "<serial>|<alsa>" connection string per candidate (unchanged -- CLI/
            # probe_with_timeout()/etc. all keep using that single opaque string,
            # see devices/aioc.py) -- split it back apart here, one combo each.
            from .devices.aioc import _parse_connection
            serials, alsas = {}, {}
            for connection in found:
                port, alsa = _parse_connection(connection)
                serials.setdefault(port, port)
                alsas.setdefault(alsa, alsa)
            self._fill_connection_combo(self.aioc_serial_combo, serials)
            self._fill_connection_combo(self.uri_combo, alsas)
        else:
            self._fill_connection_combo(self.uri_combo, found)
        self.status_label.setText(f"Found {len(found)} device(s)." if found else "No devices found.")

    def _fill_connection_combo(self, combo, found):
        """found: {connection_string: tooltip_text}. Shared by _on_scan_clicked()
        for every backend's connection combo(s) -- keeps the operator's current
        text if it's not among the freshly scanned entries, rather than silently
        discarding it."""
        current = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        for connection, desc in found.items():
            idx = combo.count()
            combo.addItem(connection)
            combo.setItemData(idx, desc, QtCore.Qt.ToolTipRole)
        if current and combo.findText(current) < 0:
            combo.addItem(current)
        if current:
            combo.setCurrentText(current)
        combo.blockSignals(False)

    def _reset_session_ui_state(self):
        """Reset PTT/E-STOP visuals to a fresh, safe, unkeyed, re-armed
        state. Used both on a full disconnect and on any flowgraph rebuild
        (device reconnect, file swap) -- the underlying tb is always brand
        new and starts unkeyed/re-armed (PlutoSafety.prepare_for_start()
        runs in its constructor), so the GUI must never show stale
        checked/locked visuals left over from the flowgraph it replaced."""
        self._reset_ptt_button_visual()
        self.estop_button.blockSignals(True)
        self.estop_button.setChecked(False)
        self.estop_button.blockSignals(False)
        self._style_estop_button(locked=False)
        self._armed = True
        self._set_indicator_idle()

    def _disconnect(self):
        self._repeat_cancel()
        self.tb.shutdown_safe()
        self.tb = None
        self._embed_waterfall(None)
        self._reset_session_ui_state()
        self._set_connected_controls_enabled(False)
        self.connect_button.setText("Connect")
        self.uri_combo.setEnabled(True)
        self.aioc_serial_combo.setEnabled(True)
        self.device_type_combo.setEnabled(True)
        self.compressor_gr_label.setText("GR: 0.0 dB")
        self.status_label.setText("Disconnected.")

    def _connect(self, uri_text):
        device_cls = devices.DEVICE_REGISTRY[self.device_type_combo.currentData()]
        # Pluto's connection is a libiio URI (bare hostname/IP gets 'ip:'
        # prefixed); HackRF's is a bare serial (or blank for "the only
        # attached one") -- normalize_uri() would wrongly mangle that.
        connection = config.normalize_uri(uri_text) if device_cls.connection_kind == "uri" else uri_text.strip()
        if device_cls.connection_kind == "uri" and not connection:
            self.status_label.setText("Please enter a device hostname, IP, or URI.")
            return
        if device_cls.connection_kind == "aioc":
            # uri_text (via the caller, see _on_connect_clicked()) is the ALSA
            # device from uri_combo; AiocDevice's single connection string is
            # still "<serial>|<alsa>" (unchanged -- see devices/aioc.py), built
            # here from the two separate combos the GUI shows for this device type.
            connection = f"{self.aioc_serial_combo.currentText().strip()}|{connection}"
        self._rebuild(connection, self._wav_path)

    def _rebuild(self, connection, wav_path):
        """Tear down the current flowgraph (if any) and build a fresh one at
        `connection` loading `wav_path`, carrying over every other current
        GUI setting (including the currently selected device type). Shared
        by device reconnects (Connect button) and WAV file swaps (File
        button) -- both need the exact same "safely stop the old TX chain,
        then build and start a new one" sequence; a stray reference to the
        old flowgraph here would leak its AD9361 buffer claim and break the
        next connect with 'Unable to create buffer' (the same class of bug
        run_gui() avoids by never holding a second reference to self.tb of
        its own)."""
        # Automatic connect at app start while the Web-TRX server holds this
        # device type: stay disconnected instead (pluto_tx/webtrx_widget.py
        # startup_blocks(); _webtrx_startup is only set around that one call).
        if getattr(self, "_webtrx_startup", False) and getattr(self, "webtrx_row", None) is not None \
                and self.webtrx_row.startup_blocks(self.device_type_combo.currentData()):
            self.status_label.setText(self.webtrx_row.startup_message(self.device_type_combo.currentData()))
            self._set_connected_controls_enabled(False)
            self.connect_button.setText("Connect")
            self.uri_combo.setEnabled(True)
            self.aioc_serial_combo.setEnabled(True)
            self.device_type_combo.setEnabled(True)
            return
        self._repeat_cancel()
        if self.tb is not None:
            self.tb.shutdown_safe()
            self.tb = None
            self._embed_waterfall(None)
            self._reset_session_ui_state()
        device_type = self.device_type_combo.currentData()
        device_cls = devices.DEVICE_REGISTRY[device_type]
        label = connection or "auto-detect"
        self.status_label.setText(f"Connecting to {device_cls.display_name} ({label})...")
        QtWidgets.QApplication.processEvents()
        probe_error = device_cls.probe_with_timeout(connection)
        if probe_error is not None:
            self.status_label.setText(f"Could not connect to {device_cls.display_name} ({label}): {probe_error}")
            self._set_connected_controls_enabled(False)
            self.connect_button.setText("Connect")
            self.uri_combo.setEnabled(True)
            self.aioc_serial_combo.setEnabled(True)
            self.device_type_combo.setEnabled(True)
            return
        try:
            new_tb = PlutoTxFlowgraph(
                device_type=device_type,
                connection=connection,
                frequency=self.freq_spin.value() * 1e6,
                power_ceiling=self._atten_ceiling_db,
                wav_path=wav_path,
                audio_device=self._audio_device,
                mode=self._current_mode,
                source=self.source_combo.currentData(),
                enable_waterfall=True,
                m17_src_callsign=self.m17_src_edit.text(),
                m17_dst_callsign=self.m17_dst_edit.text(),
                **dict(zip(_DMR_ARGS, self._dmr_call())),
                **self._dv_args(),
                freedv_variant=self.freedv_variant_combo.currentData(),
                freedv_callsign=self.freedv_callsign_edit.text(),
                digitext_text=self.digitext_text_edit.text(),
                digitext_layout=self.digitext_layout_combo.currentData(),
                digitext_zoom=self.digitext_zoom_spin.value(),
                digitext_min_freq_hz=float(self.digitext_offset_slider.value()),
                psk31_text=self.psk31_text_edit.text(),
                psk31_tone_hz=float(self.psk31_tone_slider.value()),
                rtty_text=self.rtty_text_edit.text(),
                rtty_mark_hz=float(self.rtty_mark_slider.value()),
                rtty_shift_hz=float(self.rtty_shift_combo.currentData()),
                rtty_baud_rate=float(self.rtty_baud_combo.currentData()),
                rtty_reverse=self.rtty_reverse_checkbox.isChecked(),
                meshtastic_preset_index=max(0, self.meshtastic_preset_combo.currentData() or 0),
                meshtastic_text=self.meshtastic_text_edit.text(),
                meshtastic_node_id=self._meshtastic_node_id if LORA_AVAILABLE else None,
                meshtastic_channel_name=self.meshtastic_channel_edit.text().strip() or None,
                meshtastic_psk_b64=self.meshtastic_psk_edit.text(),
                meshtastic_hop_limit=self.meshtastic_hop_spin.value(),
                meshtastic_callsign=self.meshtastic_callsign_edit.text().strip().upper(),
                pocsag_ric=self.pocsag_ric_spin.value(),
                pocsag_function=self.pocsag_function_combo.currentData(),
                pocsag_kind=self.pocsag_kind_combo.currentData(),
                pocsag_text=self.pocsag_text_edit.text(),
                pocsag_baud=self.pocsag_baud_combo.currentData(),
                pocsag_charset="de" if self.pocsag_charset_checkbox.isChecked() else "ascii",
                **{f"aprs_{name}": value for name, value in self._aprs_settings().items()},
                ft8_text=self.ft8_message_edit.text(),
                ft8_tone_hz=float(self.ft8_offset_spin.value()),
                meshcore_preset_index=max(0, self.meshcore_preset_combo.currentData() or 0),
                meshcore_kind=self.meshcore_kind_combo.currentData(),
                meshcore_name=self.meshcore_name_edit.text(),
                meshcore_text=self.meshcore_text_edit.text(),
                meshcore_route=self.meshcore_route_combo.currentData(),
                meshcore_role=self.meshcore_role_combo.currentData(),
                meshcore_location=self._meshcore_location(),
                meshcore_channel_name=self.meshcore_channel_name_edit.text(),
                meshcore_channel_secret_hex=self.meshcore_channel_key_edit.text(),
                meshcore_recipient_hex=self.meshcore_recipient_edit.text(),
            )
        except Exception as e:
            self.status_label.setText(f"Could not connect to {device_cls.display_name} ({label}): {e}")
            self._set_connected_controls_enabled(False)
            self.connect_button.setText("Connect")
            self.uri_combo.setEnabled(True)
            self.aioc_serial_combo.setEnabled(True)
            self.device_type_combo.setEnabled(True)
            return
        new_tb.set_fine_offset(float(self.fine_slider.value()))
        new_tb.ft8_drift_comp_enabled = self.ft8_drift_check.isChecked()
        new_tb.set_baseband_deviation(float(self.baseband_deviation_slider.value()))
        self._apply_subtone(new_tb)
        self._apply_fm_voice(new_tb)
        new_tb.set_nf_gain(self.nf_gain_slider.value() / 100.0)
        new_tb.set_target_power(float(self.power_slider.value()))
        new_tb.set_secondary_power("AMP", self.amp_checkbox.isChecked())
        new_tb.device.set_frequency_correction_ppm(float(self.freq_correction_spin.value()))
        # Reapply dynamics-processing settings -- a fresh flowgraph starts at
        # config.py's defaults, which would otherwise silently diverge from
        # what these controls still visually show after any rebuild (device
        # reconnect or WAV file swap), the same state-sync gap nf_gain above
        # already avoids.
        new_tb.set_gate_threshold(float(self.gate_threshold_slider.value()))
        new_tb.set_gate_enabled(self.gate_enable.isChecked())
        new_tb.set_compressor_threshold(float(self.compressor_threshold_slider.value()))
        new_tb.set_compressor_ratio(float(self.compressor_ratio_slider.value()))
        new_tb.set_compressor_enabled(self.compressor_enable.isChecked())
        new_tb.set_limiter_enabled(self.limiter_enable.isChecked())
        new_tb.set_rade_eoo_enabled(self.rade_eoo_checkbox.isChecked())
        if new_tb.mode in (PlutoTxFlowgraph.MODE_MESHTASTIC, PlutoTxFlowgraph.MODE_MESHCORE):
            self.freq_spin.setValue(new_tb.nominal_freq_hz / 1e6)  # the preset's carrier, see __init__
        if self._filebroadcast_entries:
            self._reload_all_filebroadcast_files(new_tb)
        self._wav_path = new_tb.wav_path
        self.tb = new_tb
        self._update_meshcore_info()
        self._embed_waterfall(new_tb)
        self.file_button.setText(self._file_button_text(new_tb.wav_path))
        new_tb.start()
        self._set_connected_controls_enabled(True)
        self.connect_button.setText("Disconnect")
        self.uri_combo.setEnabled(False)
        self.aioc_serial_combo.setEnabled(False)
        self.device_type_combo.setEnabled(False)
        self.status_label.setText(f"Connected to {device_cls.display_name} ({label}).")

    def _on_estop_toggled(self, checked):
        """checked=True: E-STOP triggered. checked=False: re-armed. One
        toggle button covers both directions instead of two separate ones."""
        if checked:
            self._repeat_cancel("E-STOP: repeat stopped.")
            self._js8_cancel_sequence()
            self.tb.emergency_stop()
            self._armed = False
            self._reset_ptt_button_visual()
            self.ptt_button.setEnabled(False)
            self._set_indicator_idle()
            self._style_estop_button(locked=True)
            self.status_label.setText("E-STOP triggered: attenuation at minimum, LO powered down.")
        else:
            # Deliberately NOT prepare_for_start() -- that also powers the LO
            # back up (on Pluto), which would violate the PTT<->device-safety
            # hard tie (LO stays off until the operator actually keys PTT
            # again; see flowgraph.py's key_ptt()/unkey_ptt()). Just
            # re-confirm the primary power stage is at its safe/off value.
            stage = self.tb.device.primary_stage
            self.tb.device.set_power(stage.name, stage.off_value)
            self._armed = True
            self.ptt_button.setEnabled(True)
            self._set_indicator_idle()
            self._style_estop_button(locked=False)
            self.status_label.setText("Re-armed.")

    def _tick(self):
        if self.tb is None:
            self.hw_status_label.setText("")
            return
        try:
            followed = self.tb.follow_device_frequency()
            if followed is not None:  # the radio is there already: not sent back to it
                self.freq_spin.blockSignals(True)
                self.freq_spin.setValue(followed / 1e6)
                self.freq_spin.blockSignals(False)
            state = self.tb.device.read_hw_state()
            parts = (f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in state.items())
            self.hw_status_label.setText("HW: " + ", ".join(parts))
        except Exception as e:
            self.hw_status_label.setText(f"HW status read failed: {e}")
        self.compressor_gr_label.setText(f"GR: {self.tb.compressor.gain_reduction_db():.1f} dB")

    # --- shutdown lifecycle -------------------------------------------
    def closeEvent(self, event):
        if self.tb is not None:
            self.tb.shutdown_safe()
        event.accept()


def run_gui(uri, frequency_hz=config.DEFAULT_FREQUENCY, atten_ceiling_db=pluto_device.DEFAULT_ATTEN_CEILING,
            mode=PlutoTxFlowgraph.MODE_FM):
    """Builds and shows the main window, which itself attempts the initial
    connection to `uri` (see MainWindow.__init__/its _rebuild() call) --
    unlike the old build-tb-first shape, this never raises just because the
    device isn't reachable at startup: the window still comes up, showing
    the same disconnected state a manual Disconnect leaves it in, with a
    status message and a Connect button to retry. self.tb (only ever set by
    MainWindow itself) stays the single reference to the running flowgraph,
    so there's no stray local reference here to leak an AD9361 buffer claim
    (the "Unable to create buffer: -16" bug this project hit before when a
    second reference existed)."""
    qapp = QtWidgets.QApplication(sys.argv)
    window = MainWindow(uri, frequency_hz=frequency_hz, atten_ceiling_db=atten_ceiling_db, mode=mode)
    window.show()

    def sig_handler(signum, frame):
        print(f"\nSignal {signum} received, shutting down safely...")
        if window.tb is not None:
            window.tb.shutdown_safe()
        qapp.quit()

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    orig_excepthook = sys.excepthook

    def excepthook(exc_type, exc_value, exc_tb):
        print("Uncaught exception, forcing safe state...", file=sys.stderr)
        if window.tb is not None:
            window.tb.shutdown_safe()
        orig_excepthook(exc_type, exc_value, exc_tb)

    sys.excepthook = excepthook

    try:
        return qapp.exec_()
    finally:
        if window.tb is not None:
            window.tb.shutdown_safe()
