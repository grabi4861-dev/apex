"""Cross-platform hardware, browser, audio, permission, and capability detection for APEX."""

from __future__ import annotations

import os
import platform
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import psutil


@dataclass(frozen=True)
class CapabilityReport:
    """Honest capability & environment profile for the active desktop host."""

    os_family: str  # linux | windows | macos
    os_name: str
    os_version: str
    distro: str
    arch: str
    display_session: str
    cpu_cores: int
    ram_total_gb: float
    tested_on_hardware: bool
    available_browsers: list[dict[str, str]] = field(default_factory=list)
    audio_summary: dict[str, Any] = field(default_factory=dict)
    permissions: dict[str, Any] = field(default_factory=dict)
    features: dict[str, bool] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "os_family": self.os_family,
            "os_name": self.os_name,
            "os_version": self.os_version,
            "distro": self.distro,
            "arch": self.arch,
            "display_session": self.display_session,
            "cpu_cores": self.cpu_cores,
            "ram_total_gb": self.ram_total_gb,
            "tested_on_hardware": self.tested_on_hardware,
            "available_browsers": self.available_browsers,
            "audio_summary": self.audio_summary,
            "permissions": self.permissions,
            "features": self.features,
            "limitations": self.limitations,
        }


def detect_distro_label(os_name: str) -> str:
    """Return a human-friendly OS/distro string across Linux, Windows, and macOS."""
    low = os_name.lower()
    if low == "linux":
        os_release = Path("/etc/os-release")
        if os_release.is_file():
            for line in os_release.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
        return f"Linux {platform.release()}"
    if low.startswith("win"):
        rel, ver, _csd, _ptype = platform.win32_ver()
        return f"Windows {rel or platform.release()} ({ver})" if ver else f"Windows {platform.release()}"
    if low == "darwin":
        mac_ver = platform.mac_ver()[0]
        arch = platform.machine()
        return f"macOS {mac_ver or platform.release()} ({arch})"
    return f"{os_name} {platform.release()}"


def detect_display_session(os_family: str) -> str:
    if os_family == "windows":
        return "win32"
    if os_family == "macos":
        return "cocoa"
    return os.environ.get("XDG_SESSION_TYPE", "unknown")


def detect_available_browsers(os_family: str) -> list[dict[str, str]]:
    """Detect installed desktop browsers safely without reading credentials or cookies."""
    found: list[dict[str, str]] = []
    if os_family == "linux":
        candidates = (
            ("Google Chrome", ("google-chrome", "google-chrome-stable")),
            ("Chromium", ("chromium", "chromium-browser")),
            ("Firefox", ("firefox",)),
            ("Brave", ("brave-browser", "brave")),
            ("Microsoft Edge", ("microsoft-edge", "microsoft-edge-stable")),
        )
        for label, bins in candidates:
            for b in bins:
                p = shutil.which(b)
                if p:
                    found.append({"name": label, "path": p})
                    break
    elif os_family == "windows":
        win_paths = (
            ("Google Chrome", Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"),
            ("Google Chrome", Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"),
            ("Microsoft Edge", Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"),
            ("Firefox", Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Mozilla Firefox/firefox.exe"),
            ("Brave", Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BraveSoftware/Brave-Browser/Application/brave.exe"),
        )
        seen = set()
        for label, path in win_paths:
            if label not in seen and path.is_file():
                seen.add(label)
                found.append({"name": label, "path": str(path)})
    elif os_family == "macos":
        mac_paths = (
            ("Safari", Path("/Applications/Safari.app")),
            ("Google Chrome", Path("/Applications/Google Chrome.app")),
            ("Firefox", Path("/Applications/Firefox.app")),
            ("Brave", Path("/Applications/Brave Browser.app")),
            ("Microsoft Edge", Path("/Applications/Microsoft Edge.app")),
        )
        for label, path in mac_paths:
            if path.is_dir():
                found.append({"name": label, "path": str(path)})
    return found


def detect_audio_summary() -> dict[str, Any]:
    """Inspect real audio input/output availability without raising on headless systems."""
    try:
        from voice.microphone import is_sounddevice_available, list_input_devices, list_output_devices

        sd_ok = is_sounddevice_available()
        inputs = list_input_devices()
        outputs = list_output_devices()
        return {
            "sounddevice_available": sd_ok,
            "input_count": len(inputs),
            "output_count": len(outputs),
            "input_names": [d.name for d in inputs[:5]],
            "output_names": [d.name for d in outputs[:5]],
        }
    except Exception as exc:
        return {
            "sounddevice_available": False,
            "input_count": 0,
            "output_count": 0,
            "error": str(exc),
        }


def detect_system_capabilities(os_override: Optional[str] = None) -> CapabilityReport:
    """Build a complete, honest capability report for the current or simulated OS."""
    from platform_adapters import get_platform_adapter

    adapter = get_platform_adapter(os_override=os_override)
    caps = adapter.capabilities
    os_name = (
        "Windows"
        if caps.os_family == "windows"
        else ("Darwin" if caps.os_family == "macos" else "Linux")
    )
    os_ver = platform.version() if os_override is None else caps.display_name
    distro = detect_distro_label(os_name) if os_override is None else caps.display_name
    session = detect_display_session(caps.os_family)
    vm = psutil.virtual_memory()
    browsers = detect_available_browsers(caps.os_family)
    audio = detect_audio_summary() if os_override is None else {"input_count": 0, "output_count": 0}
    perms = adapter.check_os_permissions()

    limitations: list[str] = []
    if caps.os_family == "linux" and session == "wayland":
        limitations.append("Wayland restricts arbitrary cross-app window (x, y) placement; AT-SPI2 & GNOME shortcuts are used first.")
    if not caps.tested_on_hardware:
        limitations.append(f"{caps.display_name} native hardware verification pending; adapter and packaging scripts are ready.")
    if not browsers:
        limitations.append("No desktop browser binary detected in standard paths.")
    if audio.get("input_count", 0) == 0:
        limitations.append("No active microphone input device detected yet.")

    features = {
        "app_discovery": caps.supports_app_launch,
        "window_management": caps.supports_window_control,
        "system_monitoring": caps.supports_system_monitoring,
        "voice_audio": caps.supports_audio_voice and audio.get("input_count", 0) > 0,
        "browser_automation": caps.supports_browser_automation and bool(browsers),
        "notifications": caps.supports_notifications,
        "startup_service": caps.supports_startup_service,
        "power_control": caps.supports_power_control,
        "atspi_accessibility": caps.os_family == "linux",
    }

    return CapabilityReport(
        os_family=caps.os_family,
        os_name=os_name,
        os_version=os_ver,
        distro=distro,
        arch=platform.machine() or "unknown",
        display_session=session,
        cpu_cores=psutil.cpu_count() or 1,
        ram_total_gb=round(vm.total / (1024**3), 2),
        tested_on_hardware=caps.tested_on_hardware,
        available_browsers=browsers,
        audio_summary=audio,
        permissions=perms,
        features=features,
        limitations=limitations,
    )
