#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Error: Virtual environment not found at $PROJECT_DIR/.venv" >&2
  exit 1
fi

echo "[1/4] Installing APEX Linux .desktop launcher and official logo icon..."
"$PYTHON_BIN" "$PROJECT_DIR/main.py" --install-desktop

echo "[2/4] Installing and enabling systemd user background service..."
"$PYTHON_BIN" -c "
from services.autostart import enable_autostart, get_autostart_status
res = enable_autostart(start_now=True)
print('Autostart enable:', res)
print('Service status:', get_autostart_status())
"

if [[ "${1:-}" == "--shortcut" ]]; then
  echo "[3/4] Creating Desktop shortcut..."
  "$PYTHON_BIN" -c "from services.launcher import create_desktop_shortcut; print(create_desktop_shortcut())"
else
  echo "[3/4] Skipping Desktop shortcut (pass --shortcut to create ~/Desktop/APEX.desktop)."
fi

echo "[4/4] Verifying APEX status..."
"$PYTHON_BIN" "$PROJECT_DIR/main.py" --status || true
echo "APEX installation complete. Search 'APEX' in your Ubuntu application menu and right-click -> Pin to Dash/Dock."
