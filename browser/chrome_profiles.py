"""Chrome profile discovery, safe launching/focusing, and Google account selection (privacy-preserving)."""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil

from browser.navigation import validate_public_url
from desktop.accessibility import click_ui_element, get_accessible_windows, inspect_ui_tree
from desktop.windows import focus_window

logger = logging.getLogger("apex.browser.chrome_profiles")

_ORDINAL_MAP = {
    "first": 1, "1st": 1, "one": 1, "1": 1,
    "second": 2, "2nd": 2, "two": 2, "2": 2,
    "third": 3, "3rd": 3, "three": 3, "3": 3,
    "fourth": 4, "4th": 4, "four": 4, "4": 4,
    "fifth": 5, "5th": 5, "five": 5, "5": 5,
    "sixth": 6, "6th": 6, "six": 6, "6": 6,
}


@dataclass(frozen=True)
class ChromeProfile:
    directory: str
    name: str
    gaia_name: str
    account_email: str
    is_running: bool
    is_last_used: bool
    order_index: int
    user_data_dir: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.order_index,
            "directory": self.directory,
            "name": self.name,
            "gaia_name": self.gaia_name,
            "account_email": self.account_email,
            "is_running": self.is_running,
            "is_last_used": self.is_last_used,
        }


def detect_chrome_binary() -> str | None:
    """Find the installed Chrome/Chromium executable across Linux, Windows, and macOS."""
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        for cand in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ):
            if cand.is_file():
                return str(cand)
        return shutil.which("chrome")
    if sys_name == "darwin":
        mac_bin = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if mac_bin.is_file():
            return str(mac_bin)
        return shutil.which("google-chrome")
    for candidate in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def find_chrome_user_data_dir() -> Path | None:
    """Locate the existing Chrome or Chromium user-data directory without creating new ones."""
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        cands = (
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Chromium" / "User Data",
        )
    elif sys_name == "darwin":
        cands = (
            Path.home() / "Library" / "Application Support" / "Google" / "Chrome",
            Path.home() / "Library" / "Application Support" / "Chromium",
        )
    else:
        cands = (
            Path.home() / ".config" / "google-chrome",
            Path.home() / ".config" / "chromium",
            Path.home() / "snap" / "chromium" / "common" / "chromium",
        )
    for cand in cands:
        if cand.is_dir() and (cand / "Local State").is_file():
            return cand
    return None


def _running_chrome_profile_dirs() -> tuple[bool, set[str]]:
    """Detect whether Chrome is running and any explicit --profile-directory args in process cmdlines."""
    any_running = False
    active_dirs: set[str] = set()
    uid = os.getuid() if hasattr(os, "getuid") else None
    attrs = ["pid", "name", "cmdline"] + (["uids"] if uid is not None else [])
    for proc in psutil.process_iter(attrs):
        try:
            if uid is not None:
                uids = proc.info.get("uids")
                if uids and uids.real != uid:
                    continue
            pname = str(proc.info.get("name") or "").lower()
            if "chrome" not in pname and "chromium" not in pname:
                continue
            cmd = proc.info.get("cmdline") or []
            cmd_joined = " ".join(cmd)
            if "--type=" not in cmd_joined:
                any_running = True
            for i, arg in enumerate(cmd):
                if arg.startswith("--profile-directory="):
                    active_dirs.add(arg.split("=", 1)[1].strip())
                elif arg == "--profile-directory" and i + 1 < len(cmd):
                    active_dirs.add(cmd[i + 1].strip())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return any_running, active_dirs


def _profile_sort_key(dir_name: str) -> tuple[int, int, str]:
    if dir_name == "Default":
        return (0, 0, "")
    m = re.match(r"Profile\s+(\d+)$", dir_name, re.IGNORECASE)
    if m:
        return (1, int(m.group(1)), dir_name)
    return (2, 0, dir_name.lower())


