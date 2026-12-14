"""Three-level permission definitions for APEX."""

from __future__ import annotations

from dataclasses import dataclass

from core.tool_router import LEVEL_CONFIRMATION, LEVEL_NORMAL, LEVEL_PROTECTED


@dataclass(frozen=True)
class PermissionTier:
    level: int
    name: str
    description: str
    examples: tuple[str, ...]


PERMISSION_TIERS: dict[int, PermissionTier] = {
    LEVEL_NORMAL: PermissionTier(
        level=LEVEL_NORMAL,
        name="Normal",
        description="Safe read-only inspection, opening apps, and public web lookups.",
        examples=(
            "Open applications",
            "Read CPU/RAM/disk/process telemetry",
            "Search public websites",
            "Inspect system logs & listening ports",
        ),
    ),
    LEVEL_CONFIRMATION: PermissionTier(
        level=LEVEL_CONFIRMATION,
        name="Confirmation Required",
        description="Actions that modify workspace state, submit web forms, download files, or run authorized scans.",
        examples=(
            "Save persistent personal memory",
            "Submit web forms or download files",
            "Create, rename, copy, or move files",
            "Run authorized Nmap scans or desktop input automation",
        ),
    ),
    LEVEL_PROTECTED: PermissionTier(
        level=LEVEL_PROTECTED,
        name="Protected",
        description="High-impact actions requiring explicit user approval; unrestricted root is never granted.",
        examples=(
            "Delete files or directories",
            "Install or remove system packages",
            "Modify firewall or systemd services",
            "Restart or shut down the computer",
        ),
    ),
}
