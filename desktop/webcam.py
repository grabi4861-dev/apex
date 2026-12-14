"""Authorized single-frame webcam security snapshot with visible indicator, cancel, and retention cleanup."""

from __future__ import annotations

import base64
import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import TEMP_DIR

logger = logging.getLogger("apex.desktop.webcam")

SNAPSHOT_DIR = TEMP_DIR / "webcam_snapshots"


def list_cameras() -> list[dict[str, str]]:
    """Detect connected video capture devices cleanly without activating them."""
    from desktop.camera_stream import discover_capture_cameras

    return discover_capture_cameras()


class WebcamSnapshotManager:
    """Explicitly authorized single-frame webcam capture (never silent, never continuous)."""

    def __init__(self, snapshot_dir: Optional[Path] = None, retention_minutes: int = 15) -> None:
        self.snapshot_dir = snapshot_dir or SNAPSHOT_DIR
        self.retention_minutes = max(1, int(retention_minutes))
        self.is_active = False
        self._cancel_flag = threading.Event()
        self.on_indicator_changed: Optional[Callable[[bool, str], None]] = None

    def _emit_indicator(self, active: bool, message: str) -> None:
        self.is_active = active
        if self.on_indicator_changed:
            try:
                self.on_indicator_changed(active, message)
            except Exception:
                pass

    def cancel(self) -> None:
        """Immediately cancel an ongoing or pending webcam snapshot."""
        self._cancel_flag.set()
        self._emit_indicator(False, "Webcam snapshot cancelled.")

    def purge_expired_snapshots(self) -> int:
        if not self.snapshot_dir.is_dir():
            return 0
        cutoff = time.time() - (self.retention_minutes * 60.0)
        removed = 0
        for p in self.snapshot_dir.glob("apex_cam_*.jpg"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    removed += 1
            except OSError:
                pass
        return removed

    def capture_single_snapshot(
        self,
        *,
        device: Optional[str] = None,
        authorize_cb: Optional[Callable[[], bool]] = None,
        warmup_delay_sec: float = 0.6,
    ) -> dict[str, Any]:
        """Capture one single snapshot only after explicit authorization, showing a visible indicator."""
        self.purge_expired_snapshots()
        cams = list_cameras()
        if not cams:
            return {"ok": False, "available": False, "error": "No webcam device detected on this laptop."}

        if not shutil.which("ffmpeg"):
            return {"ok": False, "available": True, "error": "ffmpeg is required to capture a webcam frame."}

        self._cancel_flag.clear()
        target_dev = device or cams[0]["device"]

        if authorize_cb is not None and not authorize_cb():
            return {"ok": False, "available": True, "cancelled": True, "error": "Webcam snapshot declined by user."}

        self._emit_indicator(True, f"CAMERA ACTIVE — Capturing authorized security snapshot ({target_dev})")
        try:
            # Brief visible indicator grace window so user can cancel immediately if needed
            deadline = time.monotonic() + max(0.0, warmup_delay_sec)
            while time.monotonic() < deadline:
                if self._cancel_flag.is_set():
                    return {"ok": False, "available": True, "cancelled": True, "error": "Webcam snapshot cancelled."}
                time.sleep(0.05)

            self.snapshot_dir.mkdir(parents=True, exist_ok=True)
            out_path = self.snapshot_dir / f"apex_cam_{int(time.time() * 1000)}.jpg"
            import platform

            sys_name = platform.system().lower()
            fmt = "v4l2" if sys_name == "linux" else "avfoundation" if sys_name == "darwin" else "dshow"
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f", fmt,
                    "-i", target_dev,
                    "-frames:v", "1",
                    "-q:v", "4",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
                timeout=8.0,
                check=False,
            )
            if self._cancel_flag.is_set():
                if out_path.is_file():
                    out_path.unlink(missing_ok=True)
                return {"ok": False, "available": True, "cancelled": True, "error": "Webcam snapshot cancelled."}

            if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
                err = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["Camera capture failed."]
                return {"ok": False, "available": True, "error": err[0]}

            raw = out_path.read_bytes()
            return {
                "ok": True,
                "available": True,
                "device": target_dev,
                "camera_name": cams[0]["name"],
                "path": str(out_path),
                "size_bytes": len(raw),
                "retention_minutes": self.retention_minutes,
                "image_base64": base64.b64encode(raw).decode("ascii"),
            }
        except Exception as exc:
            return {"ok": False, "available": True, "error": f"Webcam capture error: {exc}"}
        finally:
            self._emit_indicator(False, "Webcam idle")