def list_chrome_profiles(user_data_dir: Path | None = None) -> list[ChromeProfile]:
    """Read existing Chrome profiles safely from Local State (never reading cookies, passwords, or tokens)."""
    base = user_data_dir or find_chrome_user_data_dir()
    if base is None:
        return []
    local_state = base / "Local State"
    if not local_state.is_file():
        return []
    try:
        data = json.loads(local_state.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError):
        return []

    profile_section = data.get("profile") or {}
    info_cache = profile_section.get("info_cache") or {}
    last_used = str(profile_section.get("last_used") or "")
    any_chrome_running, active_dirs = _running_chrome_profile_dirs()

    # Also check AT-SPI Chrome window titles to infer active profile if cmdline lacked --profile-directory
    atspi_titles: list[str] = []
    if any_chrome_running:
        for item in get_accessible_windows():
            if "chrome" in str(item.get("app") or "").lower():
                atspi_titles.extend(str(w) for w in item.get("windows", []))

    sorted_dirs = sorted(info_cache.keys(), key=_profile_sort_key)
    profiles: list[ChromeProfile] = []
    idx = 0
    for dir_name in sorted_dirs:
        if not (base / dir_name).is_dir():
            continue
        meta = info_cache.get(dir_name) or {}
        disp_name = str(meta.get("name") or meta.get("shortcut_name") or dir_name).strip()
        gaia_name = str(meta.get("gaia_name") or "").strip()
        email = str(meta.get("user_name") or "").strip()
        is_last = dir_name == last_used
        is_running = (dir_name in active_dirs) or (
            any_chrome_running
            and (
                (is_last and not active_dirs)
                or any(disp_name.lower() in t.lower() for t in atspi_titles if disp_name and len(disp_name) >= 3)
            )
        )
        idx += 1
        profiles.append(
            ChromeProfile(
                directory=dir_name,
                name=disp_name,
                gaia_name=gaia_name,
                account_email=email,
                is_running=is_running,
                is_last_used=is_last,
                order_index=idx,
                user_data_dir=str(base),
            )
        )
    return profiles


def resolve_chrome_profile(
    profile_query: str = "",
    aliases: dict[str, str] | None = None,
    user_data_dir: Path | None = None,
) -> dict[str, Any]:
    """Resolve a user profile request cleanly; ask for clarification instead of guessing when ambiguous."""
    profiles = list_chrome_profiles(user_data_dir=user_data_dir)
    if not profiles:
        return {
            "resolved": False,
            "error": "No existing Google Chrome profiles were found on this machine.",
            "candidates": [],
        }

    raw = " ".join(profile_query.strip().lower().split())
    for noise in ("my ", "the ", "chrome ", "profile", "browser"):
        raw = raw.replace(noise, " ")
    q = " ".join(raw.split())

    # Apply explicit user-saved alias (e.g. chrome_personal_profile -> Profile 1)
    if q and aliases and q in aliases:
        target = aliases[q].strip().lower()
        for p in profiles:
            if p.directory.lower() == target or p.name.lower() == target or p.account_email.lower() == target:
                return {"resolved": True, "profile": p.to_dict(), "candidates": [p.to_dict()]}

    if not q:
        chosen = next((p for p in profiles if p.is_last_used), None) or next(
            (p for p in profiles if p.directory == "Default"), profiles[0]
        )
        return {"resolved": True, "profile": chosen.to_dict(), "candidates": [chosen.to_dict()]}

    # Check ordinal request ("second", "2nd", "2")
    for word in q.split():
        if word in _ORDINAL_MAP:
            pos = _ORDINAL_MAP[word] - 1
            if 0 <= pos < len(profiles):
                chosen = profiles[pos]
                return {"resolved": True, "profile": chosen.to_dict(), "candidates": [chosen.to_dict()]}
            return {
                "resolved": False,
                "error": f"Requested profile #{pos + 1}, but only {len(profiles)} Chrome profiles exist.",
                "candidates": [p.to_dict() for p in profiles],
            }

    # Exact matches on directory, display name, gaia_name, or email
    exact: list[ChromeProfile] = []
    for p in profiles:
        if q in (
            p.directory.lower(),
            p.name.lower(),
            p.gaia_name.lower(),
            p.account_email.lower(),
        ):
            exact.append(p)

    if len(exact) == 1:
        return {"resolved": True, "profile": exact[0].to_dict(), "candidates": [exact[0].to_dict()]}
    if len(exact) > 1:
        return {
            "resolved": False,
            "ambiguous": True,
            "candidates": [p.to_dict() for p in exact],
            "message": (
                f"Multiple Chrome profiles match '{profile_query}': "
                + ", ".join(
                    f"{p.name} ({p.directory}" + (f", {p.account_email}" if p.account_email else "") + ")"
                    for p in exact
                )
                + ". Ask the user which profile they want."
            ),
        }

    # Partial matches
    partial: list[ChromeProfile] = []
    for p in profiles:
        hay = f"{p.directory} {p.name} {p.gaia_name} {p.account_email}".lower()
        if q in hay:
            partial.append(p)

    if len(partial) == 1:
        return {"resolved": True, "profile": partial[0].to_dict(), "candidates": [partial[0].to_dict()]}
    if len(partial) > 1:
        return {
            "resolved": False,
            "ambiguous": True,
            "candidates": [p.to_dict() for p in partial],
            "message": (
                f"Multiple Chrome profiles partially match '{profile_query}'. "
                "Ask the user which profile to open."
            ),
        }

    return {
        "resolved": False,
        "ambiguous": True,
        "candidates": [p.to_dict() for p in profiles],
        "message": (
            f"No existing Chrome profile is named '{profile_query}'. "
            "Do not create a new profile. Show the existing profiles and ask the user which one to use."
        ),
    }


