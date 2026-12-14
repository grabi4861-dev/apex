"""Voice-controlled application lifecycle command parser (English & Kannada)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class LifecycleCommand:
    action: str  # wake_only | wake_up | open_dashboard | close_window | stop_listening | start_listening | shutdown_request | restart_request
    response_text: str
    requires_confirmation: bool = False


_WAKE_PREFIX_RE = re.compile(
    r"^(?:(?:hey|ok|okay|yo)\s+)?(?:apex[ls]?|a\.?p\.?e\.?x\.?|a-pex|apecs|epex|apix|ಅಪೆಕ್ಸ್)\b[\s,.:;!?-]*",
    re.IGNORECASE,
)

_CLEAN_PUNCT_RE = re.compile(r"[^\w\s\u0C80-\u0CFF]+")


def normalize_voice_text(text: str) -> str:
    cleaned = _CLEAN_PUNCT_RE.sub(" ", text.strip().lower())
    return " ".join(cleaned.split())


def strip_wake_prefix(text: str) -> tuple[bool, str]:
    """Return (had_wake_word, remainder_text)."""
    raw = text.strip()
    m = _WAKE_PREFIX_RE.match(raw)
    if not m:
        return False, raw
    remainder = raw[m.end() :].strip(" ,.:;!?-")
    return True, remainder


def parse_confirmation_reply(text: str) -> Optional[bool]:
    """Parse yes/no confirmation replies in English or Kannada. Returns None if unclear."""
    norm = normalize_voice_text(text)
    if not norm:
        return None
    yes_tokens = (
        "yes", "yeah", "yep", "sure", "confirm", "confirmed", "do it", "go ahead",
        "proceed", "ok", "okay", "affirmative", "please do", "shut down", "restart",
        "ಹೌದು", "ಸರಿ", "ಮಾಡು",
    )
    no_tokens = (
        "no", "nope", "nah", "cancel", "abort", "dont", "don t", "stop",
        "never mind", "nevermind", "negative", "wait", "ಬೇಡ", "ರದ್ದು",
    )
    for tok in no_tokens:
        if norm == tok or norm.startswith(tok + " ") or (" " + tok + " ") in (" " + norm + " "):
            return False
    for tok in yes_tokens:
        if norm == tok or norm.startswith(tok + " ") or (" " + tok + " ") in (" " + norm + " "):
            return True
    return None


def parse_voice_lifecycle_command(text: str) -> Optional[LifecycleCommand]:
    """Match lifecycle voice commands locally without calling Gemini."""
    raw = text.strip()
    if not raw:
        return None

    had_wake, remainder = strip_wake_prefix(raw)
    if had_wake and not remainder:
        return LifecycleCommand(
            action="wake_only",
            response_text="I'm here. What would you like me to do?",
        )

    cmd = normalize_voice_text(remainder if had_wake else raw)
    if not cmd:
        return None

    # Never confuse OS/machine power management ("shut down the laptop", "restart the computer") with shutting down APEX
    is_system_power = any(
        tok in cmd
        for tok in ("laptop", "computer", "pc", "machine", "ubuntu", "linux", "desktop", "os", "power off", "poweroff", "reboot ubuntu")
    )

    # Complete shutdown of APEX itself (must NEVER be confused with close window or laptop shutdown)
    if not is_system_power and any(
        phrase in cmd
        for phrase in (
            "shut down completely",
            "shutdown completely",
            "shut down apex",
            "shutdown apex",
            "exit apex completely",
            "quit apex completely",
            "stop apex service",
            "stop background service",
            "terminate apex",
            "turn off completely",
            "completely shut down",
            "completely shutdown",
            "ಸಂಪೂರ್ಣವಾಗಿ ನಿಲ್ಲಿಸು",
        )
    ):
        return LifecycleCommand(
            action="shutdown_request",
            response_text="Are you sure you want me to shut down APEX completely? Say yes to confirm or no to cancel.",
            requires_confirmation=True,
        )

    # Restart APEX service
    if not is_system_power and any(
        phrase in cmd
        for phrase in (
            "restart yourself",
            "restart apex",
            "reboot yourself",
            "restart the service",
            "ಮರುಪ್ರಾರಂಭಿಸು",
        )
    ):
        return LifecycleCommand(
            action="restart_request",
            response_text="Are you sure you want me to restart APEX? Say yes to confirm or no to cancel.",
            requires_confirmation=True,
        )

    # Microphone listening controls
    if any(
        phrase in cmd
        for phrase in (
            "stop listening",
            "pause listening",
            "mute microphone",
            "mute mic",
            "disable microphone",
            "turn off microphone",
            "ಕೇಳುವುದನ್ನು ನಿಲ್ಲಿಸು",
        )
    ):
        return LifecycleCommand(
            action="stop_listening",
            response_text="Microphone listening paused. You can re-enable me anytime from the tray or dashboard.",
        )

    if any(
        phrase in cmd
        for phrase in (
            "start listening",
            "resume listening",
            "unmute microphone",
            "unmute mic",
            "enable microphone",
            "turn on microphone",
            "ಕೇಳಲು ಪ್ರಾರಂಭಿಸು",
        )
    ):
        return LifecycleCommand(
            action="start_listening",
            response_text="I'm listening again.",
        )

    # Wake up (brings APEX cockpit back if hidden & activates listening)
    if any(
        phrase in cmd
        for phrase in (
            "wake up",
            "wakeup",
            "get up",
            "come back",
            "i m back",
            "are you there",
            "ಎಚ್ಚರಗೊಳ್ಳು",
        )
    ):
        return LifecycleCommand(
            action="wake_up",
            response_text="I'm back. How can I help?",
        )

    # Open / Show cockpit window
    if any(
        phrase in cmd
        for phrase in (
            "open dashboard",
            "show dashboard",
            "open the dashboard",
            "show the dashboard",
            "open apex dashboard",
            "show apex dashboard",
            "open the apex dashboard",
            "show the apex dashboard",
            "open cockpit",
            "show cockpit",
            "show yourself",
            "show window",
            "open apex",
            "show apex",
            "bring up apex",
            "open workspace",
            "ಡ್ಯಾಶ್ಬೋರ್ಡ್ ತೆರೆ",
        )
    ):
        return LifecycleCommand(
            action="open_dashboard",
            response_text="Opening your workspace.",
        )

    # Close / Hide cockpit window ONLY (keeps background service + wake word active!)
    if cmd in {"close", "hide", "minimize", "go to background", "background"} or any(
        phrase in cmd
        for phrase in (
            "hide yourself",
            "hide window",
            "hide cockpit",
            "hide apex",
            "close yourself",
            "close window",
            "close cockpit",
            "close dashboard",
            "close apex",
            "go to background",
            "run in background",
            "minimize to tray",
            "go to tray",
            "ಹಿನ್ನೆಲೆಗೆ ಹೋಗು",
        )
    ):
        return LifecycleCommand(
            action="close_window",
            response_text="Going into the background. I'll be here when you need me.",
        )

    return None
