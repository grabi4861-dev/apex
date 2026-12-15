"""Windows 10/11 platform adapter (Start Menu / Registry / Win32 / Task Scheduler / PowerShell)."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil

from platform_adapters.base import PlatformAdapter, PlatformCapabilities


class WindowsPlatformAdapter(PlatformAdapter):
    """Windows 10/11 OS adapter. Implemented cleanly; requires native Windows host verification."""

    @property
    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            os_family="windows",
            display_name="Windows 10 / 11",
            tested_on_hardware=sys.platform == "win32",
            notes="Uses Start Menu .lnk discovery, Win32 user32/PowerShell window & notification APIs, and HKCU Run/Startup.",
            permissions_required=["microphone_privacy_setting"],
        )

    @staticmethod
    def _ensure_windows() -> None:
        if platform.system().lower() != "windows":
            raise RuntimeError("WindowsPlatformAdapter requires a Windows host.")

    def list_installed_apps(self, query: str = "", limit: int = 80) -> list[dict[str, str]]:
        if platform.system().lower() != "windows":
            return []
        q = query.strip().lower()
        roots = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        found: list[dict[str, str]] = []
        seen: set[str] = set()
        for root in roots:
            if not root.is_dir():
                continue
            for lnk in root.rglob("*.lnk"):
                name = lnk.stem
                if name.lower() in seen or "uninstall" in name.lower():
                    continue
                if q and q not in name.lower():
                    continue
                seen.add(name.lower())
                found.append({"name": name, "exec": str(lnk), "source": "start_menu"})
                if len(found) >= limit:
                    return found

        builtins = [
            ("Notepad", "notepad.exe"),
            ("Calculator", "calc.exe"),
            ("File Explorer", "explorer.exe"),
            ("Command Prompt", "cmd.exe"),
            ("Windows PowerShell", "powershell.exe"),
            ("Windows Terminal", "wt.exe"),
            ("Settings", "ms-settings:"),
        ]
        for name, exe in builtins:
            if name.lower() in seen:
                continue
            if q and q not in name.lower() and q not in exe.lower():
                continue
            if exe.endswith(":") or shutil.which(exe):
                seen.add(name.lower())
                found.append({"name": name, "exec": exe, "source": "windows_builtin"})
                if len(found) >= limit:
                    break

        # Discover major Windows browsers & productivity apps dynamically across Program Files / LocalAppData
        known_win_apps = [
            ("Google Chrome", [
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
                Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
                Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            ]),
            ("Microsoft Edge", [
                Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
            ]),
            ("Firefox", [
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Mozilla Firefox/firefox.exe",
            ]),
            ("Visual Studio Code", [
                Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/Code.exe",
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft VS Code/Code.exe",
            ]),
        ]
        for app_label, cands in known_win_apps:
            if app_label.lower() in seen:
                continue
            if q and q not in app_label.lower():
                continue
            hit = next((str(p) for p in cands if p.is_file()), None)
            if hit:
                seen.add(app_label.lower())
                found.append({"name": app_label, "exec": hit, "source": "program_files"})
                if len(found) >= limit:
                    break
        return found

    def _resolve_browser_exec(self) -> str:
        for bname in ("Google Chrome", "Microsoft Edge", "Firefox", "Brave"):
            hits = self.list_installed_apps(query=bname, limit=1)
            if hits:
                return hits[0]["exec"]
        return "https://www.google.com"

    def launch_app(self, app_name: str, args: list[str] | None = None) -> dict[str, Any]:
        self._ensure_windows()
        q = app_name.strip()
        low = q.lower()
        if low in ("browser", "web browser", "my browser"):
            launch_target = self._resolve_browser_exec()
            display_name = "Browser"
        elif low in ("email", "my email", "mail"):
            launch_target = "mailto:"
            display_name = "Mail"
        else:
            aliases = {
                "google chrome": "chrome",
                "chrome": "chrome",
                "terminal": "wt",
                "files": "explorer",
                "file manager": "explorer",
                "settings": "ms-settings:",
                "system settings": "ms-settings:",
                "edge": "msedge",
                "calculator": "calc",
            }
            target = aliases.get(low, q)
            matches = self.list_installed_apps(query=q, limit=1)
            launch_target = matches[0]["exec"] if matches else target
            display_name = matches[0]["name"] if matches else q
        try:
            if args:
                proc = subprocess.Popen([launch_target, *args], start_new_session=True)
                return {"launched": True, "verified": True, "name": display_name, "pid": proc.pid, "method": "win_subprocess"}
            os.startfile(launch_target)  # type: ignore[attr-defined]
            return {"launched": True, "verified": True, "name": display_name, "method": "os_startfile"}
        except Exception as exc:
            return {"launched": False, "verified": False, "error": str(exc)}

    def close_app(self, app_name: str) -> dict[str, Any]:
        self._ensure_windows()
        q = app_name.strip().lower()
        alias_procs = {
            "google chrome": ("chrome.exe", "chrome"),
            "chrome": ("chrome.exe", "chrome"),
            "browser": ("chrome.exe", "msedge.exe", "firefox.exe"),
            "edge": ("msedge.exe", "msedge"),
            "firefox": ("firefox.exe", "firefox"),
            "notepad": ("notepad.exe",),
            "calculator": ("calculatorapp.exe", "calc.exe"),
        }
        terms = alias_procs.get(q, (q,))
        protected = {"explorer.exe", "svchost.exe", "csrss.exe", "wininit.exe", "services.exe", "lsass.exe", "apex.exe"}
        closed = 0
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = str(proc.info.get("name") or "").lower()
                if pname in protected or proc.pid == os.getpid():
                    continue
                if any(t in pname for t in terms):
                    proc.terminate()
                    closed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return {"closed": closed, "verified": closed > 0, "app": app_name}

    def list_open_windows(self) -> list[dict[str, Any]]:
        if platform.system().lower() != "windows":
            return []
        script = "Get-Process | Where-Object {$_.MainWindowTitle -ne ''} | Select-Object ProcessName,MainWindowTitle,Id | ConvertTo-Json"
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=4, check=False)
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        import json

        raw = json.loads(proc.stdout)
        items = raw if isinstance(raw, list) else [raw]
        return [{"app": str(i.get("ProcessName") or ""), "pid": int(i.get("Id") or 0), "windows": [str(i.get("MainWindowTitle") or "")]} for i in items]

    def focus_window(self, query: str) -> dict[str, Any]:
        self._ensure_windows()
        q = query.strip().replace("'", "''")
        ps = f"$ws = New-Object -ComObject WScript.Shell; $ws.AppActivate('{q}')"
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=3, check=False)
        return {"focused": proc.returncode == 0 and "True" in proc.stdout, "query": query}

    def _win32_show_window(self, title_query: str, sw_cmd: int) -> bool:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        q = title_query.strip().lower()
        if not q:
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                user32.ShowWindow(hwnd, sw_cmd)
                return True
            return False

        matched: list[int] = []
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lp):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if q in buf.value.lower():
                        matched.append(hwnd)
            return True

        user32.EnumWindows(EnumWindowsProc(_cb), 0)
        if not matched:
            return False
        user32.ShowWindow(matched[0], sw_cmd)
        if sw_cmd in (3, 9):
            user32.SetForegroundWindow(matched[0])
        return True

    def minimize_window(self, query: str = "") -> dict[str, Any]:
        self._ensure_windows()
        ok = self._win32_show_window(query, 6)  # SW_MINIMIZE
        return {"minimized": ok, "method": "win32_user32", "query": query or "active"}

    def maximize_window(self, query: str = "") -> dict[str, Any]:
        self._ensure_windows()
        ok = self._win32_show_window(query, 3)  # SW_MAXIMIZE
        return {"maximized": ok, "method": "win32_user32", "query": query or "active"}

    def restore_window(self, query: str = "") -> dict[str, Any]:
        self._ensure_windows()
        ok = self._win32_show_window(query, 9)  # SW_RESTORE
        return {"restored": ok, "method": "win32_user32", "query": query or "active"}

    def switch_window(self, target: str = "") -> dict[str, Any]:
        self._ensure_windows()
        if target.strip():
            return self.focus_window(target)
        from desktop.keyboard import press_hotkey

        return press_hotkey(["alt", "tab"])

    def minimize_all_windows(self) -> dict[str, Any]:
        self._ensure_windows()
        ps = "(New-Object -ComObject Shell.Application).MinimizeAll()"
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=3, check=False)
        return {"minimized_all": proc.returncode == 0}

    def open_folder(self, folder_name: str) -> dict[str, Any]:
        self._ensure_windows()
        from system.files import resolve_user_folder

        target = resolve_user_folder(folder_name)
        if not target.is_dir():
            return {"opened": False, "error": f"Folder not found: {target}"}
        os.startfile(str(target))  # type: ignore[attr-defined]
        return {"opened": True, "path": str(target), "app": "explorer"}

    def get_system_health(self, scope: str = "all") -> dict[str, Any]:
        from system.health_monitor import collect_full_health_report

        return collect_full_health_report(scope=scope)

    def send_desktop_notification(self, title: str, message: str) -> dict[str, Any]:
        self._ensure_windows()
        t = title.replace("'", "''")
        m = message.replace("'", "''")
        ps = (
            "try { "
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
            "$tpl = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
            f"$nodes = $tpl.GetElementsByTagName('text'); $nodes[0].AppendChild($tpl.CreateTextNode('{t}')) | Out-Null; $nodes[1].AppendChild($tpl.CreateTextNode('{m}')) | Out-Null; "
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($tpl); "
            "$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'; "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast); "
            "exit 0 } catch { exit 1 }"
        )
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=5, check=False)
        return {"sent": proc.returncode == 0, "backend": "windows_toast"}

    def configure_startup(self, enable: bool) -> dict[str, Any]:
        self._ensure_windows()
        import sys
        import winreg  # type: ignore

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                if getattr(sys, "frozen", False):
                    cmd_val = f'"{sys.executable}" --background'
                else:
                    main_py = Path(__file__).resolve().parent.parent / "main.py"
                    cmd_val = f'"{sys.executable}" "{main_py}" --background'
                winreg.SetValueEx(key, "APEX", 0, winreg.REG_SZ, cmd_val)
                return {"ok": True, "enabled": True}
            try:
                winreg.DeleteValue(key, "APEX")
            except FileNotFoundError:
                pass
            return {"ok": True, "enabled": False}

    def lock_screen(self) -> dict[str, Any]:
        self._ensure_windows()
        ok = bool(ctypes.windll.user32.LockWorkStation())  # type: ignore[attr-defined]
        return {"locked": ok}

    def power_action(self, action: str) -> dict[str, Any]:
        self._ensure_windows()
        act = action.strip().lower()
        if act == "lock":
            return self.lock_screen()
        if act == "suspend":
            proc = subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], check=False)
            return {"accepted": proc.returncode == 0, "action": "suspend"}
        if act == "restart":
            proc = subprocess.run(["shutdown", "/r", "/t", "2"], check=False)
            return {"accepted": proc.returncode == 0, "action": "restart"}
        if act == "shutdown":
            proc = subprocess.run(["shutdown", "/s", "/t", "2"], check=False)
            return {"accepted": proc.returncode == 0, "action": "shutdown"}
        return {"accepted": False, "error": f"Unsupported action: {action}"}

    def check_os_permissions(self) -> dict[str, Any]:
        mic_consent = "unknown"
        cam_consent = "unknown"
        if sys.platform == "win32":
            try:
                import winreg  # type: ignore

                for sub, key_name in (("microphone", "mic"), ("webcam", "cam")):
                    try:
                        with winreg.OpenKey(
                            winreg.HKEY_CURRENT_USER,
                            rf"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{sub}",
                        ) as k:
                            val, _ = winreg.QueryValueEx(k, "Value")
                            if key_name == "mic":
                                mic_consent = str(val)
                            else:
                                cam_consent = str(val)
                    except OSError:
                        pass
            except Exception:
                pass
        return {
            "os": "windows",
            "tested_on_hardware": sys.platform == "win32",
            "microphone_consent": mic_consent,
            "camera_consent": cam_consent,
            "note": (
                "If Microphone or Camera is Deny, open Windows Settings > Privacy & security > Microphone/Camera "
                "and enable 'Let desktop apps access your microphone/camera'."
            ),
        }