def open_chrome_profile(
    profile_query: str = "",
    url: str = "",
    aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Launch or focus an existing Google Chrome profile (and optionally open a public URL)."""
    chrome_bin = detect_chrome_binary()
    if not chrome_bin:
        return {"opened": False, "verified": False, "error": "Google Chrome / Chromium is not installed."}

    res = resolve_chrome_profile(profile_query=profile_query, aliases=aliases)
    if not res.get("resolved"):
        return {
            "opened": False,
            "verified": False,
            "ambiguous": bool(res.get("ambiguous")),
            "candidates": res.get("candidates", []),
            "error": res.get("message") or res.get("error") or "Profile could not be resolved.",
        }

    prof = res["profile"]
    prof_dir = str(prof["directory"])
    safe_url = validate_public_url(url) if url.strip() else ""

    # If already running and no URL is needed, focus it cleanly first
    if prof.get("is_running") and not safe_url:
        foc = focus_chrome_profile(prof_dir)
        if foc.get("focused"):
            return {
                "opened": True,
                "verified": True,
                "already_running": True,
                "focused": True,
                "profile": prof,
            }

    cmd = [chrome_bin, f"--profile-directory={prof_dir}"]
    if safe_url:
        cmd.append(safe_url)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception as exc:
        return {"opened": False, "verified": False, "error": f"Failed to launch Chrome: {exc}"}

    # Fast honest verification (<250ms); never block waiting for browser tabs or webpages to finish loading
    t_ver0 = time.perf_counter()
    process_started = False
    window_visible = False
    windows: list[str] = []
    deadline = time.monotonic() + 0.25
    while time.monotonic() < deadline:
        any_running, _ = _running_chrome_profile_dirs()
        if any_running or proc.poll() is None:
            process_started = True
            break
        time.sleep(0.05)

    if process_started:
        try:
            if shutil.which("wmctrl"):
                wproc = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, timeout=0.4, check=False)
                if wproc.returncode == 0:
                    for line in wproc.stdout.splitlines():
                        parts = line.split(None, 3)
                        if len(parts) >= 4 and "chrome" in parts[3].lower():
                            windows.append(parts[3].strip())
                    if windows:
                        window_visible = True
        except Exception:
            pass
        if not window_visible:
            def _bg_chrome_watch() -> None:
                try:
                    get_accessible_windows()
                except Exception:
                    pass
            threading.Thread(target=_bg_chrome_watch, name="ApexChromeVerify", daemon=True).start()

    verify_ms = round((time.perf_counter() - t_ver0) * 1000.0, 2)
    return {
        "opened": process_started or proc.poll() in (None, 0),
        "verified": process_started,
        "launch_requested": True,
        "process_started": process_started,
        "window_visible": window_visible,
        "website_loaded": False,
        "pid": proc.pid,
        "profile": prof,
        "url": safe_url,
        "windows": windows,
        "verify_ms": verify_ms,
    }


def focus_chrome_profile(profile_query: str = "", aliases: dict[str, str] | None = None) -> dict[str, Any]:
    """Focus an already-running Chrome profile window."""
    res = resolve_chrome_profile(profile_query=profile_query, aliases=aliases)
    if not res.get("resolved"):
        return {
            "focused": False,
            "ambiguous": bool(res.get("ambiguous")),
            "candidates": res.get("candidates", []),
            "error": res.get("message") or res.get("error") or "Profile could not be resolved.",
        }
    prof = res["profile"]
    name = str(prof["name"])
    email = str(prof.get("account_email") or "")

    # Try matching open Chrome window title
    for q in (name, email, "google chrome", "chrome"):
        if not q:
            continue
        wres = focus_window(q)
        if wres.get("focused"):
            return {"focused": True, "profile": prof, **wres}

    # Chromium/Chrome focuses the running profile window when invoked with --profile-directory
    chrome_bin = detect_chrome_binary()
    if chrome_bin and prof.get("is_running"):
        subprocess.Popen(
            [chrome_bin, f"--profile-directory={prof['directory']}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"focused": True, "method": "chrome_profile_activate", "profile": prof}

    return {"focused": False, "profile": prof, "error": f"Chrome profile '{name}' is not currently open."}


def inspect_visible_google_accounts(active_profile_dir: str = "") -> dict[str, Any]:
    """Inspect visible Google account entries via AT-SPI2 Chrome UI and Chrome Local State metadata."""
    profiles = list_chrome_profiles()
    profile_accounts = [
        {
            "profile_name": p.name,
            "directory": p.directory,
            "gaia_name": p.gaia_name,
            "email": p.account_email,
            "is_running": p.is_running,
        }
        for p in profiles
        if p.account_email or p.gaia_name
    ]

    # Inspect visible Google account chooser elements inside Chrome via AT-SPI2
    tree = inspect_ui_tree(app_query="chrome", max_depth=7, max_nodes=120)
    visible_emails: list[str] = []
    visible_labels: list[str] = []
    email_re = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    for el in tree.get("elements", []):
        name = str(el.get("name") or "").strip()
        if not name:
            continue
        found_emails = email_re.findall(name)
        for em in found_emails:
            if em not in visible_emails:
                visible_emails.append(em)
                visible_labels.append(name)

    return {
        "active_profile_dir": active_profile_dir,
        "visible_chooser_emails": visible_emails,
        "visible_chooser_labels": visible_labels,
        "chrome_profile_accounts": profile_accounts,
        "note": "Only visible UI labels and non-secret profile metadata are inspected; passwords/cookies are never accessed.",
    }


def select_visible_google_account(account_hint: str) -> dict[str, Any]:
    """Select an unambiguous visible Google account in Chrome UI via AT-SPI2."""
    hint = account_hint.strip().lower()
    if not hint:
        return {"selected": False, "error": "Account name, email, or ordinal (e.g. 'second') is required."}

    inspected = inspect_visible_google_accounts()
    emails = inspected["visible_chooser_emails"]
    labels = inspected["visible_chooser_labels"]

    if not emails:
        return {
            "selected": False,
            "accounts": inspected["chrome_profile_accounts"],
            "error": (
                "No visible Google account chooser is currently open in the Chrome accessibility tree. "
                "Open the Google account chooser / Gmail page or upload a screenshot so I can see the accounts."
            ),
        }

    chosen_email = ""
    for word in hint.split():
        if word in _ORDINAL_MAP:
            idx = _ORDINAL_MAP[word] - 1
            if 0 <= idx < len(emails):
                chosen_email = emails[idx]
                break
            return {
                "selected": False,
                "accounts": emails,
                "error": f"Requested account #{idx + 1}, but only {len(emails)} accounts are visible.",
            }

    if not chosen_email:
        matches = [em for em, lbl in zip(emails, labels) if hint in em.lower() or hint in lbl.lower()]
        if len(matches) == 1:
            chosen_email = matches[0]
        elif len(matches) > 1:
            return {
                "selected": False,
                "ambiguous": True,
                "accounts": matches,
                "message": f"Multiple visible Google accounts match '{account_hint}': {', '.join(matches)}. Ask the user which one to choose.",
            }
        else:
            return {
                "selected": False,
                "accounts": emails,
                "error": f"No visible Google account matched '{account_hint}'. Visible accounts: {', '.join(emails)}.",
            }

    res = click_ui_element("chrome", chosen_email)
    return {
        "selected": bool(res.get("clicked")),
        "selected_account": chosen_email,
        "accounts": emails,
        **res,
    }
