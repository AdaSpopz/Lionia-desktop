"""Security utilities: password hashing and AES-256-GCM field encryption."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import hashlib
import hmac
import os
import sys
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
AES_KEY_BYTES = 32
NONCE_BYTES = 12
GCM_TAG_BYTES = 16


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random salt."""
    if not password:
        raise ValueError("Password cannot be empty.")
    salt = os.urandom(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    digest_b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt_b64}${digest_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        algorithm, iter_str, salt_b64, digest_b64 = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        if iterations <= 0:
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected_digest = base64.urlsafe_b64decode(digest_b64.encode("ascii"))
        if len(salt) < 8 or len(expected_digest) < 16:
            return False
    except (ValueError, TypeError):
        return False

    actual_digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(actual_digest, expected_digest)


def needs_rehash(stored_hash: str) -> bool:
    """Return True if a stored password hash uses weaker parameters than current policy."""
    try:
        algorithm, iter_str, _, _ = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return True
        return int(iter_str) < PBKDF2_ITERATIONS
    except (ValueError, TypeError):
        return True


def derive_subkey(master_key: bytes, purpose: bytes) -> bytes:
    """Derive a domain-separated 256-bit subkey using HMAC-SHA256."""
    if len(master_key) != AES_KEY_BYTES:
        raise ValueError(f"Master key must be {AES_KEY_BYTES} bytes.")
    return hmac.new(master_key, purpose, hashlib.sha256).digest()


def _restrict_file_permissions(path: Path) -> None:
    """Best-effort restriction of file permissions to the current user (0o600)."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(raw_bytes: bytes) -> Optional[bytes]:
    """Protect bytes using Windows DPAPI (Current User scope)."""
    if sys.platform != "win32":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        in_buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
        in_blob = _DataBlob(len(raw_bytes), in_buf)
        out_blob = _DataBlob()
        if not crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "LioniaDBKey",
            None,
            None,
            None,
            0,
            ctypes.byref(out_blob),
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect(protected_bytes: bytes) -> Optional[bytes]:
    """Unprotect bytes using Windows DPAPI."""
    if sys.platform != "win32":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        in_buf = ctypes.create_string_buffer(protected_bytes, len(protected_bytes))
        in_blob = _DataBlob(len(protected_bytes), in_buf)
        out_blob = _DataBlob()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0,
            ctypes.byref(out_blob),
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def load_or_create_master_key(key_path: Path) -> bytes:
    """Load or generate a 256-bit AES master key, wrapped with Windows DPAPI when available."""
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        raw = key_path.read_bytes()
        if raw.startswith(b"DPAPI:"):
            unwrapped = _dpapi_unprotect(raw[len(b"DPAPI:") :])
            if unwrapped and len(unwrapped) == AES_KEY_BYTES:
                return unwrapped
            raise RuntimeError("Failed to unwrap DPAPI master key.")
        if raw.startswith(b"RAW:"):
            decoded = base64.urlsafe_b64decode(raw[len(b"RAW:") :])
            if len(decoded) == AES_KEY_BYTES:
                return decoded
        raise RuntimeError("Invalid master key format.")

    key = os.urandom(AES_KEY_BYTES)
    protected = _dpapi_protect(key)
    if protected is not None:
        key_path.write_bytes(b"DPAPI:" + protected)
    else:
        key_path.write_bytes(b"RAW:" + base64.urlsafe_b64encode(key))
    _restrict_file_permissions(key_path)
    return key


class DataCipher:
    """AES-256-GCM authenticated encryption for sensitive database columns."""

    def __init__(self, key: bytes) -> None:
        if len(key) != AES_KEY_BYTES:
            raise ValueError(f"AES-256 key must be {AES_KEY_BYTES} bytes.")
        self._aesgcm = AESGCM(key)
        self._lookup_key = derive_subkey(key, b"lionia-lookup-v1")

    def lookup_digest(self, value: str) -> str:
        """Compute a keyed HMAC-SHA256 lookup token for normalized identifiers."""
        normalized = value.strip().lower().encode("utf-8")
        digest = hmac.new(self._lookup_key, normalized, hashlib.sha256).hexdigest()
        return f"hmac1:{digest}"

    def encrypt(self, plaintext: str, context: Optional[str] = None) -> str:
        """Encrypt a UTF-8 string and return a base64 token (optionally AAD-bound)."""
        if plaintext is None:
            plaintext = ""
        nonce = os.urandom(NONCE_BYTES)
        if context is not None:
            aad = context.encode("utf-8")
            ciphertext = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), aad)
            token = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
            return f"enc2${token}"
        ciphertext = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
        token = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
        return f"enc1${token}"

    def decrypt(self, token: str, context: Optional[str] = None) -> str:
        """Decrypt a token produced by encrypt()."""
        if not token:
            return ""
        if token.startswith("enc2$"):
            raw = base64.urlsafe_b64decode(token[len("enc2$") :].encode("ascii"))
            if len(raw) < NONCE_BYTES + GCM_TAG_BYTES:
                raise ValueError("Corrupted encrypted payload.")
            nonce = raw[:NONCE_BYTES]
            ciphertext = raw[NONCE_BYTES:]
            aad = context.encode("utf-8") if context is not None else b""
            plaintext = self._aesgcm.decrypt(nonce, ciphertext, aad)
            return plaintext.decode("utf-8")
        if not token.startswith("enc1$"):
            return token
        raw = base64.urlsafe_b64decode(token[len("enc1$") :].encode("ascii"))
        if len(raw) < NONCE_BYTES + GCM_TAG_BYTES:
            raise ValueError("Corrupted encrypted payload.")
        nonce = raw[:NONCE_BYTES]
        ciphertext = raw[NONCE_BYTES:]
        plaintext = self._aesgcm.decrypt(nonce, ciphertext, None)
        return plaintext.decode("utf-8")


_BACKUP_MAGIC = b"LIONIA_BK1"


def encrypt_backup_bytes(payload: bytes, password: str) -> bytes:
    """Encrypt a backup payload using a password-derived PBKDF2 + AES-256-GCM key."""
    if not password or len(password) < 4:
        raise ValueError("Backup password must be at least 4 characters.")
    salt = os.urandom(SALT_BYTES)
    key = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, payload, _BACKUP_MAGIC)
    return _BACKUP_MAGIC + salt + nonce + ciphertext


def decrypt_backup_bytes(blob: bytes, password: str) -> bytes:
    """Decrypt and authenticate a portable backup blob created by encrypt_backup_bytes()."""
    min_len = len(_BACKUP_MAGIC) + SALT_BYTES + NONCE_BYTES + GCM_TAG_BYTES
    if not blob.startswith(_BACKUP_MAGIC) or len(blob) < min_len:
        raise ValueError("Invalid backup file format.")
    if not password:
        raise ValueError("Backup password is required.")
    offset = len(_BACKUP_MAGIC)
    salt = blob[offset : offset + SALT_BYTES]
    offset += SALT_BYTES
    nonce = blob[offset : offset + NONCE_BYTES]
    ciphertext = blob[offset + NONCE_BYTES :]
    key = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, _BACKUP_MAGIC)
    except Exception as exc:
        raise ValueError("Incorrect backup password or corrupted backup.") from exc
