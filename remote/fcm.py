"""Optional Firebase Cloud Messaging (FCM) configuration status & alert dispatcher (never fabricates keys)."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx

from memory.database import DatabaseManager

logger = logging.getLogger("apex.remote.fcm")

_FCM_TOKENS_STATE_KEY = "apex_remote_fcm_tokens_v1"


def get_fcm_status() -> dict[str, Any]:
    """Report real Firebase configuration status without fabricating credentials."""
    legacy_key = os.environ.get("APEX_FCM_SERVER_KEY", "").strip()
    sa_path = (
        os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    )
    sa_valid = bool(sa_path and os.path.isfile(sa_path))
    configured = bool(sa_valid or legacy_key)
    missing: list[str] = []
    if not configured:
        missing = [
            "FIREBASE_SERVICE_ACCOUNT_JSON (or GOOGLE_APPLICATION_CREDENTIALS) pointing to a real Firebase Admin SDK service-account JSON file on laptop",
            "app/google-services.json in android/apex-remote/app/ for Android Firebase Messaging SDK registration",
        ]
    return {
        "configured": configured,
        "mode": "service_account" if sa_valid else ("legacy_server_key" if legacy_key else "local_lan_wss_workmanager"),
        "missing": missing,
    }


def register_device_fcm_token(db: DatabaseManager, device_id: str, fcm_token: str) -> dict[str, Any]:
    """Store an Android-supplied FCM registration token against a paired device."""
    did = (device_id or "").strip()
    tok = (fcm_token or "").strip()
    if not did or not tok:
        return {"ok": False, "error": "Missing device_id or fcm_token."}
    raw = db.get_state(_FCM_TOKENS_STATE_KEY)
    try:
        tokens = json.loads(raw) if raw else {}
    except Exception:
        tokens = {}
    tokens[did] = tok
    db.set_state(_FCM_TOKENS_STATE_KEY, json.dumps(tokens))
    return {"ok": True, **get_fcm_status()}


def dispatch_fcm_alert(db: DatabaseManager, alert_dict: dict[str, Any], laptop_name: str) -> int:
    """Send FCM data notification if credentials and device tokens exist; returns delivered count."""
    status = get_fcm_status()
    if not status["configured"]:
        return 0
    raw = db.get_state(_FCM_TOKENS_STATE_KEY)
    if not raw:
        return 0
    try:
        tokens: dict[str, str] = json.loads(raw)
    except Exception:
        return 0
    if not tokens:
        return 0

    legacy_key = os.environ.get("APEX_FCM_SERVER_KEY", "").strip()
    if legacy_key:
        sent = 0
        for did, tok in tokens.items():
            try:
                resp = httpx.post(
                    "https://fcm.googleapis.com/fcm/send",
                    headers={
                        "Authorization": f"key={legacy_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "to": tok,
                        "priority": "high",
                        "data": {
                            "alert_id": str(alert_dict.get("alert_id") or ""),
                            "category": str(alert_dict.get("category") or "critical"),
                            "severity": str(alert_dict.get("severity") or "warning"),
                            "title": str(alert_dict.get("title") or "APEX Alert"),
                            "message": str(alert_dict.get("message") or ""),
                            "metric_value": str(alert_dict.get("metric_value") or ""),
                            "created_at": str(alert_dict.get("created_at") or ""),
                            "laptop_name": laptop_name,
                        },
                    },
                    timeout=5.0,
                )
                if resp.status_code == 200:
                    sent += 1
            except Exception as exc:
                logger.debug("FCM legacy push failed for %s: %s", did, exc)
        return sent

    return 0
