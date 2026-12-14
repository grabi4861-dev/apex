"""Real-time authorized laptop camera streaming (WebRTC via aiortc + adaptive encrypted WSS fallback)."""

from __future__ import annotations

import asyncio
import base64
import fractions
import logging
import os
import platform
import threading
import time
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger("apex.desktop.camera_stream")

QUALITY_PROFILES: dict[str, dict[str, Any]] = {
    "low": {"width": 480, "height": 360, "fps": 12, "jpeg_quality": 55},
    "medium": {"width": 640, "height": 480, "fps": 18, "jpeg_quality": 68},
    "high": {"width": 1280, "height": 720, "fps": 24, "jpeg_quality": 78},
}


def discover_capture_cameras() -> list[dict[str, str]]:
    """Discover real video capture cameras across Linux/Windows/macOS without activating them."""
    sys_name = platform.system().lower()
    if sys_name == "linux":
        devices = sorted(Path("/dev").glob("video*"))
        primary: list[dict[str, str]] = []
        secondary: list[dict[str, str]] = []
        for dev in devices:
            name = dev.name
            sys_dir = Path(f"/sys/class/video4linux/{name}")
            label = name
            idx_val = "0"
            if (sys_dir / "name").is_file():
                try:
                    label = (sys_dir / "name").read_text(encoding="utf-8", errors="ignore").strip() or name
                except OSError:
                    pass
            if (sys_dir / "index").is_file():
                try:
                    idx_val = (sys_dir / "index").read_text(encoding="utf-8", errors="ignore").strip() or "0"
                except OSError:
                    pass
            entry = {"device": str(dev), "name": label, "index": idx_val}
            if idx_val == "0":
                primary.append(entry)
            else:
                secondary.append(entry)
        return primary if primary else secondary

    if sys_name == "darwin":
        import re
        import shutil
        import subprocess

        if shutil.which("ffmpeg"):
            try:
                proc = subprocess.run(
                    ["ffmpeg", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                out = (proc.stderr or "") + "\n" + (proc.stdout or "")
                found: list[dict[str, str]] = []
                in_video = False
                for line in out.splitlines():
                    if "AVFoundation video devices:" in line:
                        in_video = True
                        continue
                    if "AVFoundation audio devices:" in line:
                        break
                    if in_video:
                        m = re.search(r"\[(\d+)\]\s+(.+)$", line)
                        if m and "Capture screen" not in m.group(2):
                            found.append({"device": m.group(1), "name": m.group(2).strip(), "index": m.group(1)})
                if found:
                    return found
            except Exception:
                pass
        return []
    if sys_name == "windows":
        import re
        import shutil
        import subprocess

        if shutil.which("ffmpeg"):
            try:
                proc = subprocess.run(
                    ["ffmpeg", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                out = (proc.stderr or "") + "\n" + (proc.stdout or "")
                found = []
                for line in out.splitlines():
                    if "(video)" in line:
                        m = re.search(r'"([^"]+)"', line)
                        if m:
                            found.append({"device": f"video={m.group(1)}", "name": m.group(1), "index": str(len(found))})
                if found:
                    return found
            except Exception:
                pass
        return []
    return []


def _open_camera_container(device: str, width: int, height: int, fps: int):
    import av

    sys_name = platform.system().lower()
    if sys_name == "linux":
        return av.open(
            device,
            format="v4l2",
            options={"video_size": f"{width}x{height}", "framerate": str(fps)},
        )
    if sys_name == "darwin":
        return av.open(
            device,
            format="avfoundation",
            options={"framerate": str(fps), "video_size": f"{width}x{height}"},
        )
    return av.open(
        device,
        format="dshow",
        options={"video_size": f"{width}x{height}"},
    )


def build_ice_servers() -> list[dict[str, Any]]:
    """Build ICE (STUN + optional TURN) configuration from environment."""
    stun_url = os.environ.get("APEX_STUN_URL", "stun:stun.l.google.com:19302").strip()
    servers: list[dict[str, Any]] = []
    if stun_url:
        servers.append({"urls": [stun_url]})
    turn_url = os.environ.get("APEX_TURN_URL", "").strip()
    if turn_url:
        entry: dict[str, Any] = {"urls": [turn_url]}
        t_user = os.environ.get("APEX_TURN_USERNAME", "").strip()
        t_pass = os.environ.get("APEX_TURN_CREDENTIAL", "").strip()
        if t_user:
            entry["username"] = t_user
        if t_pass:
            entry["credential"] = t_pass
        servers.append(entry)
    return servers


@dataclass
class ActiveStreamInfo:
    session_id: str
    device_id: str
    camera_device: str
    camera_name: str
    quality: str
    transport: str  # "webrtc" | "wss_frames"
    started_at: float
    frames_sent: int = 0


class LiveCameraStreamManager:
    """Manages explicitly authorized live camera sessions (WebRTC + encrypted WSS adaptive stream)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active_session: Optional[ActiveStreamInfo] = None
        self._stop_event = threading.Event()
        self._stream_thread: Optional[threading.Thread] = None
        self._pc: Any = None
        self._pc_loop: Optional[asyncio.AbstractEventLoop] = None
        self._authorized_devices: dict[str, float] = {}  # device_id -> auth_expires_mono
        self._authorize_callback: Optional[Callable[[dict[str, Any]], bool]] = None
        self.on_indicator_changed: Optional[Callable[[bool, str], None]] = None
        self.is_active = False

    def set_authorize_callback(self, cb: Optional[Callable[[dict[str, Any]], bool]]) -> None:
        self._authorize_callback = cb

    def _emit_indicator(self, active: bool, msg: str) -> None:
        self.is_active = active
        if self.on_indicator_changed:
            try:
                self.on_indicator_changed(active, msg)
            except Exception:
                pass

    def get_status(self) -> dict[str, Any]:
        cams = discover_capture_cameras()
        with self._lock:
            sess = self._active_session
            return {
                "available": bool(cams),
                "cameras": cams,
                "active": self.is_active and sess is not None,
                "active_session": {
                    "session_id": sess.session_id,
                    "device_id": sess.device_id,
                    "camera_device": sess.camera_device,
                    "camera_name": sess.camera_name,
                    "quality": sess.quality,
                    "transport": sess.transport,
                    "frames_sent": sess.frames_sent,
                } if sess else None,
                "ice_servers": build_ice_servers(),
                "webrtc_supported": self._is_webrtc_available(),
            }

    @staticmethod
    def _is_webrtc_available() -> bool:
        try:
            import aiortc  # noqa: F401
            import av  # noqa: F401
            return True
        except Exception:
            return False

    def request_authorization(
        self,
        *,
        device_id: str,
        device_name: str,
        camera_device: Optional[str] = None,
        ttl_seconds: float = 300.0,
    ) -> dict[str, Any]:
        """Require explicit user authorization on laptop before camera hardware can be opened."""
        cams = discover_capture_cameras()
        if not cams:
            return {"ok": False, "available": False, "error": "No camera hardware detected on this laptop."}

        target_cam = next((c for c in cams if c["device"] == camera_device), cams[0])
        now_m = time.monotonic()
        with self._lock:
            exp = self._authorized_devices.get(device_id, 0.0)
            if exp > now_m:
                return {"ok": True, "authorized": True, "camera": target_cam, "expires_in_sec": int(exp - now_m)}

        if self._authorize_callback is not None:
            approved = bool(
                self._authorize_callback({
                    "device_id": device_id,
                    "device_name": device_name,
                    "camera_device": target_cam["device"],
                    "camera_name": target_cam["name"],
                })
            )
            if not approved:
                return {
                    "ok": False,
                    "available": True,
                    "authorized": False,
                    "error": "Live camera request was declined on the laptop.",
                }

        with self._lock:
            self._authorized_devices[device_id] = time.monotonic() + max(30.0, ttl_seconds)
        return {"ok": True, "available": True, "authorized": True, "camera": target_cam}

    def is_device_authorized(self, device_id: str) -> bool:
        with self._lock:
            return self._authorized_devices.get(device_id, 0.0) > time.monotonic()

    def revoke_authorization(self, device_id: str = "") -> None:
        with self._lock:
            if device_id:
                self._authorized_devices.pop(device_id, None)
            else:
                self._authorized_devices.clear()

    def start_wss_stream(
        self,
        *,
        device_id: str,
        device_name: str,
        emit_frame: Callable[[dict[str, Any]], bool],
        camera_device: Optional[str] = None,
        quality: str = "medium",
        require_explicit_auth: bool = True,
    ) -> dict[str, Any]:
        """Start an authorized live encrypted WSS frame stream from the laptop camera."""
        if require_explicit_auth and not self.is_device_authorized(device_id):
            auth_res = self.request_authorization(
                device_id=device_id,
                device_name=device_name,
                camera_device=camera_device,
            )
            if not auth_res.get("ok"):
                return auth_res

        cams = discover_capture_cameras()
        if not cams:
            return {"ok": False, "available": False, "error": "No camera hardware detected on this laptop."}

        target_cam = next((c for c in cams if c["device"] == camera_device), cams[0])
        qual = quality if quality in QUALITY_PROFILES else "medium"

        self.stop_stream(reason="Starting new camera session")

        session_id = f"cam_{uuid.uuid4().hex[:12]}"
        self._stop_event.clear()
        with self._lock:
            self._active_session = ActiveStreamInfo(
                session_id=session_id,
                device_id=device_id,
                camera_device=target_cam["device"],
                camera_name=target_cam["name"],
                quality=qual,
                transport="wss_frames",
                started_at=time.monotonic(),
            )

        self._emit_indicator(
            True,
            f"CAMERA ACTIVE — Live streaming '{target_cam['name']}' to {device_name}",
        )

        self._stream_thread = threading.Thread(
            target=self._run_wss_capture_loop,
            args=(session_id, target_cam, emit_frame),
            name="ApexLiveCameraStream",
            daemon=True,
        )
        self._stream_thread.start()
        return {
            "ok": True,
            "session_id": session_id,
            "camera_device": target_cam["device"],
            "camera_name": target_cam["name"],
            "quality": qual,
            "transport": "wss_frames",
        }

    def set_quality(self, quality: str) -> bool:
        if quality not in QUALITY_PROFILES:
            return False
        with self._lock:
            if self._active_session:
                self._active_session.quality = quality
                return True
        return False

    def stop_stream(self, *, device_id: str = "", reason: str = "Stopped by user") -> dict[str, Any]:
        """Stop any active live camera stream and release the hardware camera immediately."""
        with self._lock:
            if device_id and self._active_session and self._active_session.device_id != device_id:
                return {"ok": True, "stopped": False}
            was_active = self._active_session is not None or self._pc is not None
            self._stop_event.set()

        if self._pc is not None and self._pc_loop is not None:
            try:
                fut = asyncio.run_coroutine_threadsafe(self._pc.close(), self._pc_loop)
                fut.result(timeout=2.0)
            except Exception:
                pass
            self._pc = None

        t = self._stream_thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.5)
        self._stream_thread = None

        with self._lock:
            self._active_session = None

        if was_active:
            self._emit_indicator(False, f"Camera stopped ({reason})")
        return {"ok": True, "stopped": was_active, "reason": reason}

    def _run_wss_capture_loop(
        self,
        session_id: str,
        target_cam: dict[str, str],
        emit_frame: Callable[[dict[str, Any]], bool],
    ) -> None:
        from PIL import Image

        container = None
        try:
            with self._lock:
                qual = self._active_session.quality if self._active_session else "medium"
            prof = QUALITY_PROFILES.get(qual, QUALITY_PROFILES["medium"])
            try:
                container = _open_camera_container(
                    target_cam["device"],
                    prof["width"],
                    prof["height"],
                    prof["fps"],
                )
            except Exception:
                # Retry with driver default resolution if specific size isn't supported
                import av

                sys_name = platform.system().lower()
                fmt = "v4l2" if sys_name == "linux" else ("avfoundation" if sys_name == "darwin" else "dshow")
                container = av.open(target_cam["device"], format=fmt)

            last_sent = 0.0
            for frame in container.decode(video=0):
                if self._stop_event.is_set():
                    break
                with self._lock:
                    sess = self._active_session
                    if sess is None or sess.session_id != session_id:
                        break
                    cur_prof = QUALITY_PROFILES.get(sess.quality, QUALITY_PROFILES["medium"])

                now_m = time.monotonic()
                min_interval = 1.0 / max(4, cur_prof["fps"])
                if (now_m - last_sent) < min_interval:
                    continue

                img = frame.to_image()
                if img.width > cur_prof["width"] or img.height > cur_prof["height"]:
                    img.thumbnail((cur_prof["width"], cur_prof["height"]), Image.Resampling.BILINEAR)

                buf = BytesIO()
                img.save(buf, format="JPEG", quality=cur_prof["jpeg_quality"], optimize=False)
                raw_jpeg = buf.getvalue()
                b64 = base64.b64encode(raw_jpeg).decode("ascii")

                ok = emit_frame({
                    "type": "camera_frame",
                    "session_id": session_id,
                    "camera_name": target_cam["name"],
                    "quality": sess.quality if sess else "medium",
                    "width": img.width,
                    "height": img.height,
                    "ts_ms": int(time.time() * 1000),
                    "image_base64": b64,
                })
                if not ok:
                    break
                last_sent = now_m
                with self._lock:
                    if self._active_session and self._active_session.session_id == session_id:
                        self._active_session.frames_sent += 1
        except Exception as exc:
            logger.warning("Live camera capture ended with error: %s", exc)
            try:
                emit_frame({"type": "camera_error", "session_id": session_id, "error": str(exc)})
            except Exception:
                pass
        finally:
            if container is not None:
                try:
                    container.close()
                except Exception:
                    pass
            with self._lock:
                if self._active_session and self._active_session.session_id == session_id:
                    self._active_session = None
            self._emit_indicator(False, "Camera stopped & released")

    async def handle_webrtc_offer(
        self,
        *,
        device_id: str,
        device_name: str,
        sdp: str,
        sdp_type: str = "offer",
        camera_device: Optional[str] = None,
        quality: str = "medium",
    ) -> dict[str, Any]:
        """Establish an encrypted WebRTC DTLS-SRTP PeerConnection streaming the authorized laptop camera."""
        if not self.is_device_authorized(device_id):
            auth_res = self.request_authorization(
                device_id=device_id,
                device_name=device_name,
                camera_device=camera_device,
            )
            if not auth_res.get("ok"):
                return auth_res

        if not self._is_webrtc_available():
            return {"ok": False, "error": "WebRTC backend (aiortc) not installed on laptop."}

        cams = discover_capture_cameras()
        if not cams:
            return {"ok": False, "available": False, "error": "No camera hardware detected on this laptop."}
        target_cam = next((c for c in cams if c["device"] == camera_device), cams[0])
        qual = quality if quality in QUALITY_PROFILES else "medium"
        prof = QUALITY_PROFILES[qual]

        self.stop_stream(reason="Switching to WebRTC session")

        from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
        import av

        ice_cfg = [
            RTCIceServer(
                urls=srv["urls"],
                username=srv.get("username"),
                credential=srv.get("credential"),
            )
            for srv in build_ice_servers()
        ]
        pc = RTCPeerConnection(configuration=RTCConfiguration(iceServers=ice_cfg))
        session_id = f"rtc_{uuid.uuid4().hex[:12]}"
        container = _open_camera_container(target_cam["device"], prof["width"], prof["height"], prof["fps"])

        class _LiveAvTrack(VideoStreamTrack):
            kind = "video"

            def __init__(self) -> None:
                super().__init__()
                self._iter = container.decode(video=0)
                self._pts = 0
                self._time_base = fractions.Fraction(1, 90000)

            async def recv(self) -> av.VideoFrame:
                pts, time_base = await self.next_timestamp()
                frame = await asyncio.to_thread(next, self._iter)
                frame.pts = pts
                frame.time_base = time_base
                return frame

            def stop(self) -> None:
                super().stop()
                try:
                    container.close()
                except Exception:
                    pass

        track = _LiveAvTrack()
        pc.addTrack(track)

        @pc.on("connectionstatechange")
        async def _on_conn_state() -> None:
            if pc.connectionState in ("failed", "closed", "disconnected"):
                track.stop()
                self._emit_indicator(False, f"WebRTC camera {pc.connectionState}")

        self._pc = pc
        self._pc_loop = asyncio.get_running_loop()
        with self._lock:
            self._active_session = ActiveStreamInfo(
                session_id=session_id,
                device_id=device_id,
                camera_device=target_cam["device"],
                camera_name=target_cam["name"],
                quality=qual,
                transport="webrtc",
                started_at=time.monotonic(),
            )
        self._emit_indicator(True, f"CAMERA ACTIVE (WebRTC) — {target_cam['name']} -> {device_name}")

        await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type=sdp_type))
        answer = await pc.createAnswer()
        await pc.setLocalDescription(answer)

        return {
            "ok": True,
            "session_id": session_id,
            "sdp": pc.localDescription.sdp,
            "type": pc.localDescription.type,
            "camera_name": target_cam["name"],
            "ice_servers": build_ice_servers(),
        }
