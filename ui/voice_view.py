"""Voice Settings, Live Microphone Test, and APEX Voice Diagnostics screen."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from desktop.accessibility import get_accessible_windows
from services.autostart import get_autostart_status
from voice.microphone import (
    get_pipewire_input_status,
    get_pipewire_input_volume,
    is_sounddevice_available,
    list_input_devices,
    list_output_devices,
    unmute_pipewire_input,
)
from voice.pipeline import VoiceAssistantService, format_voice_stage


class _VoiceActionWorker(QObject):
    done = Signal(object)

    def __init__(self, fn) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn())
        except Exception as exc:
            self.done.emit({"ok": False, "error": f"Voice error: {exc}"})


class VoiceSettingsScreen(QWidget):
    """Configures wake-word listening, live mic testing, audio I/O, TTS, and voice diagnostics."""

    def __init__(self, voice_service: VoiceAssistantService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.voice = voice_service
        self._thread: QThread | None = None
        self._worker: _VoiceActionWorker | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        scroll.setWidget(container)
        root = QVBoxLayout(container)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # 1. Privacy & Wake Word Card
        privacy_card = QFrame()
        privacy_card.setObjectName("Card")
        p_layout = QVBoxLayout(privacy_card)
        p_layout.setContentsMargins(18, 16, 18, 16)
        p_layout.setSpacing(10)

        p_hdr = QLabel("VOICE PRIVACY, STAGES & WAKE WORD ('APEX')")
        p_hdr.setObjectName("SectionHeading")
        p_layout.addWidget(p_hdr)

        saved_perm = self.voice.conversation_service.db.get_state("mic_permission_granted") == "true"
        self.voice.mic.set_permission(saved_perm)

        self.perm_cb = QCheckBox("Grant microphone access permission for voice & local wake-word detection")
        self.perm_cb.setChecked(saved_perm)
        self.perm_cb.toggled.connect(self._on_permission_toggled)
        p_layout.addWidget(self.perm_cb)

        self.mute_cb = QCheckBox("Mute microphone")
        self.mute_cb.setChecked(self.voice.mic.muted)
        self.mute_cb.toggled.connect(self._on_mute_toggled)
        p_layout.addWidget(self.mute_cb)

        saved_wake_req = self.voice.conversation_service.db.get_state("wake_word_required")
        wake_req = True if saved_wake_req is None else (saved_wake_req == "true")
        self.voice.wake_word_required = wake_req
        self.wake_req_cb = QCheckBox("Require 'APEX' wake phrase before voice commands (uncheck for hands-free direct mode)")
        self.wake_req_cb.setChecked(wake_req)
        self.wake_req_cb.toggled.connect(self._on_wake_req_toggled)
        p_layout.addWidget(self.wake_req_cb)

        voice_out_pref = self.voice.conversation_service.db.get_state("voice_output_enabled")
        self.voice_output_cb = QCheckBox("Speak startup greeting and voice replies aloud (TTS)")
        self.voice_output_cb.setChecked(True if voice_out_pref is None else (voice_out_pref == "true"))
        self.voice_output_cb.toggled.connect(
            lambda c: self.voice.conversation_service.db.set_state("voice_output_enabled", "true" if c else "false")
        )
        p_layout.addWidget(self.voice_output_cb)

        quiet_pref = self.voice.conversation_service.db.get_state("quiet_mode")
        self.quiet_mode_cb = QCheckBox("Quiet mode (silence startup greeting and unsolicited spoken alerts)")
        self.quiet_mode_cb.setChecked(quiet_pref == "true")
        self.quiet_mode_cb.toggled.connect(
            lambda c: self.voice.conversation_service.db.set_state("quiet_mode", "true" if c else "false")
        )
        p_layout.addWidget(self.quiet_mode_cb)

        wake_row = QHBoxLayout()
        self.wake_btn = QPushButton("Start Listening ('APEX')")
        self.wake_btn.setObjectName("PrimaryButton")
        self.wake_btn.setCheckable(True)
        self.wake_btn.toggled.connect(self._on_wake_toggled)
        self.ptt_btn = QPushButton("Speak Command Now")
        self.ptt_btn.setObjectName("SecondaryButton")
        self.ptt_btn.clicked.connect(self._run_push_to_talk)
        self.restart_voice_btn = QPushButton("Restart Voice Service")
        self.restart_voice_btn.setObjectName("SecondaryButton")
        self.restart_voice_btn.clicked.connect(self._restart_voice_service)
        self.state_lbl = QLabel(f"Voice Stage: {format_voice_stage(self.voice.state)}")
        self.state_lbl.setStyleSheet("color: #E2E6EE; font-weight: 700;")
        wake_row.addWidget(self.wake_btn)
        wake_row.addWidget(self.ptt_btn)
        wake_row.addWidget(self.restart_voice_btn)
        wake_row.addSpacing(12)
        wake_row.addWidget(self.state_lbl)
        wake_row.addStretch()
        p_layout.addLayout(wake_row)

        # Background Service & Cockpit Lifecycle Controls
        bg_row = QHBoxLayout()
        bg_pref = self.voice.conversation_service.db.get_state("background_listening_enabled")
        bg_on = self.voice.mic.permission_granted if bg_pref is None else (bg_pref == "true")
        self.bg_listen_cb = QCheckBox("Enable background listening (keeps listening when cockpit is hidden & starts at login)")
        self.bg_listen_cb.setChecked(bg_on)
        self.bg_listen_cb.toggled.connect(self._on_bg_listening_toggled)
        self.hide_cockpit_btn = QPushButton("Hide Cockpit to Tray")
        self.hide_cockpit_btn.setObjectName("SecondaryButton")
        self.hide_cockpit_btn.clicked.connect(self._hide_cockpit)
        self.quit_apex_btn = QPushButton("Quit APEX Completely")
        self.quit_apex_btn.setObjectName("DangerButton")
        self.quit_apex_btn.clicked.connect(self._quit_apex)
        bg_row.addWidget(self.bg_listen_cb, 1)
        bg_row.addWidget(self.hide_cockpit_btn)
        bg_row.addWidget(self.quit_apex_btn)
        p_layout.addLayout(bg_row)

        # 8-Stage Real-Time Pipeline Pill Strip
        stages_row = QHBoxLayout()
        stages_row.setSpacing(6)
        self._stage_pills: dict[str, QLabel] = {}
        for st_name in (
            "READY",
            "LISTENING",
            "SPEECH DETECTED",
            "TRANSCRIBING",
            "UNDERSTANDING",
            "EXECUTING",
            "VERIFYING",
            "RESPONDING",
        ):
            pill = QLabel(st_name)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setStyleSheet(
                "background: #0E1015; color: #6F7787; border: 1px solid #242833; "
                "border-radius: 6px; padding: 4px 6px; font-size: 10px; font-weight: 700;"
            )
            stages_row.addWidget(pill)
            self._stage_pills[st_name] = pill
        p_layout.addLayout(stages_row)

        # Sensitivity & Timeout row
        tune_row = QHBoxLayout()
        tune_row.addWidget(QLabel("Wake VAD Threshold:"))
        self.sens_spin = QDoubleSpinBox()
        self.sens_spin.setRange(0.15, 0.80)
        self.sens_spin.setSingleStep(0.05)
        saved_sens = self.voice.conversation_service.db.get_state("wake_vad_threshold")
        if saved_sens:
            try:
                self.voice.wakeword.set_sensitivity(float(saved_sens))
            except ValueError:
                pass
        self.sens_spin.setValue(self.voice.wakeword.threshold)
        self.sens_spin.valueChanged.connect(self._on_sensitivity_changed)
        tune_row.addWidget(self.sens_spin)

        tune_row.addSpacing(16)
        tune_row.addWidget(QLabel("Listen Timeout (s):"))
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(4.0, 25.0)
        self.timeout_spin.setSingleStep(1.0)
        self.timeout_spin.setValue(self.voice.listen_timeout)
        self.timeout_spin.valueChanged.connect(self._on_timeout_changed)
        tune_row.addWidget(self.timeout_spin)
        tune_row.addStretch()
        p_layout.addLayout(tune_row)
        root.addWidget(privacy_card)

        # 2. Live Microphone Test Card (Real Audio Only)
        mic_card = QFrame()
        mic_card.setObjectName("Card")
        m_layout = QVBoxLayout(mic_card)
        m_layout.setContentsMargins(18, 16, 18, 16)
        m_layout.setSpacing(10)

        m_hdr = QLabel("LIVE MICROPHONE TEST & AUDIO METER")
        m_hdr.setObjectName("SectionHeading")
        m_layout.addWidget(m_hdr)

        dev_row = QHBoxLayout()
        dev_row.addWidget(QLabel("Input Device:"))
        self.device_combo = QComboBox()
        self._populate_devices()
        saved_dev = self.voice.conversation_service.db.get_state("mic_device_index")
        if saved_dev:
            idx = self.device_combo.findData(int(saved_dev) if saved_dev.isdigit() else saved_dev)
            if idx >= 0:
                self.device_combo.setCurrentIndex(idx)
                self.voice.mic.device_index = self.device_combo.currentData()
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        refresh_btn = QPushButton("Refresh Devices")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self._populate_devices)
        dev_row.addWidget(self.device_combo, 1)
        dev_row.addWidget(refresh_btn)
        m_layout.addLayout(dev_row)

        info_row = QHBoxLayout()
        self.mic_status_lbl = QLabel("Device Status: Ready")
        self.mic_status_lbl.setStyleSheet("color: #C4C9D4;")
        self.mic_vol_lbl = QLabel("Input Volume: --")
        self.mic_vol_lbl.setStyleSheet("color: #9AA3B5;")
        self.fix_os_mic_btn = QPushButton("Unmute OS Mic (100%)")
        self.fix_os_mic_btn.setObjectName("SecondaryButton")
        self.fix_os_mic_btn.setVisible(False)
        self.fix_os_mic_btn.clicked.connect(self._fix_os_mic)
        self.rec_status_lbl = QLabel("Recording: Idle")
        self.rec_status_lbl.setStyleSheet("color: #9AA3B5;")
        info_row.addWidget(self.mic_status_lbl, 1)
        info_row.addWidget(self.mic_vol_lbl)
        info_row.addWidget(self.fix_os_mic_btn)
        info_row.addSpacing(12)
        info_row.addWidget(self.rec_status_lbl)
        m_layout.addLayout(info_row)

        meter_row = QHBoxLayout()
        meter_row.addWidget(QLabel("Live Audio Level:"))
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setValue(0)
        self.level_bar.setTextVisible(True)
        self.level_bar.setFormat("%p%")
        self.level_bar.setStyleSheet(
            "QProgressBar { background: #0E1015; border: 1px solid #272B36; border-radius: 6px; height: 18px; text-align: center; color: #E2E6EE; }"
            "QProgressBar::chunk { background: #14B8A6; border-radius: 5px; }"
        )
        self.test_mic_btn = QPushButton("Test Microphone (2.5s)")
        self.test_mic_btn.setObjectName("PrimaryButton")
        self.test_mic_btn.clicked.connect(self._test_microphone)
        meter_row.addWidget(self.level_bar, 1)
        meter_row.addWidget(self.test_mic_btn)
        m_layout.addLayout(meter_row)

        self.mic_test_result_lbl = QLabel("Click 'Test Microphone' and speak normally to verify real capture and transcription.")
        self.mic_test_result_lbl.setObjectName("MutedLabel")
        self.mic_test_result_lbl.setWordWrap(True)
        m_layout.addWidget(self.mic_test_result_lbl)
        root.addWidget(mic_card)

        # 3. Output Device, Language & Female Voice Synthesis Card
        dev_card = QFrame()
        dev_card.setObjectName("Card")
        d_layout = QVBoxLayout(dev_card)
        d_layout.setContentsMargins(18, 16, 18, 16)
        d_layout.setSpacing(10)

        d_hdr = QLabel("AUDIO OUTPUT, LANGUAGE & FEMALE VOICE SYNTHESIS")
        d_hdr.setObjectName("SectionHeading")
        d_layout.addWidget(d_hdr)

        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Output Device:"))
        self.output_combo = QComboBox()
        self._populate_output_devices()
        saved_out = self.voice.conversation_service.db.get_state("tts_output_device_index")
        if saved_out:
            oidx = self.output_combo.findData(int(saved_out) if saved_out.isdigit() else saved_out)
            if oidx >= 0:
                self.output_combo.setCurrentIndex(oidx)
                self.voice.tts.output_device_index = self.output_combo.currentData()
        self.output_combo.currentIndexChanged.connect(self._on_output_changed)
        out_row.addWidget(self.output_combo, 1)
        d_layout.addLayout(out_row)

        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel("Speech Recognition Language:"))
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Auto-Detect (English & Kannada)", None)
        self.lang_combo.addItem("English (en)", "en")
        self.lang_combo.addItem("Kannada (kn)", "kn")
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)
        lang_row.addWidget(self.lang_combo, 1)
        d_layout.addLayout(lang_row)

        speed_row = QHBoxLayout()
        self.speed_lbl = QLabel(f"Speech Speed: {self.voice.tts.speed:.2f}x")
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(60, 160)
        self.speed_slider.setValue(int(self.voice.tts.speed * 100))
        self.speed_slider.valueChanged.connect(self._on_speed_changed)
        speed_row.addWidget(self.speed_lbl)
        speed_row.addWidget(self.speed_slider, 1)
        d_layout.addLayout(speed_row)

        vol_row = QHBoxLayout()
        self.vol_lbl = QLabel(f"Speech Volume: {int(self.voice.tts.volume * 100)}%")
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(int(self.voice.tts.volume * 100))
        self.vol_slider.valueChanged.connect(self._on_vol_changed)
        vol_row.addWidget(self.vol_lbl)
        vol_row.addWidget(self.vol_slider, 1)
        d_layout.addLayout(vol_row)

        tts_row = QHBoxLayout()
        self.test_tts_btn = QPushButton("Test Female Voice")
        self.test_tts_btn.setObjectName("PrimaryButton")
        self.test_tts_btn.clicked.connect(self._test_voice)

        self.stop_tts_btn = QPushButton("Stop Speaking")
        self.stop_tts_btn.setObjectName("DangerButton")
        self.stop_tts_btn.clicked.connect(self.voice.tts.stop)

        self.piper_status = QLabel(self._piper_status_text())
        self.piper_status.setObjectName("MutedLabel")

        tts_row.addWidget(self.test_tts_btn)
        tts_row.addWidget(self.stop_tts_btn)
        tts_row.addSpacing(12)
        tts_row.addWidget(self.piper_status, 1)
        d_layout.addLayout(tts_row)
        root.addWidget(dev_card)

        # 4. APEX Voice Diagnostics Card
        diag_card = QFrame()
        diag_card.setObjectName("Card")
        dg_layout = QVBoxLayout(diag_card)
        dg_layout.setContentsMargins(18, 16, 18, 16)
        dg_layout.setSpacing(8)

        dg_hdr_row = QHBoxLayout()
        dg_hdr = QLabel("APEX VOICE DIAGNOSTICS")
        dg_hdr.setObjectName("SectionHeading")
        self.run_diag_btn = QPushButton("Run Full Voice Test")
        self.run_diag_btn.setObjectName("PrimaryButton")
        self.run_diag_btn.clicked.connect(self._run_full_diagnostics)
        refresh_diag_btn = QPushButton("Refresh Logs")
        refresh_diag_btn.setObjectName("SecondaryButton")
        refresh_diag_btn.clicked.connect(self.refresh_diagnostics)
        dg_hdr_row.addWidget(dg_hdr)
        dg_hdr_row.addStretch()
        dg_hdr_row.addWidget(refresh_diag_btn)
        dg_hdr_row.addWidget(self.run_diag_btn)
        dg_layout.addLayout(dg_hdr_row)

        self.diag_summary_lbl = QLabel("")
        self.diag_summary_lbl.setStyleSheet("color: #C4C9D4;")
        self.diag_summary_lbl.setWordWrap(True)
        dg_layout.addWidget(self.diag_summary_lbl)

        self.transcript_lbl = QLabel("Last Recognized Transcript: (none yet)")
        self.transcript_lbl.setStyleSheet("color: #38BDF8; font-weight: 600;")
        self.transcript_lbl.setWordWrap(True)
        dg_layout.addWidget(self.transcript_lbl)

        self.timing_lbl = QLabel("Last Command Timing: (no timed command yet)")
        self.timing_lbl.setStyleSheet("color: #C4C9D4;")
        self.timing_lbl.setWordWrap(True)
        dg_layout.addWidget(self.timing_lbl)

        self.desktop_diag_lbl = QLabel("")
        self.desktop_diag_lbl.setStyleSheet("color: #9AA3B5;")
        self.desktop_diag_lbl.setWordWrap(True)
        dg_layout.addWidget(self.desktop_diag_lbl)

        self.last_err_lbl = QLabel("Last Error: None")
        self.last_err_lbl.setStyleSheet("color: #22C55E;")
        self.last_err_lbl.setWordWrap(True)
        dg_layout.addWidget(self.last_err_lbl)

        self.diag_log_box = QPlainTextEdit()
        self.diag_log_box.setReadOnly(True)
        self.diag_log_box.setMaximumHeight(160)
        self.diag_log_box.setStyleSheet(
            "QPlainTextEdit { font-family: 'JetBrains Mono', 'Ubuntu Mono', monospace; font-size: 11px; background: #0B0D11; }"
        )
        dg_layout.addWidget(self.diag_log_box)
        root.addWidget(diag_card)

        self._refresh_mic_info()
        self.refresh_diagnostics()

    def _piper_status_text(self) -> str:
        ready = self.voice.tts.is_voice_downloaded()
        return f"Piper Voice ({self.voice.tts.voice_name}): {'Ready' if ready else 'Missing (Downloads on use)'}"

    def _populate_devices(self) -> None:
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        self.device_combo.addItem("System Default Input", None)
        for dev in list_input_devices():
            self.device_combo.addItem(dev.name, dev.index)
        self.device_combo.blockSignals(False)
        self._refresh_mic_info()

    def _populate_output_devices(self) -> None:
        self.output_combo.blockSignals(True)
        self.output_combo.clear()
        self.output_combo.addItem("System Default Output", None)
        for dev in list_output_devices():
            self.output_combo.addItem(dev.name, dev.index)
        self.output_combo.blockSignals(False)

    def _refresh_mic_info(self) -> None:
        if not hasattr(self, "mic_vol_lbl"):
            return
        devs = list_input_devices()
        pw = get_pipewire_input_status()
        vol = pw.get("volume")
        muted = bool(pw.get("muted"))
        vol_txt = f"{int(round(float(vol) * 100))}%" if isinstance(vol, (int, float)) else "System"
        if muted:
            vol_txt += " [OS MUTED]"
        self.mic_vol_lbl.setText(f"Input Volume: {vol_txt}")
        if hasattr(self, "fix_os_mic_btn"):
            needs_fix = bool(pw.get("available")) and (muted or (isinstance(vol, (int, float)) and float(vol) < 0.15))
            self.fix_os_mic_btn.setVisible(needs_fix)
        if not devs:
            self.mic_status_lbl.setText("Device Status: No microphone detected")
            self.mic_status_lbl.setStyleSheet("color: #FF5C66;")
        elif muted:
            self.mic_status_lbl.setText("OS Microphone Muted in PipeWire — click 'Unmute OS Mic'")
            self.mic_status_lbl.setStyleSheet("color: #F59E0B;")
        else:
            sel = self.device_combo.currentText() or devs[0].name
            self.mic_status_lbl.setText(f"Selected: {sel} ({len(devs)} available)")
            self.mic_status_lbl.setStyleSheet("color: #22C55E;")

    def _fix_os_mic(self) -> None:
        if unmute_pipewire_input(1.0):
            self.set_last_error("")
        else:
            self.set_last_error("Failed to unmute OS microphone via wpctl.")
        self._refresh_mic_info()

    def _run_push_to_talk(self) -> None:
        if self._thread is not None:
            return
        if not self.voice.mic.permission_granted:
            self.set_last_error("Microphone permission has not been granted.")
            return
        self.ptt_btn.setEnabled(False)
        self._run_bg(self.voice.process_push_to_talk_once, self._on_ptt_done)

    def _on_ptt_done(self, res: object) -> None:
        self.ptt_btn.setEnabled(True)
        if isinstance(res, tuple) and len(res) == 2:
            tr, reply = res
            if tr:
                self.set_recognized_transcript(str(tr))
            if reply and not tr:
                self.set_last_error(str(reply))
        self.refresh_diagnostics()

    def set_live_level(self, rms: float) -> None:
        # Scale typical laptop mic AC RMS [0..0.15] clearly to [0..100] without faking silence
        pct = max(0, min(100, int(round(rms * 650))))
        self.level_bar.setValue(pct)

    def set_last_error(self, err: str) -> None:
        if err:
            self.last_err_lbl.setText(f"Last Error: {err}")
            self.last_err_lbl.setStyleSheet("color: #FF5C66;")
        else:
            self.last_err_lbl.setText("Last Error: None")
            self.last_err_lbl.setStyleSheet("color: #22C55E;")
        self.refresh_diagnostics()

    def _on_permission_toggled(self, checked: bool) -> None:
        self.voice.mic.set_permission(checked)
        self.voice.conversation_service.db.set_state(
            "mic_permission_granted", "true" if checked else "false"
        )
        if checked and not self.voice.is_running():
            self.voice.start_wake_loop()
        elif not checked and self.voice.is_running():
            self.voice.stop_wake_loop()
        self.sync_from_service()

    def _on_mute_toggled(self, checked: bool) -> None:
        self.voice.mic.set_muted(checked)
        self.sync_from_service()

    def _on_wake_req_toggled(self, checked: bool) -> None:
        self.voice.wake_word_required = checked
        self.voice.conversation_service.db.set_state("wake_word_required", "true" if checked else "false")

    def _on_wake_toggled(self, checked: bool) -> None:
        if checked:
            if not self.voice.mic.permission_granted:
                self.wake_btn.setChecked(False)
                self.state_lbl.setText("Voice Stage: Grant mic permission first")
                return
            self.voice.mic.set_muted(False)
            started = self.voice.start_wake_loop()
            self.wake_btn.setText("Stop Listening" if started else "Start Listening ('APEX')")
            if not started:
                self.wake_btn.setChecked(False)
        else:
            self.voice.stop_wake_loop()
            self.wake_btn.setText("Start Listening ('APEX')")
        self.sync_from_service()

    def _on_bg_listening_toggled(self, checked: bool) -> None:
        win = self.window()
        if hasattr(win, "set_background_listening_enabled"):
            win.set_background_listening_enabled(checked)
        else:
            self.voice.conversation_service.db.set_state("background_listening_enabled", "true" if checked else "false")
        self.refresh_diagnostics()

    def _restart_voice_service(self) -> None:
        win = self.window()
        if hasattr(win, "restart_voice_service"):
            win.restart_voice_service()
        else:
            self.voice.stop_wake_loop()
            self.voice.start_wake_loop()
            self.sync_from_service()
        self.refresh_diagnostics()

    def _hide_cockpit(self) -> None:
        win = self.window()
        if hasattr(win, "hide_to_background"):
            win.hide_to_background()

    def _quit_apex(self) -> None:
        win = self.window()
        if hasattr(win, "tray_manager") and hasattr(win.tray_manager, "quit_cleanly"):
            win.tray_manager.quit_cleanly()
        elif hasattr(win, "force_quit"):
            win.force_quit()

    def _on_sensitivity_changed(self, val: float) -> None:
        self.voice.wakeword.set_sensitivity(val)
        self.voice.conversation_service.db.set_state("wake_vad_threshold", f"{val:.2f}")

    def _on_timeout_changed(self, val: float) -> None:
        self.voice.listen_timeout = float(val)

    def _on_device_changed(self) -> None:
        dev = self.device_combo.currentData()
        self.voice.mic.device_index = dev
        self.voice.conversation_service.db.set_state("mic_device_index", "" if dev is None else str(dev))
        self._refresh_mic_info()
        self.voice.restart_wake_stream()

    def _on_output_changed(self) -> None:
        dev = self.output_combo.currentData()
        self.voice.tts.output_device_index = dev
        self.voice.conversation_service.db.set_state("tts_output_device_index", "" if dev is None else str(dev))

    def _on_lang_changed(self) -> None:
        self.voice.language_preference = self.lang_combo.currentData()

    def _on_speed_changed(self, value: int) -> None:
        self.voice.tts.speed = value / 100.0
        self.speed_lbl.setText(f"Speech Speed: {self.voice.tts.speed:.2f}x")

    def _on_vol_changed(self, value: int) -> None:
        self.voice.tts.volume = value / 100.0
        self.vol_lbl.setText(f"Speech Volume: {value}%")

    def set_recognized_transcript(self, text: str) -> None:
        self.transcript_lbl.setText(f"Last Recognized Transcript: {text!r}" if text else "Last Recognized Transcript: (none yet)")
        self.refresh_diagnostics()

    def set_voice_state_label(self, state: str) -> None:
        running = self.voice.is_running()
        if not running and state in {"LISTENING", "LISTENING_WAKE", "ACTIVATED"}:
            state = "STOPPED"
        canonical = format_voice_stage(state)
        self.state_lbl.setText(f"Voice Stage: {canonical}")
        if hasattr(self, "_stage_pills"):
            for st_name, pill in self._stage_pills.items():
                active = st_name == canonical
                if active:
                    pill.setStyleSheet(
                        "background: #0D3B36; color: #FFFFFF; border: 1px solid #14B8A6; "
                        "border-radius: 6px; padding: 4px 6px; font-size: 10px; font-weight: 700;"
                    )
                else:
                    pill.setStyleSheet(
                        "background: #0E1015; color: #6F7787; border: 1px solid #242833; "
                        "border-radius: 6px; padding: 4px 6px; font-size: 10px; font-weight: 700;"
                    )
        if not self.voice.mic.permission_granted:
            stream_txt = "Permission Required"
        elif self.voice.mic.muted:
            stream_txt = "Muted (Mic Released)"
        elif running:
            stream_txt = f"Listening ({self.voice.mic.active_backend or 'active'})"
        elif state in {"AUDIO_UNAVAILABLE", "MIC_DISCONNECTED"}:
            stream_txt = "Microphone Unavailable"
        else:
            stream_txt = "Stopped (Mic Released)"
        self.rec_status_lbl.setText(f"Audio Stream: {stream_txt}")

    def sync_from_service(self) -> None:
        self.perm_cb.blockSignals(True)
        self.perm_cb.setChecked(self.voice.mic.permission_granted)
        self.perm_cb.blockSignals(False)

        self.mute_cb.blockSignals(True)
        self.mute_cb.setChecked(self.voice.mic.muted)
        self.mute_cb.blockSignals(False)

        if hasattr(self, "bg_listen_cb"):
            bg_pref = self.voice.conversation_service.db.get_state("background_listening_enabled")
            bg_on = self.voice.mic.permission_granted if bg_pref is None else (bg_pref == "true")
            self.bg_listen_cb.blockSignals(True)
            self.bg_listen_cb.setChecked(bg_on)
            self.bg_listen_cb.blockSignals(False)

        running = self.voice.is_running()
        self.wake_btn.blockSignals(True)
        self.wake_btn.setChecked(running and not self.voice.mic.muted)
        self.wake_btn.setText("Stop Listening" if (running and not self.voice.mic.muted) else "Start Listening ('APEX')")
        self.wake_btn.blockSignals(False)
        self.set_voice_state_label(self.voice.state)

    def refresh_diagnostics(self) -> None:
        svc_st = get_autostart_status()
        gem_ok = self.voice.conversation_service.provider.is_configured()
        stt_txt = f"Loaded ({self.voice.stt.model_size})" if self.voice.stt.is_loaded() else f"Ready ({self.voice.stt.model_size} Lazy)"
        tts_txt = "Ready" if self.voice.tts.is_voice_downloaded() else "Missing"
        out_devs = list_output_devices()
        in_devs = list_input_devices()
        mic_backend = self.voice.mic.active_backend or ("sounddevice" if is_sounddevice_available() else "pipewire")
        active_dev = self.voice.mic.active_device_name or self.device_combo.currentText() or "None"
        stream_state = "Streaming" if (self.voice.is_running() and not self.voice.mic.muted) else ("Muted" if self.voice.mic.muted else "Stopped")
        self.diag_summary_lbl.setText(
            f"Mic: {len(in_devs)} device(s) [{mic_backend}: {active_dev}] | Stream: {stream_state}  |  "
            f"Wake-Word: {self.voice.wakeword.mode} (thr={self.voice.wakeword.threshold:.2f})  |  "
            f"STT (Whisper): {stt_txt}  |  "
            f"Gemini: {'Configured (' + self.voice.conversation_service.provider.model_name + ')' if gem_ok else 'Missing'}  |  "
            f"TTS (Piper): {tts_txt}  |  "
            f"Audio Out: {len(out_devs)} sink(s)  |  "
            f"Service: {'Active' if svc_st['active'] else 'Inactive'}"
        )

        ctx = self.voice.conversation_service.desktop_context
        browser_prof = ctx.active_chrome_profile or "None selected"
        if ctx.active_chrome_profile_dir:
            browser_prof += f" ({ctx.active_chrome_profile_dir})"
        try:
            running_cnt = len(get_accessible_windows())
            atspi_status = "Connected"
        except Exception:
            running_cnt = 0
            atspi_status = "Unavailable"
        pw_status = "Open" if self.voice.conversation_service.browser.is_open() else "Idle"
        last_cmd = ctx.last_executed_command or self.voice.diagnostics.last_executed_command or "None"
        self.desktop_diag_lbl.setText(
            f"Browser Profile: {browser_prof}  |  Running Apps (AT-SPI2): {running_cnt} ({atspi_status})  |  "
            f"Playwright: {pw_status}  |  Last Command: {last_cmd}"
        )
        tr = self.voice.last_transcript or self.voice.diagnostics.last_transcript
        if tr:
            self.transcript_lbl.setText(f"Last Recognized Transcript: {tr!r}")

        timings = self.voice.diagnostics.last_timings
        if timings:
            parts = [f"{k.replace('_ms', '')}={v:.0f}ms" for k, v in timings.items()]
            self.timing_lbl.setText("Last Command Timings: " + " | ".join(parts))

        err = self.voice.diagnostics.last_error or self.voice.mic.last_error or self.voice.tts.last_error or ctx.last_error
        if err:
            self.last_err_lbl.setText(f"Last Error: {err}")
            self.last_err_lbl.setStyleSheet("color: #FF5C66;")
        else:
            self.last_err_lbl.setText("Last Error: None")
            self.last_err_lbl.setStyleSheet("color: #22C55E;")

        lines = [
            f"{e.timestamp} | {e.level:<5} | {e.event} | {e.detail}"
            for e in self.voice.diagnostics.recent_events(30)
        ]
        self.diag_log_box.setPlainText("\n".join(lines) or "No voice events recorded yet.")

    def _run_bg(self, fn, on_done) -> None:
        if self._thread is not None:
            return
        self._thread = QThread(self)
        self._worker = _VoiceActionWorker(fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(on_done)
        self._worker.done.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_worker)
        self._thread.start()

    def _cleanup_worker(self) -> None:
        self.test_tts_btn.setEnabled(True)
        self.test_mic_btn.setEnabled(True)
        self.run_diag_btn.setEnabled(True)
        if hasattr(self, "ptt_btn"):
            self.ptt_btn.setEnabled(True)
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None

    def _test_microphone(self) -> None:
        if self._thread is not None:
            return
        self.test_mic_btn.setEnabled(False)
        self.rec_status_lbl.setText("Recording: Testing (2.5s)...")
        self.mic_test_result_lbl.setText("Listening to microphone for 2.5 seconds... please speak.")

        def _do_test():
            was_running = self.voice.is_running()
            if was_running:
                self.voice.stop_wake_loop()
            try:
                res = self.voice.mic.capture_fixed_sample(seconds=2.5)
                if not res.ok:
                    return {"ok": False, "error": res.error, "device": res.device_name}
                transcript = ""
                stt_status = "silence"
                stt_ms = 0.0
                if res.audio is not None and res.detected_signal:
                    tr = self.voice.stt.transcribe(res.audio, language=self.voice.language_preference)
                    transcript = tr.text
                    stt_status = tr.status
                    stt_ms = tr.latency_ms
                return {
                    "ok": True,
                    "device": res.device_name,
                    "rms": res.rms_ac,
                    "peak": res.peak_ac,
                    "signal": res.detected_signal,
                    "stt_status": stt_status,
                    "stt_ms": stt_ms,
                    "transcript": transcript,
                }
            finally:
                if was_running:
                    self.voice.start_wake_loop()

        self._run_bg(_do_test, self._on_mic_test_done)

    def _on_mic_test_done(self, res: object) -> None:
        self.rec_status_lbl.setText("Recording: Idle")
        if not isinstance(res, dict) or not res.get("ok"):
            err = res.get("error", "Unknown error") if isinstance(res, dict) else str(res)
            self.mic_test_result_lbl.setText(f"Microphone test FAILED: {err}")
            self.set_last_error(str(err))
            return
        pct = max(0, min(100, int(round(float(res.get("rms", 0.0)) * 650))))
        self.level_bar.setValue(pct)
        txt = (
            f"Captured from {res['device']} | AC RMS={res['rms']:.4f}, Peak={res['peak']:.4f} | "
            f"Signal={'Detected' if res['signal'] else 'Very quiet/Silence'} | "
            f"STT ({res['stt_status']}, {res.get('stt_ms', 0.0):.0f}ms): {res['transcript']!r}"
        )
        self.mic_test_result_lbl.setText(txt)
        self.refresh_diagnostics()

    def _test_voice(self) -> None:
        if self._thread is not None:
            return
        self.test_tts_btn.setEnabled(False)
        self._run_bg(
            lambda: {
                "ok": self.voice.tts.speak(
                    "Hello LinuxSujith! I am APEX, ready to assist you with voice and desktop intelligence."
                ),
                "error": self.voice.tts.last_error,
            },
            self._on_test_done,
        )

    def _on_test_done(self, res: object) -> None:
        self.piper_status.setText(self._piper_status_text())
        if isinstance(res, dict) and not res.get("ok") and res.get("error"):
            self.set_last_error(str(res["error"]))
        self.refresh_diagnostics()

    def _run_full_diagnostics(self) -> None:
        if self._thread is not None:
            return
        self.run_diag_btn.setEnabled(False)
        self.diag_summary_lbl.setText("Running full voice pipeline diagnostics...")
        self._run_bg(self.voice.run_full_voice_test, self._on_full_diag_done)

    def _on_full_diag_done(self, res: object) -> None:
        self.refresh_diagnostics()
        if isinstance(res, dict):
            self.mic_test_result_lbl.setText(
                f"Full Voice Test: Mic={res.get('mic_ok')} (RMS={res.get('mic_rms_ac')}), "
                f"STT={res.get('stt_status')}, TTS={res.get('tts_playback_ok')}, Gemini={res.get('gemini_configured')}"
            )
