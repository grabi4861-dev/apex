"""Conversational desktop context tracker for resolving follow-ups ('it', 'that', active app/folder)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass
class DesktopContext:
    """Tracks recent desktop, browser, profile, terminal, and file targets across turns."""

    last_app: str = ""
    previous_app: str = ""
    last_window: str = ""
    previous_window: str = ""
    last_url: str = ""
    last_folder: str = ""
    last_file: str = ""
    last_whatsapp_contact: str = ""
    active_chrome_profile: str = ""
    active_chrome_profile_dir: str = ""
    active_google_account: str = ""
    last_screenshot_path: str = ""
    last_terminal_command: str = ""
    last_terminal_output: str = ""
    last_terminal_cwd: str = ""
    last_executed_command: str = ""
    last_error: str = ""
    recent_actions: deque[str] = field(default_factory=lambda: deque(maxlen=15))

    def record(
        self,
        action: str,
        *,
        app: str | None = None,
        window: str | None = None,
        url: str | None = None,
        folder: str | None = None,
        file_path: str | None = None,
        contact: str | None = None,
        chrome_profile: str | None = None,
        chrome_profile_dir: str | None = None,
        google_account: str | None = None,
        screenshot_path: str | None = None,
        terminal_command: str | None = None,
        terminal_output: str | None = None,
        terminal_cwd: str | None = None,
        error: str | None = None,
    ) -> None:
        self.recent_actions.append(action)
        self.last_executed_command = action
        if error is not None:
            self.last_error = error
        if app:
            if self.last_app and self.last_app != app:
                self.previous_app = self.last_app
            self.last_app = app
        if window:
            if self.last_window and self.last_window != window:
                self.previous_window = self.last_window
            self.last_window = window
        if url:
            self.last_url = url
        if folder:
            self.last_folder = folder
        if file_path:
            self.last_file = file_path
        if contact:
            self.last_whatsapp_contact = contact
        if chrome_profile:
            self.active_chrome_profile = chrome_profile
        if chrome_profile_dir:
            self.active_chrome_profile_dir = chrome_profile_dir
        if google_account:
            self.active_google_account = google_account
        if screenshot_path:
            self.last_screenshot_path = screenshot_path
        if terminal_command:
            self.last_terminal_command = terminal_command
        if terminal_output is not None:
            self.last_terminal_output = terminal_output[:8000]
        if terminal_cwd:
            self.last_terminal_cwd = terminal_cwd

    def summary_prompt(self) -> str:
        parts: list[str] = []
        if self.last_app:
            parts.append(f"last_app={self.last_app}")
        if self.previous_app:
            parts.append(f"previous_app={self.previous_app}")
        if self.last_window:
            parts.append(f"last_window={self.last_window}")
        if self.previous_window:
            parts.append(f"previous_window={self.previous_window}")
        if self.active_chrome_profile:
            parts.append(f"active_chrome_profile={self.active_chrome_profile} ({self.active_chrome_profile_dir})")
        if self.active_google_account:
            parts.append(f"active_google_account={self.active_google_account}")
        if self.last_url:
            parts.append(f"last_url={self.last_url}")
        if self.last_folder:
            parts.append(f"last_folder={self.last_folder}")
        if self.last_file:
            parts.append(f"last_file={self.last_file}")
        if self.last_screenshot_path:
            parts.append(f"last_screenshot_path={self.last_screenshot_path}")
        if self.last_terminal_command:
            parts.append(f"last_terminal_command={self.last_terminal_command}")
        if self.last_whatsapp_contact:
            parts.append(f"last_whatsapp_contact={self.last_whatsapp_contact}")
        if self.recent_actions:
            parts.append(f"recent_actions={list(self.recent_actions)[-5:]}")
        return "; ".join(parts)
