"""Local speech-to-text using faster-whisper optimized for Intel Core i3-1115G4 / 7.5 GB RAM."""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

from app.config import MODELS_DIR
from voice.microphone import normalize_for_asr

logger = logging.getLogger("apex.voice.stt")

DEFAULT_INITIAL_PROMPT = "APEX. Open Chrome, Antigravity, Terminal, Files, Downloads, Battery, RAM, Storage, News."

_HALLUCINATION_PHRASES = frozenset({
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "subtitles by",
    "amara.org",
    "let's take a look at the camera",
    "let's take a look",
    "thank you",
    "you're welcome",
    "bye",
    "you",
    "mbc",
})

_SUPPORTED_LANGS = frozenset({"en", "kn"})


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    language_probability: float
    duration_sec: float
    status: str = "ok"  # ok | silence | noise | unrecognized | error
    error: str = ""
    latency_ms: float = 0.0


class SpeechToTextEngine:
    """Lazy-loaded faster-whisper CPU int8 transcriber supporting English and Kannada."""

    def __init__(
        self,
        model_size: str = "tiny",
        compute_type: str = "int8",
        cpu_threads: int = 0,
    ) -> None:
        self.model_size = model_size
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads if cpu_threads > 0 else min(4, max(2, os.cpu_count() or 2))
        self._model = None
        self._lock = threading.Lock()
        self.last_error: str = ""

    def is_loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            from faster_whisper import WhisperModel

            cache_dir = MODELS_DIR / "whisper"
            cache_dir.mkdir(parents=True, exist_ok=True)
            logger.info("Loading faster-whisper model '%s' (%s)...", self.model_size, self.compute_type)
            self._model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
                download_root=str(cache_dir),
            )
            # Warm up CTranslate2 buffers so first real voice command has low latency
            try:
                warm_audio = np.zeros(3200, dtype=np.float32)
                segs, _ = self._model.transcribe(
                    warm_audio,
                    language="en",
                    beam_size=1,
                    best_of=1,
                    temperature=0.0,
                    without_timestamps=True,
                    max_new_tokens=1,
                    vad_filter=False,
                )
                list(segs)
            except Exception:
                pass
            self.last_error = ""

    def unload(self) -> None:
        """Release Whisper model from RAM when voice mode is explicitly unloaded."""
        with self._lock:
            self._model = None

    def transcribe_fast_wake_probe(self, audio: np.ndarray, sample_rate: int = 16000) -> TranscriptionResult:
        """Ultra-fast wake-prefix spotter on short onset audio (<=2s) to reject background media speech early."""
        if audio.size == 0:
            return TranscriptionResult(text="", language="en", language_probability=0.0, duration_sec=0.0, status="silence")
        mono = normalize_for_asr(audio.astype(np.float32).flatten())
        duration = float(len(mono) / max(1, sample_rate))
        if float(np.max(np.abs(mono))) < 0.0015:
            return TranscriptionResult(text="", language="en", language_probability=0.0, duration_sec=duration, status="silence")
        t0 = time.perf_counter()
        try:
            self.load()
            with self._lock:
                assert self._model is not None
                segs, info = self._model.transcribe(
                    mono,
                    language="en",
                    beam_size=1,
                    best_of=1,
                    temperature=0.0,
                    vad_filter=False,
                    condition_on_previous_text=False,
                    without_timestamps=True,
                    max_new_tokens=20,
                    no_speech_threshold=0.65,
                    initial_prompt="APEX, Hey APEX, Ok APEX.",
                )
                txt = " ".join(s.text.strip() for s in segs if s.text and s.text.strip()).strip()
                prob = float(getattr(info, "language_probability", 0.0) or 0.0)
        except Exception as exc:
            return TranscriptionResult(
                text="",
                language="en",
                language_probability=0.0,
                duration_sec=duration,
                status="error",
                error=str(exc),
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
        return TranscriptionResult(
            text=txt,
            language="en",
            language_probability=prob,
            duration_sec=duration,
            status="ok" if txt else "unrecognized",
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int = 16000,
        language: Optional[str] = None,
        use_internal_vad: bool = False,
    ) -> TranscriptionResult:
        """Transcribe 1D float32 mono audio (at 16kHz) to text, distinguishing silence/noise/errors."""
        if audio.size == 0:
            return TranscriptionResult(
                text="",
                language=language or "en",
                language_probability=0.0,
                duration_sec=0.0,
                status="silence",
            )

        mono_raw = audio.astype(np.float32).flatten()
        duration = float(len(mono_raw) / max(1, sample_rate))
        mono = normalize_for_asr(mono_raw)
        peak = float(np.max(np.abs(mono))) if mono.size else 0.0
        if peak < 0.0015:
            return TranscriptionResult(
                text="",
                language=language or "en",
                language_probability=0.0,
                duration_sec=duration,
                status="silence",
            )

        t_start = time.perf_counter()
        eff_lang = language or "en"
        try:
            self.load()
            with self._lock:
                assert self._model is not None
                segments_iter, info = self._model.transcribe(
                    mono,
                    language=eff_lang,
                    beam_size=1,
                    best_of=1,
                    temperature=0.0,
                    vad_filter=use_internal_vad,
                    condition_on_previous_text=False,
                    without_timestamps=True,
                    max_new_tokens=48,
                    no_speech_threshold=0.62,
                    initial_prompt=DEFAULT_INITIAL_PROMPT,
                )
                segments = list(segments_iter)
                lang = str(getattr(info, "language", None) or eff_lang)
                prob = float(getattr(info, "language_probability", 0.0) or 0.0)
        except Exception as exc:
            self.last_error = f"Speech recognition error: {exc}"
            logger.exception("Whisper transcribe failed")
            return TranscriptionResult(
                text="",
                language=language or "en",
                language_probability=0.0,
                duration_sec=duration,
                status="error",
                error=self.last_error,
                latency_ms=round((time.perf_counter() - t_start) * 1000.0, 1),
            )
        stt_ms = round((time.perf_counter() - t_start) * 1000.0, 1)

        text_parts = [seg.text.strip() for seg in segments if seg.text and seg.text.strip()]
        full_text = " ".join(text_parts).strip()

        avg_no_speech = (
            sum(float(getattr(s, "no_speech_prob", 0.0) or 0.0) for s in segments) / len(segments)
            if segments
            else 1.0
        )
        avg_logprob = (
            sum(float(getattr(s, "avg_logprob", 0.0) or 0.0) for s in segments) / len(segments)
            if segments
            else -2.0
        )
        # Reject Whisper background-noise hallucinations (unexpected non-en/kn language, low confidence, or looping)
        if full_text:
            clean_low = full_text.strip(" .!?,\"'").lower()
            words = clean_low.split()
            has_loop = len(words) >= 8 and len(set(words)) <= max(3, len(words) // 2)
            unexpected_lang = (language is None) and (lang not in _SUPPORTED_LANGS)
            if (
                clean_low in _HALLUCINATION_PHRASES
                or unexpected_lang
                or has_loop
                or (avg_no_speech >= 0.72 and len(words) <= 6)
                or (avg_logprob < -1.15 and avg_no_speech >= 0.45)
            ):
                full_text = ""

        if not full_text:
            status = "noise" if avg_no_speech >= 0.7 else "unrecognized"
            return TranscriptionResult(
                text="",
                language=lang,
                language_probability=prob,
                duration_sec=duration,
                status=status,
                latency_ms=stt_ms,
            )

        self.last_error = ""
        return TranscriptionResult(
            text=full_text,
            language=lang,
            language_probability=prob,
            duration_sec=duration,
            status="ok",
            latency_ms=stt_ms,
        )
