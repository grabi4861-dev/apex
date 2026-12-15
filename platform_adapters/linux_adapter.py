"""Linux platform adapter wrapping APEX's tested Ubuntu/Debian/Kali modules."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from desktop.accessibility import get_accessible_windows, lock_screen
from desktop.apps import close_application, launch_application, list_installed_applications
from desktop.power import restart_system, shutdown_system, suspend_system
from desktop.windows import (
    focus_window,
    list_open_windows,
    maximize_window,
    minimize_all_windows,
    minimize_window,
    restore_window,
    switch_window,
)
from platform_adapters.base import PlatformAdapter, PlatformCapabilities
from services.autostart import disable_autostart, enable_autostart, get_autostart_status
from system.files import open_folder
from system.health_monitor import collect_full_health_report
from voice.microphone import get_pipewire_input_status


class LinuxPlatformAdapter(PlatformAdapter):
    """Tested Linux (Ubuntu 24.04 / Kali / Debian) desktop adapter."""

    @property
    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            os_family="linux",
            display_name="Linux (Ubuntu / Debian / Kali)",
            tested_on_hardware=True,
            notes="Verified on Ubuntu 24.04.5 LTS with PipeWire, AT-SPI2, systemd --user, and Playwright.",
            permissions_required=["microphone_access", "wayland_portal_screenshot"],
        )

    def list_installed_apps(self, query: str = "", limit: int = 80) -> list[dict[str, str]]:
        return list_installed_applications(query=query, limit=limit)

    def launch_app(self, app_name: str, args: list[str] | None = None) -> dict[str, Any]:
        return launch_application(app_name, args=args)

    def close_app(self, app_name: str) -> dict[str, Any]:
        return close_application(app_name)

    def list_open_windows(self) -> list[dict[str, Any]]:
        return list_open_windows() or get_accessible_windows()

    def focus_window(self, query: str) -> dict[str, Any]:
        return focus_window(query)

    def minimize_window(self, query: str = "") -> dict[str, Any]:
        return minimize_window(query)

    def maximize_window(self, query: str = "") -> dict[str, Any]:
        return maximize_window(query)

    def restore_window(self, query: str = "") -> dict[str, Any]:
        return restore_window(query)

    def switch_window(self, target: str = "") -> dict[str, Any]:
        return switch_window(target)

    def minimize_all_windows(self) -> dict[str, Any]:
        return minimize_all_windows()

    def open_folder(self, folder_name: str) -> dict[str, Any]:
        return open_folder(folder_name)

    def get_system_health(self, scope: str = "all") -> dict[str, Any]:
        return collect_full_health_report(scope=scope)

    def send_desktop_notification(self, title: str, message: str) -> dict[str, Any]:
        if shutil.which("notify-send"):
            proc = subprocess.run(["notify-send", "-a", "APEX", title, message], capture_output=True, timeout=3, check=False)
            return {"sent": proc.returncode == 0, "backend": "notify-send"}
        return {"sent": False, "error": "notify-send not installed"}

    def configure_startup(self, enable: bool) -> dict[str, Any]:
        return enable_autostart(start_now=False) if enable else disable_autostart(stop_now=False)

    def lock_screen(self) -> dict[str, Any]:
        return lock_screen()

    def power_action(self, action: str) -> dict[str, Any]:
        act = action.strip().lower()
        if act == "lock":
            return lock_screen()
        if act == "suspend":
            return suspend_system()
        if act == "restart":
            return restart_system()
        if act == "shutdown":
            return shutdown_system()
        return {"accepted": False, "error": f"Unsupported power action: {action}"}

    def check_os_permissions(self) -> dict[str, Any]:
        pw = get_pipewire_input_status()
        autostart = get_autostart_status()
        return {
            "os": "linux",
            "microphone_pipewire": pw,
            "systemd_autostart": autostart,
        }
