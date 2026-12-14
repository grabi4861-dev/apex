"""Intent and conversation mode recognition (Companion vs Operator)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from personality.conversation_style import ModeType

ModePreference = Literal["auto", "companion", "operator"]

_OPERATOR_KEYWORDS = re.compile(
    r"\b("
    r"ubuntu|linux|debian|kali|terminal|bash|zsh|shell|command|prompt|systemctl|journalctl|"
    r"apt|dpkg|dnf|pacman|pip|venv|python|git|docker|nmap|wireshark|tshark|ss|ip\b|ping|traceroute|"
    r"firewall|ufw|iptables|cpu|ram|memory|disk|storage|space|free|df|lsb_release|version|"
    r"process|processes|kill|service|daemon|ssh|permission|chmod|chown|port|network|scan|audit|"
    r"cve|vulnerability|packet|browser|playwright|chrome|firefox|youtube|gmail|whatsapp|google|"
    r"profile|profiles|account|accounts|personal|work|study|tab|tabs|webpage|website|"
    r"window|windows|minimize|maximize|restore|focus|switch|launch|start|close|open|quit|exit|"
    r"antigravity|editor|calculator|calc|files|file|folder|directory|downloads|documents|desktop|"
    r"rename|move|copy|delete|install|update|screenshot|image|picture|photo|screen|display|"
    r"lock|suspend|sleep|shutdown|shut down|poweroff|power off|reboot|restart|logout|log out|"
    r"bluetooth|settings|wifi|wi-fi|vscode|type|click|scroll|press|hotkey|key|"
    r"error|traceback|stacktrace|script|debug|compile|systemd|cockpit|dashboard|background|"
    r"listening|listen|mute|unmute|wake|system|health|status|telemetry|monitor|battery|uptime|"
    r"temperature|thermal|sensor|sensors|news|briefing|headline|headlines|article|articles|"
    r"cybersecurity|cybercrime|breach|ransomware|phishing|malware|cert-in|karnataka|bengaluru|"
    r"mysuru|chamarajanagar|mystery|mysteries|illuminati|anonymous|document|read|explain|"
    r"earlier|previous|everything|unnecessary"
    r")\b",
    re.IGNORECASE,
)

_KANNADA_CHAR_RE = re.compile(r"[\u0C80-\u0CFF]")


@dataclass(frozen=True)
class IntentAnalysis:
    mode: ModeType
    language_hint: str
    intent_label: str


def analyze_intent(user_text: str, mode_override: ModePreference = "auto") -> IntentAnalysis:
    """Classify mode (companion vs operator) and language hint from user input."""
    has_kannada = bool(_KANNADA_CHAR_RE.search(user_text))
    language_hint = (
        "Kannada / Bilingual (user used Kannada script; reply naturally in Kannada or bilingual English+Kannada)."
        if has_kannada
        else "English (switch to Kannada naturally if the user requests or speaks Kannada)."
    )

    if mode_override in ("companion", "operator"):
        mode: ModeType = mode_override
    else:
        mode = "operator" if _OPERATOR_KEYWORDS.search(user_text) else "companion"

    intent_label = "system_or_technical" if mode == "operator" else "conversational"
    return IntentAnalysis(mode=mode, language_hint=language_hint, intent_label=intent_label)
