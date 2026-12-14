"""End-to-end cryptography (ECDH P-256 + HKDF-SHA256 + AES-256-GCM) and ECDSA identity signing."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any, Optional

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_HKDF_SALT = b"APEX_E2EE_V1"
_E2EE_ALG = "ECDH-P256-HKDF-AES256GCM"


def compute_spki_sha256(public_key: ec.EllipticCurvePublicKey) -> str:
    spki = public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return hashlib.sha256(spki).hexdigest()


def public_key_to_b64(public_key: ec.EllipticCurvePublicKey) -> str:
    spki = public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return base64.b64encode(spki).decode("ascii")


def b64_to_public_key(b64_spki: str) -> ec.EllipticCurvePublicKey:
    raw = base64.b64decode(b64_spki.strip(), validate=True)
    pub = serialization.load_der_public_key(raw)
    if not isinstance(pub, ec.EllipticCurvePublicKey):
        raise ValueError("Expected ECDSA/ECDH P-256 public key.")
    return pub


def derive_shared_aes_key(
    private_key: ec.EllipticCurvePrivateKey,
    peer_public_key: ec.EllipticCurvePublicKey,
    context: str = "apex-remote-e2ee",
) -> bytes:
    shared = private_key.exchange(ec.ECDH(), peer_public_key)
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=context.encode("utf-8"),
    )
    return hkdf.derive(shared)


def encrypt_e2ee_json(
    payload: dict[str, Any],
    *,
    private_key: ec.EllipticCurvePrivateKey,
    peer_public_b64: str,
    context: str = "apex-remote-e2ee",
    aad: str = "",
) -> dict[str, Any]:
    """Encrypt a JSON payload with ECDH P-256 + HKDF-SHA256 + AES-256-GCM."""
    peer_pub = b64_to_public_key(peer_public_b64)
    aes_key = derive_shared_aes_key(private_key, peer_pub, context=context)
    iv = os.urandom(12)
    plaintext = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    aad_bytes = aad.encode("utf-8") if aad else b""
    ct = AESGCM(aes_key).encrypt(iv, plaintext, aad_bytes or None)
    return {
        "v": 1,
        "alg": _E2EE_ALG,
        "sender_pub": public_key_to_b64(private_key.public_key()),
        "iv": base64.b64encode(iv).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
        "aad": aad,
        "ctx": context,
    }


def decrypt_e2ee_json(
    envelope: dict[str, Any],
    *,
    private_key: ec.EllipticCurvePrivateKey,
    expected_peer_pub_b64: Optional[str] = None,
) -> dict[str, Any]:
    """Decrypt an E2EE envelope and optionally enforce peer public key pinning."""
    if envelope.get("alg") != _E2EE_ALG:
        raise ValueError(f"Unsupported E2EE algorithm: {envelope.get('alg')}")
    sender_pub_b64 = str(envelope.get("sender_pub") or "").strip()
    if not sender_pub_b64:
        raise ValueError("Missing sender_pub in E2EE envelope.")
    if expected_peer_pub_b64 and not hmac.compare_digest(sender_pub_b64, expected_peer_pub_b64.strip()):
        raise ValueError("E2EE peer public key mismatch.")

    peer_pub = b64_to_public_key(sender_pub_b64)
    context = str(envelope.get("ctx") or "apex-remote-e2ee")
    aad = str(envelope.get("aad") or "")
    iv = base64.b64decode(str(envelope.get("iv") or ""), validate=True)
    ct = base64.b64decode(str(envelope.get("ct") or ""), validate=True)
    aes_key = derive_shared_aes_key(private_key, peer_pub, context=context)
    pt = AESGCM(aes_key).decrypt(iv, ct, aad.encode("utf-8") if aad else None)
    obj = json.loads(pt.decode("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("Decrypted E2EE payload must be a JSON object.")
    return obj


def sign_message(private_key: ec.EllipticCurvePrivateKey, message: str) -> str:
    sig = private_key.sign(message.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
    return base64.b64encode(sig).decode("ascii")


def verify_signature(public_b64: str, message: str, signature_b64: str) -> bool:
    try:
        pub = b64_to_public_key(public_b64)
        sig = base64.b64decode(signature_b64.strip(), validate=True)
        pub.verify(sig, message.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False


def load_or_create_ec_keypair(key_path: Path) -> ec.EllipticCurvePrivateKey:
    """Load an existing ECDSA/ECDH P-256 private key or generate & persist a new one (0600)."""
    target = Path(key_path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        try:
            loaded = serialization.load_pem_private_key(target.read_bytes(), password=None)
            if isinstance(loaded, ec.EllipticCurvePrivateKey):
                return loaded
        except Exception:
            pass
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    target.write_bytes(pem)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return key
