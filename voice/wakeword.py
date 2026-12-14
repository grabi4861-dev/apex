"""Local wake-word detection using Silero VAD + openWakeWord / Whisper phonetic verification."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Optional

import numpy as np

from app.config import MODELS_DIR
from voice.microphone import compute_rms, normalize_for_asr

logger = logging.getLogger("apex.voice.wakeword")

_WAKE_EXACT_TOKENS = (
    "apex",
    "apexl",
    "apexs",
    "a pex",
    "a p e x",
    "a.p.e.x",
    "a-pex",
    "apecs",
    "appex",
    "aypex",
    "avex",
    "abex",
    "epex",
    "epics",
    "apix",
    "opex",
    "ipex",
    "afex",
    "ebex",
    "upex",
    "hey picks",
    "hey pecks",
    "a pecks",
    "a picks",
    "ಅಪೆಕ್ಸ್",
    "ಎಪೆಕ್ಸ್",
)
_WAKE_PHONETIC_RE = re.compile(r"\b(?:[aeio]p[eia]x\w*|[ae]p[eia]cks?|ayp[ea]x)\b", re.IGNORECASE)


class SileroVadGate:
    """Lightweight local Silero VAD ONNX gate (16kHz audio) tuned for laptop mics."""

    def __init__(self, threshold: float = 0.40) -> None:
        self.threshold = max(0.10, min(0.85, threshold))
        self._session = None
        self._h = np.zeros((2, 1, 64), dtype=np.float32)
        self._c = np.zeros((2, 1, 64), dtype=np.float32)
        self._sr = np.array(16000, dtype=np.int64)
        self._available = False

    def initialize(self) -> bool:
        if self._session is not None:
            return self._available
        try:
            import onnxruntime as ort
            import openwakeword

            silero_path = os.path.join(
                os.path.dirname(openwakeword.__file__),
                "resources",
                "models",
                "silero_vad.onnx",
            )
            if not os.path.isfile(silero_path):
                return False
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            opts.inter_op_num_threads = 1
            self._session = ort.InferenceSession(silero_path, sess_options=opts)
            self._available = True
            return True
        except Exception as exc:
            logger.debug("Silero VAD unavailable (%s); using RMS VAD fallback.", exc)
            self._available = False
            return False

    def reset(self) -> None:
        self._h.fill(0.0)
        self._c.fill(0.0)

    def speech_probability(self, frame_float32: np.ndarray) -> float:
        """Return speech probability in [0.0, 1.0] for a 16kHz DC-free float32 audio block."""
        if frame_float32.size == 0:
            return 0.0
        rms = compute_rms(frame_float32)
        if rms < 0.0045:
            return 0.0
        if not self._available or self._session is None:
            return min(1.0, rms * 35.0)

        # Apply fixed gentle pre-gain (2.5x) for soft laptop mics without per-frame AGC distortion
        scaled = np.clip(frame_float32.astype(np.float32) * 2.5, -1.0, 1.0)
        max_prob = 0.0
        n = len(scaled)
        for start in range(0, n, 512):
            chunk = scaled[start : start + 512]
            if len(chunk) < 512:
                if len(chunk) < 128:
                    continue
                chunk = np.pad(chunk, (0, 512 - len(chunk)))
            inp = chunk.astype(np.float32).reshape(1, 512)
            out, hn, cn = self._session.run(
                None,
                {"input": inp, "sr": self._sr, "h": self._h, "c": self._c},
            )
            self._h = hn
            self._c = cn
            prob = float(out[0][0])
            if prob > max_prob:
                max_prob = prob
        return max_prob

    def is_speech(self, frame_float32: np.ndarray) -> bool:
        return self.speech_probability(frame_float32) >= self.threshold


class WakeWordDetector:
    """Detects the wake word 'APEX' locally on CPU with low idle footprint."""

    def __init__(
        self,
        wake_word: str = "APEX",
        threshold: float = 0.40,
        custom_model_path: Optional[Path] = None,
    ) -> None:
        self.wake_word = wake_word.strip().lower()
        self.threshold = max(0.10, min(0.85, threshold))
        self.custom_model_path = custom_model_path or (MODELS_DIR / "wakeword" / "apex.onnx")
        self._oww_model = None
        self._mode = "uninitialized"
        self.vad = SileroVadGate(threshold=self.threshold)

    def set_sensitivity(self, sensitivity: float) -> None:
        """Set sensitivity in [0.15, 0.80] where lower threshold = more sensitive."""
        val = max(0.15, min(0.80, float(sensitivity)))
        self.threshold = val
        self.vad.threshold = val

    def initialize(self) -> str:
        """Load custom openWakeWord ONNX model if present, else prepare Silero VAD + Whisper hybrid."""
        vad_ok = self.vad.initialize()
        try:
            if self.custom_model_path.is_file():
                from openwakeword.model import Model as OWWModel

                self._oww_model = OWWModel(
                    wakeword_models=[str(self.custom_model_path)],
                    inference_framework="onnx",
                )
                self._mode = "openwakeword_custom"
                logger.info("Loaded custom openWakeWord model: %s", self.custom_model_path)
            else:
                self._oww_model = None
                self._mode = "silero_vad_hybrid" if vad_ok else "energy_vad_fallback"
                logger.info("Wake-word detector initialized in mode=%s", self._mode)
        except Exception as exc:
            self._oww_model = None
            self._mode = "silero_vad_hybrid" if vad_ok else "energy_vad_fallback"
            logger.warning("openWakeWord model load fallback (%s); using %s.", exc, self._mode)
        return self._mode

    @property
    def mode(self) -> str:
        return self._mode

    def process_frame(self, frame_float32: np.ndarray) -> float:
        """Process an 80ms 16kHz audio frame and return wake/speech score in [0.0, 1.0]."""
        if frame_float32.size == 0:
            return 0.0

        pcm_int16 = (np.clip(frame_float32, -1.0, 1.0) * 32767.0).astype(np.int16)

        if self._oww_model is not None and self._mode == "openwakeword_custom":
            scores = self._oww_model.predict(pcm_int16)
            if scores:
                return float(max(scores.values()))
            return 0.0

        if self._mode == "silero_vad_hybrid":
            return self.vad.speech_probability(frame_float32)

        rms = compute_rms(frame_float32)
        return min(1.0, rms * 20.0)

    def matches_transcript(self, text: str) -> bool:
        """Verify if transcribed wake utterance addresses 'APEX' (ignoring mid-sentence media chatter)."""
        low = re.sub(r"[^\w\s.\u0C80-\u0CFF-]+", " ", text.strip().lower())
        low = " ".join(low.split())
        if not low:
            return False
        word_list = low.split()
        words = set(word_list)

        # Reject long background/video monologues unless wake word is explicitly at the front or greeting
        if len(word_list) > 14:
            head = " ".join(word_list[:4])
            if not any(tok in head for tok in ("apex", "a pex", "a-pex", "apecs", "epex", "epics", "apix", "hey apex", "ok apex", "ಅಪೆಕ್ಸ್")):
                return False

        # Standalone Whisper near-homophone "effects" only when very short wake-only utterance
        if low in ("effects", "a fix", "a text"):
            return True

        for tok in _WAKE_EXACT_TOKENS:
            if " " in tok or "." in tok or "-" in tok or any("\u0C80" <= ch <= "\u0CFF" for ch in tok):
                if tok in low:
                    return True
            elif tok in words:
                return True
        if self.wake_word and (self.wake_word in words or self.wake_word in low):
            return True
        if _WAKE_PHONETIC_RE.search(low):
            return True
        return False

    def reset(self) -> None:
        self.vad.reset()
        if self._oww_model is not None and hasattr(self._oww_model, "reset"):
            try:
                self._oww_model.reset()
            except Exception:
                pass
