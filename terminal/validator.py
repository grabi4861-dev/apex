"""Command allowlisting, dangerous pattern rejection, and 3-tier permission classification."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

from core.tool_router import LEVEL_CONFIRMATION, LEVEL_NORMAL, LEVEL_PROTECTED

# Commands allowed in Level 1 (Read-only / safe inspection)
READ_ONLY_COMMANDS = frozenset({
    "ls", "pwd", "whoami", "id", "uname", "hostname", "hostnamectl", "lsb_release",
    "uptime", "date", "arch", "nproc", "echo", "realpath", "dirname", "basename",
    "df", "du", "free", "lscpu", "lsblk", "lsusb", "lspci", "lsmod", "ps", "top",
    "ip", "ss", "ping", "traceroute", "dig", "host", "whois",
    "journalctl", "which", "whereis", "env", "printenv", "head", "tail", "wc",
    "grep", "rg", "find", "stat", "file", "cat",
})

# Subcommand rules for multi-mode tools
GIT_READ_SUBCOMMANDS = frozenset({"status", "log", "diff", "branch", "show", "remote", "tag"})
GIT_WRITE_SUBCOMMANDS = frozenset({"add", "commit", "checkout", "switch", "pull", "fetch", "init", "clone"})
SYSTEMCTL_READ_SUBCOMMANDS = frozenset({"status", "list-units", "list-unit-files", "is-active", "is-enabled", "show"})
SYSTEMCTL_PROTECTED_SUBCOMMANDS = frozenset({"start", "stop", "restart", "reload", "enable", "disable", "mask"})
APT_READ_SUBCOMMANDS = frozenset({"list", "search", "show", "policy"})
APT_PROTECTED_SUBCOMMANDS = frozenset({"install", "remove", "purge", "autoremove", "upgrade", "full-upgrade", "update"})

# Hard-blocked dangerous tokens or patterns (NEVER executed automatically or via AI)
_FORBIDDEN_PATTERNS = (
    re.compile(r"[;&|`$<>]"),
    re.compile(r"\b(sudo|su|doas|pkexec)\b"),
    re.compile(r"\b(mkfs|fdisk|parted|wipefs|dd)\b"),
    re.compile(r":\(\)\s*\{"),
    re.compile(r"\brm\b.*(-rf|-fr|--no-preserve-root)"),
    re.compile(r"\bchmod\b.*777\s+/"),
)


@dataclass(frozen=True)
class CommandValidationResult:
    allowed: bool
    argv: list[str]
    permission_level: int
    reason: str


def validate_command(raw_command: str) -> CommandValidationResult:
    """Parse and strictly validate a Linux command against APEX allowlists and safety rules."""
    cmd = raw_command.strip()
    if not cmd:
        return CommandValidationResult(False, [], LEVEL_PROTECTED, "Command is empty.")

    for pat in _FORBIDDEN_PATTERNS:
        if pat.search(cmd):
            return CommandValidationResult(
                False,
                [],
                LEVEL_PROTECTED,
                "Command contains blocked shell metacharacters, privilege escalation, or destructive patterns.",
            )

    try:
        argv = shlex.split(cmd)
    except ValueError as exc:
        return CommandValidationResult(False, [], LEVEL_PROTECTED, f"Invalid command quoting: {exc}")

    if not argv:
        return CommandValidationResult(False, [], LEVEL_PROTECTED, "Command is empty.")

    exe = argv[0].rsplit("/", 1)[-1]
    sub = argv[1] if len(argv) > 1 else ""

    if exe in READ_ONLY_COMMANDS:
        # Restrict ping flood / unbounded ping
        if exe == "ping" and "-f" in argv:
            return CommandValidationResult(False, [], LEVEL_PROTECTED, "Ping flood (-f) is not permitted.")
        return CommandValidationResult(True, argv, LEVEL_NORMAL, f"Allowlisted read-only tool: {exe}")

    if exe == "git":
        if sub in GIT_READ_SUBCOMMANDS:
            return CommandValidationResult(True, argv, LEVEL_NORMAL, f"Allowlisted read-only git subcommand: {sub}")
        if sub in GIT_WRITE_SUBCOMMANDS:
            return CommandValidationResult(True, argv, LEVEL_CONFIRMATION, f"Git mutation requires confirmation: {sub}")
        return CommandValidationResult(False, [], LEVEL_PROTECTED, f"Git subcommand '{sub}' is not in allowlist.")

    if exe == "systemctl":
        if sub in SYSTEMCTL_READ_SUBCOMMANDS or "--failed" in argv:
            return CommandValidationResult(True, argv, LEVEL_NORMAL, "Allowlisted systemctl read inspection.")
        if sub in SYSTEMCTL_PROTECTED_SUBCOMMANDS:
            return CommandValidationResult(True, argv, LEVEL_PROTECTED, f"System service change '{sub}' is Level 3 Protected.")
        return CommandValidationResult(False, [], LEVEL_PROTECTED, f"Unsupported systemctl action: {sub}")

    if exe in ("apt", "apt-cache"):
        if exe == "apt-cache" or sub in APT_READ_SUBCOMMANDS:
            return CommandValidationResult(True, argv, LEVEL_NORMAL, "Allowlisted package query.")
        if sub in APT_PROTECTED_SUBCOMMANDS:
            return CommandValidationResult(True, argv, LEVEL_PROTECTED, f"Package modification '{sub}' is Level 3 Protected.")
        return CommandValidationResult(False, [], LEVEL_PROTECTED, f"Unsupported apt action: {sub}")

    if exe in ("python", "python3"):
        if "--version" in argv or "-V" in argv:
            return CommandValidationResult(True, argv, LEVEL_NORMAL, "Python version check.")
        if len(argv) >= 3 and argv[1] == "-m" and argv[2] in ("venv", "pip"):
            return CommandValidationResult(True, argv, LEVEL_CONFIRMATION, "Python venv/pip operation requires confirmation.")
        return CommandValidationResult(False, [], LEVEL_PROTECTED, "Arbitrary Python script execution is blocked via terminal validator.")

    if exe in ("nmap", "tshark"):
        # Require explicit confirmation for active network/packet tools
        if any(flag in argv for flag in ("-V", "--version", "-h", "--help")):
            return CommandValidationResult(True, argv, LEVEL_NORMAL, f"{exe} version/help check.")
        return CommandValidationResult(True, argv, LEVEL_CONFIRMATION, f"Authorized network tool '{exe}' requires confirmation.")

    if exe in ("mkdir", "cp", "mv", "touch"):
        return CommandValidationResult(True, argv, LEVEL_CONFIRMATION, f"Filesystem operation '{exe}' requires confirmation.")

    if exe in ("rm", "ufw", "reboot", "shutdown", "poweroff"):
        return CommandValidationResult(True, argv, LEVEL_PROTECTED, f"Critical system operation '{exe}' is Level 3 Protected.")

    return CommandValidationResult(False, [], LEVEL_PROTECTED, f"Command '{exe}' is not in the APEX allowlist.")
