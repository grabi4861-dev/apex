"""QR pairing sessions, non-blocking laptop approval, token-hash authentication, and device revocation."""

from __future__ import annotations

import hashlib
import hmac
import json
import platform
import secrets
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from io import BytesIO
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from memory.database import DatabaseManager

_LAPTOP_ID_STATE_KEY = "apex_remote_laptop_id"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass
class PairingSession:
    pair_token: str
    short_code: str
    payload: dict[str, Any]
    payload_json: str
    expires_at_mono: float
    expires_at_iso: str
    used: bool = False


@dataclass
class PendingPairingRequest:
    request_id: str
    poll_secret: str
    device_id: str
    device_name: str
    device_model: str
    client_ip: str
    created_at_mono: float
    expires_at_mono: float
    device_e2ee_pub: str = ""
    status: str = "pending"  # pending | approved | declined | expired
    result_payload: dict[str, Any] = field(default_factory=dict)
    event: threading.Event = field(default_factory=threading.Event)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "device_model": self.device_model,
            "client_ip": self.client_ip,
            "status": self.status,
            "expires_in_sec": max(0, int(round(self.expires_at_mono - time.monotonic()))),
        }


@dataclass
class PairedDevice:
    device_id: str
    device_name: str
    device_model: str
    session_expires_at: str
    created_at: str
    last_seen_at: str
    revoked: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "device_name": self.device_name,
            "device_model": self.device_model,
            "session_expires_at": self.session_expires_at,
            "created_at": self.created_at,
            "last_seen_at": self.last_seen_at,
            "revoked": self.revoked,
        }


def get_or_create_laptop_id(db: DatabaseManager) -> str:
    existing = db.get_state(_LAPTOP_ID_STATE_KEY)
    if existing:
        return existing
    lid = f"apex-{uuid.uuid4().hex[:12]}"
    db.set_state(_LAPTOP_ID_STATE_KEY, lid)
    return lid


