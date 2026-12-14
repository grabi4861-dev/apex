"""macOS platform adapter (Apple Silicon & Intel via /Applications, osascript, LaunchAgents)."""

from __future__ import annotations

import platform
import plistlib
import subprocess
from pathlib import Path
from typing import Any

import psutil

from platform_adapters.base import PlatformAdapter, PlatformCapabilities


class MacOSPlatformAdapter(PlatformAdapter):
    """macOS adapter honoring macOS Accessibility, Screen Recording, and Microphone TCC permissions."""

    @property
    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            os_family="macos",
            display_name=f"macOS ({platform.machine()})",
            tested_on_hardware=platform.system().lower() == "darwin",
            notes="Supports Apple Silicon & Intel architectures. Requires Accessibility, Microphone & Screen Recording TCC approval.",
            permissions_required=["microphone", "camera", "accessibility", "screen_recording"],
        )

    @staticmethod
    def _ensure_macos() -> None:
        if platform.system().lower() != "darwin":
            raise RuntimeError("MacOSPlatformAdapter requires macOS (Darwin).")

    def list_installed_apps(self, query: str = "", limit: int = 80) -> list[dict[str, str]]:
        if platform.system().lower() != "darwin":
            return []
        q = query.strip().lower()
        roots = [Path("/Applications"), Path.home() / "Applications", Path("/System/Applications")]
        out: list[dict[str, str]] = []
        for root in roots:
            if not root.is_dir():
                continue
            for app_dir in sorted(root.glob("*.app")):
                name = app_dir.stem
                if q and q not in name.lower():
                    continue
                out.append({"name": name, "exec": str(app_dir), "source": "macos_app"})
                if len(out) >= limit:
                    return out
        return out

    def launch_app(self, app_name: str, args: list[str] | None = None) -> dict[str, Any]:
        self._ensure_macos()
        cmd = ["open", "-a", app_name.strip()]
        if args:
            cmd.extend(["--args", *args])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=6, check=False)
        return {"launched": proc.returncode == 0, "name": app_name, "error": proc.stderr.strip()}

    def close_app(self, app_name: str) -> dict[str, Any]:
        self._ensure_macos()
        safe_name = app_name.replace('"', "")
        proc = subprocess.run(["osascript", "-e", f'tell application "{safe_name}" to quit'], capture_output=True, text=True, timeout=5, check=False)
        return {"closed": 1 if proc.returncode == 0 else 0, "error": proc.stderr.strip()}

    def list_open_windows(self) -> list[dict[str, Any]]:
        if platform.system().lower() != "darwin":
            return []
        script = 'tell application "System Events" to get {name, title of every window} of (every process whose background only is false)'
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=4, check=False)
        if proc.returncode != 0:
            return []
        return [{"app": "macOS", "windows": [w.strip() for w in proc.stdout.split(",") if w.strip()]}]

    def focus_window(self, query: str) -> dict[str, Any]:
        self._ensure_macos()
        safe = query.replace('"', "")
        proc = subprocess.run(["osascript", "-e", f'tell application "{safe}" to activate'], capture_output=True, text=True, timeout=4, check=False)
        return {"focused": proc.returncode == 0, "query": query}

    def minimize_all_windows(self) -> dict[str, Any]:
        self._ensure_macos()
        script = 'tell application "System Events" to set visible of (every process whose visible is true and name is not "Finder") to false'
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=4, check=False)
        return {"minimized": proc.returncode == 0}

    def open_folder(self, folder_name: str) -> dict[str, Any]:
        self._ensure_macos()
        from system.files import resolve_user_folder

        low = folder_name.strip().lower()
        target = (Path.home() / "Movies") if low == "videos" else resolve_user_folder(folder_name)
        if not target.is_dir():
            return {"opened": False, "error": f"Folder not found: {target}"}
        proc = subprocess.run(["open", str(target)], capture_output=True, timeout=4, check=False)
        return {"opened": proc.returncode == 0, "path": str(target), "app": "finder"}

    def get_system_health(self, scope: str = "all") -> dict[str, Any]:
        from system.health_monitor import collect_full_health_report

        return collect_full_health_report(scope=scope)

    def send_desktop_notification(self, title: str, message: str) -> dict[str, Any]:
        self._ensure_macos()
        t = title.replace('"', '\\"')
        m = message.replace('"', '\\"')
        proc = subprocess.run(["osascript", "-e", f'display notification "{m}" with title "{t}"'], capture_output=True, timeout=4, check=False)
        return {"sent": proc.returncode == 0, "backend": "osascript"}

    def configure_startup(self, enable: bool) -> dict[str, Any]:
        self._ensure_macos()
        import sys

        plist_path = Path.home() / "Library" / "LaunchAgents" / "com.linuxsujith.apex.plist"
        if not enable:
            if plist_path.is_file():
                subprocess.run(["launchctl", "unload", str(plist_path)], capture_output=True, check=False)
                plist_path.unlink(missing_ok=True)
            return {"ok": True, "enabled": False}

        plist_path.parent.mkdir(parents=True, exist_ok=True)
        if getattr(sys, "frozen", False):
            prog_args = [sys.executable, "--background"]
        else:
            main_py = str(Path(__file__).resolve().parent.parent / "main.py")
            prog_args = [sys.executable, main_py, "--background"]
        data = {
            "Label": "com.linuxsujith.apex",
            "ProgramArguments": prog_args,
            "RunAtLoad": True,
            "KeepAlive": False,
        }
        plist_path.write_bytes(plistlib.dumps(data))
        subprocess.run(["launchctl", "load", str(plist_path)], capture_output=True, check=False)
        return {"ok": True, "enabled": True, "plist": str(plist_path)}

    def lock_screen(self) -> dict[str, Any]:
        self._ensure_macos()
        proc = subprocess.run(
            ["/System/Library/CoreServices/Menu Extras/User.menu/Contents/Resources/CGSession", "-suspend"],
            capture_output=True,
            timeout=4,
            check=False,
        )
        return {"locked": proc.returncode == 0}

    def power_action(self, action: str) -> dict[str, Any]:
        self._ensure_macos()
        act = action.strip().lower()
        if act == "lock":
            return self.lock_screen()
        if act == "suspend":
            proc = subprocess.run(["pmset", "sleepnow"], capture_output=True, check=False)
            return {"accepted": proc.returncode == 0, "action": "suspend"}
        if act == "restart":
            proc = subprocess.run(["osascript", "-e", 'tell application "System Events" to restart'], capture_output=True, check=False)
            return {"accepted": proc.returncode == 0, "action": "restart"}
        if act == "shutdown":
            proc = subprocess.run(["osascript", "-e", 'tell application "System Events" to shut down'], capture_output=True, check=False)
            return {"accepted": proc.returncode == 0, "action": "shutdown"}
        return {"accepted": False, "error": f"Unsupported action: {action}"}

    def check_os_permissions(self) -> dict[str, Any]:
        return {
            "os": "macos",
            "arch": platform.machine(),
            "tested_on_hardware": platform.system().lower() == "darwin",
            "tcc_required": ["Microphone", "Accessibility", "Screen Recording"],
        }
