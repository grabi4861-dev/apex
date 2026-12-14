"""Detailed Linux system resource monitoring via psutil."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Optional

import psutil


@dataclass(frozen=True)
class SystemSnapshot:
    cpu_percent: float
    per_core_percent: list[float]
    load_avg_1m: float
    ram_used_gb: float
    ram_total_gb: float
    ram_percent: float
    swap_used_gb: float
    swap_total_gb: float
    disk_used_gb: float
    disk_total_gb: float
    disk_percent: float
    net_sent_mb: float
    net_recv_mb: float
    battery_percent: Optional[float]
    battery_plugged: Optional[bool]
    uptime_hours: float


def get_system_snapshot() -> SystemSnapshot:
    cpu = psutil.cpu_percent(interval=0.05)
    per_core = psutil.cpu_percent(interval=None, percpu=True)
    load_1m = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    disk = psutil.disk_usage(os.path.abspath(os.sep))
    net = psutil.net_io_counters()
    bat_fn = getattr(psutil, "sensors_battery", None)
    try:
        bat = bat_fn() if bat_fn is not None else None
    except Exception:
        bat = None
    uptime_sec = max(0.0, time.time() - psutil.boot_time())

    return SystemSnapshot(
        cpu_percent=round(cpu, 1),
        per_core_percent=[round(c, 1) for c in per_core],
        load_avg_1m=round(load_1m, 2),
        ram_used_gb=round(vm.used / (1024**3), 2),
        ram_total_gb=round(vm.total / (1024**3), 2),
        ram_percent=round(vm.percent, 1),
        swap_used_gb=round(sm.used / (1024**3), 2),
        swap_total_gb=round(sm.total / (1024**3), 2),
        disk_used_gb=round(disk.used / (1024**3), 1),
        disk_total_gb=round(disk.total / (1024**3), 1),
        disk_percent=round(disk.percent, 1),
        net_sent_mb=round(net.bytes_sent / (1024**2), 2),
        net_recv_mb=round(net.bytes_recv / (1024**2), 2),
        battery_percent=round(bat.percent, 1) if bat else None,
        battery_plugged=bool(bat.power_plugged) if bat else None,
        uptime_hours=round(uptime_sec / 3600.0, 2),
    )
