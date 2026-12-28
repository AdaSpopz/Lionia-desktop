"""Tests for password hashing, key derivation, and AES-256-GCM encryption."""

import base64
import hashlib
import os
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from lionia.database import Database, _username_digest
from lionia.security import (
    PBKDF2_ITERATIONS,
    DataCipher,
    hash_password,
    load_or_create_master_key,
    needs_rehash,
    verify_password,
)


def test_password_hash_and_verify() -> None:
    hashed = hash_password("MySecret123!")
    assert hashed.startswith(f"pbkdf2_sha256${PBKDF2_ITERATIONS}$")
    assert verify_password("MySecret123!", hashed) is True
    assert verify_password("WrongPass", hashed) is False
    assert verify_password("MySecret123!", "invalid_hash") is False
    assert verify_password("MySecret123!", "pbkdf2_sha256$0$aaaaaaaaaaaa$bbbbbbbbbbbbbbbbbbbbbb==") is False
    assert needs_rehash(hashed) is False
    assert needs_rehash("pbkdf2_sha256$310000$abc$def") is True


def test_aes_gcm_roundtrip_and_context_binding() -> None:
    key = b"k" * 32
    cipher = DataCipher(key)
    # Legacy enc1$ without context
    token = cipher.encrypt("Tarefa confidencial: pagar impostos")
    assert token.startswith("enc1$")
    assert "confidencial" not in token
    assert cipher.decrypt(token) == "Tarefa confidencial: pagar impostos"

    # Context-bound enc2$ with AAD
    bound = cipher.encrypt("Segredo do usuario 1", context="tasks:1")
    assert bound.startswith("enc2$")
    assert cipher.decrypt(bound, context="tasks:1") == "Segredo do usuario 1"
    with pytest.raises(InvalidTag):
        cipher.decrypt(bound, context="tasks:2")


def test_master_key_persistence(tmp_path: Path) -> None:
    key_path = tmp_path / ".lionia.key"
    k1 = load_or_create_master_key(key_path)
    k2 = load_or_create_master_key(key_path)
    assert len(k1) == 32
    assert k1 == k2


def test_legacy_auth_migration_and_sqlite_pragmas(tmp_path: Path) -> None:
    db = Database(tmp_path / "sec_test.db")
    user = db.register_user("alice", "StrongPass99!")

    # Simulate legacy 310k PBKDF2 hash and legacy unkeyed SHA-256 username_hash
    salt = os.urandom(16)
    legacy_digest = hashlib.pbkdf2_hmac("sha256", b"StrongPass99!", salt, 310_000)
    legacy_pw_hash = (
        f"pbkdf2_sha256$310000$"
        f"{base64.urlsafe_b64encode(salt).decode('ascii')}$"
        f"{base64.urlsafe_b64encode(legacy_digest).decode('ascii')}"
    )
    legacy_u_hash = _username_digest("alice")
    with db._connect() as conn:
        conn.execute(
            "UPDATE users SET username_hash = ?, password_hash = ? WHERE id = ?",
            (legacy_u_hash, legacy_pw_hash, user.id),
        )
        secure_del = conn.execute("PRAGMA secure_delete;").fetchone()[0]
        trusted_schema = conn.execute("PRAGMA trusted_schema;").fetchone()[0]
        assert secure_del == 1
        assert trusted_schema == 0

    # Login should succeed and transparently upgrade both hashes
    authed = db.authenticate_user("alice", "StrongPass99!")
    assert authed is not None and authed.id == user.id
    with db._connect() as conn:
        row = conn.execute(
            "SELECT username_hash, password_hash FROM users WHERE id = ?",
            (user.id,),
        ).fetchone()
        assert row["username_hash"].startswith("hmac1:")
        assert not needs_rehash(row["password_hash"])

    # Non-existent user should return None cleanly
    assert db.authenticate_user("nonexistent", "StrongPass99!") is None
