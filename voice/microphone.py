"""Microphone & audio device manager with DC-pop filtering, gain normalization, and live level metering."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

logger = logging.getLogger("apex.voice.microphone")

DEFAULT_SAMPLE_RATE = 16000
DEFAULT_BLOCK_SIZE = 1280  # 80ms frames at 16kHz (ideal for openWakeWord & Silero VAD)
HARDWARE_WARMUP_BLOCKS = 4  # ~0.32s discard for Realtek ALC3204 stream-open DC pop

_SD_AVAILABLE: Optional[bool] = None


def is_sounddevice_available() -> bool:
    """Return True only if sounddevice AND the native PortAudio library are functional."""
    global _SD_AVAILABLE
    if _SD_AVAILABLE is not None:
        return _SD_AVAILABLE
    try:
        import sounddevice as sd

        sd.query_devices()
        _SD_AVAILABLE = True
    except Exception as exc:
        logger.info("PortAudio/sounddevice unavailable (%s); using PipeWire/ALSA audio backend.", exc)
        _SD_AVAILABLE = False
    return _SD_AVAILABLE


def resample_to_mono_16k(samples: np.ndarray, src_rate: int, dst_rate: int = DEFAULT_SAMPLE_RATE) -> np.ndarray:
    """Downmix multi-channel audio to mono and resample linearly to 16kHz if rates differ."""
    if samples.size == 0:
        return samples.astype(np.float32)
    arr = samples.astype(np.float32, copy=False)
    if arr.ndim > 1:
        arr = np.mean(arr, axis=1)
    if src_rate > 0 and dst_rate > 0 and src_rate != dst_rate and arr.size > 1:
        new_len = max(1, int(round(arr.size * (dst_rate / float(src_rate)))))
        x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
        arr = np.interp(x_new, x_old, arr).astype(np.float32)
    return arr


@dataclass(frozen=True)
class AudioInputDevice:
    index: str | int
    name: str
    channels: int
    default_samplerate: float
    backend: str = "sounddevice"


@dataclass(frozen=True)
class AudioOutputDevice:
    index: str | int
    name: str
    backend: str = "sounddevice"


@dataclass(frozen=True)
class MicrophoneTestResult:
    ok: bool
    device_name: str
    sample_rate: int
    samples_captured: int
    rms_ac: float
    peak_ac: float
    detected_signal: bool
    error: str = ""
    audio: Optional[np.ndarray] = None


class StreamingDCBlocker:
    """Stateful 1st-order high-pass filter across consecutive 80ms chunks (zero boundary clicks)."""

    def __init__(self, alpha: float = 0.985) -> None:
        self.alpha = alpha
        self._prev_x = 0.0
        self._prev_y = 0.0

    def reset(self) -> None:
        self._prev_x = 0.0
        self._prev_y = 0.0

    def process(self, samples: np.ndarray) -> np.ndarray:
        if samples.size == 0:
            return samples
        arr = samples.astype(np.float32, copy=False)
        out = np.empty_like(arr)
        px = self._prev_x
        py = self._prev_y
        a = self.alpha
        for i in range(arr.size):
            x = float(arr[i])
            y = x - px + a * py
            out[i] = y
            px = x
            py = y
        self._prev_x = px
        self._prev_y = py
        return np.clip(out, -1.0, 1.0)


def remove_dc_and_highpass(samples: np.ndarray) -> np.ndarray:
    """Remove DC offset and sub-40Hz hardware thump from a standalone float32 mono buffer."""
    if samples.size == 0:
        return samples
    arr = samples.astype(np.float32, copy=True)
    arr -= float(np.mean(arr))
    return StreamingDCBlocker().process(arr)


def normalize_for_asr(samples: np.ndarray, target_peak: float = 0.5, max_gain: float = 10.0) -> np.ndarray:
    """Gently amplify quiet laptop microphone speech cleanly before VAD/Whisper without boosting room noise."""
    if samples.size == 0:
        return samples
    clean = remove_dc_and_highpass(samples)
    peak = float(np.max(np.abs(clean)))
    rms = compute_rms(clean)
    if peak < 0.0018 or rms < 0.0007:
        return clean
    gain = min(max_gain, target_peak / peak)
    if gain <= 1.0:
        return clean
    return np.clip(clean * gain, -1.0, 1.0).astype(np.float32)


def compute_rms(samples: np.ndarray) -> float:
    """Compute normalized RMS amplitude in [0.0, 1.0] for float32 or int16 audio."""
    if samples.size == 0:
        return 0.0
    if samples.dtype == np.int16:
        arr = samples.astype(np.float32) / 32768.0
    else:
        arr = samples.astype(np.float32)
    return float(np.sqrt(np.mean(np.square(arr))))


def _parse_wpctl_section(section_header: str) -> list[tuple[str, str, bool]]:
    """Parse PipeWire `wpctl status` Audio Sinks or Sources lines -> [(id, name, is_default)]."""
    if not shutil.which("wpctl"):
        return []
    try:
        proc = subprocess.run(["wpctl", "status"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode != 0:
            return []
        items: list[tuple[str, str, bool]] = []
        in_audio = False
        in_sec = False
        for raw_line in proc.stdout.splitlines():
            stripped = raw_line.strip()
            if stripped == "Audio":
                in_audio = True
                continue
            if in_audio and stripped in ("Video", "Settings"):
                break
            if not in_audio:
                continue
            if f"{section_header}:" in stripped:
                in_sec = True
                continue
            if in_sec and any(h in stripped for h in ("Sinks:", "Sink endpoints:", "Sources:", "Source endpoints:", "Streams:")):
                in_sec = False
                continue
            if in_sec:
                m = re.search(r"(\*?)\s*(\d+)\.\s+(.+?)(?:\s+\[.*\])?$", stripped)
                if m:
                    is_def = m.group(1) == "*"
                    dev_id = m.group(2)
                    dev_name = m.group(3).strip()
                    items.append((dev_id, dev_name, is_def))
        return items
    except Exception:
        return []


def list_input_devices() -> list[AudioInputDevice]:
    """List available microphone input devices via sounddevice, PipeWire, or ALSA fallback."""
    if is_sounddevice_available():
        try:
            import sounddevice as sd

            devices = sd.query_devices()
            result: list[AudioInputDevice] = []
            for idx, dev in enumerate(devices):
                if int(dev.get("max_input_channels", 0)) > 0:
                    result.append(
                        AudioInputDevice(
                            index=idx,
                            name=str(dev.get("name", f"Device {idx}")),
                            channels=int(dev.get("max_input_channels", 1)),
                            default_samplerate=float(dev.get("default_samplerate", 16000.0)),
                            backend="sounddevice",
                        )
                    )
            if result:
                return result
        except Exception as exc:
            logger.debug("sounddevice query failed (%s); checking PipeWire/ALSA capture devices.", exc)

    pw_sources = _parse_wpctl_section("Sources")
    if pw_sources:
        return [
            AudioInputDevice(
                index=f"pw:{dev_id}",
                name=f"{dev_name} (PipeWire #{dev_id})" + (" [Default]" if is_def else ""),
                channels=1,
                default_samplerate=float(DEFAULT_SAMPLE_RATE),
                backend="pipewire",
            )
            for dev_id, dev_name, is_def in pw_sources
        ]

    if shutil.which("arecord"):
        proc = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=3, check=False)
        fallback: list[AudioInputDevice] = []
        for line in proc.stdout.splitlines():
            m = re.search(r"card\s+(\d+):\s*([^,]+),\s*device\s+(\d+):\s*(.+)$", line.strip())
            if m:
                card, cname, dev, dname = m.group(1), m.group(2).strip(), m.group(3), m.group(4).strip()
                fallback.append(
                    AudioInputDevice(
                        index=f"alsa:plughw:{card},{dev}",
                        name=f"{cname} - {dname}",
                        channels=1,
                        default_samplerate=16000.0,
                        backend="alsa",
                    )
                )
        return fallback
    return []


def list_output_devices() -> list[AudioOutputDevice]:
    """List available audio playback devices via sounddevice or PipeWire Sinks."""
    if is_sounddevice_available():
        try:
            import sounddevice as sd

            devices = sd.query_devices()
            result: list[AudioOutputDevice] = []
            for idx, dev in enumerate(devices):
                if int(dev.get("max_output_channels", 0)) > 0:
                    result.append(
                        AudioOutputDevice(
                            index=idx,
                            name=str(dev.get("name", f"Output {idx}")),
                            backend="sounddevice",
                        )
                    )
            if result:
                return result
        except Exception:
            pass

    pw_sinks = _parse_wpctl_section("Sinks")
    if pw_sinks:
        return [
            AudioOutputDevice(
                index=f"pw:{dev_id}",
                name=f"{dev_name} (PipeWire #{dev_id})" + (" [Default]" if is_def else ""),
                backend="pipewire",
            )
            for dev_id, dev_name, is_def in pw_sinks
        ]
    return []


def get_pipewire_input_status() -> dict[str, object]:
    """Return PipeWire default source volume and mute state cleanly."""
    if not shutil.which("wpctl"):
        return {"available": False, "volume": None, "muted": False}
    try:
        proc = subprocess.run(
            ["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0:
            out = proc.stdout.strip()
            m = re.search(r"Volume:\s*([0-9.]+)", out)
            vol = float(m.group(1)) if m else None
            muted = "[MUTED]" in out.upper()
            return {"available": True, "volume": vol, "muted": muted, "raw": out}
    except Exception:
        pass
    return {"available": False, "volume": None, "muted": False}


def unmute_pipewire_input(target_volume: float = 1.0) -> bool:
    """Unmute and restore default PipeWire mic source volume when explicitly requested by user."""
    if not shutil.which("wpctl"):
        return False
    vol = max(0.2, min(1.5, float(target_volume)))
    try:
        p1 = subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "0"], capture_output=True, timeout=2, check=False)
        p2 = subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SOURCE@", f"{vol:.2f}"], capture_output=True, timeout=2, check=False)
        return p1.returncode == 0 and p2.returncode == 0
    except Exception:
        return False


def is_media_playing() -> bool:
    """Detect whether external media (YouTube, music, video player) is actively playing."""
    if shutil.which("playerctl"):
        try:
            proc = subprocess.run(["playerctl", "status"], capture_output=True, text=True, timeout=1.0, check=False)
            if proc.returncode == 0 and proc.stdout.strip().lower() == "playing":
                return True
        except Exception:
            pass
    return False


def get_pipewire_input_volume() -> Optional[float]:
    """Return PipeWire default source volume [0.0..1.5] if available."""
    st = get_pipewire_input_status()
    vol = st.get("volume")
    return float(vol) if isinstance(vol, (int, float)) else None


def build_cli_record_cmd(
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    device_index: Optional[str | int] = None,
) -> list[str] | None:
    """Build pw-record or arecord command honoring optional configured device target."""
    if shutil.which("pw-record"):
        cmd = [
            "pw-record",
            "--rate",
            str(sample_rate),
            "--channels",
            "1",
            "--format",
            "s16",
        ]
        if isinstance(device_index, str) and device_index.startswith("pw:"):
            cmd.extend(["--target", device_index.split(":", 1)[1]])
        cmd.append("-")
        return cmd

    if shutil.which("arecord"):
        cmd = [
            "arecord",
            "-q",
            "-f",
            "S16_LE",
            "-r",
            str(sample_rate),
            "-c",
            "1",
            "-t",
            "raw",
        ]
        if isinstance(device_index, str) and device_index.startswith("alsa:"):
            cmd.extend(["-D", device_index.split(":", 1)[1]])
        return cmd
    return None


class MicrophoneStream:
    """Manages microphone input with conflict-free stream locking, DC-pop filtering, and device validation."""

    def __init__(
        self,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        block_size: int = DEFAULT_BLOCK_SIZE,
        device_index: Optional[str | int] = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.device_index = device_index
        self.muted = False
        self.permission_granted = False
        self._stream = None
        self._lock = threading.Lock()
        self._capture_lock = threading.Lock()
        self._running = False
        self.last_error: str = ""
        self.active_backend: str = "uninitialized"
        self.active_device_name: str = ""

    def set_permission(self, granted: bool) -> None:
        self.permission_granted = granted
        if not granted:
            self.close()

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if muted:
            self.close()

    def ensure_valid_device(self) -> Optional[AudioInputDevice]:
        """Auto-select a valid microphone device if configured one is missing or unset."""
        devices = list_input_devices()
        if not devices:
            self.last_error = "No microphone input devices detected."
            return None
        if self.device_index is not None:
            for dev in devices:
                if dev.index == self.device_index:
                    self.active_backend = dev.backend
                    self.active_device_name = dev.name
                    self.last_error = ""
                    return dev
        # Auto-select default or first available device
        default_dev = next((d for d in devices if "[Default]" in d.name), devices[0])
        self.device_index = default_dev.index
        self.active_backend = default_dev.backend
        self.active_device_name = default_dev.name
        self.last_error = ""
        return default_dev

    def capture_fixed_sample(
        self,
        seconds: float = 2.5,
        on_level: Optional[Callable[[float], None]] = None,
    ) -> MicrophoneTestResult:
        """Capture a short real microphone sample (bypassing wake-loop conflicts cleanly) for testing."""
        dev = self.ensure_valid_device()
        if dev is None:
            return MicrophoneTestResult(
                ok=False,
                device_name="None",
                sample_rate=self.sample_rate,
                samples_captured=0,
                rms_ac=0.0,
                peak_ac=0.0,
                detected_signal=False,
                error="No microphone device found.",
            )

        if not self._capture_lock.acquire(timeout=0.5):
            return MicrophoneTestResult(
                ok=False,
                device_name=dev.name,
                sample_rate=self.sample_rate,
                samples_captured=0,
                rms_ac=0.0,
                peak_ac=0.0,
                detected_signal=False,
                error="Microphone stream is busy. Pause wake-word listening or wait a moment before testing.",
            )

        try:
            total_blocks = max(1, int((seconds * self.sample_rate) / self.block_size))
            collected: list[np.ndarray] = []

            used_sd = False
            if is_sounddevice_available() and (self.device_index is None or isinstance(self.device_index, int)):
                try:
                    import sounddevice as sd

                    sd_dev = self.device_index if isinstance(self.device_index, int) else None
                    dev_info = sd.query_devices(sd_dev, "input")
                    dev_rate = int(round(float(dev_info.get("default_samplerate", self.sample_rate))))
                    try:
                        stream_rate = self.sample_rate
                        sd.check_input_settings(device=sd_dev, samplerate=stream_rate, channels=1, dtype="float32")
                    except Exception:
                        stream_rate = dev_rate if dev_rate > 0 else self.sample_rate
                    block_sz = max(256, int(round(self.block_size * (stream_rate / float(self.sample_rate)))))
                    with sd.InputStream(
                        samplerate=stream_rate,
                        blocksize=block_sz,
                        channels=1,
                        dtype="float32",
                        device=sd_dev,
                    ) as stream:
                        used_sd = True
                        self.active_backend = "sounddevice"
                        for idx in range(total_blocks + HARDWARE_WARMUP_BLOCKS):
                            data, _ = stream.read(block_sz)
                            mono = resample_to_mono_16k(data, stream_rate, self.sample_rate)
                            clean = remove_dc_and_highpass(mono)
                            if idx < HARDWARE_WARMUP_BLOCKS:
                                continue
                            if on_level:
                                on_level(compute_rms(clean))
                            collected.append(clean)
                except Exception as exc:
                    logger.debug("sounddevice fixed capture fallback (%s)", exc)
                    collected.clear()

            if not used_sd:
                cmd = build_cli_record_cmd(self.sample_rate, self.device_index)
                if not cmd:
                    return MicrophoneTestResult(
                        ok=False,
                        device_name=dev.name,
                        sample_rate=self.sample_rate,
                        samples_captured=0,
                        rms_ac=0.0,
                        peak_ac=0.0,
                        detected_signal=False,
                        error="No audio capture backend available (sounddevice/pw-record/arecord missing).",
                    )
                self.active_backend = "pipewire" if cmd[0] == "pw-record" else "alsa"
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                chunk_bytes = self.block_size * 2
                try:
                    assert proc.stdout is not None
                    for idx in range(total_blocks + HARDWARE_WARMUP_BLOCKS):
                        raw = proc.stdout.read(chunk_bytes)
                        if not raw:
                            err_txt = proc.stderr.read().decode("utf-8", errors="ignore").strip() if proc.stderr else ""
                            return MicrophoneTestResult(
                                ok=False,
                                device_name=dev.name,
                                sample_rate=self.sample_rate,
                                samples_captured=0,
                                rms_ac=0.0,
                                peak_ac=0.0,
                                detected_signal=False,
                                error=err_txt or "Microphone stream ended unexpectedly.",
                            )
                        pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                        clean = remove_dc_and_highpass(pcm)
                        if idx < HARDWARE_WARMUP_BLOCKS:
                            continue
                        if on_level:
                            on_level(compute_rms(clean))
                        collected.append(clean)
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()

            if not collected:
                return MicrophoneTestResult(
                    ok=False,
                    device_name=dev.name,
                    sample_rate=self.sample_rate,
                    samples_captured=0,
                    rms_ac=0.0,
                    peak_ac=0.0,
                    detected_signal=False,
                    error="No audio samples captured.",
                )

            audio = np.concatenate(collected)
            rms_ac = compute_rms(audio)
            peak_ac = float(np.max(np.abs(audio)))
            return MicrophoneTestResult(
                ok=True,
                device_name=dev.name,
                sample_rate=self.sample_rate,
                samples_captured=int(audio.size),
                rms_ac=rms_ac,
                peak_ac=peak_ac,
                detected_signal=peak_ac >= 0.002,
                audio=audio,
            )
        except Exception as exc:
            self.last_error = str(exc)
            return MicrophoneTestResult(
                ok=False,
                device_name=dev.name,
                sample_rate=self.sample_rate,
                samples_captured=0,
                rms_ac=0.0,
                peak_ac=0.0,
                detected_signal=False,
                error=str(exc),
            )
        finally:
            self._capture_lock.release()

    def record_utterance(
        self,
        max_seconds: float = 12.0,
        silence_seconds: float = 1.1,
        vad_threshold: float = 0.005,
        on_level: Optional[Callable[[float], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> np.ndarray:
        """Capture a single spoken utterance using DC-filtered energy VAD segmentation (for Push-To-Talk)."""
        if not self.permission_granted or self.muted:
            return np.zeros(0, dtype=np.float32)

        with self._capture_lock:
            if is_sounddevice_available() and (self.device_index is None or isinstance(self.device_index, int)):
                try:
                    import sounddevice as sd

                    sd_dev = self.device_index if isinstance(self.device_index, int) else None
                    return self._record_sounddevice(
                        sd,
                        device=sd_dev,
                        max_seconds=max_seconds,
                        silence_seconds=silence_seconds,
                        vad_threshold=vad_threshold,
                        on_level=on_level,
                        cancel_check=cancel_check,
                    )
                except Exception as exc:
                    logger.debug("sounddevice capture unavailable (%s); using PipeWire/ALSA stream.", exc)
            return self._record_cli_fallback(
                max_seconds=max_seconds,
                silence_seconds=silence_seconds,
                vad_threshold=vad_threshold,
                on_level=on_level,
                cancel_check=cancel_check,
            )

    def _record_sounddevice(
        self,
        sd,
        device: Optional[int],
        max_seconds: float,
        silence_seconds: float,
        vad_threshold: float,
        on_level: Optional[Callable[[float], None]],
        cancel_check: Optional[Callable[[], bool]],
    ) -> np.ndarray:
        frames: list[np.ndarray] = []
        pre_roll: list[np.ndarray] = []
        heard_speech = False
        last_speech_ts = time.monotonic()
        start_ts = time.monotonic()
        block_idx = 0

        with self._lock:
            with sd.InputStream(
                samplerate=self.sample_rate,
                blocksize=self.block_size,
                channels=1,
                dtype="float32",
                device=device,
            ) as stream:
                while (time.monotonic() - start_ts) < max_seconds:
                    if self.muted or not self.permission_granted:
                        break
                    if cancel_check and cancel_check():
                        break
                    data, _overflowed = stream.read(self.block_size)
                    clean = remove_dc_and_highpass(data[:, 0])
                    block_idx += 1
                    if block_idx <= HARDWARE_WARMUP_BLOCKS:
                        continue
                    rms = compute_rms(clean)
                    if on_level:
                        on_level(rms)

                    if not heard_speech:
                        pre_roll.append(clean)
                        if len(pre_roll) > 4:
                            pre_roll.pop(0)
                    if rms >= vad_threshold:
                        if not heard_speech:
                            frames.extend(pre_roll)
                        heard_speech = True
                        last_speech_ts = time.monotonic()
                        frames.append(clean)
                    elif heard_speech:
                        frames.append(clean)
                        if (time.monotonic() - last_speech_ts) >= silence_seconds:
                            break

        if not frames or not heard_speech:
            return np.zeros(0, dtype=np.float32)
        return normalize_for_asr(np.concatenate(frames))

    def _record_cli_fallback(
        self,
        max_seconds: float = 10.0,
        silence_seconds: float = 1.1,
        vad_threshold: float = 0.005,
        on_level: Optional[Callable[[float], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> np.ndarray:
        cmd = build_cli_record_cmd(sample_rate=self.sample_rate, device_index=self.device_index)
        if not cmd:
            self.last_error = "No audio capture command (pw-record / arecord) available."
            return np.zeros(0, dtype=np.float32)

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        frames: list[np.ndarray] = []
        pre_roll: list[np.ndarray] = []
        chunk_bytes = self.block_size * 2
        start_ts = time.monotonic()
        heard = False
        last_speech_ts = start_ts
        block_idx = 0
        try:
            assert proc.stdout is not None
            while (time.monotonic() - start_ts) < max_seconds:
                if self.muted or not self.permission_granted:
                    break
                if cancel_check and cancel_check():
                    break
                raw = proc.stdout.read(chunk_bytes)
                if not raw:
                    break
                pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                clean = remove_dc_and_highpass(pcm)
                block_idx += 1
                if block_idx <= HARDWARE_WARMUP_BLOCKS:
                    continue
                rms = compute_rms(clean)
                if on_level:
                    on_level(rms)
                if not heard:
                    pre_roll.append(clean)
                    if len(pre_roll) > 4:
                        pre_roll.pop(0)
                if rms >= vad_threshold:
                    if not heard:
                        frames.extend(pre_roll)
                    heard = True
                    last_speech_ts = time.monotonic()
                    frames.append(clean)
                elif heard:
                    frames.append(clean)
                    if (time.monotonic() - last_speech_ts) >= silence_seconds:
                        break
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if not frames or not heard:
            return np.zeros(0, dtype=np.float32)
        return normalize_for_asr(np.concatenate(frames))

    def close(self) -> None:
        with self._lock:
            self._running = False
            if self._stream is not None:
                try:
                    self._stream.stop()
                    self._stream.close()
                except Exception:
                    pass
                self._stream = None
