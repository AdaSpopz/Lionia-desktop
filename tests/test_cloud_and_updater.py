"""Tests for environment config (prod/homolog), online updater security, and E2E cloud sync."""

import base64
import hashlib
import json
import os
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from lionia.config import load_app_config
from lionia.database import Database
from lionia.security import DataCipher
from lionia.sync import (
    CloudSession,
    SupabaseSyncClient,
    derive_e2e_key,
    username_to_cloud_email,
)
from lionia.updater import (
    UpdateInfo,
    download_and_verify_update,
    fetch_update_manifest,
    is_newer_version,
    parse_version,
)


def test_environment_isolation_prod_vs_homolog(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "lionia_env.json").write_text(
        json.dumps(
            {
                "github_repo": "user/lionia",
                "prod": {
                    "supabase_url": "https://prod.supabase.co",
                    "supabase_anon_key": "anon-prod",
                },
                "homolog": {
                    "supabase_url": "https://homolog.supabase.co",
                    "supabase_anon_key": "anon-homolog",
                },
            }
        ),
        encoding="utf-8",
    )

    prod_cfg = load_app_config(env_override="prod", root_dir=tmp_path)
    homolog_cfg = load_app_config(env_override="homolog", root_dir=tmp_path)

    assert prod_cfg.is_homolog is False
    assert prod_cfg.data_dir == tmp_path / "data"
    assert prod_cfg.single_instance_name == "LioniaDesktopSingleInstance"
    assert prod_cfg.supabase_url == "https://prod.supabase.co"
    assert prod_cfg.update_manifest_url.endswith("/updates/prod/version.json")

    assert homolog_cfg.is_homolog is True
    assert homolog_cfg.data_dir == tmp_path / "data_homolog"
    assert homolog_cfg.single_instance_name == "LioniaDesktopSingleInstance_homolog"
    assert homolog_cfg.supabase_url == "https://homolog.supabase.co"
    assert homolog_cfg.update_manifest_url.endswith("/updates/homolog/version.json")


def test_version_comparison_and_https_enforcement(tmp_path: Path) -> None:
    assert parse_version("v1.2.10") == (1, 2, 10)
    assert is_newer_version("1.0.1", "1.0.0") is True
    assert is_newer_version("1.0.0", "1.0.0") is False
    assert is_newer_version("0.9.9", "1.0.0") is False

    with pytest.raises(ValueError):
        fetch_update_manifest("http://insecure.example.com/version.json", "1.0.0")

    bad_info = UpdateInfo(
        version="1.0.1",
        download_url="http://insecure.example.com/Lionia.exe",
        sha256="a" * 64,
    )
    with pytest.raises(ValueError):
        download_and_verify_update(bad_info, tmp_path / "Lionia.exe")


def test_e2e_sync_payload_encryption_and_aad_binding(tmp_path: Path) -> None:
    salt_b64 = base64.urlsafe_b64encode(os.urandom(16)).decode("ascii")
    key = derive_e2e_key("MySyncPass123", salt_b64, iterations=100_000)
    cipher = DataCipher(key)

    db = Database(tmp_path / "local.db")
    u = db.register_user("gustavo", "pass1234")
    db.create_task(u.id, "Tarefa secreta", "daily", 20)

    captured: list[dict] = []

    class _MockSyncClient(SupabaseSyncClient):
        def _request_json(self, method, path, body=None, access_token=None, extra_headers=None):
            if isinstance(body, list):
                captured.extend(body)
            return {}

    client = _MockSyncClient("https://homolog.supabase.co", "anon-key")
    session = CloudSession(
        user_uuid="11111111-2222-3333-4444-555555555555",
        email="g@example.com",
        access_token="jwt-token",
    )
    count = client.push_local_data(db, u.id, session, cipher)
    assert count >= 2  # settings + task

    task_rec = next(r for r in captured if r["entity_type"] == "task")
    assert task_rec["payload_enc"].startswith("enc2$")
    assert "Tarefa secreta" not in task_rec["payload_enc"]

    # Decrypting with matching AAD succeeds; wrong user/entity fails
    ctx = f"{session.user_uuid}:task:{task_rec['entity_id']}"
    decrypted = json.loads(cipher.decrypt(task_rec["payload_enc"], context=ctx))
    assert decrypted["title"] == "Tarefa secreta"

    with pytest.raises(InvalidTag):
        cipher.decrypt(task_rec["payload_enc"], context="other-user:task:1")


