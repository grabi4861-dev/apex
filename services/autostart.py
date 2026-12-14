"""Systemd user service management for APEX automatic login startup and background control."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.config import BASE_DIR

SERVICE_NAME = "apex-agent.service"
SYSTEMD_USER_DIR = Path.home() / ".config" / "systemd" / "user"


def build_systemd_unit(python_exe: str | None = None, workdir: Path | None = None) -> str:
    wd = (workdir or BASE_DIR).resolve()
    py = python_exe or str(wd / ".venv" / "bin" / "python")
    if not Path(py).exists():
        py = sys.executable
    main_py = wd / "main.py"
    return (
        "[Unit]\n"
        "Description=APEX — Autonomous Personal Executive Background Service\n"
        "After=graphical-session.target pipewire.service pipewire-pulse.service\n"
        "Wants=pipewire.service\n"
        "PartOf=graphical-session.target\n"
        "StartLimitIntervalSec=60\n"
        "StartLimitBurst=5\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={wd}\n"
        f"ExecStart={py} {main_py} --background\n"
        "Restart=on-failure\n"
        "RestartSec=4\n"
        "TimeoutStopSec=10\n"
        "KillMode=process\n"
        "Environment=PYTHONUNBUFFERED=1\n\n"
        "[Install]\n"
        "WantedBy=graphical-session.target\n"
    )


def get_service_file_path(user_dir: Path | None = None) -> Path:
    return (user_dir or SYSTEMD_USER_DIR) / SERVICE_NAME


def is_running_under_systemd() -> bool:
    """Return True when the current process was launched by systemd."""
    return bool(os.environ.get("INVOCATION_ID"))


def _run_systemctl(*args: str, timeout: float = 8.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["systemctl", "--user", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def ensure_systemd_unit(user_dir: Path | None = None) -> Path:
    target_dir = user_dir or SYSTEMD_USER_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    unit_path = get_service_file_path(target_dir)
    unit_path.write_text(build_systemd_unit(), encoding="utf-8")
    if shutil.which("systemctl"):
        _run_systemctl("daemon-reload")
    return unit_path


def get_autostart_status(user_dir: Path | None = None) -> dict[str, Any]:
    if user_dir is None and platform.system().lower() != "linux":
        return {
            "installed": False,
            "enabled": False,
            "active": False,
            "substate": "native_os",
            "main_pid": os.getpid(),
            "unit_path": "",
            "service_name": platform.system(),
        }
    unit_path = get_service_file_path(user_dir)
    installed = unit_path.is_file()
    enabled = False
    active = False
    substate = "inactive"
    main_pid = 0

    if installed and shutil.which("systemctl"):
        p1 = _run_systemctl("is-enabled", SERVICE_NAME, timeout=3.0)
        enabled = p1.returncode == 0 and p1.stdout.strip() == "enabled"

        p2 = _run_systemctl("is-active", SERVICE_NAME, timeout=3.0)
        active = p2.returncode == 0 and p2.stdout.strip() == "active"

        p3 = _run_systemctl(
            "show",
            SERVICE_NAME,
            "--property=ActiveState,SubState,MainPID",
            "--no-pager",
            timeout=3.0,
        )
        if p3.returncode == 0:
            for line in p3.stdout.splitlines():
                if line.startswith("SubState="):
                    substate = line.split("=", 1)[1].strip() or substate
                elif line.startswith("MainPID="):
                    try:
                        main_pid = int(line.split("=", 1)[1].strip())
                    except ValueError:
                        main_pid = 0

    return {
        "installed": installed,
        "enabled": enabled,
        "active": active,
        "substate": substate,
        "main_pid": main_pid,
        "unit_path": str(unit_path),
        "service_name": SERVICE_NAME,
    }


def enable_autostart(user_dir: Path | None = None, start_now: bool = False) -> dict[str, Any]:
    sys_name = platform.system().lower()
    if user_dir is None and sys_name in ("windows", "darwin"):
        from platform_adapters import get_platform_adapter

        return get_platform_adapter().configure_startup(True)

    unit_path = ensure_systemd_unit(user_dir)
    if not shutil.which("systemctl"):
        return {"ok": True, "unit_path": str(unit_path), "note": "Unit written; systemctl not available."}

    args = ["enable", "--now", SERVICE_NAME] if start_now else ["enable", SERVICE_NAME]
    res = _run_systemctl(*args, timeout=10.0)
    return {
        "ok": res.returncode == 0,
        "unit_path": str(unit_path),
        "stdout": res.stdout.strip(),
        "stderr": res.stderr.strip(),
    }


def disable_autostart(user_dir: Path | None = None, stop_now: bool = False) -> dict[str, Any]:
    sys_name = platform.system().lower()
    if user_dir is None and sys_name in ("windows", "darwin"):
        from platform_adapters import get_platform_adapter

        return get_platform_adapter().configure_startup(False)

    unit_path = get_service_file_path(user_dir)
    stdout = ""
    stderr = ""
    ok = True
    if shutil.which("systemctl"):
        args = ["disable", "--now", SERVICE_NAME] if stop_now else ["disable", SERVICE_NAME]
        res = _run_systemctl(*args, timeout=10.0)
        ok = res.returncode == 0
        stdout = res.stdout.strip()
        stderr = res.stderr.strip()
        if not stop_now and unit_path.is_file():
            # Keep unit file or remove? Remove unit file only if user explicitly disables AND stops
            pass
        _run_systemctl("daemon-reload")
    if stop_now and unit_path.is_file():
        unit_path.unlink()
    return {"ok": ok, "disabled": True, "stdout": stdout, "stderr": stderr}


def start_service(user_dir: Path | None = None) -> dict[str, Any]:
    if user_dir is None and platform.system().lower() != "linux":
        return {"ok": False, "error": "Background systemd service control is Linux-only; use native OS startup on Windows/macOS."}
    ensure_systemd_unit(user_dir)
    if not shutil.which("systemctl"):
        return {"ok": False, "error": "systemctl is not available."}
    res = _run_systemctl("start", SERVICE_NAME, timeout=10.0)
    return {"ok": res.returncode == 0, "stdout": res.stdout.strip(), "stderr": res.stderr.strip()}


def stop_service() -> dict[str, Any]:
    if platform.system().lower() != "linux":
        return {"ok": False, "error": "Background systemd service control is Linux-only."}
    if not shutil.which("systemctl"):
        return {"ok": False, "error": "systemctl is not available."}
    # Never block the service's own main thread waiting for systemd to stop this very process
    st = get_autostart_status()
    if is_running_under_systemd() or st.get("main_pid") == os.getpid():
        subprocess.Popen(
            ["systemctl", "--user", "stop", SERVICE_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "stdout": "Stop requested asynchronously.", "stderr": ""}
    res = _run_systemctl("stop", SERVICE_NAME, timeout=10.0)
    return {"ok": res.returncode == 0, "stdout": res.stdout.strip(), "stderr": res.stderr.strip()}


def restart_service(user_dir: Path | None = None) -> dict[str, Any]:
    if user_dir is None and platform.system().lower() != "linux":
        return {"ok": False, "error": "Background systemd service control is Linux-only."}
    ensure_systemd_unit(user_dir)
    if not shutil.which("systemctl"):
        return {"ok": False, "error": "systemctl is not available."}
    st = get_autostart_status(user_dir)
    if is_running_under_systemd() or st.get("main_pid") == os.getpid():
        subprocess.Popen(
            ["systemctl", "--user", "restart", SERVICE_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "stdout": "Restart requested asynchronously.", "stderr": ""}
    res = _run_systemctl("restart", SERVICE_NAME, timeout=12.0)
    return {"ok": res.returncode == 0, "stdout": res.stdout.strip(), "stderr": res.stderr.strip()}


def spawn_detached_restart(background: bool = False) -> None:
    """Trigger a safe restart either via systemd user service or detached process respawn."""
    sys_name = platform.system().lower()
    if sys_name == "linux" and shutil.which("systemctl"):
        st = get_autostart_status()
        if st.get("active") or is_running_under_systemd():
            subprocess.Popen(
                ["systemctl", "--user", "restart", SERVICE_NAME],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return

    if getattr(sys, "frozen", False):
        args = [sys.executable]
        cwd = str(Path(sys.executable).resolve().parent)
    else:
        wd = BASE_DIR.resolve()
        py = str(wd / ".venv" / "bin" / "python")
        if sys_name == "windows":
            py_win = str(wd / ".venv" / "Scripts" / "python.exe")
            py = py_win if Path(py_win).exists() else sys.executable
        elif not Path(py).exists():
            py = sys.executable
        args = [py, str(wd / "main.py")]
        cwd = str(wd)

    if background:
        args.append("--background")

    if sys_name == "windows":
        cmd_str = " ".join(f'"{a}"' for a in args)
        subprocess.Popen(
            ["cmd", "/c", f"timeout /t 1 /nobreak >nul & start \"\" {cmd_str}"],
            cwd=cwd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return

    # Small shell delay lets current instance release single-instance lock cleanly before respawn
    subprocess.Popen(
        [
            "/bin/sh",
            "-c",
            'sleep 0.6; exec "$@"',
            "apex-restart",
            *args,
        ],
        cwd=cwd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
