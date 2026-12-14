"""Linux diagnostics helpers (journalctl logs, failed services, error explanations)."""

from __future__ import annotations

from terminal.executor import TerminalExecutor


class LinuxDiagnostics:
    """Read-only diagnostic queries using validated Linux tools."""

    def __init__(self, executor: TerminalExecutor | None = None) -> None:
        self.executor = executor or TerminalExecutor()

    def recent_system_logs(self, lines: int = 40, priority: str = "err") -> dict[str, object]:
        safe_lines = max(5, min(200, int(lines)))
        safe_prio = priority if priority in {"emerg", "alert", "crit", "err", "warning", "notice", "info"} else "err"
        cmd = f"journalctl -p {safe_prio} -n {safe_lines} --no-pager"
        res = self.executor.run_validated(cmd, timeout=10)
        return {
            "command": cmd,
            "returncode": res.returncode,
            "logs": res.stdout or res.stderr,
        }

    def failed_services(self) -> dict[str, object]:
        cmd = "systemctl --failed --no-pager"
        res = self.executor.run_validated(cmd, timeout=10)
        return {
            "command": cmd,
            "returncode": res.returncode,
            "output": res.stdout or res.stderr,
        }
