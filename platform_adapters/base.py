"""Abstract cross-platform OS adapter interface separating APEX CORE from OS control."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PlatformCapabilities:
    os_family: str  # linux | windows | macos
    display_name: str
    tested_on_hardware: bool
    supports_app_launch: bool = True
    supports_window_control: bool = True
    supports_system_monitoring: bool = True
    supports_audio_voice: bool = True
    supports_browser_automation: bool = True
    supports_notifications: bool = True
    supports_startup_service: bool = True
    supports_power_control: bool = True
    notes: str = ""
    permissions_required: list[str] = field(default_factory=list)


class PlatformAdapter(ABC):
    """Unified OS abstraction implemented for Linux, Windows, and macOS."""

    @property
    @abstractmethod
    def capabilities(self) -> PlatformCapabilities:
        """Report honest OS capabilities and hardware test status."""

    @abstractmethod
    def list_installed_apps(self, query: str = "", limit: int = 80) -> list[dict[str, str]]:
        """Discover installed desktop applications."""

    @abstractmethod
    def launch_app(self, app_name: str, args: list[str] | None = None) -> dict[str, Any]:
        """Launch an installed application by name/alias."""

    @abstractmethod
    def close_app(self, app_name: str) -> dict[str, Any]:
        """Gracefully close a running user application."""

    @abstractmethod
    def list_open_windows(self) -> list[dict[str, Any]]:
        """List currently open windows."""

    @abstractmethod
    def focus_window(self, query: str) -> dict[str, Any]:
        """Focus an open window matching query."""

    @abstractmethod
    def minimize_all_windows(self) -> dict[str, Any]:
        """Show desktop / minimize active windows."""

    def minimize_window(self, query: str = "") -> dict[str, Any]:
        """Minimize a matching or active window."""
        return {"minimized": False, "error": "Not implemented for this platform."}

    def maximize_window(self, query: str = "") -> dict[str, Any]:
        """Maximize a matching or active window."""
        return {"maximized": False, "error": "Not implemented for this platform."}

    def restore_window(self, query: str = "") -> dict[str, Any]:
        """Restore a minimized or maximized window."""
        return {"restored": False, "error": "Not implemented for this platform."}

    def switch_window(self, target: str = "") -> dict[str, Any]:
        """Switch focus to a matching window or cycle windows."""
        if target.strip():
            return self.focus_window(target)
        return {"switched": False, "error": "Not implemented for this platform."}

    @abstractmethod
    def open_folder(self, folder_name: str) -> dict[str, Any]:
        """Open a standard user folder (Downloads, Documents, Desktop)."""

    @abstractmethod
    def get_system_health(self, scope: str = "all") -> dict[str, Any]:
        """Collect real OS CPU, RAM, storage, battery, and thermal metrics."""

    @abstractmethod
    def send_desktop_notification(self, title: str, message: str) -> dict[str, Any]:
        """Display a native desktop notification."""

    @abstractmethod
    def configure_startup(self, enable: bool) -> dict[str, Any]:
        """Enable or disable automatic login startup."""

    @abstractmethod
    def lock_screen(self) -> dict[str, Any]:
        """Lock the desktop session."""

    @abstractmethod
    def power_action(self, action: str) -> dict[str, Any]:
        """Execute safe OS power action (lock | suspend | restart | shutdown)."""

    @abstractmethod
    def check_os_permissions(self) -> dict[str, Any]:
        """Inspect OS-level microphone, accessibility, and screen-recording permissions."""
