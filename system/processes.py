"""Process inspection, suspicious process flagging, and systemd service listing."""

from __future__ import annotations

import platform
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

import psutil


@dataclass(frozen=True)
class ProcessEntry:
    pid: int
    name: str
    username: str
    cpu_percent: float
    memory_mb: float
    status: str
    cmdline: str
    suspicious_reason: str = ""


def list_processes(limit: int = 35, sort_by: str = "cpu") -> list[ProcessEntry]:
    entries: list[ProcessEntry] = []
    for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_info", "status", "cmdline", "exe"]):
        try:
            info = proc.info
            mem_info = info.get("memory_info")
            mem_mb = round((mem_info.rss / (1024**2)), 1) if mem_info else 0.0
            cmd = " ".join(info.get("cmdline") or [])[:160]
            exe = str(info.get("exe") or "")
            suspicious = ""
            if "(deleted)" in exe:
                suspicious = "Executable deleted from disk while running"
            elif exe.startswith("/tmp/") or exe.startswith("/dev/shm/"):
                suspicious = "Running from temporary/volatile directory"

            entries.append(
                ProcessEntry(
                    pid=int(info["pid"]),
                    name=str(info.get("name") or ""),
                    username=str(info.get("username") or ""),
                    cpu_percent=round(float(info.get("cpu_percent") or 0.0), 1),
                    memory_mb=mem_mb,
                    status=str(info.get("status") or ""),
                    cmdline=cmd,
                    suspicious_reason=suspicious,
                )
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    key_fn = (lambda e: e.memory_mb) if sort_by == "memory" else (lambda e: e.cpu_percent)
    entries.sort(key=key_fn, reverse=True)
    return entries[:limit]


def list_systemd_services(limit: int = 40) -> list[dict[str, Any]]:
    sys_name = platform.system().lower()
    if sys_name.startswith("win") and hasattr(psutil, "win_service_iter"):
        services: list[dict[str, Any]] = []
        try:
            for svc in psutil.win_service_iter():
                try:
                    info = svc.as_dict()
                    services.append(
                        {
                            "unit": str(info.get("name") or ""),
                            "load": str(info.get("start_type") or "auto"),
                            "active": str(info.get("status") or ""),
                            "sub": str(info.get("username") or ""),
                            "description": str(info.get("display_name") or ""),
                        }
                    )
                    if len(services) >= limit:
                        break
                except Exception:
                    continue
        except Exception:
            pass
        return services

    if sys_name == "darwin" and shutil.which("launchctl"):
        try:
            proc = subprocess.run(
                ["launchctl", "list"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            services = []
            for line in proc.stdout.splitlines()[1:]:
                parts = line.split("\t", 2)
                if len(parts) == 3:
                    pid_s, status_s, label = parts
                    services.append(
                        {
                            "unit": label,
                            "load": "loaded",
                            "active": "running" if pid_s != "-" else "idle",
                            "sub": f"pid={pid_s}" if pid_s != "-" else f"rc={status_s}",
                            "description": "macOS LaunchAgent / Daemon",
                        }
                    )
                    if len(services) >= limit:
                        break
            return services
        except Exception:
            return []

    if not shutil.which("systemctl"):
        return []

    try:
        proc = subprocess.run(
            ["systemctl", "list-units", "--type=service", "--no-pager", "--plain", "--no-legend"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except Exception:
        return []
    services = []
    for line in proc.stdout.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4:
            services.append(
                {
                    "unit": parts[0],
                    "load": parts[1],
                    "active": parts[2],
                    "sub": parts[3],
                    "description": parts[4] if len(parts) > 4 else "",
                }
            )
            if len(services) >= limit:
                break
    return services
