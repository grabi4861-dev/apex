"""Combines APEX identity, active mode, and persistent personal memory into system prompts."""

from __future__ import annotations

from typing import Literal, Sequence

from personality.companion_mode import COMPANION_DIRECTIVES
from personality.identity import CORE_IDENTITY
from personality.operator_mode import OPERATOR_DIRECTIVES

ModeType = Literal["companion", "operator"]


def build_system_prompt(
    mode: ModeType,
    personal_memories: Sequence[tuple[str, str]] | None = None,
    conversation_summary: str | None = None,
    language_hint: str | None = None,
    desktop_context: str | None = None,
) -> str:
    """Build the complete dynamic system instruction for APEX CORE."""
    sections = [CORE_IDENTITY.strip()]

    if mode == "operator":
        sections.append(OPERATOR_DIRECTIVES.strip())
    else:
        sections.append(COMPANION_DIRECTIVES.strip())

    if language_hint:
        sections.append(f"Language Context: {language_hint}")

    if desktop_context:
        sections.append(f"Current Desktop Context (for resolving follow-ups like 'it' or 'that'):\n{desktop_context}")

    if personal_memories:
        mem_lines = ["User-Approved Persistent Preferences & Memory:"]
        for key, value in personal_memories:
            mem_lines.append(f"- {key}: {value}")
        sections.append("\n".join(mem_lines))

    if conversation_summary:
        sections.append(f"Earlier Conversation Summary:\n{conversation_summary.strip()}")

    return "\n\n".join(sections)
