"""Platform adapter factory selecting Linux, Windows, or macOS adapter cleanly."""

from __future__ import annotations

import platform
from typing import Optional

from platform_adapters.base import PlatformAdapter, PlatformCapabilities
from platform_adapters.capabilities import CapabilityReport, detect_system_capabilities
from platform_adapters.linux_adapter import LinuxPlatformAdapter
from platform_adapters.macos_adapter import MacOSPlatformAdapter
from platform_adapters.windows_adapter import WindowsPlatformAdapter


def get_platform_adapter(os_override: Optional[str] = None) -> PlatformAdapter:
    target = (os_override or platform.system()).strip().lower()
    if target.startswith("win"):
        return WindowsPlatformAdapter()
    if target in ("darwin", "macos", "mac"):
        return MacOSPlatformAdapter()
    return LinuxPlatformAdapter()


__all__ = [
    "CapabilityReport",
    "PlatformAdapter",
    "PlatformCapabilities",
    "LinuxPlatformAdapter",
    "WindowsPlatformAdapter",
    "MacOSPlatformAdapter",
    "detect_system_capabilities",
    "get_platform_adapter",
]