def test_bidirectional_pull_and_idempotency(tmp_path: Path) -> None:
    salt_b64 = base64.urlsafe_b64encode(os.urandom(16)).decode("ascii")
    key = derive_e2e_key("SyncPass99!", salt_b64, iterations=100_000)
    cipher = DataCipher(key)

    db1 = Database(tmp_path / "pc1.db")
    u1 = db1.register_user("alice", "pass1234")
    t1 = db1.create_task(u1.id, "Correr 5km", "weekly", 40, weekdays=[1, 3, 5])
    sub1 = db1.create_subtask(u1.id, t1.id, "Aquecimento", deadline_at="2026-12-29T07:00")
    db1.set_subtask_completed(u1.id, sub1.id, True)
    db1.create_store_item(u1.id, "Filme", 30)

    remote_rows: list[dict] = []

    class _MemSyncClient(SupabaseSyncClient):
        def _request_json(self, method, path, body=None, access_token=None, extra_headers=None):
            if method == "POST" and isinstance(body, list):
                remote_rows.clear()
                remote_rows.extend(body)
                return {}
            if method == "GET":
                return list(remote_rows)
            return {}

    client = _MemSyncClient("https://prod.supabase.co", "anon-key")
    session = CloudSession("11111111-2222-3333-4444-555555555555", "a@b.com", "jwt")
    pushed = client.push_local_data(db1, u1.id, session, cipher)
    assert pushed == 4  # settings + task + subtask + store_item

    # Pull into fresh DB2
    db2 = Database(tmp_path / "pc2.db")
    u2 = db2.register_user("alice", "pass1234")
    pulled = client.pull_remote_data(db2, u2.id, session, cipher)
    assert pulled == 4
    assert len(db2.list_tasks(u2.id)) == 1
    assert len(db2.list_subtasks(u2.id)) == 1
    assert db2.list_subtasks(u2.id)[0].completed is True
    assert len(db2.list_store_items(u2.id)) == 1

    # Second pull is idempotent (only settings re-applies, no duplicate tasks/subtasks/items)
    client.pull_remote_data(db2, u2.id, session, cipher)
    assert len(db2.list_tasks(u2.id)) == 1
    assert len(db2.list_subtasks(u2.id)) == 1
    assert len(db2.list_store_items(u2.id)) == 1


def test_username_to_cloud_email_determinism_and_normalization() -> None:
    expected_digest = hashlib.sha256(b"gustavo").hexdigest()[:24]
    expected = f"lionia.{expected_digest}@lionia.app"

    assert username_to_cloud_email("gustavo") == expected
    assert username_to_cloud_email("  Gustavo  ") == expected
    assert username_to_cloud_email("GUSTAVO") == expected
    assert username_to_cloud_email("alice") != expected

    with pytest.raises(ValueError):
        username_to_cloud_email("   ")


