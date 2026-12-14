"""Secure configuration management for APEX."""

from __future__ import annotations

import logging
import os
import platform
import re
import sys
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from security.credentials import OSCredentialStore


def _resolve_bundle_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _resolve_runtime_dir(bundle_dir: Path) -> Path:
    if not getattr(sys, "frozen", False):
        return bundle_dir
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        root = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "APEX"
    elif sys_name == "darwin":
        root = Path.home() / "Library" / "Application Support" / "APEX"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "apex"
    return root


def _resolve_user_secrets_path() -> Path:
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "APEX" / "secrets.env"
    if sys_name == "darwin":
        return Path.home() / "Library" / "Application Support" / "APEX" / "secrets.env"
    return Path.home() / ".config" / "apex" / "secrets.env"


BASE_DIR = _resolve_bundle_dir()
RUNTIME_DIR = _resolve_runtime_dir(BASE_DIR)
ASSETS_DIR = BASE_DIR / "assets"
LOGO_PATH = ASSETS_DIR / "apex_logo.jpg"
DATA_DIR = RUNTIME_DIR / "data"
LOGS_DIR = RUNTIME_DIR / "logs"
TEMP_DIR = RUNTIME_DIR / "temp"
MODELS_DIR = RUNTIME_DIR / "models"
DB_PATH = DATA_DIR / "apex.db"
VERSION_PATH = BASE_DIR / "VERSION"
USER_SECRETS_PATH = _resolve_user_secrets_path()


def read_app_version() -> str:
    """Read semantic version from VERSION file cleanly."""
    try:
        if VERSION_PATH.is_file():
            val = VERSION_PATH.read_text(encoding="utf-8").strip()
            if val:
                return val
    except OSError:
        pass
    return "1.0.0"


def _load_env_sources() -> None:
    """Load environment variables from user secrets file and workspace .env without overwriting existing env vars."""
    if USER_SECRETS_PATH.is_file():
        load_dotenv(USER_SECRETS_PATH, override=False)
    workspace_env = BASE_DIR / ".env"
    if workspace_env.is_file():
        load_dotenv(workspace_env, override=False)


_load_env_sources()


class ApexSettings(BaseSettings):
    """Validated runtime settings for APEX across development, staging, and production profiles."""

    model_config = SettingsConfigDict(
        env_file=(str(USER_SECRETS_PATH), str(BASE_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "APEX"
    app_full_name: str = "Autonomous Personal Executive"
    tagline: str = "BEYOND COMMAND. BEYOND LIMITS."
    developer: str = "LinuxSujith"
    app_version: str = Field(default_factory=read_app_version)

    gemini_api_key: Optional[SecretStr] = Field(default=None, alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash", alias="GEMINI_MODEL")
    gemini_fallback_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_FALLBACK_MODEL")

    apex_env: Literal["development", "staging", "production"] = Field(default="production", alias="APEX_ENV")
    timezone: str = Field(default="Asia/Kolkata", alias="APEX_TIMEZONE")
    log_level: str = Field(default="INFO", alias="APEX_LOG_LEVEL")
    auto_cleanup_enabled: bool = Field(default=True, alias="APEX_AUTO_CLEANUP_ENABLED")
    update_manifest_url: str = Field(
        default="https://website-self-ten-72.vercel.app/releases/manifest.json",
        alias="APEX_UPDATE_MANIFEST_URL",
    )

    # Voice defaults (Phase 2)
    wake_word: str = "APEX"
    mic_muted: bool = False
    tts_speed: float = 1.0
    tts_volume: float = 0.9
    preferred_languages: str = "en,kn"

    # Phone Remote, Relay & Health Monitor defaults
    remote_enabled: bool = Field(default=True, alias="APEX_REMOTE_ENABLED")
    remote_https_port: int = Field(default=8765, alias="APEX_REMOTE_HTTPS_PORT")
    remote_wss_port: int = Field(default=8766, alias="APEX_REMOTE_WSS_PORT")
    remote_session_days: int = Field(default=30, alias="APEX_REMOTE_SESSION_DAYS")
    remote_relay_url: str = Field(default="", alias="APEX_RELAY_URL")

    @field_validator("apex_env", mode="before")
    @classmethod
    def _normalize_env(cls, value: object) -> str:
        raw = str(value or "production").strip().lower()
        if raw in ("dev", "development"):
            return "development"
        if raw in ("stage", "staging"):
            return "staging"
        return "production"

    def is_production(self) -> bool:
        return self.apex_env == "production"

    def is_staging(self) -> bool:
        return self.apex_env == "staging"

    def is_development(self) -> bool:
        return self.apex_env == "development"

    def has_gemini_key(self) -> bool:
        """Return True when a non-empty Gemini API key is configured."""
        if self.gemini_api_key is None:
            return False
        return bool(self.gemini_api_key.get_secret_value().strip())

    def get_gemini_key(self) -> Optional[str]:
        """Return the raw key strictly for in-memory SDK initialization."""
        if self.gemini_api_key is None:
            return None
        val = self.gemini_api_key.get_secret_value().strip()
        return val or None

    def set_gemini_key(self, new_key: Optional[str]) -> None:
        """Update the in-memory Gemini API key cleanly."""
        clean = (new_key or "").strip()
        self.gemini_api_key = SecretStr(clean) if clean else None


class SecretRedactingFilter(logging.Filter):
    """Redacts API keys or bearer tokens from all log records."""

    _KEY_PATTERNS = (
        re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"),
        re.compile(r"(AQ\.[0-9A-Za-z\-_]{16,})"),
        re.compile(r"(GEMINI_API_KEY\s*=\s*)([^\s,;]+)"),
        re.compile(r"(Bearer\s+)([A-Za-z0-9\-_\.=]{16,})", re.IGNORECASE),
        re.compile(r'("(?:auth_token|pair_token|token)"\s*:\s*")([^"]{12,})(")'),
    )

    def __init__(self, known_secrets: Optional[list[str]] = None) -> None:
        super().__init__()
        self._known_secrets = [s for s in (known_secrets or []) if s and len(s) >= 8]

    def add_secret(self, secret: str) -> None:
        """Register an additional secret string to redact from all future log records."""
        clean = (secret or "").strip()
        if len(clean) >= 8 and clean not in self._known_secrets:
            self._known_secrets.append(clean)

    def _redact(self, text: str) -> str:
        for secret in self._known_secrets:
            if secret in text:
                text = text.replace(secret, "[REDACTED]")
        for pattern in self._KEY_PATTERNS:
            if pattern.groups == 3:
                text = pattern.sub(r"\1[REDACTED]\3", text)
            elif pattern.groups == 2:
                text = pattern.sub(r"\1[REDACTED]", text)
            else:
                text = pattern.sub("[REDACTED]", text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redact(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    self._redact(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: self._redact(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def get_settings(credential_store: Optional[OSCredentialStore] = None) -> ApexSettings:
    """Return an initialized ApexSettings instance with OS credential store precedence."""
    _load_env_sources()
    cfg = ApexSettings()
    store = credential_store or OSCredentialStore()
    if store.is_explicitly_removed():
        cfg.set_gemini_key(None)
        return cfg
    saved = store.load_gemini_key()
    if saved:
        cfg.set_gemini_key(saved)
    return cfg


def ensure_directories() -> None:
    """Ensure required local runtime directories exist."""
    for directory in (DATA_DIR, LOGS_DIR, TEMP_DIR, MODELS_DIR, ASSETS_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    # Secure data and logs directories for the local user
    for restricted in (DATA_DIR, LOGS_DIR, TEMP_DIR):
        try:
            os.chmod(restricted, 0o700)
        except OSError:
            pass
