"""Application lifecycle management, logging initialization, and system checks."""

from __future__ import annotations

import logging
import platform
import sys
import threading
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from app.config import (
    DB_PATH,
    LOGO_PATH,
    LOGS_DIR,
    TEMP_DIR,
    ApexSettings,
    SecretRedactingFilter,
    ensure_directories,
    get_settings,
)
from memory.cleanup import CleanupReport, DailyCleanupService, MidnightCleanupScheduler
from memory.database import DatabaseManager
from platform_adapters.capabilities import CapabilityReport, detect_system_capabilities


@dataclass(frozen=True)
class EnvironmentReport:
    """Detected cross-platform OS, Python, capability, and asset/configuration status."""

    os_name: str
    os_release: str
    distro: str
    python_version: str
    display_session: str
    logo_present: bool
    gemini_configured: bool
    db_path: Path
    os_family: str = "linux"
    arch: str = "x86_64"
    app_version: str = "1.0.0"
    apex_env: str = "production"
    capabilities: Optional[CapabilityReport] = None


def configure_logging(settings: ApexSettings) -> logging.Logger:
    """Configure rotating file + console logging with secret redaction and env profile."""
    ensure_directories()
    root_logger = logging.getLogger("apex")
    default_lvl = "DEBUG" if settings.is_development() else settings.log_level.upper()
    level = getattr(logging, default_lvl, logging.INFO)
    if settings.is_production() and level < logging.INFO:
        level = logging.INFO
    root_logger.setLevel(level)

    known_secrets: list[str] = []
    key = settings.get_gemini_key()
    if key:
        known_secrets.append(key)
    redact_filter = SecretRedactingFilter(known_secrets=known_secrets)

    if not root_logger.handlers:
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        file_handler = RotatingFileHandler(
            LOGS_DIR / "apex.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(redact_filter)
        root_logger.addHandler(file_handler)

        if sys.stdout is not None:
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(level)
            console_handler.setFormatter(formatter)
            console_handler.addFilter(redact_filter)
            root_logger.addHandler(console_handler)

    return root_logger


def install_global_crash_hooks(logger: logging.Logger) -> None:
    """Install safe crash hooks so uncaught exceptions log cleanly without exposing secrets."""
    prev_sys = sys.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            prev_sys(exc_type, exc_value, exc_tb)
            return
        logger.critical("Unhandled exception in APEX main thread", exc_info=(exc_type, exc_value, exc_tb))
        prev_sys(exc_type, exc_value, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit:
            return
        logger.error(
            "Unhandled exception in background thread %s",
            getattr(args.thread, "name", "unknown"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def register_runtime_secret(secret: str) -> None:
    """Ensure any newly configured credential is immediately masked across APEX loggers."""
    root_logger = logging.getLogger("apex")
    for handler in root_logger.handlers:
        for flt in handler.filters:
            if isinstance(flt, SecretRedactingFilter):
                flt.add_secret(secret)


def detect_environment(settings: Optional[ApexSettings] = None) -> EnvironmentReport:
    """Inspect OS, architecture, capabilities, logo asset, and Gemini configuration safely."""
    cfg = settings or get_settings()
    caps = detect_system_capabilities()
    return EnvironmentReport(
        os_name=platform.system(),
        os_release=platform.release(),
        distro=caps.distro,
        python_version=platform.python_version(),
        display_session=caps.display_session,
        logo_present=LOGO_PATH.is_file(),
        gemini_configured=cfg.has_gemini_key(),
        db_path=DB_PATH,
        os_family=caps.os_family,
        arch=caps.arch,
        app_version=cfg.app_version,
        apex_env=cfg.apex_env,
        capabilities=caps,
    )


class AppLifecycle:
    """Coordinates startup, overdue daily cleanup, database initialization, and clean shutdown."""

    def __init__(self, settings: Optional[ApexSettings] = None, db_path: Optional[Path] = None) -> None:
        self.settings = settings or get_settings()
        self.logger = configure_logging(self.settings)
        install_global_crash_hooks(self.logger)
        self.db = DatabaseManager(db_path or DB_PATH, timezone_name=self.settings.timezone)
        self.cleanup_service = DailyCleanupService(
            db=self.db,
            temp_dir=TEMP_DIR,
            timezone_name=self.settings.timezone,
            default_enabled=self.settings.auto_cleanup_enabled,
        )
        self.cleanup_scheduler = MidnightCleanupScheduler(self.cleanup_service)
        self.last_startup_cleanup: Optional[CleanupReport] = None
        self.env_report = detect_environment(self.settings)

    def startup(self) -> EnvironmentReport:
        """Run startup initialization and execute overdue midnight cleanup before loading old chats."""
        ensure_directories()
        self.db.initialize()
        self.last_startup_cleanup = self.cleanup_service.run_overdue_on_startup()
        self.cleanup_scheduler.start()
        self.logger.info(
            "APEX v%s [%s] starting | OS=%s (%s) | Python=%s | Session=%s | Logo=%s | Gemini=%s | StartupCleanup=%s",
            self.env_report.app_version,
            self.env_report.apex_env,
            self.env_report.distro,
            self.env_report.arch,
            self.env_report.python_version,
            self.env_report.display_session,
            "OK" if self.env_report.logo_present else "MISSING",
            "CONFIGURED" if self.env_report.gemini_configured else "UNCONFIGURED",
            self.last_startup_cleanup.reason if self.last_startup_cleanup else "none",
        )
        return self.env_report

    def shutdown(self) -> None:
        """Stop schedulers, close database, and flush logs cleanly."""
        self.logger.info("APEX shutting down cleanly.")
        self.cleanup_scheduler.stop()
        self.db.close()
        for handler in list(self.logger.handlers):
            handler.flush()