def test_full_8_entity_sync_preserves_completed_expired_focus_and_purchases(
    tmp_path: Path,
) -> None:
    salt_b64 = base64.urlsafe_b64encode(os.urandom(16)).decode("ascii")
    key = derive_e2e_key("SyncAll8Pass!", salt_b64, iterations=100_000)
    cipher = DataCipher(key)

    db1 = Database(tmp_path / "db1.db")
    u1 = db1.register_user("bob", "pass1234")
    t_done = db1.create_task(u1.id, "Ler livro", "daily", 25)
    t_exp = db1.create_task(
        u1.id,
        "Enviar relatório",
        "daily",
        30,
        deadline_at="2020-01-01T10:00",
        expire_penalty_enabled=True,
        expire_penalty_points=5,
    )
    t_active = db1.create_task(u1.id, "Meditar", "daily", 15)

    db1.set_task_completed(u1.id, t_done.id, True)
    db1.apply_expired_penalties(u1.id)
    db1.record_focus_session(u1.id, 25, task_id=t_active.id, bonus_points=10)
    item = db1.create_store_item(u1.id, "Café", 10)
    db1.purchase_store_item(u1.id, item.id)

    remote_rows: list[dict] = []

    class _MemSyncClient(SupabaseSyncClient):
        def _request_json(self, method, path, body=None, access_token=None, extra_headers=None):
            if method == "POST" and isinstance(body, list):
                remote_rows.clear()
                remote_rows.extend(body)
                return {}
            if method == "GET":
                return list(remote_rows)
            return {}

    client = _MemSyncClient("https://prod.supabase.co", "anon-key")
    session = CloudSession("11111111-2222-3333-4444-555555555555", "bob@lionia.app", "jwt")
    pushed = client.push_local_data(db1, u1.id, session, cipher)
    # settings(1) + tasks(3) + store_item(1) + completion(1) + expiration(1) + focus(1) + purchase(1) = 9
    assert pushed == 9
    entity_types = {r["entity_type"] for r in remote_rows}
    assert entity_types == {
        "settings",
        "task",
        "store_item",
        "completion",
        "expiration",
        "focus_session",
        "purchase",
    }

    db2 = Database(tmp_path / "db2.db")
    u2 = db2.register_user("bob", "pass1234")
    pulled = client.pull_remote_data(db2, u2.id, session, cipher)
    assert pulled == 9

    tasks_db2 = {t.title: t for t in db2.list_tasks(u2.id)}
    assert tasks_db2["Ler livro"].completed_current_period is True
    assert tasks_db2["Ler livro"].expired_current_period is False
    assert tasks_db2["Enviar relatório"].expired_current_period is True
    assert tasks_db2["Enviar relatório"].completed_current_period is False
    assert tasks_db2["Meditar"].completed_current_period is False
    assert tasks_db2["Meditar"].expired_current_period is False

    assert len(db2.list_completed_tasks(u2.id)) == 1
    assert len(db2.list_expired_tasks(u2.id)) == 1
    assert len(db2.list_focus_sessions(u2.id)) == 1
    assert len(db2.list_purchases(u2.id)) == 1

    # Second pull is idempotent
    client.pull_remote_data(db2, u2.id, session, cipher)
    assert len(db2.list_completed_tasks(u2.id)) == 1
    assert len(db2.list_expired_tasks(u2.id)) == 1
    assert len(db2.list_focus_sessions(u2.id)) == 1
    assert len(db2.list_purchases(u2.id)) == 1


def test_remembered_sync_password_encrypted_and_cleared(tmp_path: Path) -> None:
    db = Database(tmp_path / "rem.db", key_path=tmp_path / ".rem.key")
    u = db.register_user("clara", "MySecretPass99!")
    db.set_remembered_user(u.id, sync_password="MySecretPass99!")

    with db._connect() as conn:
        row = conn.execute(
            "SELECT remembered_user_id, remembered_sync_enc FROM app_session WHERE id = 1"
        ).fetchone()
    assert row["remembered_user_id"] == u.id
    assert row["remembered_sync_enc"].startswith("enc2$")
    assert "MySecretPass99!" not in row["remembered_sync_enc"]

    assert db.get_remembered_sync_password(u.id) == "MySecretPass99!"
    assert db.get_remembered_sync_password(u.id + 999) is None

    db.set_remembered_user(None)
    assert db.get_remembered_user() is None
    assert db.get_remembered_sync_password(u.id) is None
    with db._connect() as conn:
        cleared = conn.execute(
            "SELECT remembered_user_id, remembered_sync_enc FROM app_session WHERE id = 1"
        ).fetchone()
    assert cleared["remembered_user_id"] is None
    assert cleared["remembered_sync_enc"] == ""


