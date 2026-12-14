"""OS-backed secure credential storage for APEX (Secret Service / WinCred / Keychain + encrypted fallback)."""

from __future__ import annotations

import logging
import os
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger("apex.security.credentials")

SERVICE_NAME = "apex-autonomous-executive"
GEMINI_ACCOUNT_NAME = "gemini_api_key"
DEFAULT_VAULT_DIR = Path.home() / ".config" / "apex"


@dataclass(frozen=True)
class CredentialBackendInfo:
    """Honest report of which secure credential storage backend is active."""

    backend_name: str
    is_os_keyring: bool
    os_family: str
    vault_path: str


class OSCredentialStore:
    """Stores sensitive API keys in the host OS keyring with Fernet file fallback."""

    def __init__(
        self,
        vault_dir: Optional[Path] = None,
        *,
        prefer_os_keyring: Optional[bool] = None,
        service_name: str = SERVICE_NAME,
    ) -> None:
        self.vault_dir = Path(vault_dir) if vault_dir is not None else DEFAULT_VAULT_DIR
        self.service_name = service_name
        self._vault_file = self.vault_dir / "credentials.vault"
        self._vault_key_file = self.vault_dir / ".vault.key"
        self._removed_marker = self.vault_dir / ".gemini_removed"
        # Default to real OS keyring unless an explicit isolated test vault_dir is provided
        if prefer_os_keyring is None:
            self._prefer_os_keyring = vault_dir is None
        else:
            self._prefer_os_keyring = prefer_os_keyring

    def _get_os_keyring(self):
        if not self._prefer_os_keyring:
            return None
        try:
            import keyring
            from keyring.backends import fail, null

            kr = keyring.get_keyring()
            if isinstance(kr, (fail.Keyring, null.Keyring)):
                return None
            return keyring
        except Exception as exc:
            logger.debug("OS keyring unavailable, using encrypted vault fallback: %s", exc)
            return None

    def describe_backend(self) -> CredentialBackendInfo:
        os_fam = platform.system() or "Linux"
        kr = self._get_os_keyring()
        if kr is not None:
            backend_obj = kr.get_keyring()
            cls_name = type(backend_obj).__name__
            if os_fam == "Linux":
                friendly = f"Linux Secret Service ({cls_name})"
            elif os_fam == "Windows":
                friendly = f"Windows Credential Manager ({cls_name})"
            elif os_fam == "Darwin":
                friendly = f"macOS Keychain ({cls_name})"
            else:
                friendly = f"OS Keyring ({cls_name})"
            return CredentialBackendInfo(
                backend_name=friendly,
                is_os_keyring=True,
                os_family=os_fam,
                vault_path=f"keyring://{self.service_name}/{GEMINI_ACCOUNT_NAME}",
            )
        return CredentialBackendInfo(
            backend_name="Encrypted Local Vault (Fernet chmod 0600)",
            is_os_keyring=False,
            os_family=os_fam,
            vault_path=str(self._vault_file),
        )

    def _ensure_vault_dir(self) -> None:
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.vault_dir, 0o700)
        except OSError:
            pass

    def _get_fernet(self, *, create: bool) -> Optional[Fernet]:
        if not self._vault_key_file.is_file():
            if not create:
                return None
            self._ensure_vault_dir()
            key = Fernet.generate_key()
            self._vault_key_file.write_bytes(key)
            try:
                os.chmod(self._vault_key_file, 0o600)
            except OSError:
                pass
        raw_key = self._vault_key_file.read_bytes().strip()
        return Fernet(raw_key)

    def is_explicitly_removed(self) -> bool:
        return self._removed_marker.is_file()

    def clear_removed_marker(self) -> None:
        try:
            if self._removed_marker.exists():
                self._removed_marker.unlink()
        except OSError:
            pass

    def store_gemini_key(self, api_key: str) -> CredentialBackendInfo:
        """Persist Gemini API key securely in OS keyring or encrypted local vault."""
        clean = (api_key or "").strip()
        if not clean:
            raise ValueError("Cannot store an empty Gemini API key.")
        self.clear_removed_marker()

        kr = self._get_os_keyring()
        if kr is not None:
            try:
                kr.set_password(self.service_name, GEMINI_ACCOUNT_NAME, clean)
                # Remove fallback vault copy if migrating to real OS keyring
                if self._vault_file.exists():
                    self._vault_file.unlink(missing_ok=True)
                return self.describe_backend()
            except Exception as exc:
                logger.warning("OS keyring write failed, using encrypted vault fallback: %s", exc)

        self._ensure_vault_dir()
        fernet = self._get_fernet(create=True)
        assert fernet is not None
        token = fernet.encrypt(clean.encode("utf-8"))
        self._vault_file.write_bytes(token)
        try:
            os.chmod(self._vault_file, 0o600)
        except OSError:
            pass
        return CredentialBackendInfo(
            backend_name="Encrypted Local Vault (Fernet chmod 0600)",
            is_os_keyring=False,
            os_family=platform.system() or "Linux",
            vault_path=str(self._vault_file),
        )

    def load_gemini_key(self) -> Optional[str]:
        """Load saved Gemini API key from OS keyring or encrypted local vault."""
        if self.is_explicitly_removed():
            return None

        kr = self._get_os_keyring()
        if kr is not None:
            try:
                val = kr.get_password(self.service_name, GEMINI_ACCOUNT_NAME)
                if val and val.strip():
                    return val.strip()
            except Exception as exc:
                logger.debug("OS keyring read failed: %s", exc)

        if self._vault_file.is_file():
            try:
                fernet = self._get_fernet(create=False)
                if fernet is not None:
                    raw = fernet.decrypt(self._vault_file.read_bytes().strip())
                    val = raw.decode("utf-8").strip()
                    if val:
                        return val
            except (InvalidToken, OSError, UnicodeDecodeError) as exc:
                logger.warning("Could not decrypt local credential vault: %s", exc)
        return None

    def delete_gemini_key(self) -> None:
        """Delete saved Gemini API key from OS keyring, vault, and mark explicitly removed."""
        kr = self._get_os_keyring()
        if kr is not None:
            try:
                if kr.get_password(self.service_name, GEMINI_ACCOUNT_NAME) is not None:
                    kr.delete_password(self.service_name, GEMINI_ACCOUNT_NAME)
            except Exception as exc:
                logger.debug("OS keyring delete notice: %s", exc)
        try:
            if self._vault_file.exists():
                self._vault_file.unlink()
        except OSError:
            pass
        self._ensure_vault_dir()
        try:
            self._removed_marker.write_text("1", encoding="utf-8")
            os.chmod(self._removed_marker, 0o600)
        except OSError:
            pass
