"""Linux .desktop launcher, official icon installation, and Desktop shortcut management."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from PIL import Image

from app.config import ASSETS_DIR, BASE_DIR, LOGO_PATH

logger = logging.getLogger("apex.services.launcher")

DESKTOP_ID = "apex.desktop"
APPLICATIONS_DIR = Path.home() / ".local" / "share" / "applications"
ICONS_DIR = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps"
DESKTOP_SHORTCUT_DIR = Path.home() / "Desktop"


def ensure_square_png_icon(
    source_logo: Path | None = None,
    dest_png: Path | None = None,
    project_icon_png: Path | None = None,
) -> Path | None:
    """Convert the official APEX logo into a crisp 256x256 PNG icon for Linux desktop/dock integration."""
    src = source_logo or LOGO_PATH
    if not src.is_file():
        return None

    target_hicolor = dest_png or (ICONS_DIR / "apex.png")
    target_hicolor.parent.mkdir(parents=True, exist_ok=True)

    proj_png = project_icon_png or (ASSETS_DIR / "apex_icon.png")
    proj_png.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src) as img:
        rgba = img.convert("RGBA")
        # Center-crop or pad onto a dark square #090A0D canvas so the official logo stays undistorted
        size = max(rgba.size)
        canvas = Image.new("RGBA", (size, size), (9, 10, 13, 255))
        offset = ((size - rgba.width) // 2, (size - rgba.height) // 2)
        canvas.paste(rgba, offset, rgba)
        resized = canvas.resize((256, 256), Image.Resampling.LANCZOS)
        resized.save(target_hicolor, format="PNG")
        resized.save(proj_png, format="PNG")

    return target_hicolor


def build_desktop_entry(
    python_exe: str | None = None,
    workdir: Path | None = None,
    icon_path: str | None = None,
) -> str:
    """Generate a Freedesktop-compliant .desktop launcher entry for APEX."""
    wd = (workdir or BASE_DIR).resolve()
    py = python_exe or str(wd / ".venv" / "bin" / "python")
    if not Path(py).exists():
        py = sys.executable
    main_py = wd / "main.py"
    icon = icon_path or str(ICONS_DIR / "apex.png")
    return (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=APEX\n"
        "GenericName=Autonomous Personal Executive\n"
        "Comment=APEX — Autonomous Personal Executive (Voice & Desktop AI)\n"
        f"Exec={py} {main_py}\n"
        f"Path={wd}\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "Keywords=APEX;AI;Assistant;Voice;Linux;Automation;Gemini;\n"
        "StartupNotify=true\n"
        "StartupWMClass=apex\n"
        "X-GNOME-UsesNotifications=true\n"
        "Actions=Background;Check;\n\n"
        "[Desktop Action Background]\n"
        "Name=Start APEX in Background\n"
        f"Exec={py} {main_py} --background\n\n"
        "[Desktop Action Check]\n"
        "Name=Run APEX Diagnostics\n"
        f"Exec={py} {main_py} --check\n"
    )


def get_launcher_path(apps_dir: Path | None = None) -> Path:
    return (apps_dir or APPLICATIONS_DIR) / DESKTOP_ID


def install_desktop_launcher(
    apps_dir: Path | None = None,
    icons_dir: Path | None = None,
    python_exe: str | None = None,
    workdir: Path | None = None,
) -> dict[str, Any]:
    """Install the APEX .desktop launcher and official icon, then validate and refresh caches."""
    target_apps = apps_dir or APPLICATIONS_DIR
    target_icons = icons_dir or ICONS_DIR
    target_apps.mkdir(parents=True, exist_ok=True)
    target_icons.mkdir(parents=True, exist_ok=True)

    icon_file = ensure_square_png_icon(dest_png=target_icons / "apex.png")
    icon_ref = str(icon_file) if icon_file else str(LOGO_PATH)

    desktop_path = get_launcher_path(target_apps)
    desktop_path.write_text(
        build_desktop_entry(python_exe=python_exe, workdir=workdir, icon_path=icon_ref),
        encoding="utf-8",
    )
    os.chmod(desktop_path, 0o755)

    valid = True
    val_msg = ""
    if shutil.which("desktop-file-validate"):
        proc = subprocess.run(
            ["desktop-file-validate", str(desktop_path)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        valid = proc.returncode == 0
        val_msg = (proc.stdout + "\n" + proc.stderr).strip()

    if shutil.which("update-desktop-database"):
        subprocess.run(
            ["update-desktop-database", str(target_apps)],
            capture_output=True,
            timeout=5,
            check=False,
        )

    hicolor_root = target_icons.parent.parent
    if shutil.which("gtk-update-icon-cache") and (hicolor_root / "index.theme").is_file():
        subprocess.run(
            ["gtk-update-icon-cache", "-f", "-t", str(hicolor_root)],
            capture_output=True,
            timeout=5,
            check=False,
        )

    return {
        "ok": valid and desktop_path.is_file(),
        "desktop_path": str(desktop_path),
        "icon_path": icon_ref,
        "validated": valid,
        "validation_message": val_msg,
    }


def create_desktop_shortcut(desktop_dir: Path | None = None) -> dict[str, Any]:
    """Create a clickable APEX.desktop shortcut on ~/Desktop (supported by Ubuntu DING)."""
    target_dir = desktop_dir or DESKTOP_SHORTCUT_DIR
    if not target_dir.is_dir():
        return {"ok": False, "error": f"Desktop directory not found: {target_dir}"}

    launcher_res = install_desktop_launcher()
    shortcut_path = target_dir / "APEX.desktop"
    shortcut_path.write_text(Path(launcher_res["desktop_path"]).read_text(encoding="utf-8"), encoding="utf-8")
    os.chmod(shortcut_path, 0o755)

    if shutil.which("gio"):
        subprocess.run(
            ["gio", "set", str(shortcut_path), "metadata::trusted", "true"],
            capture_output=True,
            timeout=3,
            check=False,
        )

    return {"ok": shortcut_path.is_file(), "shortcut_path": str(shortcut_path)}


def get_launcher_status(apps_dir: Path | None = None, desktop_dir: Path | None = None) -> dict[str, Any]:
    dp = get_launcher_path(apps_dir)
    sp = (desktop_dir or DESKTOP_SHORTCUT_DIR) / "APEX.desktop"
    icon_file = ICONS_DIR / "apex.png"
    return {
        "launcher_installed": dp.is_file(),
        "launcher_path": str(dp),
        "icon_installed": icon_file.is_file(),
        "icon_path": str(icon_file),
        "shortcut_present": sp.is_file(),
        "shortcut_path": str(sp),
    }
