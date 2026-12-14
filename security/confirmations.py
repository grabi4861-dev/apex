"""Confirmation policy helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ConfirmationRequest:
    action: str
    permission_level: int
    arguments: dict[str, Any]
    summary: str
