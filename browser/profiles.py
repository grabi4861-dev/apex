"""Multi-browser & existing profile discovery (Chrome, Chromium, Firefox, Brave, Edge) without credential extraction."""

from __future__ import annotations

import configparser
import logging
import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from browser.chrome_profiles import list_chrome_profiles, resolve_chrome_profile
from browser.navigation import validate_public_url

logger = logging.getLogger("apex.browser.profiles")


@dataclass(frozen=True)
class BrowserProfileEntry:
    browser: str  # chrome | chromium | firefox | brave | edge
    profile_id: str  # directory name or Firefox profile name
    display_name: str
    email: str = ""
    is_default: bool = False
    is_running: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "browser": self.browser,
            "profile_id": self.profile_id,
            "display_name": self.display_name,
            "email": self.email,
            "is_default": self.is_default,
            "is_running": self.is_running,
        }


def detect_installed_browsers() -> list[dict[str, str]]:
    """Detect installed desktop browsers without creating anonymous sessions."""
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        win_cands = [
            ("chrome", "Google Chrome", [
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
                Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            ]),
            ("edge", "Microsoft Edge", [
                Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
            ]),
            ("firefox", "Firefox", [
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Mozilla Firefox/firefox.exe",
            ]),
            ("brave", "Brave Browser", [
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
            ]),
        ]
        found: list[dict[str, str]] = []
        for key, label, paths in win_cands:
            exe = next((str(p) for p in paths if p.is_file()), None)
            if exe:
                found.append({"browser": key, "name": label, "binary": exe})
        return found
    if sys_name == "darwin":
        mac_cands = [
            ("chrome", "Google Chrome", Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")),
            ("firefox", "Firefox", Path("/Applications/Firefox.app/Contents/MacOS/firefox")),
            ("brave", "Brave Browser", Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")),
            ("edge", "Microsoft Edge", Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")),
        ]
        return [
            {"browser": k, "name": lbl, "binary": str(p)}
            for k, lbl, p in mac_cands
            if p.is_file()
        ]
    candidates = [
        ("chrome", "Google Chrome", ("google-chrome", "google-chrome-stable")),
        ("chromium", "Chromium", ("chromium", "chromium-browser")),
        ("firefox", "Firefox", ("firefox",)),
        ("brave", "Brave Browser", ("brave-browser", "brave")),
        ("edge", "Microsoft Edge", ("microsoft-edge", "microsoft-edge-stable")),
    ]
    found_linux: list[dict[str, str]] = []
    for key, label, bins in candidates:
        exe = next((shutil.which(b) for b in bins if shutil.which(b)), None)
        if exe:
            found_linux.append({"browser": key, "name": label, "binary": exe})
    return found_linux


def list_firefox_profiles(ff_dir: Path | None = None) -> list[BrowserProfileEntry]:
    """Read Firefox profiles cleanly from profiles.ini without touching cookies/logins."""
    sys_name = platform.system().lower()
    if ff_dir is not None:
        base = ff_dir
    elif sys_name.startswith("win"):
        base = Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox"
    elif sys_name == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Firefox"
    else:
        base = Path.home() / ".mozilla" / "firefox"
    if not base.is_dir():
        snap_ff = Path.home() / "snap" / "firefox" / "common" / ".mozilla" / "firefox"
        if snap_ff.is_dir():
            base = snap_ff
    ini_path = base / "profiles.ini"
    if not ini_path.is_file():
        return []
    cp = configparser.ConfigParser()
    try:
        cp.read(ini_path, encoding="utf-8")
    except Exception:
        return []

    profiles: list[BrowserProfileEntry] = []
    for sec in cp.sections():
        if not sec.startswith("Profile"):
            continue
        name = cp.get(sec, "Name", fallback="").strip()
        path = cp.get(sec, "Path", fallback="").strip()
        is_def = cp.get(sec, "Default", fallback="0").strip() == "1"
        if name:
            profiles.append(
                BrowserProfileEntry(
                    browser="firefox",
                    profile_id=name,
                    display_name=name,
                    email="",
                    is_default=is_def,
                    is_running=False,
                )
            )
        elif path:
            profiles.append(
                BrowserProfileEntry(
                    browser="firefox",
                    profile_id=path,
                    display_name=path,
                    is_default=is_def,
                    is_running=False,
                )
            )
    return profiles


def discover_all_browser_profiles() -> dict[str, Any]:
    """Discover installed browsers and all existing user profiles across Chrome, Chromium, Firefox, etc."""
    browsers = detect_installed_browsers()
    entries: list[BrowserProfileEntry] = []

    for cp in list_chrome_profiles():
        entries.append(
            BrowserProfileEntry(
                browser="chrome" if "google-chrome" in cp.user_data_dir else "chromium",
                profile_id=cp.directory,
                display_name=cp.name,
                email=cp.account_email,
                is_default=cp.is_last_used or cp.directory == "Default",
                is_running=cp.is_running,
            )
        )

    # Check Chromium separately if Google Chrome was primary
    chrom_dir = Path.home() / ".config" / "chromium"
    if not chrom_dir.is_dir():
        chrom_dir = Path.home() / "snap" / "chromium" / "common" / "chromium"
    if chrom_dir.is_dir() and (chrom_dir / "Local State").is_file():
        for cp in list_chrome_profiles(user_data_dir=chrom_dir):
            if not any(e.browser == "chromium" and e.profile_id == cp.directory for e in entries):
                entries.append(
                    BrowserProfileEntry(
                        browser="chromium",
                        profile_id=cp.directory,
                        display_name=cp.name,
                        email=cp.account_email,
                        is_default=cp.is_last_used or cp.directory == "Default",
                        is_running=cp.is_running,
                    )
                )

    entries.extend(list_firefox_profiles())
    return {
        "browsers": browsers,
        "profiles": [e.to_dict() for e in entries],
    }


def open_existing_browser_profile(
    *,
    browser: str = "",
    profile_query: str = "",
    url: str = "",
    aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Launch or focus a specific installed browser + existing profile, never an anonymous session."""
    safe_url = validate_public_url(url) if url.strip() else ""
    b_low = browser.strip().lower()
    installed = {b["browser"]: b["binary"] for b in detect_installed_browsers()}

    if b_low == "firefox" or ("firefox" in profile_query.lower() and "chrome" not in b_low):
        ff_bin = installed.get("firefox")
        if not ff_bin:
            return {"opened": False, "error": "Firefox is not installed on this machine."}
        ff_profiles = list_firefox_profiles()
        q = profile_query.replace("firefox", "").replace("profile", "").strip().lower()
        chosen = None
        if q:
            matches = [p for p in ff_profiles if q in p.display_name.lower() or q in p.profile_id.lower()]
            if len(matches) > 1:
                return {
                    "opened": False,
                    "ambiguous": True,
                    "candidates": [m.to_dict() for m in matches],
                    "message": "Multiple Firefox profiles matched. Ask user which profile to open.",
                }
            if len(matches) == 1:
                chosen = matches[0]
            else:
                return {"opened": False, "error": f"No Firefox profile matched '{profile_query}'."}
        elif ff_profiles:
            chosen = next((p for p in ff_profiles if p.is_default), ff_profiles[0])

        cmd = [ff_bin]
        if chosen is not None:
            cmd.extend(["-P", chosen.profile_id])
        if safe_url:
            cmd.append(safe_url)
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(0.25)
        return {
            "opened": proc.poll() in (None, 0),
            "browser": "firefox",
            "profile": chosen.to_dict() if chosen else {"display_name": "Default"},
            "url": safe_url,
            "pid": proc.pid,
        }

    # Chrome / Chromium / Brave / Edge profile resolution
    if b_low in ("chromium", "brave", "edge") and b_low in installed:
        exe = installed[b_low]
        cmd = [exe]
        if profile_query.strip():
            cmd.append(f"--profile-directory={profile_query.strip()}")
        if safe_url:
            cmd.append(safe_url)
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(0.25)
        return {"opened": proc.poll() in (None, 0), "browser": b_low, "url": safe_url, "pid": proc.pid}

    from browser.chrome_profiles import open_chrome_profile

    return open_chrome_profile(profile_query=profile_query, url=safe_url, aliases=aliases)
