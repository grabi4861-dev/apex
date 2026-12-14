#!/usr/bin/env python3
"""Build a clean Debian/Ubuntu .deb package for APEX Desktop."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
PKG_NAME = "apex-agent"
ARCH = "amd64"
BUILD_ROOT = ROOT / "build" / "deb_pkg"
PKG_DIR = BUILD_ROOT / f"{PKG_NAME}_{VERSION}_{ARCH}"
OUT_DIR = ROOT / "dist"
OUT_DEB = OUT_DIR / f"{PKG_NAME}_{VERSION}_{ARCH}.deb"

EXCLUDE_DIRS = {
    ".venv",
    ".git",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".next",
    "data",
    "logs",
    "temp",
    "dist",
    "build",
    "website",
    "android",
    "models",
}

EXCLUDE_FILES = {
    ".env",
    ".env.local",
}


def should_skip(rel_path: Path) -> bool:
    for part in rel_path.parts:
        if part in EXCLUDE_DIRS:
            return True
    if rel_path.name in EXCLUDE_FILES or rel_path.name.endswith(".pyc"):
        return True
    return False


def build_deb() -> Path:
    if PKG_DIR.exists():
        shutil.rmtree(PKG_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    opt_apex = PKG_DIR / "opt" / "apex"
    usr_bin = PKG_DIR / "usr" / "bin"
    apps_dir = PKG_DIR / "usr" / "share" / "applications"
    icon_dir = PKG_DIR / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
    debian_dir = PKG_DIR / "DEBIAN"

    for d in (opt_apex, usr_bin, apps_dir, icon_dir, debian_dir):
        d.mkdir(parents=True, exist_ok=True)

    for src in ROOT.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(ROOT)
        if should_skip(rel):
            continue
        dest = opt_apex / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)

    icon_src = ROOT / "assets" / "apex_icon.png"
    if icon_src.exists():
        shutil.copy2(icon_src, icon_dir / "apex.png")

    launcher = usr_bin / "apex"
    launcher.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
APEX_HOME="/opt/apex"
VENV_PY="/opt/apex/.venv/bin/python"
if [ -x "$VENV_PY" ]; then
  exec "$VENV_PY" "$APEX_HOME/main.py" "$@"
elif command -v python3 >/dev/null 2>&1; then
  exec python3 "$APEX_HOME/main.py" "$@"
else
  echo "Python 3 is required to run APEX." >&2
  exit 1
fi
""",
        encoding="utf-8",
    )
    os.chmod(launcher, 0o755)

    desktop_entry = apps_dir / "apex.desktop"
    desktop_entry.write_text(
        """[Desktop Entry]
Name=APEX
GenericName=Autonomous Personal Executive
Comment=BEYOND COMMAND. BEYOND LIMITS. — Personal AI Command System by LinuxSujith
Exec=/usr/bin/apex
Icon=apex
Terminal=false
Type=Application
Categories=Utility;Office;System;
StartupNotify=true
""",
        encoding="utf-8",
    )

    total_kb = sum(
        p.stat().st_size for p in PKG_DIR.rglob("*") if p.is_file()
    ) // 1024

    control = debian_dir / "control"
    control.write_text(
        f"""Package: {PKG_NAME}
Version: {VERSION}
Section: utils
Priority: optional
Architecture: {ARCH}
Installed-Size: {max(total_kb, 1)}
Depends: python3 (>= 3.10), python3-venv, python3-pip
Maintainer: LinuxSujith <support@apex-ecosystem.local>
Description: APEX - Autonomous Personal Executive Desktop Assistant
 Hybrid local/cloud personal desktop AI command system with voice wake-word
 detection, screen vision, browser automation, scheduled tasks, and secure
 Android Remote pairing.
""",
        encoding="utf-8",
    )

    postinst = debian_dir / "postinst"
    postinst.write_text(
        """#!/usr/bin/env bash
set -e
if [ -f /opt/apex/requirements.txt ] && [ ! -d /opt/apex/.venv ]; then
  echo "APEX installed in /opt/apex. Run the following to finish virtualenv setup:"
  echo "  python3 -m venv /opt/apex/.venv && /opt/apex/.venv/bin/pip install -r /opt/apex/requirements.txt"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
exit 0
""",
        encoding="utf-8",
    )
    os.chmod(postinst, 0o755)

    subprocess.run(
        ["dpkg-deb", "--build", "--root-owner-group", str(PKG_DIR), str(OUT_DEB)],
        check=True,
    )
    print(f"Built {OUT_DEB} ({OUT_DEB.stat().st_size} bytes)")
    return OUT_DEB


if __name__ == "__main__":
    build_deb()
