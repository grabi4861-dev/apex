"""Safe non-shell subprocess command executor."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass

from terminal.validator import CommandValidationResult, validate_command

logger = logging.getLogger("apex.terminal.executor")


@dataclass(frozen=True)
class CommandExecutionOutput:
    command: str
    allowed: bool
    permission_level: int
    returncode: int
    stdout: str
    stderr: str
    reason: str


class TerminalExecutor:
    """Executes only validated, allowlisted Linux commands without shell=True."""

    def inspect(self, raw_command: str) -> CommandValidationResult:
        return validate_command(raw_command)

    def run_validated(self, raw_command: str, timeout: int = 20, cwd: str | None = None) -> CommandExecutionOutput:
        val = validate_command(raw_command)
        if not val.allowed:
            return CommandExecutionOutput(
                command=raw_command,
                allowed=False,
                permission_level=val.permission_level,
                returncode=-1,
                stdout="",
                stderr=val.reason,
                reason=val.reason,
            )

        argv = list(val.argv)
        # Safety bound for ping if user omitted -c
        if argv[0].rsplit("/", 1)[-1] == "ping" and "-c" not in argv:
            argv.extend(["-c", "4"])

        try:
            proc = subprocess.run(
                argv,
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=cwd,
                check=False,
            )
            return CommandExecutionOutput(
                command=raw_command,
                allowed=True,
                permission_level=val.permission_level,
                returncode=proc.returncode,
                stdout=proc.stdout[:16000],
                stderr=proc.stderr[:8000],
                reason=val.reason,
            )
        except FileNotFoundError:
            return CommandExecutionOutput(
                command=raw_command,
                allowed=True,
                permission_level=val.permission_level,
                returncode=127,
                stdout="",
                stderr=f"Command not found: {argv[0]}",
                reason=val.reason,
            )
        except subprocess.TimeoutExpired:
            return CommandExecutionOutput(
                command=raw_command,
                allowed=True,
                permission_level=val.permission_level,
                returncode=-2,
                stdout="",
                stderr=f"Command timed out after {timeout}s.",
                reason=val.reason,
            )