def test_points_balance_sync_including_after_deduct(tmp_path: Path) -> None:
    salt_b64 = base64.urlsafe_b64encode(os.urandom(16)).decode("ascii")
    key = derive_e2e_key("PointsSyncPass1!", salt_b64, iterations=100_000)
    cipher = DataCipher(key)

    db1 = Database(tmp_path / "p1.db")
    u1 = db1.register_user("diana", "pass1234")
    t1 = db1.create_task(u1.id, "Estudar", "daily", 100)
    db1.set_task_completed(u1.id, t1.id, True)
    new_bal = db1.deduct_points(u1.id, 35)
    assert new_bal == 65

    remote_rows: list[dict] = []

    class _MemSyncClient(SupabaseSyncClient):
        def _request_json(self, method, path, body=None, access_token=None, extra_headers=None):
            if method == "POST" and isinstance(body, list):
                remote_rows.clear()
                remote_rows.extend(body)
                return {}
            if method == "GET":
                return list(remote_rows)
            return {}

    client = _MemSyncClient("https://prod.supabase.co", "anon-key")
    session = CloudSession("11111111-2222-3333-4444-555555555555", "diana@lionia.app", "jwt")
    client.push_local_data(db1, u1.id, session, cipher)

    db2 = Database(tmp_path / "p2.db")
    u2 = db2.register_user("diana", "pass1234")
    assert db2.get_user(u2.id).points_balance == 0

    client.pull_remote_data(db2, u2.id, session, cipher)
    assert db2.get_user(u2.id).points_balance == 65


def test_subtask_store_item_field_parity_and_streak_sync(tmp_path: Path) -> None:
    salt_b64 = base64.urlsafe_b64encode(os.urandom(16)).decode("ascii")
    key = derive_e2e_key("ParityPass1!", salt_b64, iterations=100_000)
    cipher = DataCipher(key)

    db1 = Database(tmp_path / "par1.db")
    u1 = db1.register_user("eva", "pass1234")
    t1 = db1.create_task(u1.id, "Treinar", "daily", 20, is_recurring=True)
    sub1 = db1.create_subtask(u1.id, t1.id, "Aquecer")
    db1.set_subtask_completed(u1.id, sub1.id, True)
    db1.update_task_sync_state(
        u1.id,
        t1.id,
        streak_count=5,
        last_completed_at="2026-12-28T10:00:00",
        deadline_at="2026-12-29T10:00",
        late_penalty_pending=True,
    )
    db1.create_store_item(u1.id, "Cinema", 50, max_quantity=2, reset_interval_value=7, reset_interval_unit="days")

    remote_rows: list[dict] = []

    class _MemSyncClient(SupabaseSyncClient):
        def _request_json(self, method, path, body=None, access_token=None, extra_headers=None):
            if method == "POST" and isinstance(body, list):
                remote_rows.clear()
                remote_rows.extend(body)
                return {}
            if method == "GET":
                return list(remote_rows)
            return {}

    client = _MemSyncClient("https://prod.supabase.co", "anon-key")
    session = CloudSession("11111111-2222-3333-4444-555555555555", "eva@lionia.app", "jwt")
    client.push_local_data(db1, u1.id, session, cipher)

    sub_row = next(r for r in remote_rows if r["entity_type"] == "subtask")
    sub_obj = json.loads(
        cipher.decrypt(sub_row["payload_enc"], context=f"{session.user_uuid}:subtask:{sub_row['entity_id']}")
    )
    assert isinstance(sub_obj["task_id"], str)
    assert "completed_at" in sub_obj and sub_obj["completed_at"] != ""
    assert "created_at" in sub_obj and sub_obj["created_at"] != ""

    item_row = next(r for r in remote_rows if r["entity_type"] == "store_item")
    item_obj = json.loads(
        cipher.decrypt(item_row["payload_enc"], context=f"{session.user_uuid}:store_item:{item_row['entity_id']}")
    )
    assert "next_reset_at" in item_obj
    assert "created_at" in item_obj and item_obj["created_at"] != ""

    # Pull into DB2 where task already exists with older/lower streak
    db2 = Database(tmp_path / "par2.db")
    u2 = db2.register_user("eva", "pass1234")
    t2 = db2.create_task(u2.id, "Treinar", "daily", 20, is_recurring=True)
    assert t2.streak_count == 0

    client.pull_remote_data(db2, u2.id, session, cipher)
    updated_t2 = db2.get_task(u2.id, t2.id)
    assert updated_t2.streak_count == 5
    assert updated_t2.last_completed_at == "2026-12-28T10:00:00"
    assert updated_t2.deadline_at == "2026-12-29T10:00"
    assert updated_t2.late_penalty_pending is True
