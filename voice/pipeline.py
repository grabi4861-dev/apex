"""Single-stream two-way voice pipeline: Mic (DC-filtered) -> Silero VAD -> Whisper -> Gemini/Tools -> Piper TTS."""

from __future__ import annotations

import logging
import queue
import re
import subprocess
import threading
import time
from typing import Callable, Optional

import numpy as np

from core.conversation import ConversationService
from voice.commands import (
    parse_confirmation_reply,
    parse_voice_lifecycle_command,
    strip_wake_prefix,
)
from voice.diagnostics import VoiceDiagnosticsRecorder
from voice.microphone import (
    DEFAULT_BLOCK_SIZE,
    DEFAULT_SAMPLE_RATE,
    HARDWARE_WARMUP_BLOCKS,
    MicrophoneStream,
    StreamingDCBlocker,
    build_cli_record_cmd,
    compute_rms,
    get_pipewire_input_status,
    is_sounddevice_available,
    normalize_for_asr,
    remove_dc_and_highpass,
    resample_to_mono_16k,
)
from voice.speech_to_text import SpeechToTextEngine
from voice.text_to_speech import TextToSpeechEngine
from voice.voice_interrupt import VoiceInterruptController
from voice.wakeword import WakeWordDetector

logger = logging.getLogger("apex.voice.pipeline")


CANONICAL_STAGE_MAP: dict[str, str] = {
    "SLEEPING": "READY",
    "STOPPED": "STOPPED",
    "READY": "READY",
    "LISTENING_WAKE": "LISTENING",
    "LISTENING": "LISTENING",
    "SPEECH_DETECTED": "SPEECH DETECTED",
    "SPEECH DETECTED": "SPEECH DETECTED",
    "TRANSCRIBING": "TRANSCRIBING",
    "UNDERSTANDING": "UNDERSTANDING",
    "PLANNING": "UNDERSTANDING",
    "THINKING": "UNDERSTANDING",
    "ACTIVATED": "UNDERSTANDING",
    "EXECUTING": "EXECUTING",
    "EXECUTING_ACTION": "EXECUTING",
    "VERIFYING": "VERIFYING",
    "SPEAKING": "RESPONDING",
    "RESPONDING": "RESPONDING",
    "MUTED": "MUTED",
    "PERMISSION_REQUIRED": "PERMISSION REQUIRED",
    "MIC_DISCONNECTED": "MIC DISCONNECTED",
    "AUDIO_UNAVAILABLE": "AUDIO UNAVAILABLE",
}


def format_voice_stage(state: str) -> str:
    """Map internal voice pipeline state to the 8 canonical display stages."""
    return CANONICAL_STAGE_MAP.get(state, state)