def render_qr_png_bytes(payload_json: str) -> bytes:
    """Render a crisp, high-contrast QR code PNG with a wide quiet zone for reliable phone scanning."""
    import qrcode

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=12,
        border=4,
    )
    qr.add_data(payload_json)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#000000", back_color="#FFFFFF")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class RemoteAuthManager:
    """Manages short-lived QR pairing tokens, non-blocking approvals, and SHA-256 device sessions."""

    def __init__(
        self,
        db: DatabaseManager,
        timezone_name: str = "Asia/Kolkata",
        session_days: int = 30,
    ) -> None:
        self.db = db
        self.timezone = ZoneInfo(timezone_name)
        self.session_days = max(1, min(365, session_days))
        self.laptop_id = get_or_create_laptop_id(db)
        self.laptop_name = socket.gethostname() or "APEX-Laptop"
        self.spki_sha256: str = ""
        self.e2ee_pub_b64: str = ""
        self._lock = threading.RLock()
        self._active_pair: Optional[PairingSession] = None
        self._pending_requests: dict[str, PendingPairingRequest] = {}
        self._approval_callback: Optional[Callable[[dict[str, Any]], bool]] = None
        self._on_pending_callback: Optional[Callable[[dict[str, Any]], None]] = None
        self._on_paired_callback: Optional[Callable[[dict[str, Any]], None]] = None
        self._on_expired_callback: Optional[Callable[[str], None]] = None
        self._last_session_status: str = "idle"  # idle | waiting_scan | pending_approval | approved | cancelled | expired

    def set_approval_callback(self, cb: Optional[Callable[[dict[str, Any]], bool]]) -> None:
        self._approval_callback = cb

    def set_on_pending_callback(self, cb: Optional[Callable[[dict[str, Any]], None]]) -> None:
        self._on_pending_callback = cb

    def set_on_paired_callback(self, cb: Optional[Callable[[dict[str, Any]], None]]) -> None:
        self._on_paired_callback = cb

    def set_on_expired_callback(self, cb: Optional[Callable[[str], None]]) -> None:
        self._on_expired_callback = cb

    def get_active_pairing_summary(self) -> Optional[dict[str, Any]]:
        expired_notify = False
        with self._lock:
            sess = self._active_pair
            if sess is None or sess.used:
                return None
            remaining = sess.expires_at_mono - time.monotonic()
            if remaining <= 0:
                self._active_pair = None
                self._last_session_status = "expired"
                expired_notify = True
            else:
                return {
                    "short_code": sess.short_code,
                    "expires_at": sess.expires_at_iso,
                    "remaining_seconds": max(0, int(remaining)),
                    "payload": sess.payload,
                }
        if expired_notify and self._on_expired_callback is not None:
            try:
                self._on_expired_callback("QR pairing session expired.")
            except Exception:
                pass
        return None

    def cancel_pairing_session(self) -> dict[str, Any]:
        """Cancel the active QR pairing session and any pending unapproved pairing requests immediately."""
        cancelled_pending = 0
        had_active = False
        with self._lock:
            if self._active_pair is not None:
                had_active = True
                self._active_pair.used = True
                self._active_pair = None
            for req in self._pending_requests.values():
                if req.status == "pending":
                    req.status = "cancelled"
                    req.event.set()
                    cancelled_pending += 1
            self._last_session_status = "cancelled"
        return {
            "ok": True,
            "cancelled": True,
            "had_active_qr": had_active,
            "cancelled_pending": cancelled_pending,
        }

    def get_pairing_state_snapshot(self) -> dict[str, Any]:
        """Return synchronized pairing session, pending approvals, and countdown state for desktop UI."""
        active_qr = self.get_active_pairing_summary()
        pending = self.list_pending_requests()
        if pending:
            state = "pending_approval"
        elif active_qr is not None:
            state = "waiting_scan"
        else:
            state = self._last_session_status if self._last_session_status in ("expired", "cancelled", "approved") else "idle"
        return {
            "state": state,
            "active_session": active_qr,
            "pending_requests": pending,
        }

    def _audit(self, action: str, status: str, details: dict[str, Any], level: int = 1) -> None:
        try:
            with self.db._lock:
                conn = self.db.connect()
                conn.execute(
                    "INSERT INTO audit_logs (timestamp, action, permission_level, status, details_json) VALUES (?, ?, ?, ?, ?)",
                    (self.db.now_iso(), action, level, status, json.dumps(details, ensure_ascii=False)),
                )
                conn.commit()
        except Exception:
            pass

    def set_crypto_identity(self, *, spki_sha256: str = "", e2ee_pub_b64: str = "") -> None:
        self.spki_sha256 = (spki_sha256 or "").strip()
        self.e2ee_pub_b64 = (e2ee_pub_b64 or "").strip()

    def get_device_e2ee_pub(self, device_id: str) -> str:
        did = (device_id or "").strip()
        if not did:
            return ""
        return (self.db.get_state(f"apex_device_e2ee_pub:{did}") or "").strip()

    def mark_device_verified(self, device_id: str) -> None:
        did = (device_id or "").strip()
        if did:
            self.db.set_state(f"apex_device_verified:{did}", self.db.now_iso())

    def is_device_verified(self, device_id: str) -> bool:
        did = (device_id or "").strip()
        return bool(did and self.db.get_state(f"apex_device_verified:{did}"))

    def create_pairing_session(
        self,
        *,
        host: str,
        https_port: int,
        wss_port: int,
        cert_sha256: str,
        ttl_seconds: int = 180,
        relay_url: str = "",
        hosts: Optional[list[str]] = None,
        spki_sha256: str = "",
        e2ee_pub: str = "",
        ipv6_hosts: Optional[list[str]] = None,
    ) -> PairingSession:
        """Create a fresh single-use short-lived pairing session (replaces any previous unused session)."""
        with self._lock:
            pair_token = secrets.token_urlsafe(24)
            short_code = f"APX-{secrets.randbelow(900000) + 100000}"
            session_id = f"ps_{uuid.uuid4().hex[:12]}"
            ttl = max(30, min(600, int(ttl_seconds)))
            now = datetime.now(self.timezone)
            exp_dt = now + timedelta(seconds=ttl)
            exp_iso = exp_dt.isoformat(timespec="seconds")

            host_list = [h for h in (hosts or [host]) if h]
            if host and host not in host_list:
                host_list.insert(0, host)

            eff_spki = (spki_sha256 or self.spki_sha256).strip()
            eff_e2ee = (e2ee_pub or self.e2ee_pub_b64).strip()

            payload: dict[str, Any] = {
                "v": 2,
                "protocol_version": 3,
                "app": "APEX_REMOTE",
                "session_id": session_id,
                "host": host,
                "hosts": host_list,
                "https_port": https_port,
                "wss_port": wss_port,
                "laptop_id": self.laptop_id,
                "laptop_name": self.laptop_name,
                "os": platform.system(),
                "cert_sha256": cert_sha256,
                "pair_token": pair_token,
                "short_code": short_code,
                "expires_at": exp_iso,
            }
            if eff_spki:
                payload["spki_sha256"] = eff_spki
            if eff_e2ee:
                payload["e2ee_pub"] = eff_e2ee
            if ipv6_hosts:
                payload["ipv6_hosts"] = [h for h in ipv6_hosts if h]
            if (relay_url or "").strip().startswith(("wss://", "ws://")):
                clean_r = relay_url.strip()
                if clean_r.startswith("wss://"):
                    payload["relay_url"] = clean_r
            payload_json = json.dumps(payload, separators=(",", ":"))
            session = PairingSession(
                pair_token=pair_token,
                short_code=short_code,
                payload=payload,
                payload_json=payload_json,
                expires_at_mono=time.monotonic() + ttl,
                expires_at_iso=exp_iso,
            )
            self._active_pair = session
            self._last_session_status = "waiting_scan"
            self._audit("pairing_session_created", "ok", {"session_id": session_id, "ttl": ttl, "hosts": host_list})
            return session

    def _validate_and_consume_session(self, pair_token: str, short_code: str) -> Optional[str]:
        """Validate token/code against active session; returns error string or None on success (consuming token)."""
        with self._lock:
            sess = self._active_pair
            if sess is None or sess.used:
                return "No active unused pairing session. Generate a new QR code on the laptop."
            if time.monotonic() > sess.expires_at_mono:
                self._active_pair = None
                self._last_session_status = "expired"
                if self._on_expired_callback is not None:
                    try:
                        self._on_expired_callback("QR pairing session expired.")
                    except Exception:
                        pass
                return "Pairing session expired. Generate a fresh QR code on the laptop."
            tok_ok = bool(pair_token.strip()) and hmac.compare_digest(pair_token.strip(), sess.pair_token)
            norm_code = short_code.strip().upper()
            if norm_code and not norm_code.startswith("APX-") and len(norm_code) == 6 and norm_code.isdigit():
                norm_code = f"APX-{norm_code}"
            code_ok = bool(norm_code) and hmac.compare_digest(norm_code, sess.short_code)
            if not (tok_ok or code_ok):
                return "Invalid pairing token or pairing code."
            sess.used = True
            self._active_pair = None
            return None

    def _issue_device_credentials(
        self,
        *,
        device_id: str,
        device_name: str,
        device_model: str,
        device_e2ee_pub: str = "",
    ) -> dict[str, Any]:
        auth_token = secrets.token_urlsafe(32)
        token_hash = _hash_token(auth_token)
        now = datetime.now(self.timezone)
        exp_dt = now + timedelta(days=self.session_days)
        now_iso = now.isoformat(timespec="seconds")
        exp_iso = exp_dt.isoformat(timespec="seconds")

        with self.db._lock:
            conn = self.db.connect()
            conn.execute(
                """
                INSERT INTO paired_devices
                (device_id, device_name, device_model, token_hash, session_expires_at, created_at, last_seen_at, revoked)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(device_id) DO UPDATE SET
                    device_name = excluded.device_name,
                    device_model = excluded.device_model,
                    token_hash = excluded.token_hash,
                    session_expires_at = excluded.session_expires_at,
                    last_seen_at = excluded.last_seen_at,
                    revoked = 0
                """,
                (device_id, device_name, device_model, token_hash, exp_iso, now_iso, now_iso),
            )
            conn.commit()

        if (device_e2ee_pub or "").strip():
            self.db.set_state(f"apex_device_e2ee_pub:{device_id}", device_e2ee_pub.strip())

        result_payload: dict[str, Any] = {
            "ok": True,
            "status": "approved",
            "device_id": device_id,
            "device_name": device_name,
            "auth_token": auth_token,
            "session_expires_at": exp_iso,
            "laptop_id": self.laptop_id,
            "laptop_name": self.laptop_name,
            "os": platform.system(),
        }
        if self.spki_sha256:
            result_payload["spki_sha256"] = self.spki_sha256
        if self.e2ee_pub_b64:
            result_payload["e2ee_pub"] = self.e2ee_pub_b64

        self._last_session_status = "approved"
        self._audit(
            "pairing_approved",
            "ok",
            {"device_id": device_id, "device_name": device_name, "e2ee": bool(device_e2ee_pub)},
            level=2,
        )
        if self._on_paired_callback is not None:
            try:
                self._on_paired_callback({
                    "device_id": device_id,
                    "device_name": device_name,
                    "device_model": device_model,
                    "session_expires_at": exp_iso,
                })
            except Exception:
                pass
        return result_payload

    def _purge_expired_requests_locked(self) -> None:
        now_m = time.monotonic()
        stale = [rid for rid, req in self._pending_requests.items() if (now_m - req.created_at_mono) > 300]
        for rid in stale:
            self._pending_requests.pop(rid, None)

    def start_async_pairing(
        self,
        *,
        pair_token: str = "",
        short_code: str = "",
        device_name: str = "Android Phone",
        device_model: str = "",
        device_id: str | None = None,
        client_ip: str = "",
        approval_ttl_sec: float = 90.0,
        device_e2ee_pub: str = "",
    ) -> dict[str, Any]:
        """Validate QR token once and create a non-blocking pending approval request for the desktop UI."""
        err = self._validate_and_consume_session(pair_token, short_code)
        if err:
            self._audit("pairing_attempt_rejected", "failed", {"client_ip": client_ip, "reason": err}, level=2)
            return {"ok": False, "error": err}

        clean_id = (device_id or "").strip() or f"dev_{uuid.uuid4().hex[:16]}"
        clean_name = (device_name or "Android Phone").strip()[:64]
        clean_model = (device_model or "").strip()[:64]
        clean_pub = (device_e2ee_pub or "").strip()

        # If no UI pending listener AND no blocking approval callback exist, approve immediately (headless tests)
        if self._on_pending_callback is None and self._approval_callback is None:
            return self._issue_device_credentials(
                device_id=clean_id,
                device_name=clean_name,
                device_model=clean_model,
                device_e2ee_pub=clean_pub,
            )

        req_id = f"pair_{uuid.uuid4().hex[:16]}"
        poll_secret = secrets.token_urlsafe(20)
        now_m = time.monotonic()
        pending = PendingPairingRequest(
            request_id=req_id,
            poll_secret=poll_secret,
            device_id=clean_id,
            device_name=clean_name,
            device_model=clean_model,
            client_ip=client_ip,
            created_at_mono=now_m,
            expires_at_mono=now_m + max(20.0, approval_ttl_sec),
            device_e2ee_pub=clean_pub,
        )
        with self._lock:
            self._purge_expired_requests_locked()
            self._pending_requests[req_id] = pending

        if self._on_pending_callback is not None:
            try:
                self._on_pending_callback({
                    "request_id": req_id,
                    "device_id": clean_id,
                    "device_name": clean_name,
                    "device_model": clean_model,
                    "client_ip": client_ip,
                    "laptop_name": self.laptop_name,
                })
            except Exception:
                pass
        elif self._approval_callback is not None:
            # Run legacy blocking callback in background thread so HTTP response returns immediately
            def _bg_approve() -> None:
                try:
                    approved = bool(self._approval_callback({
                        "request_id": req_id,
                        "device_id": clean_id,
                        "device_name": clean_name,
                        "device_model": clean_model,
                        "client_ip": client_ip,
                        "laptop_name": self.laptop_name,
                    }))
                    if approved:
                        self.approve_pending_request(req_id)
                    else:
                        self.decline_pending_request(req_id)
                except Exception:
                    self.decline_pending_request(req_id)

            threading.Thread(target=_bg_approve, name="ApexPairApproval", daemon=True).start()

        return {
            "ok": True,
            "status": "pending_approval",
            "request_id": req_id,
            "poll_secret": poll_secret,
            "laptop_id": self.laptop_id,
            "laptop_name": self.laptop_name,
            "device_id": clean_id,
        }

    def poll_pairing_status(self, request_id: str, poll_secret: str) -> dict[str, Any]:
        with self._lock:
            req = self._pending_requests.get(request_id.strip())
            if req is None:
                return {"ok": False, "status": "unknown", "error": "Pairing request not found or expired."}
            if not hmac.compare_digest(poll_secret.strip(), req.poll_secret):
                return {"ok": False, "status": "unauthorized", "error": "Invalid pairing poll secret."}
            if req.status == "pending" and time.monotonic() > req.expires_at_mono:
                req.status = "expired"
                req.event.set()
            if req.status == "pending":
                return {
                    "ok": True,
                    "status": "pending_approval",
                    "request_id": req.request_id,
                    "laptop_name": self.laptop_name,
                    "expires_in_sec": max(0, int(round(req.expires_at_mono - time.monotonic()))),
                }
            if req.status == "approved":
                return dict(req.result_payload)
            if req.status == "declined":
                return {"ok": False, "status": "declined", "error": "Pairing request was declined on the laptop."}
            if req.status == "cancelled":
                return {"ok": False, "status": "cancelled", "error": "Pairing session was cancelled on the laptop."}
            return {"ok": False, "status": "expired", "error": "Pairing approval timed out. Generate a new QR code."}

    def approve_pending_request(self, request_id: str) -> dict[str, Any]:
        with self._lock:
            req = self._pending_requests.get(request_id.strip())
            if req is None:
                return {"ok": False, "error": "Pairing request not found."}
            if req.status != "pending":
                return {"ok": req.status == "approved", "status": req.status}
            if time.monotonic() > req.expires_at_mono:
                req.status = "expired"
                req.event.set()
                return {"ok": False, "error": "Pairing request already expired."}
            creds = self._issue_device_credentials(
                device_id=req.device_id,
                device_name=req.device_name,
                device_model=req.device_model,
                device_e2ee_pub=req.device_e2ee_pub,
            )
            req.result_payload = creds
            req.status = "approved"
            req.event.set()
            return creds

    def decline_pending_request(self, request_id: str) -> dict[str, Any]:
        with self._lock:
            req = self._pending_requests.get(request_id.strip())
            if req is None:
                return {"ok": False, "error": "Pairing request not found."}
            if req.status == "pending":
                req.status = "declined"
                req.event.set()
                self._audit("pairing_declined", "denied", {"device_id": req.device_id, "device_name": req.device_name}, level=2)
            return {"ok": True, "status": req.status}

    def list_pending_requests(self) -> list[dict[str, Any]]:
        with self._lock:
            self._purge_expired_requests_locked()
            now_m = time.monotonic()
            out: list[dict[str, Any]] = []
            for req in self._pending_requests.values():
                if req.status == "pending" and now_m <= req.expires_at_mono:
                    out.append(req.to_public_dict())
            return out

    def complete_pairing(
        self,
        pair_token: str = "",
        device_name: str = "Android Phone",
        device_model: str = "",
        device_id: str | None = None,
        short_code: str = "",
        device_e2ee_pub: str = "",
    ) -> dict[str, Any]:
        """Validate single-use pairing token or short code synchronously (used by tests & legacy clients)."""
        err = self._validate_and_consume_session(pair_token, short_code)
        if err:
            self._audit("pairing_attempt_rejected", "failed", {"reason": err}, level=2)
            return {"ok": False, "error": err}

        clean_id = (device_id or "").strip() or f"dev_{uuid.uuid4().hex[:16]}"
        clean_name = (device_name or "Android Phone").strip()[:64]
        clean_model = (device_model or "").strip()[:64]

        if self._approval_callback is not None:
            approved = bool(
                self._approval_callback({
                    "device_id": clean_id,
                    "device_name": clean_name,
                    "device_model": clean_model,
                    "laptop_name": self.laptop_name,
                })
            )
            if not approved:
                self._audit("pairing_declined", "denied", {"device_id": clean_id, "device_name": clean_name}, level=2)
                return {"ok": False, "error": "Pairing request was declined on the laptop."}

        return self._issue_device_credentials(
            device_id=clean_id,
            device_name=clean_name,
            device_model=clean_model,
            device_e2ee_pub=device_e2ee_pub,
        )

    def authenticate(self, device_id: str, bearer_token: str) -> tuple[bool, Optional[PairedDevice], str]:
        """Verify bearer token hash, revocation status, and session expiry."""
        did = (device_id or "").strip()
        tok = (bearer_token or "").strip()
        if not did or not tok:
            return False, None, "Missing device credentials."

        with self.db._lock:
            conn = self.db.connect()
            row = conn.execute(
                """
                SELECT device_id, device_name, device_model, token_hash, session_expires_at, created_at, last_seen_at, revoked
                FROM paired_devices
                WHERE device_id = ?
                """,
                (did,),
            ).fetchone()
            if row is None:
                return False, None, "Device is not paired."
            if int(row["revoked"]):
                return False, None, "Device pairing has been revoked."

            try:
                exp_dt = datetime.fromisoformat(str(row["session_expires_at"]))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=self.timezone)
                if datetime.now(self.timezone) > exp_dt:
                    return False, None, "Device session expired. Please pair again."
            except ValueError:
                return False, None, "Invalid session expiry timestamp."

            if not hmac.compare_digest(_hash_token(tok), str(row["token_hash"])):
                return False, None, "Invalid authentication token."

            now_iso = datetime.now(self.timezone).isoformat(timespec="seconds")
            conn.execute(
                "UPDATE paired_devices SET last_seen_at = ? WHERE device_id = ?",
                (now_iso, did),
            )
            conn.commit()

            return True, PairedDevice(
                device_id=row["device_id"],
                device_name=row["device_name"],
                device_model=row["device_model"],
                session_expires_at=row["session_expires_at"],
                created_at=row["created_at"],
                last_seen_at=now_iso,
                revoked=False,
            ), ""

    def revoke_device(self, device_id: str) -> bool:
        with self.db._lock:
            conn = self.db.connect()
            cur = conn.execute(
                "UPDATE paired_devices SET revoked = 1 WHERE device_id = ?",
                (device_id.strip(),),
            )
            conn.commit()
            ok = cur.rowcount > 0
        if ok:
            self._audit("device_revoked", "ok", {"device_id": device_id.strip()}, level=2)
        return ok

    def list_devices(self, include_revoked: bool = False) -> list[PairedDevice]:
        with self.db._lock:
            conn = self.db.connect()
            q = (
                "SELECT device_id, device_name, device_model, session_expires_at, created_at, last_seen_at, revoked "
                "FROM paired_devices "
            )
            if not include_revoked:
                q += "WHERE revoked = 0 "
            q += "ORDER BY last_seen_at DESC"
            rows = conn.execute(q).fetchall()
        return [
            PairedDevice(
                device_id=r["device_id"],
                device_name=r["device_name"],
                device_model=r["device_model"],
                session_expires_at=r["session_expires_at"],
                created_at=r["created_at"],
                last_seen_at=r["last_seen_at"],
                revoked=bool(r["revoked"]),
            )
            for r in rows
        ]
