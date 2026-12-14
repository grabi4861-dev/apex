"""Linux desktop application discovery, launching with verification, focusing, and graceful closing."""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil

from desktop.accessibility import click_ui_element, get_accessible_windows, inspect_ui_tree

logger = logging.getLogger("apex.desktop.apps")

_APP_CACHE_LOCK = threading.Lock()
_APP_CACHE_TTL_SEC = 60.0
_APP_CACHE_TS = 0.0
_APP_CACHE_LIST: list["DesktopApp"] = []

_DEFAULT_APP_DIRS = (
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
    Path.home() / ".local" / "share" / "applications",
    Path("/var/lib/snapd/desktop/applications"),
    Path("/var/lib/flatpak/exports/share/applications"),
    Path.home() / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
)

# Essential Linux desktop / session processes that must NEVER be killed when closing user apps
_ESSENTIAL_PROCESSES = frozenset({
    "systemd", "init", "gnome-shell", "mutter", "wayland", "xwayland",
    "dbus-daemon", "dbus-broker", "pipewire", "pipewire-pulse", "wireplumber",
    "pulseaudio", "gjs", "gdm", "gdm3", "gdm-wayland-session", "gdm-session-worker",
    "at-spi-bus-launcher", "at-spi2-registryd", "xdg-desktop-portal",
    "xdg-desktop-portal-gnome", "xdg-desktop-portal-gtk", "xdg-document-portal",
    "xdg-permission-store", "ibus-daemon", "ibus-x11", "ibus-extension-gtk3",
    "ibus-portal", "evolution-alarm-notify", "update-notifier", "nm-applet",
    "polkit-gnome-authentication-agent-1", "ssh-agent", "gpg-agent", "gnome-session-binary",
    "gnome-session-ctl", "gnome-keyring-daemon", "tracker-miner-fs-3", "snapd-desktop-integration",
})

_TERMINAL_CANDIDATES = (
    "gnome-terminal",
    "konsole",
    "xfce4-terminal",
    "kitty",
    "alacritty",
    "tilix",
    "terminator",
    "mate-terminal",
    "lxterminal",
    "qterminal",
    "wezterm",
    "x-terminal-emulator",
)

# Natural-language aliases -> desktop/process hints (never restricting to a fixed list)
_APP_ALIASES: dict[str, tuple[str, ...]] = {
    "antigravity": ("antigravity", "antigravity-ide", "antigravity ide"),
    "antigravity ide": ("antigravity", "antigravity-ide"),
    "ai editor": ("antigravity", "cursor", "code"),
    "my ai editor": ("antigravity", "cursor", "code"),
    "chrome": ("google chrome", "google-chrome", "chrome"),
    "google chrome": ("google chrome", "google-chrome", "chrome"),
    "browser": ("google chrome", "firefox", "chromium"),
    "web browser": ("google chrome", "firefox", "chromium"),
    "files": ("files", "org.gnome.nautilus", "nautilus", "thunar", "dolphin", "nemo"),
    "file manager": ("files", "org.gnome.nautilus", "nautilus", "thunar", "dolphin", "nemo"),
    "explorer": ("files", "org.gnome.nautilus", "nautilus"),
    "vscode": ("visual studio code", "code"),
    "vs code": ("visual studio code", "code"),
    "settings": ("settings", "org.gnome.settings", "gnome-control-center", "system settings"),
    "system settings": ("settings", "org.gnome.settings", "gnome-control-center"),
    "terminal": ("terminal", "org.gnome.terminal", "gnome-terminal", "gnome-terminal-server", "konsole", "xfce4-terminal", "kitty", "alacritty"),
    "my terminal": ("terminal", "org.gnome.terminal", "gnome-terminal", "gnome-terminal-server"),
    "command prompt": ("terminal", "org.gnome.terminal", "gnome-terminal", "gnome-terminal-server"),
    "console": ("terminal", "org.gnome.terminal", "gnome-terminal", "konsole"),
    "calculator": ("calculator", "org.gnome.calculator", "gnome-calculator", "kcalc", "galculator"),
    "calc": ("calculator", "org.gnome.calculator", "gnome-calculator"),
    "firefox": ("firefox", "firefox_firefox", "org.mozilla.firefox"),
}

_STRIP_PREFIXES = ("open ", "launch ", "start ", "run ", "my ", "the ")


