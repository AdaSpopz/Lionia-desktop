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


def username_to_cloud_email(username: str) -> str:
    """Deterministically map a normalized Lionia username to a synthetic Supabase email."""
    normalized = username.strip().lower()
    if not normalized:
        raise ValueError("Username cannot be empty.")
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]
    return f"lionia.{digest}@lionia.app"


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

    def sign_in_username(self, username: str, password: str) -> CloudSession:
        return self.sign_in(username_to_cloud_email(username), password)

    def sign_up_username(self, username: str, password: str) -> CloudSession:
        return self.sign_up(username_to_cloud_email(username), password)

    def authenticate_or_register_username(
        self, username: str, password: str, register: bool = False
    ) -> CloudSession:
        """Sign in with username+password, auto-registering on first cloud sync if needed."""
        if register:
            try:
                return self.sign_up_username(username, password)
            except RuntimeError:
                return self.sign_in_username(username, password)
        try:
            return self.sign_in_username(username, password)
        except RuntimeError as sign_in_err:
            try:
                return self.sign_up_username(username, password)
            except RuntimeError:
                raise sign_in_err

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

    def sign_in_username(self, username: str, password: str) -> CloudSession:
        return self.sign_in(username_to_cloud_email(username), password)

    def sign_up_username(self, username: str, password: str) -> CloudSession:
        return self.sign_up(username_to_cloud_email(username), password)

    def authenticate_or_register_username(
        self, username: str, password: str, register: bool = False
    ) -> CloudSession:
        """Sign in with username+password, auto-registering on first cloud sync if needed."""
        if register:
            try:
                return self.sign_up_username(username, password)
            except RuntimeError:
                return self.sign_in_username(username, password)
        try:
            return self.sign_in_username(username, password)
        except RuntimeError as sign_in_err:
            try:
                return self.sign_up_username(username, password)
            except RuntimeError:
                raise sign_in_err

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
        user = db.get_user(local_user_id)
        settings_payload = {
            "language": settings.language,
            "theme": settings.theme,
            "notify_enabled": settings.notify_enabled,
            "notify_interval_minutes": settings.notify_interval_minutes,
            "focus_minutes": settings.focus_minutes,
            "short_break_minutes": settings.short_break_minutes,
            "long_break_minutes": settings.long_break_minutes,
            "focus_points": settings.focus_points,
        }
        if user is not None:
            settings_payload["points_balance"] = user.points_balance
        records.append(_pack("settings", "main", settings_payload))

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
                        "late_penalty_pending": t.late_penalty_pending,
                        "created_at": t.created_at,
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
                        "task_id": str(s.task_id),
                        "title": s.title,
                        "deadline_at": s.deadline_at,
                        "completed": s.completed,
                        "completed_at": s.completed_at,
                        "created_at": s.created_at,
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
                        "next_reset_at": item.next_reset_at,
                        "created_at": item.created_at,
                    },
                )
            )

        for c in db.list_completed_tasks(local_user_id, limit=5000):
            records.append(
                _pack(
                    "completion",
                    str(c.id),
                    {
                        "task_id": str(c.task_id),
                        "task_title": c.task_title,
                        "task_icon": c.task_icon,
                        "task_priority": c.task_priority,
                        "task_frequency": c.task_frequency,
                        "is_recurring": c.is_recurring,
                        "period_key": c.period_key,
                        "points_awarded": c.points_awarded,
                        "penalty_applied": c.penalty_applied,
                        "completed_at": c.completed_at,
                    },
                )
            )

        for e in db.list_expired_tasks(local_user_id, limit=5000):
            records.append(
                _pack(
                    "expiration",
                    str(e.id),
                    {
                        "task_id": str(e.task_id),
                        "task_title": e.task_title,
                        "task_icon": e.task_icon,
                        "task_priority": e.task_priority,
                        "task_frequency": e.task_frequency,
                        "deadline_at": e.deadline_at,
                        "period_key": e.period_key,
                        "points_deducted": e.points_deducted,
                        "applied_at": e.applied_at,
                    },
                )
            )

        for f in db.list_focus_sessions(local_user_id, limit=5000):
            records.append(
                _pack(
                    "focus_session",
                    str(f.id),
                    {
                        "task_id": str(f.task_id) if f.task_id is not None else "",
                        "task_title": f.task_title,
                        "duration_minutes": f.duration_minutes,
                        "points_awarded": f.points_awarded,
                        "completed_at": f.completed_at,
                    },
                )
            )

        for p in db.list_purchases(local_user_id, limit=5000):
            records.append(
                _pack(
                    "purchase",
                    str(p.id),
                    {
                        "item_id": str(p.item_id) if p.item_id is not None else "",
                        "item_name": p.item_name,
                        "cost_points": p.cost_points,
                        "purchased_at": p.purchased_at,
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

    def pull_remote_data(
        self,
        db: Database,
        local_user_id: int,
        session: CloudSession,
        cipher: DataCipher,
    ) -> int:
        """Fetch encrypted records from Supabase, verify AAD, and merge into local SQLite."""
        q_uid = urllib.parse.quote(session.user_uuid, safe="")
        rows = self._request_json(
            "GET",
            (
                f"/rest/v1/lionia_sync_records?user_id=eq.{q_uid}&deleted=eq.false"
                "&select=entity_type,entity_id,payload_enc,updated_at"
            ),
            access_token=session.access_token,
        )
        if not isinstance(rows, list) or not rows:
            return 0

        existing_tasks = {t.title.strip().lower(): t for t in db.list_tasks(local_user_id)}
        existing_items = {i.name.strip().lower(): i for i in db.list_store_items(local_user_id)}
        task_id_map: dict[str, int] = {}
        item_id_map: dict[str, int] = {}
        merged = 0

        decrypted_by_type: dict[str, list[tuple[str, dict]]] = {
            "settings": [],
            "task": [],
            "subtask": [],
            "store_item": [],
            "completion": [],
            "expiration": [],
            "focus_session": [],
            "purchase": [],
        }
        for row in rows:
            e_type = str(row.get("entity_type", ""))
            e_id = str(row.get("entity_id", ""))
            token = str(row.get("payload_enc", ""))
            if e_type not in decrypted_by_type or not token:
                continue
            ctx = f"{session.user_uuid}:{e_type}:{e_id}"
            obj = json.loads(cipher.decrypt(token, context=ctx))
            if isinstance(obj, dict):
                decrypted_by_type[e_type].append((e_id, obj))

        for _, s_obj in decrypted_by_type["settings"]:
            db.update_settings(
                local_user_id,
                language=s_obj.get("language"),
                theme=s_obj.get("theme"),
                notify_enabled=s_obj.get("notify_enabled"),
                notify_interval_minutes=s_obj.get("notify_interval_minutes"),
                focus_minutes=s_obj.get("focus_minutes"),
                short_break_minutes=s_obj.get("short_break_minutes"),
                long_break_minutes=s_obj.get("long_break_minutes"),
                focus_points=s_obj.get("focus_points"),
            )
            if "points_balance" in s_obj and isinstance(s_obj["points_balance"], int) and not isinstance(s_obj["points_balance"], bool) and s_obj["points_balance"] >= 0:
                db.set_points_balance(local_user_id, int(s_obj["points_balance"]))
            merged += 1

        for e_id, t_obj in decrypted_by_type["task"]:
            title = str(t_obj.get("title", "")).strip()
            if not title:
                continue
            key = title.lower()
            if key in existing_tasks:
                local_task = existing_tasks[key]
                task_id_map[e_id] = local_task.id
                remote_streak = max(0, int(t_obj.get("streak_count", 0) or 0))
                remote_last = str(t_obj.get("last_completed_at", "") or "")
                if (remote_last and remote_last > local_task.last_completed_at) or (
                    remote_last == local_task.last_completed_at
                    and remote_streak > local_task.streak_count
                ):
                    db.update_task_sync_state(
                        local_user_id,
                        local_task.id,
                        streak_count=remote_streak,
                        last_completed_at=remote_last,
                        deadline_at=str(t_obj.get("deadline_at", local_task.deadline_at) or ""),
                        late_penalty_pending=bool(
                            t_obj.get("late_penalty_pending", local_task.late_penalty_pending)
                        ),
                    )
                    merged += 1
                continue
            created = db.create_task(
                user_id=local_user_id,
                title=title,
                frequency=t_obj.get("frequency", "daily"),
                points=int(t_obj.get("points", 10)),
                description=t_obj.get("description", ""),
                scheduled_date=t_obj.get("scheduled_date") or None,
                scheduled_time=t_obj.get("scheduled_time", ""),
                priority=t_obj.get("priority", "medium"),
                icon=t_obj.get("icon", "📝"),
                late_penalty_enabled=bool(t_obj.get("late_penalty_enabled", False)),
                late_penalty_points=int(t_obj.get("late_penalty_points", 0)),
                expire_penalty_enabled=bool(t_obj.get("expire_penalty_enabled", False)),
                expire_penalty_points=int(t_obj.get("expire_penalty_points", 0)),
                deadline_at=t_obj.get("deadline_at", ""),
                is_recurring=bool(t_obj.get("is_recurring", False)),
                category=t_obj.get("category", ""),
                weekdays=t_obj.get("weekdays", []),
            )
            remote_streak = max(0, int(t_obj.get("streak_count", 0) or 0))
            remote_last = str(t_obj.get("last_completed_at", "") or "")
            if remote_streak > 0 or remote_last:
                db.update_task_sync_state(
                    local_user_id,
                    created.id,
                    streak_count=remote_streak,
                    last_completed_at=remote_last,
                )
            task_id_map[e_id] = created.id
            existing_tasks[key] = created
            merged += 1

        existing_subs = {
            (s.task_id, s.title.strip().lower())
            for s in db.list_subtasks(local_user_id)
        }
        for _, sub_obj in decrypted_by_type["subtask"]:
            remote_tid = str(sub_obj.get("task_id", ""))
            local_tid = task_id_map.get(remote_tid)
            title = str(sub_obj.get("title", "")).strip()
            if local_tid is None or not title:
                continue
            if (local_tid, title.lower()) in existing_subs:
                continue
            created_sub = db.create_subtask(
                user_id=local_user_id,
                task_id=local_tid,
                title=title,
                deadline_at=str(sub_obj.get("deadline_at", "")),
            )
            if sub_obj.get("completed"):
                db.set_subtask_completed(local_user_id, created_sub.id, True)
            existing_subs.add((local_tid, title.lower()))
            merged += 1

        for e_id, i_obj in decrypted_by_type["store_item"]:
            name = str(i_obj.get("name", "")).strip()
            if not name:
                continue
            key = name.lower()
            if key in existing_items:
                item_id_map[e_id] = existing_items[key].id
                continue
            created_item = db.create_store_item(
                user_id=local_user_id,
                name=name,
                cost_points=int(i_obj.get("cost_points", 10)),
                description=i_obj.get("description", ""),
                icon=i_obj.get("icon", "🎁"),
                max_quantity=int(i_obj.get("max_quantity", 0)),
                reset_interval_value=int(i_obj.get("reset_interval_value", 0)),
                reset_interval_unit=i_obj.get("reset_interval_unit", "days"),
            )
            item_id_map[e_id] = created_item.id
            existing_items[key] = created_item
            merged += 1

        for _, c_obj in decrypted_by_type["completion"]:
            remote_tid = str(c_obj.get("task_id", ""))
            task_title = str(c_obj.get("task_title", "")).strip()
            local_tid = task_id_map.get(remote_tid)
            if local_tid is None and task_title:
                matched = existing_tasks.get(task_title.lower())
                if matched is not None:
                    local_tid = matched.id
            period_key = str(c_obj.get("period_key", "")).strip()
            if local_tid is None or not period_key:
                continue
            inserted = db.import_sync_completion(
                user_id=local_user_id,
                task_id=local_tid,
                task_title=task_title,
                task_icon=str(c_obj.get("task_icon", "📝")),
                task_priority=str(c_obj.get("task_priority", "medium")),
                task_frequency=str(c_obj.get("task_frequency", "daily")),
                is_recurring=bool(c_obj.get("is_recurring", False)),
                period_key=period_key,
                points_awarded=int(c_obj.get("points_awarded", 0)),
                penalty_applied=int(c_obj.get("penalty_applied", 0)),
                completed_at=str(c_obj.get("completed_at", "")),
            )
            if inserted:
                merged += 1

        for _, e_obj in decrypted_by_type["expiration"]:
            remote_tid = str(e_obj.get("task_id", ""))
            task_title = str(e_obj.get("task_title", "")).strip()
            local_tid = task_id_map.get(remote_tid)
            if local_tid is None and task_title:
                matched = existing_tasks.get(task_title.lower())
                if matched is not None:
                    local_tid = matched.id
            period_key = str(e_obj.get("period_key", "")).strip()
            if local_tid is None or not period_key:
                continue
            inserted = db.import_sync_expiration(
                user_id=local_user_id,
                task_id=local_tid,
                task_title=task_title,
                task_icon=str(e_obj.get("task_icon", "📝")),
                task_priority=str(e_obj.get("task_priority", "medium")),
                task_frequency=str(e_obj.get("task_frequency", "daily")),
                deadline_at=str(e_obj.get("deadline_at", "")),
                period_key=period_key,
                points_deducted=int(e_obj.get("points_deducted", 0)),
                applied_at=str(e_obj.get("applied_at", "")),
            )
            if inserted:
                merged += 1

        existing_focus = {
            (f.completed_at, f.duration_minutes, f.task_title.strip().lower())
            for f in db.list_focus_sessions(local_user_id, limit=5000)
        }
        for _, f_obj in decrypted_by_type["focus_session"]:
            completed_at = str(f_obj.get("completed_at", "")).strip()
            duration = int(f_obj.get("duration_minutes", 25))
            task_title = str(f_obj.get("task_title", "")).strip()
            if not completed_at:
                continue
            fkey = (completed_at, duration, task_title.lower())
            if fkey in existing_focus:
                continue
            remote_tid = str(f_obj.get("task_id", ""))
            local_tid = task_id_map.get(remote_tid) if remote_tid else None
            db.import_sync_focus_session(
                user_id=local_user_id,
                task_id=local_tid,
                task_title=task_title,
                duration_minutes=duration,
                points_awarded=int(f_obj.get("points_awarded", 0)),
                completed_at=completed_at,
            )
            existing_focus.add(fkey)
            merged += 1

        existing_purchases = {
            (p.purchased_at, p.item_name.strip().lower(), p.cost_points)
            for p in db.list_purchases(local_user_id, limit=5000)
        }
        for _, p_obj in decrypted_by_type["purchase"]:
            purchased_at = str(p_obj.get("purchased_at", "")).strip()
            item_name = str(p_obj.get("item_name", "")).strip()
            cost_points = int(p_obj.get("cost_points", 0))
            if not purchased_at or not item_name:
                continue
            pkey = (purchased_at, item_name.lower(), cost_points)
            if pkey in existing_purchases:
                continue
            remote_iid = str(p_obj.get("item_id", ""))
            local_iid = item_id_map.get(remote_iid) if remote_iid else None
            if local_iid is None and item_name.lower() in existing_items:
                local_iid = existing_items[item_name.lower()].id
            db.import_sync_purchase(
                user_id=local_user_id,
                item_id=local_iid,
                item_name=item_name,
                cost_points=cost_points,
                purchased_at=purchased_at,
            )
            existing_purchases.add(pkey)
            merged += 1

        return merged


class SyncWorker(QThread):
    """Background worker for bidirectional Supabase E2E sync."""

    finished_ok = Signal(int, int)
    failed = Signal(str)

    def __init__(
        self,
        client: SupabaseSyncClient,
        db: Database,
        local_user_id: int,
        username: str,
        password: str,
        register: bool = False,
    ) -> None:
        super().__init__()
        self.client = client
        self.db = db
        self.local_user_id = local_user_id
        self.username = username
        self.password = password
        self.register = register

    def run(self) -> None:
        try:
            session = self.client.authenticate_or_register_username(
                self.username, self.password, register=self.register
            )
            cipher = self.client.get_or_create_cipher(session, self.password)
            pulled = self.client.pull_remote_data(
                self.db, self.local_user_id, session, cipher
            )
            pushed = self.client.push_local_data(
                self.db, self.local_user_id, session, cipher
            )
            self.finished_ok.emit(pulled, pushed)
        except Exception as exc:
            self.failed.emit(str(exc))
