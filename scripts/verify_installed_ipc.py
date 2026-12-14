"""Verify that an installed APEX instance responds cleanly via IPC STATUS and shuts down on QUIT."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ipc import send_ipc_command  # noqa: E402


def main() -> int:
    for attempt in range(1, 21):
        status = send_ipc_command("STATUS")
        if status and status.get("ok"):
            print(f"IPC STATUS (attempt {attempt}): {status}")
            quit_resp = send_ipc_command("QUIT")
            print(f"IPC QUIT: {quit_resp}")
            return 0 if (quit_resp and quit_resp.get("ok")) else 1
        time.sleep(1.0)
    print("ERROR: Installed APEX instance did not respond to IPC STATUS.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