@dataclass(frozen=True)
class DesktopApp:
    name: str
    exec_cmd: str
    desktop_file: str
    desktop_id: str = ""
    generic_name: str = ""
    keywords: str = ""
    categories: str = ""
    wm_class: str = ""
    source: str = "desktop"  # desktop | snap | flatpak | appimage | binary


def _iter_app_dirs() -> list[Path]:
    dirs: list[Path] = list(_DEFAULT_APP_DIRS)
    xdg_data = os.environ.get("XDG_DATA_DIRS", "")
    for part in xdg_data.split(":"):
        if part.strip():
            p = Path(part.strip()) / "applications"
            if p not in dirs:
                dirs.append(p)
    return [d for d in dirs if d.is_dir()]


def _clean_exec_argv(exec_cmd: str) -> list[str]:
    """Parse a .desktop Exec= string safely, removing %u/%U/%f/%F field codes."""
    tokens = shlex.split(exec_cmd)
    cleaned = [t for t in tokens if not (len(t) == 2 and t.startswith("%"))]
    return cleaned


def discover_applications(force_refresh: bool = False) -> list[DesktopApp]:
    """Scan standard XDG, Snap, Flatpak, AppImage, and known binary locations for installed apps (cached 60s)."""
    global _APP_CACHE_TS, _APP_CACHE_LIST
    now = time.monotonic()
    with _APP_CACHE_LOCK:
        if not force_refresh and _APP_CACHE_LIST and (now - _APP_CACHE_TS) < _APP_CACHE_TTL_SEC:
            return list(_APP_CACHE_LIST)

    apps: dict[str, DesktopApp] = {}
    waydroid_entries: list[DesktopApp] = []

    for folder in _iter_app_dirs():
        is_snap = "snapd" in str(folder)
        is_flatpak = "flatpak" in str(folder)
        src_kind = "snap" if is_snap else ("flatpak" if is_flatpak else "desktop")

        for desktop_file in sorted(folder.glob("*.desktop")):
            name = ""
            generic_name = ""
            exec_cmd = ""
            keywords = ""
            categories = ""
            wm_class = ""
            no_display = False
            hidden = False
            in_main_entry = False
            try:
                for line in desktop_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    stripped = line.strip()
                    if stripped.startswith("["):
                        in_main_entry = stripped == "[Desktop Entry]"
                        continue
                    if not in_main_entry:
                        continue
                    if line.startswith("Name=") and not name:
                        name = line.split("=", 1)[1].strip()
                    elif line.startswith("GenericName=") and not generic_name:
                        generic_name = line.split("=", 1)[1].strip()
                    elif line.startswith("Exec=") and not exec_cmd:
                        exec_cmd = line.split("=", 1)[1].strip()
                    elif line.startswith("Keywords=") and not keywords:
                        keywords = line.split("=", 1)[1].strip()
                    elif line.startswith("Categories=") and not categories:
                        categories = line.split("=", 1)[1].strip()
                    elif line.startswith("StartupWMClass=") and not wm_class:
                        wm_class = line.split("=", 1)[1].strip()
                    elif stripped in ("NoDisplay=true", "Hidden=true"):
                        no_display = True
                        if stripped == "Hidden=true":
                            hidden = True
            except OSError:
                continue

            if no_display or hidden or not name or not exec_cmd:
                continue

            entry = DesktopApp(
                name=name,
                exec_cmd=exec_cmd,
                desktop_file=str(desktop_file),
                desktop_id=desktop_file.name,
                generic_name=generic_name,
                keywords=keywords,
                categories=categories,
                wm_class=wm_class,
                source=src_kind,
            )
            if desktop_file.name.startswith("waydroid."):
                waydroid_entries.append(entry)
                continue
            apps.setdefault(name.lower(), entry)

    # Register waydroid entries only if they don't collide with native Linux apps
    for entry in waydroid_entries:
        apps.setdefault(entry.name.lower(), entry)

    # Discover AppImages in ~/Applications and ~/.local/bin
    for appimg_dir in (Path.home() / "Applications", Path.home() / ".local" / "bin"):
        if appimg_dir.is_dir():
            for p in sorted(appimg_dir.glob("*.AppImage")):
                if os.access(p, os.X_OK):
                    stem = p.stem.split("-")[0].replace("_", " ").strip() or p.stem
                    apps.setdefault(
                        stem.lower(),
                        DesktopApp(
                            name=stem,
                            exec_cmd=shlex.quote(str(p)),
                            desktop_file="",
                            desktop_id=p.name,
                            keywords="appimage",
                            source="appimage",
                        ),
                    )

    # Discover Antigravity & major installed binaries that may lack a .desktop file
    extra_bins: list[tuple[str, tuple[str, ...], str, str]] = [
        ("Antigravity", ("/usr/bin/antigravity", "/opt/antigravity-ide/antigravity", "/opt/antigravity-2/antigravity"), "AI Editor;IDE;Development", "antigravity"),
        ("Google Chrome", ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable"), "Web Browser;Internet", "google-chrome"),
        ("Chromium", ("/usr/bin/chromium", "/usr/bin/chromium-browser"), "Web Browser;Internet", "chromium"),
        ("Firefox", ("/usr/bin/firefox", "/snap/bin/firefox"), "Web Browser;Internet", "firefox"),
        ("Visual Studio Code", ("/usr/bin/code", "/snap/bin/code"), "Editor;IDE;Development", "code"),
        ("Cursor", ("/usr/bin/cursor",), "AI Editor;IDE", "cursor"),
    ]
    for disp_name, paths, kw, wm in extra_bins:
        if disp_name.lower() in apps:
            continue
        found_bin = shutil.which(wm) or next((p for p in paths if Path(p).is_file() and os.access(p, os.X_OK)), None)
        if found_bin:
            apps[disp_name.lower()] = DesktopApp(
                name=disp_name,
                exec_cmd=shlex.quote(found_bin),
                desktop_file="",
                desktop_id="",
                keywords=kw,
                wm_class=wm,
                source="binary",
            )

    sorted_apps = sorted(apps.values(), key=lambda a: a.name.lower())
    with _APP_CACHE_LOCK:
        _APP_CACHE_LIST = sorted_apps
        _APP_CACHE_TS = time.monotonic()
    return list(sorted_apps)


def list_installed_applications(query: str = "", limit: int = 100) -> list[dict[str, str]]:
    """Return installed desktop applications filtered by optional search query."""
    q = query.strip().lower()
    apps = discover_applications()
    out: list[dict[str, str]] = []
    for a in apps:
        hay = f"{a.name} {a.generic_name} {a.desktop_id} {a.keywords} {a.categories} {a.wm_class}".lower()
        if q and q not in hay:
            continue
        out.append(
            {
                "name": a.name,
                "desktop_id": a.desktop_id,
                "exec": a.exec_cmd,
                "source": a.source,
            }
        )
        if len(out) >= limit:
            break
    return out


def _normalize_app_query(app_name: str) -> str:
    q = " ".join(app_name.strip().lower().split())
    for pref in _STRIP_PREFIXES:
        if q.startswith(pref):
            q = q[len(pref) :].strip()
    return q


def _match_desktop_app(app_name: str, apps: list[DesktopApp]) -> DesktopApp | None:
    q = _normalize_app_query(app_name)
    if not q:
        return None
    candidates = [q, *_APP_ALIASES.get(q, ())]

    # 1. Exact non-waydroid match first
    for cand in candidates:
        exact = next(
            (
                a
                for a in apps
                if not a.desktop_id.startswith("waydroid.")
                and (a.name.lower() == cand or a.desktop_id.lower() == f"{cand}.desktop" or a.wm_class.lower() == cand)
            ),
            None,
        )
        if exact:
            return exact

    # 2. Exact match including waydroid if nothing native matched
    for cand in candidates:
        exact = next((a for a in apps if a.name.lower() == cand or a.desktop_id.lower() == f"{cand}.desktop"), None)
        if exact:
            return exact

    # 3. Partial match prioritizing native desktop entries over waydroid
    native_apps = [a for a in apps if not a.desktop_id.startswith("waydroid.")]
    for pool in (native_apps, apps):
        for cand in candidates:
            partial = next(
                (
                    a
                    for a in pool
                    if cand in a.name.lower()
                    or cand in a.desktop_id.lower()
                    or cand in a.wm_class.lower()
                    or cand in a.keywords.lower()
                    or cand in a.generic_name.lower()
                ),
                None,
            )
            if partial:
                return partial
    return None


def find_application(query: str) -> dict[str, Any]:
    """Search installed applications, aliases, and binaries without launching."""
    q = _normalize_app_query(query)
    if not q:
        return {"found": False, "error": "Application query cannot be empty."}
    apps = discover_applications()
    best = _match_desktop_app(q, apps)
    matches = list_installed_applications(query=q, limit=15)
    if best is not None:
        return {
            "found": True,
            "best_match": {
                "name": best.name,
                "exec": best.exec_cmd,
                "desktop_id": best.desktop_id,
                "desktop_file": best.desktop_file,
                "source": best.source,
            },
            "matches": matches,
        }
    exe_path = shutil.which(q)
    if exe_path:
        return {
            "found": True,
            "best_match": {"name": q, "exec": exe_path, "desktop_id": "", "source": "binary"},
            "matches": matches,
        }
    return {
        "found": False,
        "query": query,
        "matches": matches,
        "error": f"No installed application found matching '{query}'.",
    }


def detect_installed_terminal() -> dict[str, str] | None:
    """Dynamically discover an installed Linux terminal emulator."""
    apps = discover_applications()
    for candidate in _TERMINAL_CANDIDATES:
        bin_path = shutil.which(candidate)
        if bin_path:
            matched = _match_desktop_app(candidate, apps)
            return {
                "name": matched.name if matched else candidate,
                "binary": bin_path,
                "desktop_id": matched.desktop_id if matched else "",
            }
    for a in apps:
        if "terminalemulator" in a.categories.lower():
            argv = _clean_exec_argv(a.exec_cmd)
            if argv:
                return {"name": a.name, "binary": argv[0], "desktop_id": a.desktop_id}
    return None


def _process_matches_terms(pname: str, exe_path: str, cmdline: list[str], terms: tuple[str, ...]) -> bool:
    """Match ONLY against process name or executable basename, never against arbitrary CLI flags/paths."""
    exe_base = Path(exe_path).name.lower() if exe_path else ""
    argv0_base = Path(cmdline[0]).name.lower() if cmdline else ""
    candidates = [c for c in (pname, exe_base, argv0_base) if c]
    for term in terms:
        t = term.strip().lower()
        if not t or len(t) < 3:
            continue
        for cand in candidates:
            if cand == t or cand.startswith(t) or (len(t) >= 5 and t in cand):
                return True
    return False


def _resolve_process_terms(query: str, match: DesktopApp | None) -> tuple[str, ...]:
    """Build safe executable/process-name matching terms (excluding generic human labels like 'files')."""
    _GENERIC_LABELS = {"files", "file manager", "explorer", "settings", "system settings", "browser", "web browser", "ai editor", "my ai editor", "command prompt"}
    terms: list[str] = []
    if query not in _GENERIC_LABELS:
        terms.append(query)
    for alias in _APP_ALIASES.get(query, ()):
        if alias not in _GENERIC_LABELS and " " not in alias:
            terms.append(alias)
    if match:
        argv_exec = _clean_exec_argv(match.exec_cmd)
        if argv_exec:
            exe_token = argv_exec[0].rsplit("/", 1)[-1].lower()
            if exe_token and exe_token not in _GENERIC_LABELS:
                terms.append(exe_token)
        if match.wm_class and " " not in match.wm_class:
            terms.append(match.wm_class.lower())
        if match.name.lower() not in _GENERIC_LABELS and " " not in match.name:
            terms.append(match.name.lower())
    return tuple(dict.fromkeys(t for t in terms if t))


def _is_process_running(query_terms: tuple[str, ...]) -> list[int]:
    current_uid = os.getuid()
    pids: list[int] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline", "uids"]):
        try:
            uids = proc.info.get("uids")
            if uids and uids.real != current_uid:
                continue
            if proc.pid == os.getpid():
                continue
            pname = str(proc.info.get("name") or "").lower()
            if pname in _ESSENTIAL_PROCESSES:
                continue
            cmdline = proc.info.get("cmdline") or []
            exe_path = str(proc.info.get("exe") or "")
            if _process_matches_terms(pname, exe_path, cmdline, query_terms):
                pids.append(proc.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def list_running_applications() -> list[dict[str, Any]]:
    """List currently running user desktop applications combining AT-SPI2 windows and psutil."""
    atspi = get_accessible_windows()
    apps: list[dict[str, Any]] = []
    for entry in atspi:
        pid = int(entry.get("pid") or 0)
        aname = str(entry.get("app") or "")
        wins = [str(w) for w in entry.get("windows", []) if str(w).strip()]
        if not wins and aname.lower() in _ESSENTIAL_PROCESSES:
            continue
        apps.append(
            {
                "app": aname,
                "pid": pid,
                "windows": wins,
                "source": "atspi",
            }
        )
    return apps


def _wmctrl_windows_matching(search_terms: tuple[str, ...]) -> list[str]:
    """Quick (<20ms) window-title probe via wmctrl; never blocks on AT-SPI."""
    if not shutil.which("wmctrl"):
        return []
    try:
        proc = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, timeout=0.4, check=False)
        if proc.returncode != 0:
            return []
        hits: list[str] = []
        for line in proc.stdout.splitlines():
            parts = line.split(None, 3)
            if len(parts) >= 4:
                title = parts[3].strip()
                low = title.lower()
                if title and any(t and t in low for t in search_terms):
                    hits.append(title)
        return hits
    except Exception:
        return []


def _verify_app_running(
    search_terms: tuple[str, ...],
    launched_proc: subprocess.Popen | None,
    launch_method: str,
    timeout_s: float = 0.30,
) -> tuple[bool, bool, list[str], list[int], float]:
    """Fast honest verification: returns (process_started, window_visible, detected_windows, pids, verify_ms)."""
    t0 = time.perf_counter()
    process_started = False
    window_visible = False
    detected_windows: list[str] = []
    pids_now: list[int] = []

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        pids_now = _is_process_running(search_terms)
        if pids_now or (launched_proc is not None and launched_proc.poll() is None):
            process_started = True
            break
        if launched_proc and launched_proc.poll() not in (None, 0) and launch_method != "gtk-launch":
            break
        time.sleep(0.05)

    # Fast wmctrl probe (<20ms); heavy AT-SPI scan stays strictly off the hot path
    if process_started:
        detected_windows = _wmctrl_windows_matching(search_terms)
        if detected_windows:
            window_visible = True

    if process_started and not window_visible:
        def _bg_watch() -> None:
            end_ts = time.monotonic() + 4.0
            while time.monotonic() < end_ts:
                time.sleep(0.5)
                try:
                    for item in get_accessible_windows():
                        aname = str(item.get("app") or "").lower()
                        wins = [str(w) for w in item.get("windows", []) if str(w).strip()]
                        if wins and any(t and (t in aname or any(t in w.lower() for w in wins)) for t in search_terms):
                            logger.debug("Async window verified for %s: %s", search_terms[:1], wins[:2])
                            return
                except Exception:
                    return

        threading.Thread(target=_bg_watch, name="ApexAppVerify", daemon=True).start()

    verify_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return process_started, window_visible, detected_windows, pids_now, verify_ms


def launch_application(app_name: str, args: list[str] | None = None) -> dict[str, Any]:
    """Open an installed Linux application dynamically by name/alias and verify it actually opened."""
    query = _normalize_app_query(app_name)
    if not query:
        return {"launched": False, "verified": False, "error": "Application name cannot be empty."}

    apps = discover_applications()
    match = _match_desktop_app(query, apps)

    search_terms = _resolve_process_terms(query, match)

    existing_pids = _is_process_running(search_terms)
    already_running = bool(existing_pids)
    extra_args = [str(a) for a in (args or []) if str(a).strip()]

    launched_proc: subprocess.Popen | None = None
    launch_method = ""
    display_name = match.name if match else app_name.strip()

    try:
        if match is not None and match.desktop_id and not extra_args and shutil.which("gtk-launch"):
            launched_proc = subprocess.Popen(
                ["gtk-launch", match.desktop_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            launch_method = "gtk-launch"
        elif match is not None:
            argv = _clean_exec_argv(match.exec_cmd) + extra_args
            if not argv:
                return {"launched": False, "verified": False, "error": f"Desktop entry for '{display_name}' has empty Exec."}
            launched_proc = subprocess.Popen(
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            launch_method = match.source or "desktop_exec"
        else:
            exe_path = shutil.which(query)
            if not exe_path and query in ("terminal", "command prompt", "my terminal"):
                term = detect_installed_terminal()
                if term:
                    exe_path = term["binary"]
                    display_name = term["name"]
            if not exe_path:
                return {
                    "launched": False,
                    "verified": False,
                    "installed": False,
                    "error": f"Application '{app_name}' is not installed or could not be found.",
                }
            launched_proc = subprocess.Popen(
                [exe_path, *extra_args],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            launch_method = "which_binary"
    except Exception as exc:
        return {"launched": False, "verified": False, "error": f"Failed to launch '{display_name}': {exc}"}

    process_started, window_visible, detected_windows, pids_now, verify_ms = _verify_app_running(
        search_terms, launched_proc, launch_method
    )
    if not process_started and launch_method == "gtk-launch" and match is not None and match.exec_cmd:
        argv = _clean_exec_argv(match.exec_cmd) + extra_args
        if argv:
            try:
                launched_proc = subprocess.Popen(
                    argv,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                launch_method = match.source or "desktop_exec_fallback"
                process_started, window_visible, detected_windows, pids_now, verify_ms = _verify_app_running(
                    search_terms, launched_proc, launch_method
                )
            except Exception:
                pass
    if pids_now:
        existing_pids = pids_now

    launch_accepted = launched_proc is not None and launched_proc.poll() in (None, 0)
    return {
        "launched": process_started or launch_accepted,
        "verified": process_started,
        "launch_requested": True,
        "process_started": process_started,
        "window_visible": window_visible,
        "website_loaded": False,
        "already_running": already_running,
        "name": display_name,
        "pid": launched_proc.pid if launched_proc else (existing_pids[0] if existing_pids else 0),
        "windows": detected_windows,
        "method": launch_method,
        "verify_ms": verify_ms,
    }


def focus_application(app_name: str) -> dict[str, Any]:
    """Focus or raise a running application by name."""
    from desktop.windows import focus_window

    wres = focus_window(app_name)
    if wres.get("focused"):
        return wres

    apps = discover_applications()
    match = _match_desktop_app(app_name, apps)
    if match and match.desktop_id and shutil.which("gtk-launch"):
        pids = _is_process_running((app_name.lower(), match.name.lower()))
        if pids:
            subprocess.Popen(
                ["gtk-launch", match.desktop_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return {"focused": True, "method": "gtk-launch", "name": match.name}
    return {"focused": False, "error": f"Running application '{app_name}' not found or could not be focused."}


def _has_save_dialog(app_query: str) -> bool:
    """Check AT-SPI tree for unsaved-changes / save-prompt dialogs before escalating close."""
    tree = inspect_ui_tree(app_query=app_query, max_depth=4, max_nodes=60)
    for el in tree.get("elements", []):
        role = str(el.get("role") or "").lower()
        name = str(el.get("name") or "").lower()
        if role in ("dialog", "alert", "push button") and any(
            tok in name for tok in ("save", "unsaved", "discard", "don't save", "changes")
        ):
            return True
    return False


def _graceful_close_windows(terms: tuple[str, ...], check_atspi: bool = True) -> tuple[int, list[str]]:
    """Attempt graceful window close via wmctrl -ic (and at most one AT-SPI fallback)."""
    closed_methods: list[str] = []
    if shutil.which("wmctrl"):
        proc = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, timeout=1.5, check=False)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                parts = line.split(None, 3)
                if len(parts) >= 4:
                    wid, title = parts[0], parts[3]
                    if any(t in title.lower() for t in terms if t):
                        subprocess.run(["wmctrl", "-ic", wid], capture_output=True, timeout=1.0, check=False)
                        closed_methods.append("wmctrl_ic")

    if not closed_methods and check_atspi and terms and terms[0]:
        res = click_ui_element(terms[0], "Close", role_hint="push button")
        if res.get("clicked"):
            closed_methods.append("atspi_close_button")

    return len(closed_methods), closed_methods


def close_application(app_name: str, force: bool = False) -> dict[str, Any]:
    """Gracefully close a user-owned application (window close -> save-aware check -> SIGTERM)."""
    query = _normalize_app_query(app_name)
    if not query:
        return {"closed": 0, "verified": False, "error": "Application name cannot be empty."}

    if query in ("apex", "apex-agent") or query in _ESSENTIAL_PROCESSES:
        return {
            "closed": 0,
            "verified": False,
            "error": f"Refusing to terminate essential/protected process '{app_name}' via close_application.",
        }

    apps = discover_applications()
    match = _match_desktop_app(query, apps)
    terms = _resolve_process_terms(query, match)

    running_before = _is_process_running(terms)
    if not running_before:
        return {"closed": 0, "verified": True, "note": f"No running process found for '{app_name}'."}

    # 1. Try graceful window close first (gives save-aware apps a chance to prompt)
    is_browser = any(b in query for b in ("chrome", "chromium", "firefox", "brave"))
    graceful_count, methods = _graceful_close_windows(terms, check_atspi=not is_browser)
    if graceful_count > 0:
        time.sleep(0.45)
        still_running = _is_process_running(terms)
        if not still_running:
            return {"closed": len(running_before), "pids": running_before, "verified": True, "methods": methods}
        if not is_browser and _has_save_dialog(query):
            return {
                "closed": 0,
                "verified": False,
                "save_prompt_detected": True,
                "error": f"'{match.name if match else app_name}' has unsaved changes and is asking to save. Please respond to the save dialog.",
            }

    # 2. Send SIGTERM to user-owned matching processes (never essential or APEX)
    current_uid = os.getuid()
    termed_pids: list[int] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline", "uids"]):
        try:
            uids = proc.info.get("uids")
            if uids and uids.real != current_uid:
                continue
            if proc.pid == os.getpid():
                continue
            pname = str(proc.info.get("name") or "").lower()
            cmdline = proc.info.get("cmdline") or []
            cmd_joined = " ".join(cmdline).lower()
            exe_path = str(proc.info.get("exe") or "")
            if pname in _ESSENTIAL_PROCESSES or "apex/main.py" in cmd_joined:
                continue
            if _process_matches_terms(pname, exe_path, cmdline, terms):
                proc.terminate()
                termed_pids.append(proc.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    deadline = time.monotonic() + 1.5
    still_alive = [pid for pid in termed_pids if psutil.pid_exists(pid)]
    while still_alive and time.monotonic() < deadline:
        time.sleep(0.15)
        still_alive = [pid for pid in termed_pids if psutil.pid_exists(pid)]
    if still_alive and force:
        for pid in list(still_alive):
            try:
                psutil.Process(pid).kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        time.sleep(0.3)
        still_alive = [pid for pid in termed_pids if psutil.pid_exists(pid)]

    verified = len(still_alive) == 0
    return {
        "closed": len(termed_pids) - len(still_alive),
        "pids": termed_pids,
        "remaining_pids": still_alive,
        "verified": verified,
        "error": (f"Some processes for '{app_name}' refused graceful close (PIDs {still_alive})." if not verified else ""),
    }


def close_all_user_applications(
    exclude_apps: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Gracefully close all open user desktop applications without killing essential services or APEX."""
    excludes = {"apex", "gjs", "gnome-shell", *(x.strip().lower() for x in (exclude_apps or []) if x.strip())}
    atspi = get_accessible_windows()

    targets: list[str] = []
    seen: set[str] = set()
    for item in atspi:
        aname = str(item.get("app") or "").strip()
        pid = int(item.get("pid") or 0)
        wins = [str(w) for w in item.get("windows", []) if str(w).strip()]
        if not aname or not wins:
            continue
        low = aname.lower()
        if pid == os.getpid() or low in _ESSENTIAL_PROCESSES or any(ex in low for ex in excludes):
            continue
        # Double-check process cmdline isn't APEX itself
        if pid:
            try:
                cmd = " ".join(psutil.Process(pid).cmdline()).lower()
                if "apex/main.py" in cmd:
                    continue
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if low not in seen:
            seen.add(low)
            targets.append(aname)

    if not targets:
        return {"closed_apps": [], "failed_apps": [], "verified": True, "note": "No closable user application windows were open."}

    closed_apps: list[str] = []
    failed_apps: list[dict[str, Any]] = []
    for app in targets:
        res = close_application(app, force=force)
        if res.get("verified"):
            closed_apps.append(app)
        else:
            failed_apps.append({"app": app, "reason": res.get("error") or "Refused to close"})

    return {
        "closed_apps": closed_apps,
        "failed_apps": failed_apps,
        "verified": len(failed_apps) == 0,
    }
