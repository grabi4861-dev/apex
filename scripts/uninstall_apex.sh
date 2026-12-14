#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"

echo "Stopping and disabling APEX systemd user service..."
if [[ -x "$PYTHON_BIN" ]]; then
  "$PYTHON_BIN" -c "from services.autostart import disable_autostart; print(disable_autostart(stop_now=True))"
else
  systemctl --user disable --now apex-agent.service 2>/dev/null || true
  rm -f "$HOME/.config/systemd/user/apex-agent.service"
  systemctl --user daemon-reload || true
fi

echo "Removing desktop launcher and shortcut..."
rm -f "$HOME/.local/share/applications/apex.desktop"
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/apex.png"
rm -f "$HOME/Desktop/APEX.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

echo "APEX desktop launcher and background service removed. Project files in $PROJECT_DIR were preserved."