class VoiceAssistantService:
    """Coordinates single-stream wake-word listening, speech recognition, Gemini actions, and spoken replies."""

    def __init__(
        self,
        conversation_service: ConversationService,
        mic: Optional[MicrophoneStream] = None,
        wakeword: Optional[WakeWordDetector] = None,
        stt: Optional[SpeechToTextEngine] = None,
        tts: Optional[TextToSpeechEngine] = None,
        diagnostics: Optional[VoiceDiagnosticsRecorder] = None,
    ) -> None:
        self.diagnostics = diagnostics or VoiceDiagnosticsRecorder()
        self.conversation_service = conversation_service
        self.interrupt = VoiceInterruptController()
        self.mic = mic or MicrophoneStream()
        self.wakeword = wakeword or WakeWordDetector()
        self.stt = stt or SpeechToTextEngine(model_size="tiny", compute_type="int8", cpu_threads=0)
        self.tts = tts or TextToSpeechEngine(interrupt_ctrl=self.interrupt, diagnostics=self.diagnostics)
        if self.tts.diagnostics is None:
            self.tts.diagnostics = self.diagnostics
        if hasattr(self.conversation_service, "set_news_tts"):
            self.conversation_service.set_news_tts(self.tts)

        self._thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._work_queue: queue.Queue[Optional[tuple[str, np.ndarray, bool, float]]] = queue.Queue(maxsize=8)
        self._stream_start_lock = threading.Lock()
        self._stop_flag = threading.Event()
        self._flush_queue_requested = threading.Event()
        self._state = "SLEEPING"
        self.active_conversation_id: Optional[int] = None
        self.language_preference: Optional[str] = None  # None = auto (English/Kannada)
        self.listen_timeout: float = 12.0
        self.wake_word_required: bool = True
        self.use_chime_on_wake: bool = True
        self.last_transcript: str = ""

        # Wake & conversation state
        self._pending_confirmation: Optional[str] = None  # "shutdown" | "restart"
        self._active_window_until: float = 0.0
        self._last_wake_ts: float = 0.0
        self._ignore_audio_until: float = 0.0
        self._recent_tts_phrases: list[tuple[float, set[str]]] = []

        # Speech burst accumulator on the single stream
        self._speech_frames: list[np.ndarray] = []
        self._pre_roll: list[np.ndarray] = []
        self._silence_count: int = 0
        self._speech_active: bool = False
        self._speech_started_ts: float = 0.0
        self._in_command_mode: bool = False
        self._command_wait_started_ts: float = 0.0
        self._probe_sent: bool = False
        self._probe_matched: bool = False
        self._suppress_until_silence: bool = False
        self._suppress_silence_count: int = 0

        self.on_state_changed: Optional[Callable[[str], None]] = None
        self.on_level: Optional[Callable[[float], None]] = None
        self.on_transcript: Optional[Callable[[str], None]] = None
        self.on_turn_completed: Optional[Callable[[int, str, str], None]] = None
        self.on_lifecycle_action: Optional[Callable[[str], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None

    @property
    def state(self) -> str:
        return self._state

    @property
    def display_state(self) -> str:
        return format_voice_stage(self._state)

    def _set_state(self, state: str) -> None:
        self._state = state
        self.diagnostics.last_stage = state
        if self.on_state_changed:
            try:
                self.on_state_changed(state)
            except Exception:
                pass

    def _report_error(self, msg: str) -> None:
        self.diagnostics.record("VOICE_ERROR", msg, level="ERROR")
        if self.on_error:
            try:
                self.on_error(msg)
            except Exception:
                pass

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start_wake_loop(self) -> bool:
        """Start single-stream background wake-word monitoring (requires microphone permission)."""
        with self._stream_start_lock:
            if not self.mic.permission_granted:
                self._set_state("PERMISSION_REQUIRED")
                return False
            if self.is_running():
                if self.mic.muted:
                    self.mic.set_muted(False)
                return True

            dev = self.mic.ensure_valid_device()
            if dev is None:
                self._report_error(self.mic.last_error or "No valid microphone device found.")
                self._set_state("AUDIO_UNAVAILABLE")
                return False

            self.diagnostics.record("AUDIO_DEVICE_SELECTED", f"{dev.name} ({dev.index})")
            pw_st = get_pipewire_input_status()
            if pw_st.get("available"):
                if pw_st.get("muted"):
                    self._report_error("OS microphone input is muted in PipeWire (unmute in Voice Settings or system audio).")
                elif isinstance(pw_st.get("volume"), (int, float)) and float(pw_st["volume"]) < 0.05:
                    self._report_error("OS microphone input volume is near 0% in PipeWire (raise input gain in Voice Settings).")
            self._stop_flag.clear()
            while not self._work_queue.empty():
                try:
                    self._work_queue.get_nowait()
                except queue.Empty:
                    break

            # Pre-load Whisper STT in background so the very first spoken command has zero cold-start lag
            if not self.stt.is_loaded():
                threading.Thread(target=self._preload_stt, name="ApexSttPreload", daemon=True).start()

            self._worker_thread = threading.Thread(target=self._worker_loop, name="ApexVoiceWorker", daemon=True)
            self._worker_thread.start()
            self._thread = threading.Thread(target=self._run_loop, name="ApexVoiceLoop", daemon=True)
            self._thread.start()
            return True

    def _preload_stt(self) -> None:
        try:
            self.stt.load()
        except Exception as exc:
            logger.debug("Background STT preload deferred: %s", exc)
        try:
            from desktop.apps import discover_applications

            discover_applications()
        except Exception:
            pass
        try:
            if self.conversation_service.provider.is_configured() and hasattr(self.conversation_service.provider, "_get_client"):
                self.conversation_service.provider._get_client()
        except Exception:
            pass

    def stop_wake_loop(self) -> None:
        self._stop_flag.set()
        self.interrupt.request_interrupt()
        try:
            self._work_queue.put_nowait(None)
        except queue.Full:
            pass
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=2.0)
            self._worker_thread = None
        self.mic.close()
        self._reset_buffers()
        self._in_command_mode = False
        self._set_state("STOPPED")

    def restart_wake_stream(self) -> None:
        if self.is_running():
            self.stop_wake_loop()
            self.start_wake_loop()

    def _reset_buffers(self) -> None:
        self._speech_frames.clear()
        self._pre_roll.clear()
        self._silence_count = 0
        self._speech_active = False
        self._probe_sent = False
        self._probe_matched = False

    def _record_spoken_text(self, text: str) -> None:
        now = time.monotonic()
        words = {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 2}
        self._recent_tts_phrases = [(ts, ws) for ts, ws in self._recent_tts_phrases if (now - ts) < 6.0]
        if words:
            self._recent_tts_phrases.append((now, words))

    def _is_self_echo(self, transcript: str) -> bool:
        now = time.monotonic()
        words = {w for w in re.findall(r"[a-z0-9]+", transcript.lower()) if len(w) >= 2}
        if not words or "apex" in words:
            return False
        for ts, tts_words in self._recent_tts_phrases:
            if (now - ts) > 4.5 or not tts_words:
                continue
            overlap = len(words & tts_words) / float(len(words))
            if overlap >= 0.65 and len(words) >= 2:
                return True
        return False

    def _speak_with_echo_guard(self, text: str) -> bool:
        if not text:
            return True
        self._set_state("SPEAKING")
        self._record_spoken_text(text)
        ok = self.tts.speak(text)
        if not ok and self.tts.last_error and not self.tts.interrupt.should_stop():
            self._report_error(f"TTS failed: {self.tts.last_error}")
        self._ignore_audio_until = time.monotonic() + 0.45
        self._flush_queue_requested.set()
        self._reset_buffers()
        self.wakeword.reset()
        return ok

    def speak_startup_greeting(
        self,
        text: str,
        *,
        quiet_mode: bool = False,
        voice_output_enabled: bool = True,
    ) -> dict[str, object]:
        """Speak the launch greeting once if voice output is enabled and quiet mode is off."""
        if quiet_mode or not voice_output_enabled or self.tts.volume <= 0.0:
            return {"ok": True, "spoken": False, "skipped": "quiet_or_muted"}
        clean = (text or "").strip()
        if not clean:
            return {"ok": True, "spoken": False, "skipped": "empty"}
        prev_state = self._state
        self._record_spoken_text(clean)
        ok = self.tts.speak(clean)
        self._ignore_audio_until = time.monotonic() + 0.45
        self._flush_queue_requested.set()
        self._reset_buffers()
        self.wakeword.reset()
        if self._state == "SPEAKING":
            self._set_state(prev_state)
        if not ok:
            err = self.tts.last_error or "Audio output is unavailable for startup greeting."
            self.diagnostics.record("STARTUP_GREETING_TTS_UNAVAILABLE", err, level="WARNING")
            return {"ok": False, "spoken": False, "error": err}
        self.diagnostics.record("STARTUP_GREETING_SPOKEN", clean[:80])
        return {"ok": True, "spoken": True}

    def _cue_wake_ready(self) -> None:
        """Play a non-intrusive ready chime (<150ms) so wake-only never talks over a follow-up command."""
        if self.use_chime_on_wake and self.tts.play_ready_chime():
            self._ignore_audio_until = time.monotonic() + 0.16
            self._flush_queue_requested.set()
            self._reset_buffers()
            self.wakeword.reset()
            return
        self._speak_with_echo_guard("Yes?")

    def process_push_to_talk_once(self) -> tuple[str, str]:
        """Single synchronous voice turn (for PTT button in cockpit)."""
        if not self.mic.permission_granted:
            return "", "Microphone permission has not been granted."
        if self.mic.muted:
            return "", "Microphone is currently muted."

        was_running = self.is_running()
        if was_running:
            self.stop_wake_loop()

        try:
            self.interrupt.request_interrupt()
            self._set_state("LISTENING")
            audio = self.mic.record_utterance(
                max_seconds=self.listen_timeout,
                silence_seconds=1.1,
                on_level=self.on_level,
                cancel_check=lambda: self._stop_flag.is_set(),
            )
            if audio.size == 0:
                self._set_state("SLEEPING")
                return "", ""
            return self._handle_audio_command(audio)
        finally:
            if was_running:
                self.start_wake_loop()

    def handle_transcript(
        self,
        transcript: str,
        speak_response: bool = True,
        *,
        stt_ms: float = 0.0,
        capture_ms: float = 0.0,
    ) -> tuple[str, str]:
        """Route a transcribed utterance through pending confirmation, lifecycle commands, fast local router, or APEX Brain."""
        t_turn0 = time.perf_counter()
        clean = transcript.strip()
        if not clean:
            return "", ""

        self.last_transcript = clean
        self.diagnostics.last_transcript = clean
        if self.on_transcript:
            try:
                self.on_transcript(clean)
            except Exception:
                pass

        if self._is_self_echo(clean):
            self.diagnostics.record("ECHO_SUPPRESSED", f"Discarded self-TTS echo: {clean!r}")
            self._set_state("LISTENING" if (self.is_running() and self._in_command_mode) else ("LISTENING_WAKE" if self.is_running() else "SLEEPING"))
            return clean, ""

        # 1. Pending shutdown/restart confirmation check
        if self._pending_confirmation is not None:
            decision = parse_confirmation_reply(clean)
            pending = self._pending_confirmation
            self._pending_confirmation = None
            if decision is True:
                if pending == "shutdown":
                    msg = "Shutting down APEX completely. Goodbye."
                    if speak_response:
                        self._speak_with_echo_guard(msg)
                    if self.on_lifecycle_action:
                        self.on_lifecycle_action("shutdown_confirmed")
                    return clean, msg
                if pending == "restart":
                    msg = "Restarting APEX now. Back in a moment."
                    if speak_response:
                        self._speak_with_echo_guard(msg)
                    if self.on_lifecycle_action:
                        self.on_lifecycle_action("restart_confirmed")
                    return clean, msg
            elif decision is False:
                msg = f"{pending.capitalize()} cancelled. I'm still here."
                if speak_response:
                    self._speak_with_echo_guard(msg)
                self._active_window_until = time.monotonic() + 12.0
                return clean, msg

        # 2. Local lifecycle command routing (fast, works offline, zero Gemini cost)
        t_int0 = time.perf_counter()
        lifecycle_cmd = parse_voice_lifecycle_command(clean)
        if lifecycle_cmd is not None:
            intent_ms = round((time.perf_counter() - t_int0) * 1000.0, 2)
            self.diagnostics.record("ACTION_SELECTED", f"lifecycle:{lifecycle_cmd.action}")
            if lifecycle_cmd.requires_confirmation:
                self._pending_confirmation = (
                    "shutdown" if lifecycle_cmd.action == "shutdown_request" else "restart"
                )
            elif lifecycle_cmd.action in ("wake_only", "wake_up", "open_dashboard", "start_listening"):
                self._active_window_until = time.monotonic() + max(4.0, self.listen_timeout)
                self._in_command_mode = True
                self._command_wait_started_ts = time.monotonic()
            elif lifecycle_cmd.action in ("close_window", "stop_listening"):
                self._active_window_until = 0.0
                self._in_command_mode = False

            if lifecycle_cmd.action == "stop_listening":
                self.mic.set_muted(True)

            if self.on_lifecycle_action:
                self.on_lifecycle_action(lifecycle_cmd.action)
            self.diagnostics.record("ACTION_EXECUTED", f"lifecycle:{lifecycle_cmd.action}")
            self.diagnostics.record("ACTION_VERIFIED", f"lifecycle:{lifecycle_cmd.action}")

            t_tts0 = time.perf_counter()
            if speak_response:
                if lifecycle_cmd.action == "wake_only":
                    self._cue_wake_ready()
                else:
                    self._speak_with_echo_guard(lifecycle_cmd.response_text)
            tts_ms = round((time.perf_counter() - t_tts0) * 1000.0, 2) if speak_response else 0.0
            self.diagnostics.record_timings({
                "capture_ms": capture_ms,
                "stt_ms": stt_ms,
                "intent_ms": intent_ms,
                "tts_ms": tts_ms,
                "total_ms": round((time.perf_counter() - t_turn0) * 1000.0, 2),
            })

            if lifecycle_cmd.action == "stop_listening":
                self._set_state("MUTED")
            elif self._in_command_mode and self.is_running():
                self._set_state("LISTENING")
            else:
                self._set_state("LISTENING_WAKE" if self.is_running() else "SLEEPING")
            return clean, lifecycle_cmd.response_text

        # 3. Strip leading wake word ("APEX, open Chrome" -> "open Chrome") and route local-first or via APEX Brain
        _had_wake, query = strip_wake_prefix(clean)
        final_query = query or clean

        # Fast local control while NewsSpeechReader is active (pause/resume/next/stop)
        reader = getattr(self.conversation_service, "news_reader", None)
        if reader is not None and reader.state in ("READING", "PAUSED"):
            q_low = final_query.strip().lower()
            if q_low in ("pause", "pause news", "pause reading"):
                res = reader.pause()
                return clean, "Paused news reading." if res.get("ok") else str(res.get("message", ""))
            if q_low in ("resume", "continue", "resume news", "resume reading"):
                res = reader.resume()
                return clean, "Resuming news reading." if res.get("ok") else str(res.get("message", ""))
            if q_low in ("next", "next news", "next story", "skip", "skip story"):
                reader.next_story()
                return clean, "Skipping to the next news story."
            if q_low in ("stop reading", "stop news"):
                reader.stop()
                return clean, "Stopped news reading."
            if q_low in ("explain this story", "explain this news", "explain this"):
                cur = reader.current_story()
                if cur is not None:
                    self.conversation_service.news_session.update([cur])
                    reader.pause()

        self._set_state("THINKING")
        self.diagnostics.record("GEMINI_REQUEST_STARTED", f"query={final_query[:100]}")

        def _on_brain_stage(st: str) -> None:
            if st in ("UNDERSTANDING", "PLANNING"):
                self._set_state(st)
            elif st == "EXECUTING":
                self._set_state("EXECUTING_ACTION")
            elif st == "VERIFYING":
                self._set_state("VERIFYING")

        t_exec_wall0 = time.perf_counter()
        conv, _u, _a, reply = self.conversation_service.send_message(
            user_text=final_query,
            conversation_id=self.active_conversation_id,
            is_voice=True,
            voice_transcript=clean,
            on_stage=_on_brain_stage,
        )
        route_wall_ms = round((time.perf_counter() - t_exec_wall0) * 1000.0, 2)
        self.active_conversation_id = conv.id
        self.diagnostics.record(
            "GEMINI_RESPONSE_RECEIVED",
            f"mode={reply.mode} provider={reply.provider_name} tools={len(reply.tool_events)} wall_ms={route_wall_ms} error={reply.error or 'none'}",
            level="ERROR" if reply.error else "INFO",
        )

        if reply.tool_events:
            self._set_state("EXECUTING_ACTION")
            for ev in reply.tool_events:
                self.diagnostics.record("ACTION_SELECTED", ev.tool_name)
                self.diagnostics.record("ACTION_EXECUTED", f"{ev.tool_name} success={ev.success}")
                self.diagnostics.record(
                    "ACTION_VERIFIED",
                    f"{ev.tool_name} ok={ev.success}" + (f" err={ev.error}" if ev.error else ""),
                    level="WARNING" if not ev.success else "INFO",
                )
            self._set_state("VERIFYING")

        if reply.error:
            self._report_error(reply.error)

        self._active_window_until = time.monotonic() + 15.0
        self._in_command_mode = True
        self._command_wait_started_ts = time.monotonic()

        if self.on_turn_completed:
            self.on_turn_completed(conv.id, clean, reply.text)

        t_tts0 = time.perf_counter()
        if speak_response:
            self._speak_with_echo_guard(reply.text)
        tts_ms = round((time.perf_counter() - t_tts0) * 1000.0, 2) if speak_response else 0.0

        timings = {
            "capture_ms": capture_ms,
            "stt_ms": stt_ms,
            "intent_ms": float(reply.timings.get("intent_ms", 0.0)),
            "gemini_ms": 0.0 if reply.execution_path == "local_fast" else float(reply.timings.get("execute_ms", route_wall_ms)),
            "execute_ms": float(reply.timings.get("execute_ms", route_wall_ms)),
            "verify_ms": float(reply.timings.get("verify_ms", 0.0)),
            "tts_ms": tts_ms,
            "total_ms": round((time.perf_counter() - t_turn0) * 1000.0, 2),
        }
        self.diagnostics.record_timings(timings)
        self._set_state("LISTENING" if (self.is_running() and self._in_command_mode) else ("LISTENING_WAKE" if self.is_running() else "SLEEPING"))
        return clean, reply.text

    def _handle_audio_command(self, audio: np.ndarray, capture_ms: float = 0.0) -> tuple[str, str]:
        self._set_state("TRANSCRIBING")
        stt_res = self.stt.transcribe(
            audio,
            sample_rate=DEFAULT_SAMPLE_RATE,
            language=self.language_preference,
        )
        if stt_res.status == "error":
            self._report_error(stt_res.error or "Speech recognition failed.")
            self._set_state("LISTENING_WAKE" if self.is_running() else "SLEEPING")
            return "", stt_res.error
        transcript = stt_res.text.strip()
        if not transcript:
            self.diagnostics.record("SPEECH_UNRECOGNIZED", f"status={stt_res.status} dur={stt_res.duration_sec:.2f}s stt_ms={stt_res.latency_ms}")
            self._set_state("LISTENING" if (self.is_running() and self._in_command_mode) else ("LISTENING_WAKE" if self.is_running() else "SLEEPING"))
            return "", ""
        self.diagnostics.record("SPEECH_TRANSCRIBED", f"lang={stt_res.language} stt_ms={stt_res.latency_ms} text={transcript[:120]}")
        return self.handle_transcript(transcript, speak_response=True, stt_ms=stt_res.latency_ms, capture_ms=capture_ms)

    def _run_loop(self) -> None:
        mode = self.wakeword.initialize()
        self.diagnostics.record("WAKEWORD_ENGINE_STARTED", f"mode={mode} threshold={self.wakeword.threshold:.2f}")
        self._set_state("LISTENING_WAKE")

        use_sd = is_sounddevice_available() and (
            self.mic.device_index is None or isinstance(self.mic.device_index, int)
        )

        backoff_sec = 0.5
        while not self._stop_flag.is_set():
            if self.mic.muted or not self.mic.permission_granted:
                self._set_state("MUTED" if self.mic.muted else "PERMISSION_REQUIRED")
                self._stop_flag.wait(0.25)
                continue

            stream_failed = False
            try:
                if use_sd:
                    stream_failed = self._stream_loop_sounddevice(mode)
                else:
                    stream_failed = self._stream_loop_cli(mode)
            except Exception as exc:
                self._report_error(f"Microphone stream error: {exc}")
                stream_failed = True

            if self._stop_flag.is_set():
                break

            if stream_failed:
                self._set_state("MIC_DISCONNECTED")
                self._stop_flag.wait(backoff_sec)
                backoff_sec = min(5.0, backoff_sec * 1.8)
                # Attempt clean audio-device recovery before next stream open
                try:
                    self.mic.ensure_valid_device()
                except Exception:
                    pass
            else:
                backoff_sec = 0.5

    def _stream_loop_sounddevice(self, mode: str) -> bool:
        import sounddevice as sd

        sd_dev = self.mic.device_index if isinstance(self.mic.device_index, int) else None
        self._reset_buffers()
        self._in_command_mode = False
        dc_blocker = StreamingDCBlocker()
        warmup = 0

        with self.mic._capture_lock:
            dev_info = sd.query_devices(sd_dev, "input")
            dev_rate = int(round(float(dev_info.get("default_samplerate", DEFAULT_SAMPLE_RATE))))
            try:
                stream_rate = DEFAULT_SAMPLE_RATE
                sd.check_input_settings(device=sd_dev, samplerate=stream_rate, channels=1, dtype="float32")
            except Exception:
                stream_rate = dev_rate if dev_rate > 0 else DEFAULT_SAMPLE_RATE
            block_sz = max(256, int(round(DEFAULT_BLOCK_SIZE * (stream_rate / float(DEFAULT_SAMPLE_RATE)))))
            with sd.InputStream(
                samplerate=stream_rate,
                blocksize=block_sz,
                channels=1,
                dtype="float32",
                device=sd_dev,
            ) as stream:
                self.mic.active_backend = "sounddevice"
                self.diagnostics.record("MICROPHONE_INITIALIZED", f"backend=sounddevice dev={sd_dev} rate={stream_rate}")
                while not self._stop_flag.is_set() and not self.mic.muted and self.mic.permission_granted:
                    if self._flush_queue_requested.is_set():
                        self._flush_queue_requested.clear()
                        dc_blocker.reset()
                    data, _ = stream.read(block_sz)
                    if time.monotonic() < self._ignore_audio_until or self.tts.interrupt.is_speaking():
                        continue
                    mono = resample_to_mono_16k(data, stream_rate, DEFAULT_SAMPLE_RATE)
                    clean = dc_blocker.process(mono)
                    warmup += 1
                    if warmup <= HARDWARE_WARMUP_BLOCKS:
                        continue
                    self._process_stream_frame(mode, clean)
        return False

    def _stream_loop_cli(self, mode: str) -> bool:
        import queue

        cmd = build_cli_record_cmd(sample_rate=DEFAULT_SAMPLE_RATE, device_index=self.mic.device_index)
        if not cmd:
            self._report_error("No audio capture backend (sounddevice / pw-record / arecord) available.")
            self._set_state("AUDIO_UNAVAILABLE")
            return True

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        chunk_bytes = DEFAULT_BLOCK_SIZE * 2
        self._reset_buffers()
        self._in_command_mode = False
        dc_blocker = StreamingDCBlocker()
        frame_q: queue.Queue[Optional[bytes]] = queue.Queue(maxsize=120)

        def _reader() -> None:
            buf = bytearray()
            try:
                assert proc.stdout is not None
                while not self._stop_flag.is_set():
                    chunk = proc.stdout.read(chunk_bytes - len(buf))
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) < chunk_bytes:
                        continue
                    raw = bytes(buf[:chunk_bytes])
                    del buf[:chunk_bytes]
                    try:
                        frame_q.put_nowait(raw)
                    except queue.Full:
                        # Drop oldest frame if consumer stalled briefly
                        try:
                            frame_q.get_nowait()
                        except queue.Empty:
                            pass
                        frame_q.put_nowait(raw)
            finally:
                try:
                    frame_q.put_nowait(None)
                except queue.Full:
                    pass

        reader_thread = threading.Thread(target=_reader, name="ApexMicReader", daemon=True)
        reader_thread.start()

        warmup = 0
        read_any = False
        self.mic.active_backend = "pipewire" if cmd[0] == "pw-record" else "alsa"
        self.diagnostics.record("MICROPHONE_INITIALIZED", f"cmd={' '.join(cmd)}")
        try:
            while not self._stop_flag.is_set() and not self.mic.muted and self.mic.permission_granted:
                if self._flush_queue_requested.is_set():
                    self._flush_queue_requested.clear()
                    drained = 0
                    while True:
                        try:
                            q_item = frame_q.get_nowait()
                            if q_item is None:
                                return not read_any
                            drained += 1
                        except queue.Empty:
                            break
                    dc_blocker.reset()
                    self._reset_buffers()
                    self.wakeword.reset()
                    if drained:
                        logger.debug("Flushed %d stale echo/TTS audio frames from queue.", drained)
                try:
                    raw = frame_q.get(timeout=0.5)
                except queue.Empty:
                    if proc.poll() is not None:
                        break
                    continue
                if raw is None:
                    err = proc.stderr.read().decode("utf-8", errors="ignore").strip() if proc.stderr else ""
                    if err:
                        self._report_error(f"Audio stream closed: {err}")
                    return not read_any or (proc.poll() not in (None, 0))
                read_any = True
                if time.monotonic() < self._ignore_audio_until or self.tts.interrupt.is_speaking():
                    continue
                pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                clean = dc_blocker.process(pcm)
                warmup += 1
                if warmup <= HARDWARE_WARMUP_BLOCKS:
                    continue
                self._process_stream_frame(mode, clean)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
            reader_thread.join(timeout=1.0)
        return False

    def _process_stream_frame(self, mode: str, clean: np.ndarray) -> None:
        """Process one clean DC-removed 80ms frame on the single persistent microphone stream."""
        # Always drain & discard audio during TTS playback + echo guard to keep pipe buffer empty
        if time.monotonic() < self._ignore_audio_until or self.tts.interrupt.is_speaking():
            return

        rms = compute_rms(clean)
        if self.on_level:
            self.on_level(rms)

        # Check active follow-up window expiry
        if self._in_command_mode and not self._speech_active and time.monotonic() >= self._active_window_until:
            self._in_command_mode = False
            self._reset_buffers()
            self._set_state("LISTENING_WAKE")

        score = self.wakeword.process_frame(clean)
        if mode == "openwakeword_custom" and not self._in_command_mode:
            if score >= self.wakeword.threshold:
                now = time.monotonic()
                if (now - self._last_wake_ts) >= 1.2:
                    self._last_wake_ts = now
                    self.wakeword.reset()
                    self.diagnostics.record("WAKEWORD_DETECTED", "custom_onnx")
                    self._in_command_mode = True
                    self._active_window_until = now + 18.0
                    self._speak_with_echo_guard("I'm here. What can I do for you?")
                    self._set_state("LISTENING")
            return

        is_speech = score >= self.wakeword.threshold if mode == "silero_vad_hybrid" else (rms >= 0.005)

        # If an ongoing monologue (e.g. YouTube video / meeting) failed wake-prefix check, ignore until silence
        if self._suppress_until_silence and not self._in_command_mode:
            if is_speech:
                self._suppress_silence_count = 0
                return
            self._suppress_silence_count += 1
            if self._suppress_silence_count >= 7:
                self._suppress_until_silence = False
                self._suppress_silence_count = 0
                self._set_state("LISTENING_WAKE")
            return

        if not self._speech_active:
            self._pre_roll.append(clean)
            if len(self._pre_roll) > 8:
                self._pre_roll.pop(0)
            if is_speech:
                self._speech_active = True
                self._speech_started_ts = time.monotonic()
                self._speech_frames = list(self._pre_roll)
                self._speech_frames.append(clean)
                self._silence_count = 0
                self._probe_sent = False
                self._probe_matched = False
                self.diagnostics.record("SPEECH_STARTED", f"mode={'cmd' if self._in_command_mode else 'wake'} score={score:.2f} rms={rms:.4f}")
                self._set_state("SPEECH_DETECTED")
            return

        self._speech_frames.append(clean)
        if is_speech:
            self._silence_count = 0
        else:
            self._silence_count += 1

        # Early wake-prefix spotting only on long monologues (>3.3s) so normal 1-3s commands never double-run Whisper
        if (
            not self._in_command_mode
            and self.wake_word_required
            and not self._probe_sent
            and len(self._speech_frames) >= 42
        ):
            self._probe_sent = True
            probe_clip = np.concatenate(self._speech_frames[:25])
            try:
                self._work_queue.put_nowait(("wake_probe", probe_clip, False, 0.0))
            except queue.Full:
                pass

        max_blocks = 125 if self._in_command_mode else 85  # 10s max command vs ~6.8s wake+command burst
        silence_blocks = 5  # 400ms fast end-of-speech detection (saves ~240ms per command)

        if self._silence_count >= silence_blocks or len(self._speech_frames) >= max_blocks:
            snippet = np.concatenate(self._speech_frames)
            capture_ms = round((time.monotonic() - self._speech_started_ts) * 1000.0, 1)
            in_cmd = self._in_command_mode
            self._reset_buffers()
            if snippet.size < DEFAULT_BLOCK_SIZE * 4:
                self._set_state("LISTENING" if in_cmd else "LISTENING_WAKE")
                return

            # Offload STT, intent routing, execution & TTS to worker so mic stream NEVER blocks
            try:
                self._work_queue.put_nowait(("utterance", snippet, in_cmd, capture_ms))
            except queue.Full:
                try:
                    self._work_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._work_queue.put_nowait(("utterance", snippet, in_cmd, capture_ms))
                except queue.Full:
                    pass

    def _worker_loop(self) -> None:
        """Asynchronous STT + command execution + TTS worker decoupled from microphone reader."""
        while not self._stop_flag.is_set():
            try:
                item = self._work_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None or self._stop_flag.is_set():
                break
            kind, snippet, in_cmd, capture_ms = item
            try:
                if kind == "wake_probe":
                    if not self._work_queue.empty():
                        continue
                    probe = self.stt.transcribe_fast_wake_probe(snippet, sample_rate=DEFAULT_SAMPLE_RATE)
                    if probe.text and self.wakeword.matches_transcript(probe.text):
                        self._probe_matched = True
                        self.diagnostics.record("WAKE_PROBE_MATCHED", f"stt_ms={probe.latency_ms} text={probe.text!r}")
                    else:
                        self._suppress_until_silence = True
                        self._suppress_silence_count = 0
                        self._reset_buffers()
                        self.diagnostics.record("WAKE_PROBE_SUPPRESSED", f"Ignored ongoing non-wake speech ({probe.text[:40]!r})")
                        self._set_state("LISTENING_WAKE")
                    continue

                if in_cmd:
                    self._handle_audio_command(snippet, capture_ms=capture_ms)
                    continue

                self._set_state("TRANSCRIBING")
                check = self.stt.transcribe(
                    snippet,
                    sample_rate=DEFAULT_SAMPLE_RATE,
                    language=self.language_preference or "en",
                )
                if check.status == "error":
                    self._report_error(check.error or "Wake STT error")
                    self._set_state("LISTENING_WAKE")
                    continue

                if check.text:
                    # Never silently discard recognized speech — always surface transcript to diagnostics & UI
                    self.last_transcript = check.text
                    self.diagnostics.last_transcript = check.text
                    self.diagnostics.record("WAKE_CANDIDATE", f"stt_ms={check.latency_ms} text={check.text!r}")
                    if self.on_transcript:
                        try:
                            self.on_transcript(check.text)
                        except Exception:
                            pass

                if check.text and (not self.wake_word_required or self.wakeword.matches_transcript(check.text)):
                    now = time.monotonic()
                    if (now - self._last_wake_ts) < 1.0:
                        self._set_state("LISTENING_WAKE")
                        continue
                    self._last_wake_ts = now
                    self.wakeword.reset()
                    self.diagnostics.record("WAKEWORD_DETECTED", f"transcript={check.text!r}")
                    self.diagnostics.record("SPEECH_TRANSCRIBED", f"lang={check.language} stt_ms={check.latency_ms} text={check.text!r}")
                    self._set_state("ACTIVATED")
                    self.handle_transcript(check.text, speak_response=True, stt_ms=check.latency_ms, capture_ms=capture_ms)
                else:
                    if check.text:
                        self.diagnostics.record("WAKE_UNMATCHED", f"Heard {check.text!r} (say 'APEX' to activate)")
                    self._set_state("LISTENING_WAKE")
            except Exception as exc:
                logger.exception("Voice worker error")
                self._report_error(f"Voice worker error: {exc}")
                self._set_state("LISTENING_WAKE" if self.is_running() else "SLEEPING")

    def run_full_voice_test(self) -> dict[str, object]:
        """Run a real non-destructive hardware & pipeline diagnostic check."""
        was_running = self.is_running()
        if was_running:
            self.stop_wake_loop()
        try:
            devs = self.mic.ensure_valid_device()
            mic_res = self.mic.capture_fixed_sample(seconds=1.5)
            stt_status = "ready" if self.stt.is_loaded() else "lazy_unloaded"
            try:
                self.stt.load()
                stt_status = "loaded_ok"
            except Exception as exc:
                stt_status = f"error: {exc}"

            tts_ok = self.tts.is_voice_downloaded()
            tts_speak_ok = self.tts.speak("APEX voice diagnostics verified.")
            gem_ok = self.conversation_service.provider.is_configured()
            return {
                "mic_device": devs.name if devs else "None",
                "mic_ok": mic_res.ok,
                "mic_rms_ac": round(mic_res.rms_ac, 5),
                "mic_peak_ac": round(mic_res.peak_ac, 5),
                "mic_error": mic_res.error,
                "wakeword_mode": self.wakeword.initialize(),
                "stt_status": stt_status,
                "tts_model_present": tts_ok,
                "tts_playback_ok": tts_speak_ok,
                "tts_error": self.tts.last_error,
                "gemini_configured": gem_ok,
                "last_error": self.diagnostics.last_error,
            }
        finally:
            if was_running:
                self.start_wake_loop()
