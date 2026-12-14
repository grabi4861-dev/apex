"""Secure laptop receiver for Android phone document scanner uploads (local only, never auto-cloud)."""

from __future__ import annotations

import base64
import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image

DEFAULT_SCANS_DIR = Path.home() / "Documents" / "APEX" / "Scans"


def _resolve_safe_scan_dir(folder: str = "") -> Path:
    """Resolve destination folder safely inside user's home directory without path traversal."""
    home = Path.home().resolve()
    raw = folder.strip()
    if not raw:
        target = DEFAULT_SCANS_DIR.resolve()
    else:
        cand = Path(raw).expanduser()
        target = (home / cand).resolve() if not cand.is_absolute() else cand.resolve()
        if target != home and home not in target.parents:
            raise ValueError("Scan destination folder must remain inside the user home directory.")
    target.mkdir(parents=True, exist_ok=True)
    return target


def save_scanned_document(
    *,
    image_base64: str,
    filename: str = "",
    folder: str = "",
    output_format: str = "pdf",
    ocr_text: str = "",
) -> dict[str, Any]:
    """Decode an approved phone document scan and save it as PDF or PNG/JPG on the laptop."""
    if not image_base64.strip():
        return {"ok": False, "error": "Empty scan image payload."}
    try:
        raw_bytes = base64.b64decode(image_base64, validate=True)
    except Exception:
        return {"ok": False, "error": "Invalid base64 scan payload."}

    if len(raw_bytes) > 25 * 1024 * 1024:
        return {"ok": False, "error": "Scan exceeds 25 MB limit."}

    fmt = output_format.strip().lower()
    if fmt not in ("pdf", "png", "jpg", "jpeg"):
        fmt = "pdf"

    dest_dir = _resolve_safe_scan_dir(folder)
    stamp = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y%m%d_%H%M%S")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(filename).stem if filename else f"APEX_Scan_{stamp}").strip("_") or f"APEX_Scan_{stamp}"
    ext = "jpg" if fmt in ("jpg", "jpeg") else fmt
    out_path = dest_dir / f"{stem}.{ext}"
    if out_path.exists():
        out_path = dest_dir / f"{stem}_{stamp}.{ext}"

    img = Image.open(io.BytesIO(raw_bytes))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    if ext == "pdf":
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(str(out_path), "PDF", resolution=150.0)
    elif ext == "png":
        img.save(str(out_path), "PNG")
    else:
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(str(out_path), "JPEG", quality=92)

    ocr_path = ""
    if ocr_text.strip():
        txt_file = out_path.with_suffix(".txt")
        txt_file.write_text(ocr_text.strip(), encoding="utf-8")
        ocr_path = str(txt_file)

    return {
        "ok": True,
        "path": str(out_path),
        "filename": out_path.name,
        "directory": str(dest_dir),
        "format": ext,
        "size_bytes": out_path.stat().st_size,
        "ocr_path": ocr_path,
    }
