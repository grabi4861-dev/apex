"""Safe cross-platform file management with Level 3 protection for deletions."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

# Critical system directories across Linux, macOS, and Windows that APEX must NEVER delete or overwrite
_PROTECTED_ROOTS = (
    Path("/"),
    Path("/bin"),
    Path("/boot"),
    Path("/dev"),
    Path("/etc"),
    Path("/lib"),
    Path("/lib64"),
    Path("/proc"),
    Path("/root"),
    Path("/sbin"),
    Path("/sys"),
    Path("/usr"),
    Path("/var"),
    Path("/System"),
    Path("/Library"),
    Path("/Applications"),
)


def _is_protected_path(target: Path) -> bool:
    resolved = target.resolve()
    if resolved == Path.home().resolve():
        return True
    if resolved == resolved.anchor or str(resolved) == resolved.drive + "\\":
        return True
    low = str(resolved).lower().replace("/", "\\")
    if any(
        low == p or low.startswith(p + "\\")
        for p in ("c:\\windows", "c:\\program files", "c:\\program files (x86)")
    ) and low in ("c:\\windows", "c:\\program files", "c:\\program files (x86)"):
        return True
    for p in _PROTECTED_ROOTS:
        if resolved == p:
            return True
    return False


def create_folder(path: str) -> dict[str, Any]:
    target = Path(path).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    return {"created": True, "path": str(target)}


def search_files(root_dir: str, pattern: str, limit: int = 50) -> list[str]:
    base = Path(root_dir).expanduser().resolve()
    if not base.is_dir():
        return []
    matches: list[str] = []
    for item in base.rglob(pattern):
        matches.append(str(item))
        if len(matches) >= limit:
            break
    return matches


def resolve_user_folder(folder_name_or_path: str) -> Path:
    """Resolve friendly Linux user folder names like Downloads, Documents, Desktop, or custom paths."""
    raw = folder_name_or_path.strip()
    low = raw.lower()
    home = Path.home()
    named = {
        "home": home,
        "downloads": home / "Downloads",
        "documents": home / "Documents",
        "desktop": home / "Desktop",
        "pictures": home / "Pictures",
        "music": home / "Music",
        "videos": home / "Videos",
    }
    if low in named:
        return named[low]
    return Path(raw).expanduser().resolve()


def open_folder(folder_name_or_path: str) -> dict[str, Any]:
    """Open a directory in the host OS file manager (Nautilus / xdg-open / Explorer / Finder)."""
    target = resolve_user_folder(folder_name_or_path)
    if not target.is_dir():
        return {"opened": False, "error": f"Folder does not exist: {target}"}
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        os.startfile(str(target))  # type: ignore[attr-defined]
        return {"opened": True, "path": str(target), "app": "explorer"}
    if sys_name == "darwin":
        subprocess.Popen(["open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"opened": True, "path": str(target), "app": "finder"}
    if shutil.which("nautilus"):
        subprocess.Popen(["nautilus", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"opened": True, "path": str(target), "app": "nautilus"}
    if shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"opened": True, "path": str(target), "app": "xdg-open"}
    return {"opened": False, "error": "No desktop file opener available."}


def find_files_advanced(
    root_dir: str = "~",
    pattern: str = "*",
    min_size_mb: float | None = None,
    extension: str | None = None,
    latest_only: bool = False,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Search files with optional size filter (e.g. >100 MB), extension filter, and newest-first sorting."""
    base = resolve_user_folder(root_dir)
    if not base.is_dir():
        return []
    ext = extension.lower().lstrip(".") if extension else ""
    min_bytes = int(min_size_mb * 1024 * 1024) if min_size_mb is not None else 0
    results: list[dict[str, Any]] = []
    scanned = 0
    for item in base.rglob(pattern or "*"):
        scanned += 1
        if scanned > 25000:
            break
        try:
            if not item.is_file():
                continue
            if ext and item.suffix.lower().lstrip(".") != ext:
                continue
            st = item.stat()
            if st.st_size < min_bytes:
                continue
            results.append(
                {
                    "path": str(item),
                    "name": item.name,
                    "size_mb": round(st.st_size / (1024 * 1024), 2),
                    "mtime": st.st_mtime,
                }
            )
        except OSError:
            continue
    results.sort(key=lambda r: r["mtime"], reverse=True)
    return results[: (1 if latest_only else limit)]


def rename_path(src: str, new_name: str) -> dict[str, Any]:
    s = Path(src).expanduser().resolve()
    if not s.exists() or _is_protected_path(s):
        raise ValueError("Source path does not exist or is protected.")
    clean_name = Path(new_name).name
    if not clean_name:
        raise ValueError("Invalid new name.")
    dst = s.with_name(clean_name)
    s.rename(dst)
    return {"renamed": True, "from": str(s), "to": str(dst)}


def copy_path(src: str, dst: str) -> dict[str, Any]:
    s = Path(src).expanduser().resolve()
    d = Path(dst).expanduser().resolve()
    if not s.exists():
        raise FileNotFoundError(f"Source not found: {s}")
    if s.is_dir():
        shutil.copytree(s, d, dirs_exist_ok=True)
    else:
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
    return {"copied": True, "from": str(s), "to": str(d)}


def move_path(src: str, dst: str) -> dict[str, Any]:
    s = Path(src).expanduser().resolve()
    d = Path(dst).expanduser().resolve()
    if not s.exists() or _is_protected_path(s):
        raise ValueError("Source path does not exist or is protected.")
    d.parent.mkdir(parents=True, exist_ok=True)
    moved = shutil.move(str(s), str(d))
    return {"moved": True, "from": str(s), "to": str(moved)}


def open_file_os(path: str) -> dict[str, Any]:
    """Open a local file or folder using the active OS default handler."""
    target = Path(path).expanduser().resolve()
    if not target.exists():
        raise FileNotFoundError(f"Path not found: {target}")
    import platform

    sys_name = platform.system().lower()
    if sys_name == "windows":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys_name == "darwin":
        subprocess.Popen(["open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"opened": True, "path": str(target)}


def open_file_xdg(path: str) -> dict[str, Any]:
    """Backward-compatible wrapper around open_file_os()."""
    return open_file_os(path)


def delete_path(path: str) -> dict[str, Any]:
    """Delete a file or directory (Level 3 Protected — requires explicit user confirmation)."""
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return {"deleted": False, "error": "Target path does not exist."}
    if _is_protected_path(target):
        return {"deleted": False, "error": f"Refusing to delete protected system/home root: {target}"}
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"deleted": True, "path": str(target)}
