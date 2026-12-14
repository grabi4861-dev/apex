"""Version management and HTTPS release manifest update checker for APEX."""

from __future__ import annotations

import platform
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from app.config import read_app_version


@dataclass(frozen=True)
class UpdateCheckResult:
    """Result of checking a remote HTTPS release manifest."""

    ok: bool
    current_version: str
    latest_version: str
    update_available: bool
    platform_key: str
    download_url: str = ""
    sha256: str = ""
    release_date: str = ""
    notes: str = ""
    error: str = ""


def parse_semver(version_str: str) -> tuple[int, ...]:
    """Parse semantic version string like '1.0.0' into comparable integer tuple."""
    parts: list[int] = []
    for seg in (version_str or "").strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def compare_versions(current: str, latest: str) -> int:
    """Return -1 if current < latest, 0 if equal, 1 if current > latest."""
    a = parse_semver(current)
    b = parse_semver(latest)
    if a < b:
        return -1
    if a > b:
        return 1
    return 0


def current_platform_key() -> str:
    sys_name = platform.system().strip().lower()
    if sys_name.startswith("win"):
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def check_for_updates(
    manifest_url: str,
    *,
    current_version: Optional[str] = None,
    timeout_sec: float = 6.0,
) -> UpdateCheckResult:
    """Query an HTTPS release manifest JSON and compare against the local VERSION safely."""
    cur_ver = (current_version or read_app_version()).strip()
    plat = current_platform_key()
    clean_url = (manifest_url or "").strip()
    if not clean_url or not clean_url.startswith("https://"):
        return UpdateCheckResult(
            ok=False,
            current_version=cur_ver,
            latest_version=cur_ver,
            update_available=False,
            platform_key=plat,
            error="Update manifest URL must be configured with HTTPS.",
        )

    try:
        resp = httpx.get(clean_url, timeout=timeout_sec, follow_redirects=True)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
    except Exception as exc:
        return UpdateCheckResult(
            ok=False,
            current_version=cur_ver,
            latest_version=cur_ver,
            update_available=False,
            platform_key=plat,
            error=f"Unable to check updates: {type(exc).__name__}",
        )

    latest_ver = str(data.get("version") or cur_ver).strip()
    release_date = str(data.get("releaseDate") or "").strip()
    platforms = data.get("platforms") or {}
    entry = platforms.get(plat) or {}
    available = bool(entry.get("available", False))
    dl_path = str(entry.get("downloadUrl") or entry.get("downloadPath") or "").strip()
    if dl_path.startswith("/"):
        # Resolve relative path against manifest origin
        from urllib.parse import urlparse

        parsed = urlparse(clean_url)
        dl_path = f"{parsed.scheme}://{parsed.netloc}{dl_path}"

    is_newer = compare_versions(cur_ver, latest_ver) < 0 and available and bool(dl_path)
    return UpdateCheckResult(
        ok=True,
        current_version=cur_ver,
        latest_version=latest_ver,
        update_available=is_newer,
        platform_key=plat,
        download_url=dl_path,
        sha256=str(entry.get("sha256") or ""),
        release_date=release_date,
        notes=str(entry.get("releaseNotes") or ""),
    )
