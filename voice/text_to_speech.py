"""Local feminine text-to-speech via Piper (with Kannada fallback, output selection, and overlap lock)."""

from __future__ import annotations

import io
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path
from typing import Optional

import numpy as np

from app.config import MODELS_DIR
from voice.diagnostics import VoiceDiagnosticsRecorder
from voice.microphone import is_sounddevice_available
from voice.voice_interrupt import VoiceInterruptController

logger = logging.getLogger("apex.voice.tts")

_KANNADA_RE = re.compile(r"[\u0C80-\u0CFF]")

DEFAULT_PIPER_VOICE_NAME = "en_US-amy-medium"
PIPER_VOICE_URLS = {
    "en_US-amy-medium": (
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/amy/medium/en_US-amy-medium.onnx",
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/amy/medium/en_US-amy-medium.onnx.json",
    ),
}


class TextToSpeechEngine:
    """Female local TTS using Piper ONNX voices with output device selection and non-overlapping playback."""

    def __init__(
        self,
        voice_name: str = DEFAULT_PIPER_VOICE_NAME,
        speed: float = 1.0,
        volume: float = 0.9,
        output_device_index: Optional[str | int] = None,
        interrupt_ctrl: Optional[VoiceInterruptController] = None,
        diagnostics: Optional[VoiceDiagnosticsRecorder] = None,
    ) -> None:
        self.voice_name = voice_name
        self.speed = max(0.5, min(2.0, speed))
        self.volume = max(0.0, min(1.0, volume))
        self.output_device_index = output_device_index
        self.interrupt = interrupt_ctrl or VoiceInterruptController()
        self.diagnostics = diagnostics
        self._voice = None
        self._lock = threading.Lock()
        self._speak_lock = threading.Lock()
        self.last_error: str = ""

    def voice_model_paths(self) -> tuple[Path, Path]:
        piper_dir = MODELS_DIR / "piper"
        return piper_dir / f"{self.voice_name}.onnx", piper_dir / f"{self.voice_name}.onnx.json"

    def is_voice_downloaded(self) -> bool:
        onnx_path, json_path = self.voice_model_paths()
        return onnx_path.is_file() and json_path.is_file()

    def ensure_voice_model(self) -> bool:
        """Download the default female Piper voice model if not present locally."""
        onnx_path, json_path = self.voice_model_paths()
        if onnx_path.is_file() and json_path.is_file():
            return True
        urls = PIPER_VOICE_URLS.get(self.voice_name)
        if not urls:
            self.last_error = f"Unknown Piper voice model: {self.voice_name}"
            return False
        import httpx

        onnx_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Downloading Piper female voice model '%s'...", self.voice_name)
        try:
            with httpx.Client(follow_redirects=True, timeout=120.0) as client:
                for url, target in zip(urls, (onnx_path, json_path)):
                    tmp = target.with_suffix(target.suffix + ".part")
                    with client.stream("GET", url) as resp:
                        resp.raise_for_status()
                        with open(tmp, "wb") as fh:
                            for chunk in resp.iter_bytes():
                                fh.write(chunk)
                    tmp.replace(target)
            self.last_error = ""
            return True
        except Exception as exc:
            self.last_error = f"Failed to download Piper voice '{self.voice_name}': {exc}"
            logger.warning(self.last_error)
            return False

    def _load_piper_voice(self):
        with self._lock:
            if self._voice is not None:
                return self._voice
            onnx_path, json_path = self.voice_model_paths()
            if not onnx_path.is_file() and not self.ensure_voice_model():
                return None
            try:
                try:
                    from piper_tts.voice import PiperVoice
                except ImportError:
                    from piper.voice import PiperVoice

                self._voice = PiperVoice.load(str(onnx_path), config_path=str(json_path))
                return self._voice
            except Exception as exc:
                self.last_error = f"Could not load PiperVoice: {exc}"
                logger.warning(self.last_error)
                return None

    def synthesize_pcm(self, text: str) -> tuple[np.ndarray, int]:
        """Synthesize float32 mono PCM and sample_rate for the given text."""
        clean = self._clean_for_speech(text)
        if not clean:
            return np.zeros(0, dtype=np.float32), 22050

        if _KANNADA_RE.search(clean):
            pcm_kn, sr_kn = self._synthesize_espeak(clean, lang="kn+f3")
            if pcm_kn.size > 0:
                return pcm_kn, sr_kn
            return np.zeros(0, dtype=np.float32), 22050

        voice = self._load_piper_voice()
        if voice is not None:
            try:
                try:
                    from piper_tts.config import SynthesisConfig
                except ImportError:
                    from piper.config import SynthesisConfig

                syn_cfg = SynthesisConfig(length_scale=1.0 / max(0.5, self.speed))
                chunks: list[np.ndarray] = []
                sr = int(getattr(voice.config, "sample_rate", 22050))
                for audio_chunk in voice.synthesize(clean, syn_config=syn_cfg):
                    arr = getattr(audio_chunk, "audio_float_array", None)
                    if arr is not None:
                        chunks.append(arr.astype(np.float32))
                    else:
                        raw = getattr(audio_chunk, "audio_int16_bytes", b"")
                        if raw:
                            chunks.append(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0)
                if chunks:
                    pcm = np.concatenate(chunks) * self.volume
                    return np.clip(pcm, -1.0, 1.0), sr
            except Exception as exc:
                self.last_error = f"Piper synthesis error: {exc}"
                logger.warning("Piper synthesis error (%s); falling back to espeak-ng.", exc)

        return self._synthesize_espeak(clean, lang="en+f3")

    def _synthesize_espeak(self, text: str, lang: str = "en+f3") -> tuple[np.ndarray, int]:
        if not shutil.which("espeak-ng"):
            return np.zeros(0, dtype=np.float32), 22050
        wpm = int(round(165 * self.speed))
        proc = subprocess.run(
            ["espeak-ng", "-v", lang, "-s", str(wpm), "--stdout", text],
            capture_output=True,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0 or len(proc.stdout) <= 44:
            return np.zeros(0, dtype=np.float32), 22050
        import io

        with wave.open(io.BytesIO(proc.stdout), "rb") as wf:
            sr = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
            pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
            pcm = np.clip(pcm * self.volume, -1.0, 1.0)
            return pcm, sr

    def play_ready_chime(self) -> bool:
        """Play a crisp 120ms dual-tone cue on wake-word activation without blocking user speech."""
        sr = 22050
        dur1 = int(sr * 0.055)
        dur2 = int(sr * 0.065)
        t1 = np.linspace(0.0, 0.055, dur1, endpoint=False, dtype=np.float32)
        t2 = np.linspace(0.0, 0.065, dur2, endpoint=False, dtype=np.float32)
        env1 = np.sin(np.pi * np.linspace(0.0, 1.0, dur1, dtype=np.float32))
        env2 = np.sin(np.pi * np.linspace(0.0, 1.0, dur2, dtype=np.float32))
        tone1 = 0.22 * self.volume * env1 * np.sin(2.0 * np.pi * 880.0 * t1)
        tone2 = 0.24 * self.volume * env2 * np.sin(2.0 * np.pi * 1318.5 * t2)
        pcm = np.concatenate([tone1, tone2]).astype(np.float32)
        return self.play_pcm(pcm, sr)

    def play_pcm(self, pcm: np.ndarray, sr: int) -> bool:
        """Play synthesized or recorded PCM audio through the selected output device."""
        if pcm.size == 0:
            self.last_error = "Empty audio buffer."
            return False

        with self._speak_lock:
            self.interrupt.mark_speaking(True)
            try:
                if is_sounddevice_available() and (self.output_device_index is None or isinstance(self.output_device_index, int)):
                    try:
                        import sounddevice as sd

                        return self._play_sounddevice(sd, pcm, sr)
                    except Exception:
                        pass
                return self._play_platform_fallback(pcm, sr)
            finally:
                self.interrupt.mark_speaking(False)

    def speak(self, text: str) -> bool:
        """Speak text aloud without overlapping previous speech; returns False if interrupted or playback failed."""
        clean = self._clean_for_speech(text)
        if not clean:
            return True

        self.last_error = ""
        if self.diagnostics:
            self.diagnostics.record("TTS_STARTED", f"chars={len(clean)}")

        with self._speak_lock:
            if _KANNADA_RE.search(clean) and not shutil.which("espeak-ng"):
                if shutil.which("spd-say"):
                    ok = self._speak_spd_say(clean, lang="kn")
                    if ok and self.diagnostics:
                        self.diagnostics.record("TTS_PLAYBACK_COMPLETED", "backend=spd-say-kn")
                    return ok
                self.last_error = "Kannada speech requires espeak-ng or spd-say."
                if self.diagnostics:
                    self.diagnostics.record("TTS_FAILED", self.last_error, level="ERROR")
                return False

            pcm, sr = self.synthesize_pcm(text)
            if pcm.size == 0:
                if sys.platform == "darwin" and shutil.which("say"):
                    ok = self._speak_macos_say(clean)
                    if ok and self.diagnostics:
                        self.diagnostics.record("TTS_PLAYBACK_COMPLETED", "backend=macos-say")
                    return ok
                if sys.platform == "win32":
                    ok = self._speak_windows_sapi(clean)
                    if ok and self.diagnostics:
                        self.diagnostics.record("TTS_PLAYBACK_COMPLETED", "backend=windows-sapi")
                    return ok
                if shutil.which("spd-say"):
                    ok = self._speak_spd_say(clean, lang="en")
                    if ok and self.diagnostics:
                        self.diagnostics.record("TTS_PLAYBACK_COMPLETED", "backend=spd-say-en")
                    return ok
                self.last_error = self.last_error or "TTS model produced empty audio."
                if self.diagnostics:
                    self.diagnostics.record("TTS_FAILED", self.last_error, level="ERROR")
                return False

            self.interrupt.mark_speaking(True)
            try:
                if is_sounddevice_available() and (self.output_device_index is None or isinstance(self.output_device_index, int)):
                    try:
                        import sounddevice as sd

                        ok = self._play_sounddevice(sd, pcm, sr)
                    except Exception:
                        ok = self._play_platform_fallback(pcm, sr)
                else:
                    ok = self._play_platform_fallback(pcm, sr)
            finally:
                self.interrupt.mark_speaking(False)

            if ok:
                if self.diagnostics:
                    self.diagnostics.record("TTS_PLAYBACK_COMPLETED", f"sr={sr} samples={pcm.size}")
            else:
                if not self.interrupt.should_stop():
                    self.last_error = self.last_error or "Audio output playback failed."
                    if self.diagnostics:
                        self.diagnostics.record("TTS_FAILED", self.last_error, level="ERROR")
            return ok

    def _speak_spd_say(self, text: str, lang: str = "kn") -> bool:
        if not shutil.which("spd-say"):
            self.last_error = "spd-say is not installed."
            return False
        self.interrupt.mark_speaking(True)
        proc = subprocess.Popen(
            ["spd-say", "-w", "-l", lang, "-t", "female1", text],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            while proc.poll() is None:
                if self.interrupt.should_stop():
                    proc.terminate()
                    return False
                self.interrupt._stop_event.wait(0.05)
            ok = proc.returncode == 0
            if not ok:
                self.last_error = f"spd-say exited with code {proc.returncode}"
            return ok
        finally:
            self.interrupt.mark_speaking(False)

    def _play_sounddevice(self, sd, pcm: np.ndarray, sr: int) -> bool:
        sd_dev = self.output_device_index if isinstance(self.output_device_index, int) else None
        chunk_frames = max(256, int(sr * 0.05))
        with sd.OutputStream(samplerate=sr, channels=1, dtype="float32", device=sd_dev) as out:
            for start in range(0, len(pcm), chunk_frames):
                if self.interrupt.should_stop():
                    return False
                chunk = pcm[start : start + chunk_frames]
                out.write(chunk.reshape(-1, 1))
        return True

    def _play_platform_fallback(self, pcm: np.ndarray, sr: int) -> bool:
        """Cross-platform audio playback fallback (winsound on Windows, afplay on macOS, pw-play/aplay on Linux)."""
        if sys.platform == "win32":
            try:
                import winsound  # type: ignore

                buf = io.BytesIO()
                int16_pcm = (np.clip(pcm, -1.0, 1.0) * 32767.0).astype(np.int16)
                with wave.open(buf, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sr)
                    wf.writeframes(int16_pcm.tobytes())
                winsound.PlaySound(buf.getvalue(), winsound.SND_MEMORY)
                return True
            except Exception as exc:
                self.last_error = f"Windows winsound playback error: {exc}"
                return False
        if sys.platform == "darwin" and shutil.which("afplay"):
            tmp_path: str | None = None
            try:
                int16_pcm = (np.clip(pcm, -1.0, 1.0) * 32767.0).astype(np.int16)
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                    tmp_path = tf.name
                with wave.open(tmp_path, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sr)
                    wf.writeframes(int16_pcm.tobytes())
                proc = subprocess.Popen(["afplay", tmp_path], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                while proc.poll() is None:
                    if self.interrupt.should_stop():
                        proc.terminate()
                        return False
                    self.interrupt._stop_event.wait(0.05)
                return proc.returncode == 0
            except Exception as exc:
                self.last_error = f"macOS afplay error: {exc}"
                return False
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
        return self._play_aplay(pcm, sr)

    def _speak_macos_say(self, text: str) -> bool:
        if not shutil.which("say"):
            self.last_error = "macOS say utility not found."
            return False
        wpm = max(90, min(360, int(round(175 * self.speed))))
        self.interrupt.mark_speaking(True)
        proc = subprocess.Popen(
            ["say", "-r", str(wpm), text],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            while proc.poll() is None:
                if self.interrupt.should_stop():
                    proc.terminate()
                    return False
                self.interrupt._stop_event.wait(0.05)
            ok = proc.returncode == 0
            if not ok:
                err = proc.stderr.read().decode("utf-8", errors="ignore").strip() if proc.stderr else ""
                self.last_error = err or f"macOS say exited with code {proc.returncode}"
            return ok
        finally:
            self.interrupt.mark_speaking(False)

    def _speak_windows_sapi(self, text: str) -> bool:
        rate = max(-10, min(10, int(round((self.speed - 1.0) * 6))))
        vol = max(0, min(100, int(round(self.volume * 100))))
        safe_txt = text.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female) } catch {}; "
            f"$s.Rate = {rate}; $s.Volume = {vol}; $s.Speak('{safe_txt}')"
        )
        self.interrupt.mark_speaking(True)
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", ps],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            while proc.poll() is None:
                if self.interrupt.should_stop():
                    proc.terminate()
                    return False
                self.interrupt._stop_event.wait(0.05)
            ok = proc.returncode == 0
            if not ok:
                err = proc.stderr.read().decode("utf-8", errors="ignore").strip() if proc.stderr else ""
                self.last_error = err or f"Windows SAPI exited with code {proc.returncode}"
            return ok
        finally:
            self.interrupt.mark_speaking(False)

    def _play_aplay(self, pcm: np.ndarray, sr: int) -> bool:
        if shutil.which("pw-play"):
            cmd = ["pw-play", "--rate", str(sr), "--channels", "1", "--format", "s16"]
            if isinstance(self.output_device_index, str) and self.output_device_index.startswith("pw:"):
                cmd.extend(["--target", self.output_device_index.split(":", 1)[1]])
            cmd.append("-")
        elif shutil.which("aplay"):
            cmd = ["aplay", "-q", "-f", "S16_LE", "-r", str(sr), "-c", "1", "-t", "raw"]
        else:
            self.last_error = "No audio playback command (pw-play / aplay) available."
            return False
        int16_bytes = (np.clip(pcm, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            step = max(512, sr * 2 // 10)
            for start in range(0, len(int16_bytes), step):
                if self.interrupt.should_stop():
                    proc.terminate()
                    return False
                assert proc.stdin is not None
                proc.stdin.write(int16_bytes[start : start + step])
                proc.stdin.flush()
            if proc.stdin:
                proc.stdin.close()
            rc = proc.wait(timeout=15)
            if rc != 0:
                err_txt = proc.stderr.read().decode("utf-8", errors="ignore").strip() if proc.stderr else ""
                self.last_error = err_txt or f"Playback exited with code {rc}"
                return False
            return True
        except Exception as exc:
            self.last_error = f"Playback error: {exc}"
            proc.kill()
            return False

    def stop(self) -> None:
        self.interrupt.request_interrupt()

    def unload(self) -> None:
        with self._lock:
            self._voice = None

    @staticmethod
    def _clean_for_speech(text: str) -> str:
        cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        cleaned = re.sub(r"[`*_#>]+", "", cleaned)
        return " ".join(cleaned.split())
