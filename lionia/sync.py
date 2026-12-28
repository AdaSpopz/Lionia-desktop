"""End-to-End Encrypted Supabase Sync client for Lionia (Desktop & Mobile compatible)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

from PySide6.QtCore import QThread, Signal

from lionia.database import Database
from lionia.security import PBKDF2_ITERATIONS, SALT_BYTES, DataCipher


@dataclass(frozen=True)
class CloudSession:
    user_uuid: str
    email: str
    access_token: str


def _require_https(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Supabase URL must use HTTPS.")


def derive_e2e_key(sync_password: str, salt_b64: str, iterations: int = PBKDF2_ITERATIONS) -> bytes:
    """Derive a 256-bit E2E encryption key from the user's sync password and salt."""
    if not sync_password or len(sync_password) < 4:
        raise ValueError("Sync password must be at least 4 characters.")
    salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
    return hashlib.pbkdf2_hmac(
        "sha256", sync_password.encode("utf-8"), salt, max(100_000, int(iterations))
    )


class SupabaseSyncClient:
    """REST client for Supabase Auth and RLS-protected E2E encrypted sync."""

    def __init__(self, supabase_url: str, anon_key: str, timeout: float = 12.0) -> None:
        self.url = supabase_url.strip().rstrip("/")
        self.anon_key = anon_key.strip()
        self.timeout = timeout
        if self.url:
            _require_https(self.url)

    def _request_json(
        self,
        method: str,
        path: str,
        body: Optional[object] = None,
        access_token: Optional[str] = None,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> object:
        if not self.url or not self.anon_key:
            raise ValueError("Supabase URL and anon key are not configured.")
        _require_https(self.url)

        headers = {
            "apikey": self.anon_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        else:
            headers["Authorization"] = f"Bearer {self.anon_key}"
        if extra_headers:
            headers.update(extra_headers)

        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{self.url}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                if not raw:
                    return {}
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Cloud error ({exc.code}): {err_body[:200]}") from exc

    def sign_in(self, email: str, password: str) -> CloudSession:
        res = self._request_json(
            "POST",
            "/auth/v1/token?grant_type=password",
            body={"email": email.strip(), "password": password},
        )
        if not isinstance(res, dict) or "access_token" not in res:
            raise RuntimeError("Invalid login response from Supabase.")
        user_obj = res.get("user") or {}
        return CloudSession(
            user_uuid=str(user_obj.get("id", "")),
            email=str(user_obj.get("email", email.strip())),
            access_token=str(res["access_token"]),
        )

    def sign_up(self, email: str, password: str) -> CloudSession:
        res = self._request_json(
            "POST",
            "/auth/v1/signup",
            body={"email": email.strip(), "password": password},
        )
        if not isinstance(res, dict) or "access_token" not in res:
            raise RuntimeError(
                "Account created. If email confirmation is enabled, verify your email before signing in."
            )
        user_obj = res.get("user") or {}
        return CloudSession(
            user_uuid=str(user_obj.get("id", "")),
            email=str(user_obj.get("email", email.strip())),
            access_token=str(res["access_token"]),
        )

    def get_or_create_cipher(self, session: CloudSession, sync_password: str) -> DataCipher:
        """Fetch user's KDF salt from Supabase or create one, and return an E2E DataCipher."""
        q_uid = urllib.parse.quote(session.user_uuid, safe="")
        rows = self._request_json(
            "GET",
            f"/rest/v1/lionia_key_meta?user_id=eq.{q_uid}&select=kdf_salt,kdf_iterations",
            access_token=session.access_token,
        )
        if isinstance(rows, list) and rows:
            salt_b64 = str(rows[0]["kdf_salt"])
            iters = int(rows[0].get("kdf_iterations", PBKDF2_ITERATIONS))
        else:
            salt_b64 = base64.urlsafe_b64encode(os.urandom(SALT_BYTES)).decode("ascii")
            iters = PBKDF2_ITERATIONS
            self._request_json(
                "POST",
                "/rest/v1/lionia_key_meta",
                body={
                    "user_id": session.user_uuid,
                    "kdf_salt": salt_b64,
                    "kdf_iterations": iters,
                },
                access_token=session.access_token,
                extra_headers={"Prefer": "resolution=merge-duplicates"},
            )
        key = derive_e2e_key(sync_password, salt_b64, iters)
        return DataCipher(key)

    def push_local_data(
        self,
        db: Database,
        local_user_id: int,
        session: CloudSession,
        cipher: DataCipher,
    ) -> int:
        """Encrypt local user records client-side and upsert them into Supabase."""
        now_iso = datetime.now(timezone.utc).isoformat()
        records: list[dict] = []

        def _pack(entity_type: str, entity_id: str, obj: dict) -> dict:
            ctx = f"{session.user_uuid}:{entity_type}:{entity_id}"
            token = cipher.encrypt(json.dumps(obj, ensure_ascii=False), context=ctx)
            return {
                "user_id": session.user_uuid,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "payload_enc": token,
                "deleted": False,
                "updated_at": now_iso,
            }

        settings = db.get_settings(local_user_id)
        records.append(
            _pack(
                "settings",
                "main",
                {
                    "language": settings.language,
                    "theme": settings.theme,
                    "notify_enabled": settings.notify_enabled,
                    "notify_interval_minutes": settings.notify_interval_minutes,
                    "focus_minutes": settings.focus_minutes,
                    "short_break_minutes": settings.short_break_minutes,
                    "long_break_minutes": settings.long_break_minutes,
                    "focus_points": settings.focus_points,
                },
            )
        )

        for t in db.list_tasks(local_user_id):
            records.append(
                _pack(
                    "task",
                    str(t.id),
                    {
                        "title": t.title,
                        "description": t.description,
                        "frequency": t.frequency,
                        "priority": t.priority,
                        "icon": t.icon,
                        "points": t.points,
                        "scheduled_date": t.scheduled_date,
                        "scheduled_time": t.scheduled_time,
                        "late_penalty_enabled": t.late_penalty_enabled,
                        "late_penalty_points": t.late_penalty_points,
                        "expire_penalty_enabled": t.expire_penalty_enabled,
                        "expire_penalty_points": t.expire_penalty_points,
                        "deadline_at": t.deadline_at,
                        "is_recurring": t.is_recurring,
                        "category": t.category,
                        "weekdays": t.weekdays,
                        "streak_count": t.streak_count,
                        "last_completed_at": t.last_completed_at,
                    },
                )
            )

        for s in db.list_subtasks(local_user_id):
            records.append(
                _pack(
                    "subtask",
                    str(s.id),
                    {
                        "task_id": s.task_id,
                        "title": s.title,
                        "deadline_at": s.deadline_at,
                        "completed": s.completed,
                    },
                )
            )

        for item in db.list_store_items(local_user_id):
            records.append(
                _pack(
                    "store_item",
                    str(item.id),
                    {
                        "name": item.name,
                        "description": item.description,
                        "icon": item.icon,
                        "cost_points": item.cost_points,
                        "max_quantity": item.max_quantity,
                        "remaining_quantity": item.remaining_quantity,
                        "reset_interval_value": item.reset_interval_value,
                        "reset_interval_unit": item.reset_interval_unit,
                    },
                )
            )

        if records:
            self._request_json(
                "POST",
                "/rest/v1/lionia_sync_records?on_conflict=user_id,entity_type,entity_id",
                body=records,
                access_token=session.access_token,
                extra_headers={"Prefer": "resolution=merge-duplicates"},
            )
        return len(records)


class SyncWorker(QThread):
    """Background worker for Supabase E2E sync."""

    finished_ok = Signal(int)
    failed = Signal(str)

    def __init__(
        self,
        client: SupabaseSyncClient,
        db: Database,
        local_user_id: int,
        email: str,
        password: str,
        register: bool = False,
    ) -> None:
        super().__init__()
        self.client = client
        self.db = db
        self.local_user_id = local_user_id
        self.email = email
        self.password = password
        self.register = register

    def run(self) -> None:
        try:
            session = (
                self.client.sign_up(self.email, self.password)
                if self.register
                else self.client.sign_in(self.email, self.password)
            )
            cipher = self.client.get_or_create_cipher(session, self.password)
            count = self.client.push_local_data(
                self.db, self.local_user_id, session, cipher
            )
            self.finished_ok.emit(count)
        except Exception as exc:
            self.failed.emit(str(exc))
