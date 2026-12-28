"""Encrypted SQLite database layer for Lionia."""

from __future__ import annotations

import calendar
import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from lionia.security import (
    DataCipher,
    decrypt_backup_bytes,
    encrypt_backup_bytes,
    hash_password,
    load_or_create_master_key,
    needs_rehash,
    verify_password,
)

_DUMMY_PASSWORD_HASH = (
    "pbkdf2_sha256$600000$AAAAAAAAAAAAAAAAAAAAAA==$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
)
_SQL_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

VALID_FREQUENCIES = ("daily", "weekly", "monthly", "annual")
VALID_PRIORITIES = ("low", "medium", "high")
VALID_RESET_UNITS = ("days", "weeks", "months", "years")
VALID_LANGUAGES = ("pt_BR", "en_US")
VALID_THEMES = ("dark", "light")
TASK_ICONS = (
    "📝", "💼", "📚", "🏋️", "🛒", "🧹", "💻", "🎯",
    "⏰", "💰", "❤️", "🎨", "🏠", "📅", "⚡", "🌟",
)
STORE_ICONS = (
    "🎁", "🎮", "🍕", "☕", "🎬", "🛍️", "🎧", "✈️",
    "📚", "🍦", "🏆", "💎", "🎵", "🛋️", "🍔", "🌟",
)


def get_period_key(frequency: str, ref_date: Optional[date] = None) -> str:
    """Return the canonical period identifier for a task frequency."""
    d = ref_date or date.today()
    if frequency == "daily":
        return d.strftime("%Y-%m-%d")
    if frequency == "weekly":
        iso = d.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if frequency == "monthly":
        return d.strftime("%Y-%m")
    if frequency == "annual":
        return d.strftime("%Y")
    raise ValueError(f"Invalid frequency: {frequency}")


def _advance_datetime(
    dt: datetime, frequency: str, anchor_day: Optional[int] = None
) -> datetime:
    """Advance a datetime by one recurrence period (daily=24h, weekly=7d, monthly=1m, annual=1y)."""
    if frequency == "daily":
        return dt + timedelta(days=1)
    if frequency == "weekly":
        return dt + timedelta(weeks=1)
    if frequency == "monthly":
        year = dt.year + (1 if dt.month == 12 else 0)
        month = 1 if dt.month == 12 else dt.month + 1
        target_day = anchor_day if anchor_day is not None else dt.day
        max_day = calendar.monthrange(year, month)[1]
        return dt.replace(year=year, month=month, day=min(target_day, max_day))
    if frequency == "annual":
        year = dt.year + 1
        target_day = anchor_day if anchor_day is not None else dt.day
        max_day = calendar.monthrange(year, dt.month)[1]
        return dt.replace(year=year, day=min(target_day, max_day))
    raise ValueError(f"Invalid frequency: {frequency}")


def _advance_interval(
    dt: datetime, value: int, unit: str, anchor_day: Optional[int] = None
) -> datetime:
    """Advance a datetime by a custom N-unit interval (days, weeks, months, years)."""
    n = max(1, int(value))
    if unit == "days":
        return dt + timedelta(days=n)
    if unit == "weeks":
        return dt + timedelta(weeks=n)
    if unit == "months":
        total_months = dt.month - 1 + n
        year = dt.year + total_months // 12
        month = (total_months % 12) + 1
        target_day = anchor_day if anchor_day is not None else dt.day
        max_day = calendar.monthrange(year, month)[1]
        return dt.replace(year=year, month=month, day=min(target_day, max_day))
    if unit == "years":
        year = dt.year + n
        target_day = anchor_day if anchor_day is not None else dt.day
        max_day = calendar.monthrange(year, dt.month)[1]
        return dt.replace(year=year, day=min(target_day, max_day))
    raise ValueError(f"Invalid reset unit: {unit}")


def _normalize_weekdays(weekdays: Optional[Sequence[int] | str]) -> List[int]:
    """Normalize weekday numbers to a sorted unique list of ISO weekdays (1=Mon..7=Sun)."""
    if not weekdays:
        return []
    if isinstance(weekdays, str):
        parts = [p.strip() for p in weekdays.split(",") if p.strip()]
        raw = []
        for p in parts:
            try:
                raw.append(int(p))
            except ValueError:
                continue
    else:
        raw = [int(d) for d in weekdays]
    return sorted({d for d in raw if 1 <= d <= 7})


def _weekdays_to_str(weekdays: Optional[Sequence[int] | str]) -> str:
    return ",".join(str(d) for d in _normalize_weekdays(weekdays))


def _normalize_tags(tags: Optional[Sequence[str] | str]) -> List[str]:
    """Normalize comma-separated or sequence tags into deduplicated clean strings."""
    if not tags:
        return []
    if isinstance(tags, str):
        items = [t.strip() for t in tags.split(",")]
    else:
        items = [str(t).strip() for t in tags]
    seen: set[str] = set()
    result: List[str] = []
    for item in items:
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _task_period_key(
    frequency: str,
    weekdays: Optional[Sequence[int] | str] = None,
    ref_date: Optional[date] = None,
) -> str:
    """Return period key; weekly tasks with specific weekdays use per-day keys."""
    if frequency == "weekly" and _normalize_weekdays(weekdays):
        d = ref_date or date.today()
        return d.strftime("%Y-%m-%d")
    return get_period_key(frequency, ref_date)


def _advance_task_deadline(
    dt: datetime,
    frequency: str,
    weekdays: Optional[Sequence[int] | str] = None,
    anchor_day: Optional[int] = None,
) -> datetime:
    """Advance a task deadline, respecting specific weekdays for weekly tasks."""
    allowed = _normalize_weekdays(weekdays)
    if frequency == "weekly" and allowed:
        candidate = dt + timedelta(days=1)
        for _ in range(8):
            if candidate.date().isoweekday() in allowed:
                return candidate
            candidate += timedelta(days=1)
    return _advance_datetime(dt, frequency, anchor_day=anchor_day)


def _parse_iso_datetime(value: str) -> Optional[datetime]:
    """Parse an ISO datetime string into a naive local datetime, or None if invalid."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def _username_digest(username: str) -> str:
    normalized = username.strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass
class User:
    id: int
    username: str
    display_name: str
    email: str
    points_balance: int
    created_at: str


@dataclass
class UserSettings:
    user_id: int
    language: str
    theme: str
    notify_enabled: bool
    notify_interval_minutes: int
    focus_minutes: int = 25
    short_break_minutes: int = 5
    long_break_minutes: int = 15
    focus_points: int = 5


@dataclass
class Task:
    id: int
    user_id: int
    title: str
    description: str
    frequency: str
    priority: str
    icon: str
    points: int
    scheduled_date: str
    scheduled_time: str
    late_penalty_enabled: bool
    late_penalty_points: int
    expire_penalty_enabled: bool
    expire_penalty_points: int
    deadline_at: str
    is_recurring: bool
    late_penalty_pending: bool
    completed_current_period: bool
    expired_current_period: bool
    created_at: str
    category: str = ""
    tags: List[str] = field(default_factory=list)
    weekdays: List[int] = field(default_factory=list)
    streak_count: int = 0
    last_completed_at: str = ""
    subtask_total: int = 0
    subtask_done: int = 0


@dataclass
class Subtask:
    id: int
    task_id: int
    user_id: int
    title: str
    deadline_at: str
    completed: bool
    completed_at: str
    created_at: str
    task_title: str = ""
    task_icon: str = "📝"


@dataclass
class FocusSession:
    id: int
    user_id: int
    task_id: Optional[int]
    task_title: str
    duration_minutes: int
    points_awarded: int
    completed_at: str


@dataclass
class DashboardStats:
    total_active_tasks: int
    completed_count: int
    expired_count: int
    completion_rate: float
    points_balance: int
    points_earned: int
    points_penalized: int
    points_spent: int
    focus_sessions_count: int
    focus_minutes_total: int
    by_frequency: Dict[str, Dict[str, int]]
    by_category: Dict[str, int]


@dataclass
class TaskCompletionRecord:
    id: int
    task_id: int
    user_id: int
    task_title: str
    task_icon: str
    task_priority: str
    task_frequency: str
    is_recurring: bool
    period_key: str
    points_awarded: int
    penalty_applied: int
    completed_at: str


@dataclass
class TaskExpirationRecord:
    id: int
    task_id: int
    user_id: int
    task_title: str
    task_icon: str
    task_priority: str
    task_frequency: str
    deadline_at: str
    period_key: str
    points_deducted: int
    applied_at: str


@dataclass
class StoreItem:
    id: int
    user_id: int
    name: str
    description: str
    icon: str
    cost_points: int
    max_quantity: int
    remaining_quantity: int
    reset_interval_value: int
    reset_interval_unit: str
    next_reset_at: str
    created_at: str


@dataclass
class StorePurchase:
    id: int
    user_id: int
    item_id: Optional[int]
    item_name: str
    cost_points: int
    purchased_at: str


class Database:
    """Thread-safe SQLite repository with AES-256-GCM encryption on sensitive fields."""

    def __init__(
        self,
        db_path: Path,
        key_path: Optional[Path] = None,
        cipher: Optional[DataCipher] = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if cipher is not None:
            self.cipher = cipher
        else:
            resolved_key_path = key_path or (self.db_path.parent / ".lionia.key")
            master_key = load_or_create_master_key(resolved_key_path)
            self.cipher = DataCipher(master_key)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA secure_delete = ON;")
        conn.execute("PRAGMA trusted_schema = OFF;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username_hash TEXT NOT NULL UNIQUE,
                    username_enc TEXT NOT NULL,
                    display_name_enc TEXT NOT NULL,
                    email_enc TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    points_balance INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id INTEGER PRIMARY KEY,
                    language TEXT NOT NULL DEFAULT 'pt_BR',
                    theme TEXT NOT NULL DEFAULT 'dark',
                    notify_enabled INTEGER NOT NULL DEFAULT 1,
                    notify_interval_minutes INTEGER NOT NULL DEFAULT 60,
                    focus_minutes INTEGER NOT NULL DEFAULT 25,
                    short_break_minutes INTEGER NOT NULL DEFAULT 5,
                    long_break_minutes INTEGER NOT NULL DEFAULT 15,
                    focus_points INTEGER NOT NULL DEFAULT 5,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title_enc TEXT NOT NULL,
                    description_enc TEXT NOT NULL,
                    frequency TEXT NOT NULL CHECK (frequency IN ('daily', 'weekly', 'monthly', 'annual')),
                    priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low', 'medium', 'high')),
                    icon TEXT NOT NULL DEFAULT '📝',
                    points INTEGER NOT NULL DEFAULT 10,
                    scheduled_date TEXT NOT NULL,
                    scheduled_time TEXT NOT NULL DEFAULT '',
                    late_penalty_enabled INTEGER NOT NULL DEFAULT 0,
                    late_penalty_points INTEGER NOT NULL DEFAULT 0,
                    expire_penalty_enabled INTEGER NOT NULL DEFAULT 0,
                    expire_penalty_points INTEGER NOT NULL DEFAULT 0,
                    deadline_at TEXT NOT NULL DEFAULT '',
                    is_recurring INTEGER NOT NULL DEFAULT 0,
                    late_penalty_pending INTEGER NOT NULL DEFAULT 0,
                    category_enc TEXT NOT NULL DEFAULT '',
                    tags_enc TEXT NOT NULL DEFAULT '',
                    weekdays TEXT NOT NULL DEFAULT '',
                    streak_count INTEGER NOT NULL DEFAULT 0,
                    last_completed_at TEXT NOT NULL DEFAULT '',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS task_completions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    task_title_enc TEXT NOT NULL DEFAULT '',
                    task_icon TEXT NOT NULL DEFAULT '📝',
                    task_priority TEXT NOT NULL DEFAULT 'medium',
                    task_frequency TEXT NOT NULL DEFAULT 'daily',
                    task_is_recurring INTEGER NOT NULL DEFAULT 0,
                    period_key TEXT NOT NULL,
                    points_awarded INTEGER NOT NULL,
                    penalty_applied INTEGER NOT NULL DEFAULT 0,
                    completed_at TEXT NOT NULL,
                    UNIQUE (task_id, period_key),
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS task_expirations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    task_title_enc TEXT NOT NULL DEFAULT '',
                    task_icon TEXT NOT NULL DEFAULT '📝',
                    task_priority TEXT NOT NULL DEFAULT 'medium',
                    task_frequency TEXT NOT NULL DEFAULT 'daily',
                    deadline_at TEXT NOT NULL DEFAULT '',
                    period_key TEXT NOT NULL,
                    points_deducted INTEGER NOT NULL,
                    applied_at TEXT NOT NULL,
                    UNIQUE (task_id, period_key),
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS store_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    name_enc TEXT NOT NULL,
                    description_enc TEXT NOT NULL,
                    icon TEXT NOT NULL DEFAULT '🎁',
                    cost_points INTEGER NOT NULL,
                    max_quantity INTEGER NOT NULL DEFAULT 0,
                    remaining_quantity INTEGER NOT NULL DEFAULT 0,
                    reset_interval_value INTEGER NOT NULL DEFAULT 0,
                    reset_interval_unit TEXT NOT NULL DEFAULT 'days',
                    next_reset_at TEXT NOT NULL DEFAULT '',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS store_purchases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    item_id INTEGER,
                    item_name_enc TEXT NOT NULL,
                    cost_points INTEGER NOT NULL,
                    purchased_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (item_id) REFERENCES store_items(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS app_session (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    remembered_user_id INTEGER,
                    FOREIGN KEY (remembered_user_id) REFERENCES users(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS focus_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    task_id INTEGER,
                    task_title_enc TEXT NOT NULL DEFAULT '',
                    duration_minutes INTEGER NOT NULL,
                    points_awarded INTEGER NOT NULL DEFAULT 0,
                    completed_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS subtasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    title_enc TEXT NOT NULL,
                    deadline_at TEXT NOT NULL DEFAULT '',
                    completed INTEGER NOT NULL DEFAULT 0,
                    completed_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                """
            )
            self._ensure_column(conn, "tasks", "category_enc", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "tasks", "tags_enc", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "tasks", "weekdays", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "tasks", "streak_count", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "tasks", "last_completed_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "user_settings", "focus_minutes", "INTEGER NOT NULL DEFAULT 25")
            self._ensure_column(conn, "user_settings", "short_break_minutes", "INTEGER NOT NULL DEFAULT 5")
            self._ensure_column(conn, "user_settings", "long_break_minutes", "INTEGER NOT NULL DEFAULT 15")
            self._ensure_column(conn, "user_settings", "focus_points", "INTEGER NOT NULL DEFAULT 5")
            self._ensure_column(conn, "tasks", "priority", "TEXT NOT NULL DEFAULT 'medium'")
            self._ensure_column(conn, "tasks", "icon", "TEXT NOT NULL DEFAULT '📝'")
            self._ensure_column(conn, "tasks", "late_penalty_enabled", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "tasks", "late_penalty_points", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "tasks", "expire_penalty_enabled", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "tasks", "expire_penalty_points", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "tasks", "deadline_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "tasks", "is_recurring", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "tasks", "late_penalty_pending", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "task_completions", "task_title_enc", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "task_completions", "task_icon", "TEXT NOT NULL DEFAULT '📝'")
            self._ensure_column(conn, "task_completions", "task_priority", "TEXT NOT NULL DEFAULT 'medium'")
            self._ensure_column(conn, "task_completions", "task_frequency", "TEXT NOT NULL DEFAULT 'daily'")
            self._ensure_column(conn, "task_completions", "task_is_recurring", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "task_completions", "penalty_applied", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "task_expirations", "task_title_enc", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "task_expirations", "task_icon", "TEXT NOT NULL DEFAULT '📝'")
            self._ensure_column(conn, "task_expirations", "task_priority", "TEXT NOT NULL DEFAULT 'medium'")
            self._ensure_column(conn, "task_expirations", "task_frequency", "TEXT NOT NULL DEFAULT 'daily'")
            self._ensure_column(conn, "task_expirations", "deadline_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "store_items", "icon", "TEXT NOT NULL DEFAULT '🎁'")
            self._ensure_column(conn, "store_items", "max_quantity", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "store_items", "remaining_quantity", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "store_items", "reset_interval_value", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "store_items", "reset_interval_unit", "TEXT NOT NULL DEFAULT 'days'")
            self._ensure_column(conn, "store_items", "next_reset_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "app_session", "remembered_sync_enc", "TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def _ensure_column(
        conn: sqlite3.Connection, table: str, column: str, definition: str
    ) -> None:
        if not _SQL_IDENT_RE.fullmatch(table) or not _SQL_IDENT_RE.fullmatch(column):
            raise ValueError(f"Unsafe SQL identifier: {table}.{column}")
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    # ------------------------------------------------------------------
    # Users & Auth
    # ------------------------------------------------------------------

    def register_user(
        self,
        username: str,
        password: str,
        display_name: str = "",
        email: str = "",
        language: str = "pt_BR",
        theme: str = "dark",
    ) -> User:
        clean_user = username.strip()
        if len(clean_user) < 3:
            raise ValueError("Username must be at least 3 characters.")
        if len(password) < 4:
            raise ValueError("Password must be at least 4 characters.")
        if language not in VALID_LANGUAGES:
            language = "pt_BR"
        if theme not in VALID_THEMES:
            theme = "dark"

        u_hash = self.cipher.lookup_digest(clean_user)
        legacy_hash = _username_digest(clean_user)
        now = datetime.now().isoformat(timespec="seconds")
        pwd_hash = hash_password(password)
        disp = display_name.strip() or clean_user

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM users WHERE username_hash IN (?, ?)",
                (u_hash, legacy_hash),
            ).fetchone()
            if existing is not None:
                raise ValueError("Username already exists.")

            cur = conn.execute(
                """
                INSERT INTO users (
                    username_hash, username_enc, display_name_enc,
                    email_enc, password_hash, points_balance, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    u_hash,
                    self.cipher.encrypt(clean_user),
                    self.cipher.encrypt(disp),
                    self.cipher.encrypt(email.strip()),
                    pwd_hash,
                    now,
                ),
            )
            user_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO user_settings (user_id, language, theme, notify_enabled, notify_interval_minutes)
                VALUES (?, ?, ?, 1, 60)
                """,
                (user_id, language, theme),
            )

        return self.get_user(user_id)  # type: ignore[return-value]

    def authenticate_user(self, username: str, password: str) -> Optional[User]:
        u_hash = self.cipher.lookup_digest(username)
        legacy_hash = _username_digest(username)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username_hash = ?", (u_hash,)
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT * FROM users WHERE username_hash = ?", (legacy_hash,)
                ).fetchone()
        if row is None:
            # Uniform PBKDF2 work to mitigate username-enumeration timing side-channels.
            verify_password(password, _DUMMY_PASSWORD_HASH)
            return None
        if not verify_password(password, row["password_hash"]):
            return None

        # Transparently upgrade legacy SHA-256 lookup hashes and weaker PBKDF2 hashes.
        new_u_hash = u_hash if row["username_hash"] != u_hash else None
        new_p_hash = hash_password(password) if needs_rehash(row["password_hash"]) else None
        if new_u_hash is not None or new_p_hash is not None:
            with self._connect() as conn:
                if new_u_hash is not None and new_p_hash is not None:
                    conn.execute(
                        "UPDATE users SET username_hash = ?, password_hash = ? WHERE id = ?",
                        (new_u_hash, new_p_hash, row["id"]),
                    )
                elif new_u_hash is not None:
                    conn.execute(
                        "UPDATE users SET username_hash = ? WHERE id = ?",
                        (new_u_hash, row["id"]),
                    )
                elif new_p_hash is not None:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (new_p_hash, row["id"]),
                    )
        return self._row_to_user(row)

    def get_user(self, user_id: int) -> Optional[User]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return self._row_to_user(row) if row else None

    def set_remembered_user(
        self, user_id: Optional[int], sync_password: Optional[str] = None
    ) -> None:
        """Persist or clear the remembered user ID and encrypted sync password for automatic login."""
        sync_enc = (
            self.cipher.encrypt(sync_password, context=f"app_session:sync:{user_id}")
            if user_id is not None and sync_password
            else ""
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_session (id, remembered_user_id, remembered_sync_enc)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    remembered_user_id = excluded.remembered_user_id,
                    remembered_sync_enc = excluded.remembered_sync_enc
                """,
                (user_id, sync_enc),
            )

    def get_remembered_user(self) -> Optional[User]:
        """Return the remembered user if one is saved and still exists."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT remembered_user_id FROM app_session WHERE id = 1"
            ).fetchone()
        if row is None or row["remembered_user_id"] is None:
            return None
        return self.get_user(int(row["remembered_user_id"]))

    def get_remembered_sync_password(self, user_id: int) -> Optional[str]:
        """Decrypt and return the remembered sync password for user_id, if stored."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT remembered_user_id, remembered_sync_enc FROM app_session WHERE id = 1"
            ).fetchone()
        if (
            row is None
            or row["remembered_user_id"] != user_id
            or not row["remembered_sync_enc"]
        ):
            return None
        try:
            return self.cipher.decrypt(
                row["remembered_sync_enc"], context=f"app_session:sync:{user_id}"
            )
        except Exception:
            return None

    def deduct_points(self, user_id: int, amount: int) -> int:
        """Deduct points from a user's balance (only subtraction, never addition)."""
        pts = int(amount)
        if pts <= 0:
            raise ValueError("Points to deduct must be greater than zero.")
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET points_balance = MAX(0, points_balance - ?) WHERE id = ?",
                (pts, user_id),
            )
            row = conn.execute(
                "SELECT points_balance FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise ValueError("User not found.")
            return int(row["points_balance"])

    def set_points_balance(self, user_id: int, balance: int) -> int:
        """Set a user's points balance directly (clamped to >= 0) for cloud sync."""
        bal = max(0, int(balance))
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET points_balance = MAX(0, ?) WHERE id = ?",
                (bal, user_id),
            )
            row = conn.execute(
                "SELECT points_balance FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise ValueError("User not found.")
            return int(row["points_balance"])

    def _row_to_user(self, row: sqlite3.Row) -> User:
        return User(
            id=row["id"],
            username=self.cipher.decrypt(row["username_enc"]),
            display_name=self.cipher.decrypt(row["display_name_enc"]),
            email=self.cipher.decrypt(row["email_enc"]),
            points_balance=row["points_balance"],
            created_at=row["created_at"],
        )

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_settings(self, user_id: int) -> UserSettings:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_settings WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return UserSettings(user_id, "pt_BR", "dark", True, 60)
        keys = row.keys()
        return UserSettings(
            user_id=row["user_id"],
            language=row["language"],
            theme=row["theme"],
            notify_enabled=bool(row["notify_enabled"]),
            notify_interval_minutes=row["notify_interval_minutes"],
            focus_minutes=int(row["focus_minutes"]) if "focus_minutes" in keys else 25,
            short_break_minutes=int(row["short_break_minutes"]) if "short_break_minutes" in keys else 5,
            long_break_minutes=int(row["long_break_minutes"]) if "long_break_minutes" in keys else 15,
            focus_points=int(row["focus_points"]) if "focus_points" in keys else 5,
        )

    def update_settings(
        self,
        user_id: int,
        language: Optional[str] = None,
        theme: Optional[str] = None,
        notify_enabled: Optional[bool] = None,
        notify_interval_minutes: Optional[int] = None,
        focus_minutes: Optional[int] = None,
        short_break_minutes: Optional[int] = None,
        long_break_minutes: Optional[int] = None,
        focus_points: Optional[int] = None,
    ) -> UserSettings:
        current = self.get_settings(user_id)
        new_lang = language if language in VALID_LANGUAGES else current.language
        new_theme = theme if theme in VALID_THEMES else current.theme
        new_notify = (
            current.notify_enabled if notify_enabled is None else bool(notify_enabled)
        )
        new_interval = (
            current.notify_interval_minutes
            if notify_interval_minutes is None
            else max(1, int(notify_interval_minutes))
        )
        new_focus = (
            current.focus_minutes
            if focus_minutes is None
            else max(1, min(180, int(focus_minutes)))
        )
        new_short = (
            current.short_break_minutes
            if short_break_minutes is None
            else max(1, min(180, int(short_break_minutes)))
        )
        new_long = (
            current.long_break_minutes
            if long_break_minutes is None
            else max(1, min(180, int(long_break_minutes)))
        )
        new_focus_pts = (
            current.focus_points
            if focus_points is None
            else max(0, min(100_000, int(focus_points)))
        )
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE user_settings
                SET language = ?, theme = ?, notify_enabled = ?, notify_interval_minutes = ?,
                    focus_minutes = ?, short_break_minutes = ?, long_break_minutes = ?,
                    focus_points = ?
                WHERE user_id = ?
                """,
                (
                    new_lang,
                    new_theme,
                    int(new_notify),
                    new_interval,
                    new_focus,
                    new_short,
                    new_long,
                    new_focus_pts,
                    user_id,
                ),
            )
        return self.get_settings(user_id)

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------

    def create_task(
        self,
        user_id: int,
        title: str,
        frequency: str,
        points: int,
        description: str = "",
        scheduled_date: Optional[str] = None,
        scheduled_time: str = "",
        priority: str = "medium",
        icon: str = "📝",
        late_penalty_enabled: bool = False,
        late_penalty_points: int = 0,
        expire_penalty_enabled: bool = False,
        expire_penalty_points: int = 0,
        deadline_at: str = "",
        is_recurring: bool = False,
        category: str = "",
        tags: Optional[Sequence[str] | str] = None,
        weekdays: Optional[Sequence[int] | str] = None,
    ) -> Task:
        if frequency not in VALID_FREQUENCIES:
            raise ValueError(f"Invalid frequency: {frequency}")
        if priority not in VALID_PRIORITIES:
            priority = "medium"
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Task title cannot be empty.")
        pts = max(0, int(points))
        clean_dl = deadline_at.strip()
        s_date = scheduled_date or (clean_dl[:10] if len(clean_dl) >= 10 else date.today().isoformat())
        s_time = scheduled_time.strip() or (clean_dl[11:16] if len(clean_dl) >= 16 else "")
        now = datetime.now().isoformat(timespec="seconds")
        clean_icon = icon.strip() or "📝"
        clean_cat = category.strip()
        clean_tags = ", ".join(_normalize_tags(tags))
        clean_weekdays = _weekdays_to_str(weekdays) if frequency == "weekly" else ""

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    user_id, title_enc, description_enc, frequency, priority, icon,
                    points, scheduled_date, scheduled_time,
                    late_penalty_enabled, late_penalty_points,
                    expire_penalty_enabled, expire_penalty_points, deadline_at,
                    is_recurring, late_penalty_pending, category_enc, tags_enc, weekdays,
                    is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 1, ?)
                """,
                (
                    user_id,
                    self.cipher.encrypt(clean_title),
                    self.cipher.encrypt(description.strip()),
                    frequency,
                    priority,
                    clean_icon,
                    pts,
                    s_date,
                    s_time,
                    int(bool(late_penalty_enabled)),
                    max(0, int(late_penalty_points)),
                    int(bool(expire_penalty_enabled)),
                    max(0, int(expire_penalty_points)),
                    clean_dl,
                    int(bool(is_recurring)),
                    self.cipher.encrypt(clean_cat) if clean_cat else "",
                    self.cipher.encrypt(clean_tags) if clean_tags else "",
                    clean_weekdays,
                    now,
                ),
            )
            task_id = cur.lastrowid
        return self.get_task(user_id, task_id)  # type: ignore[return-value]

    def update_task(
        self,
        user_id: int,
        task_id: int,
        title: str,
        frequency: str,
        points: int,
        description: str = "",
        scheduled_date: Optional[str] = None,
        scheduled_time: str = "",
        priority: str = "medium",
        icon: str = "📝",
        late_penalty_enabled: bool = False,
        late_penalty_points: int = 0,
        expire_penalty_enabled: bool = False,
        expire_penalty_points: int = 0,
        deadline_at: str = "",
        is_recurring: bool = False,
        category: str = "",
        tags: Optional[Sequence[str] | str] = None,
        weekdays: Optional[Sequence[int] | str] = None,
    ) -> Optional[Task]:
        if frequency not in VALID_FREQUENCIES:
            raise ValueError(f"Invalid frequency: {frequency}")
        if priority not in VALID_PRIORITIES:
            priority = "medium"
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Task title cannot be empty.")
        pts = max(0, int(points))
        clean_dl = deadline_at.strip()
        s_date = scheduled_date or (clean_dl[:10] if len(clean_dl) >= 10 else date.today().isoformat())
        s_time = scheduled_time.strip() or (clean_dl[11:16] if len(clean_dl) >= 16 else "")
        clean_icon = icon.strip() or "📝"
        clean_cat = category.strip()
        clean_tags = ", ".join(_normalize_tags(tags))
        clean_weekdays = _weekdays_to_str(weekdays) if frequency == "weekly" else ""

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET title_enc = ?, description_enc = ?, frequency = ?, priority = ?, icon = ?,
                    points = ?, scheduled_date = ?, scheduled_time = ?,
                    late_penalty_enabled = ?, late_penalty_points = ?,
                    expire_penalty_enabled = ?, expire_penalty_points = ?, deadline_at = ?,
                    is_recurring = ?, category_enc = ?, tags_enc = ?, weekdays = ?
                WHERE id = ? AND user_id = ? AND is_active = 1
                """,
                (
                    self.cipher.encrypt(clean_title),
                    self.cipher.encrypt(description.strip()),
                    frequency,
                    priority,
                    clean_icon,
                    pts,
                    s_date,
                    s_time,
                    int(bool(late_penalty_enabled)),
                    max(0, int(late_penalty_points)),
                    int(bool(expire_penalty_enabled)),
                    max(0, int(expire_penalty_points)),
                    clean_dl,
                    int(bool(is_recurring)),
                    self.cipher.encrypt(clean_cat) if clean_cat else "",
                    self.cipher.encrypt(clean_tags) if clean_tags else "",
                    clean_weekdays,
                    task_id,
                    user_id,
                ),
            )
        return self.get_task(user_id, task_id)

    def delete_task(self, user_id: int, task_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            )

    def get_task(
        self, user_id: int, task_id: int, ref_date: Optional[date] = None
    ) -> Optional[Task]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND user_id = ? AND is_active = 1",
                (task_id, user_id),
            ).fetchone()
            if row is None:
                return None
            period_key = _task_period_key(row["frequency"], row["weekdays"], ref_date)
            comp = conn.execute(
                "SELECT id FROM task_completions WHERE task_id = ? AND period_key = ?",
                (task_id, period_key),
            ).fetchone()
            if row["is_recurring"]:
                exp = conn.execute(
                    "SELECT id FROM task_expirations WHERE task_id = ? AND period_key = ?",
                    (task_id, period_key),
                ).fetchone()
            else:
                exp = conn.execute(
                    "SELECT id FROM task_expirations WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
            sub_row = conn.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(completed), 0) AS done FROM subtasks WHERE task_id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
        sub_total = int(sub_row["total"]) if sub_row else 0
        sub_done = int(sub_row["done"]) if sub_row else 0
        return self._row_to_task(row, comp is not None, exp is not None, sub_total, sub_done)

    def list_tasks(
        self,
        user_id: int,
        frequency: Optional[str] = None,
        ref_date: Optional[date] = None,
    ) -> List[Task]:
        with self._connect() as conn:
            if frequency:
                rows = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE user_id = ? AND frequency = ? AND is_active = 1
                    ORDER BY scheduled_date ASC, scheduled_time ASC, id DESC
                    """,
                    (user_id, frequency),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE user_id = ? AND is_active = 1
                    ORDER BY scheduled_date ASC, scheduled_time ASC, id DESC
                    """,
                    (user_id,),
                ).fetchall()

            completions = conn.execute(
                "SELECT task_id, period_key FROM task_completions WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            expirations = conn.execute(
                "SELECT task_id, period_key FROM task_expirations WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            sub_counts = conn.execute(
                """
                SELECT task_id, COUNT(*) AS total, COALESCE(SUM(completed), 0) AS done
                FROM subtasks
                WHERE user_id = ?
                GROUP BY task_id
                """,
                (user_id,),
            ).fetchall()

        done_set = {(c["task_id"], c["period_key"]) for c in completions}
        exp_set = {(e["task_id"], e["period_key"]) for e in expirations}
        exp_task_ids = {e["task_id"] for e in expirations}
        sub_map = {
            int(s["task_id"]): (int(s["total"]), int(s["done"]))
            for s in sub_counts
        }
        tasks: List[Task] = []
        for row in rows:
            p_key = _task_period_key(row["frequency"], row["weekdays"], ref_date)
            is_expired = (
                (row["id"], p_key) in exp_set
                if row["is_recurring"]
                else row["id"] in exp_task_ids
            )
            sub_total, sub_done = sub_map.get(int(row["id"]), (0, 0))
            tasks.append(
                self._row_to_task(
                    row,
                    (row["id"], p_key) in done_set,
                    is_expired,
                    sub_total,
                    sub_done,
                )
            )
        return tasks

    def apply_expired_penalties(
        self,
        user_id: int,
        now_dt: Optional[datetime] = None,
    ) -> tuple[int, int]:
        """Mark tasks with deadline_at <= now as expired, deduct penalties once per period, and advance recurring tasks."""
        now = now_dt or datetime.now()
        applied_count = 0

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tasks
                WHERE user_id = ? AND is_active = 1 AND deadline_at != ''
                """,
                (user_id,),
            ).fetchall()

            for row in rows:
                deadline = _parse_iso_datetime(row["deadline_at"])
                if deadline is None:
                    continue
                if now < deadline:
                    continue

                period_key = _task_period_key(row["frequency"], row["weekdays"], deadline.date())
                comp = conn.execute(
                    "SELECT id FROM task_completions WHERE task_id = ? AND period_key = ?",
                    (row["id"], period_key),
                ).fetchone()

                if comp is None:
                    exp = conn.execute(
                        "SELECT id FROM task_expirations WHERE task_id = ? AND period_key = ?",
                        (row["id"], period_key),
                    ).fetchone()
                    if exp is None:
                        deduct = (
                            max(0, int(row["expire_penalty_points"]))
                            if row["expire_penalty_enabled"]
                            else 0
                        )
                        conn.execute(
                            """
                            INSERT INTO task_expirations (
                                task_id, user_id, task_title_enc, task_icon, task_priority,
                                task_frequency, deadline_at, period_key, points_deducted, applied_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                row["id"],
                                user_id,
                                row["title_enc"],
                                row["icon"],
                                row["priority"],
                                row["frequency"],
                                row["deadline_at"],
                                period_key,
                                deduct,
                                now.isoformat(timespec="seconds"),
                            ),
                        )
                        if deduct > 0:
                            conn.execute(
                                "UPDATE users SET points_balance = MAX(0, points_balance - ?) WHERE id = ?",
                                (deduct, user_id),
                            )
                            applied_count += 1

                    if row["is_recurring"] and row["late_penalty_enabled"]:
                        conn.execute(
                            "UPDATE tasks SET late_penalty_pending = 1, streak_count = 0 WHERE id = ?",
                            (row["id"],),
                        )
                    else:
                        conn.execute(
                            "UPDATE tasks SET streak_count = 0 WHERE id = ?",
                            (row["id"],),
                        )

                if row["is_recurring"]:
                    next_dl = deadline
                    anchor_day = deadline.day
                    missed_intermediate = False
                    for _ in range(50_000):
                        if next_dl > now:
                            break
                        candidate = _advance_task_deadline(
                            next_dl,
                            row["frequency"],
                            weekdays=row["weekdays"],
                            anchor_day=anchor_day,
                        )
                        if candidate <= next_dl:
                            break
                        next_dl = candidate
                        if next_dl <= now and not missed_intermediate:
                            cand_key = _task_period_key(
                                row["frequency"], row["weekdays"], next_dl.date()
                            )
                            cand_comp = conn.execute(
                                "SELECT id FROM task_completions WHERE task_id = ? AND period_key = ?",
                                (row["id"], cand_key),
                            ).fetchone()
                            if cand_comp is None:
                                missed_intermediate = True
                    if missed_intermediate:
                        conn.execute(
                            "UPDATE tasks SET deadline_at = ?, scheduled_date = ?, streak_count = 0 WHERE id = ?",
                            (
                                next_dl.strftime("%Y-%m-%dT%H:%M"),
                                next_dl.date().isoformat(),
                                row["id"],
                            ),
                        )
                    else:
                        conn.execute(
                            "UPDATE tasks SET deadline_at = ?, scheduled_date = ? WHERE id = ?",
                            (
                                next_dl.strftime("%Y-%m-%dT%H:%M"),
                                next_dl.date().isoformat(),
                                row["id"],
                            ),
                        )

            bal_row = conn.execute(
                "SELECT points_balance FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            balance = int(bal_row["points_balance"]) if bal_row else 0
            return balance, applied_count

    def set_task_completed(
        self,
        user_id: int,
        task_id: int,
        completed: bool,
        ref_date: Optional[date] = None,
        now_dt: Optional[datetime] = None,
    ) -> int:
        """Toggle task completion for its current period and return updated user points_balance."""
        now = now_dt or datetime.now()
        ref_d = ref_date or now.date()

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND user_id = ? AND is_active = 1",
                (task_id, user_id),
            ).fetchone()
            if row is None:
                raise ValueError("Task not found.")

            period_key = _task_period_key(row["frequency"], row["weekdays"], ref_d)
            existing = conn.execute(
                "SELECT id, points_awarded FROM task_completions WHERE task_id = ? AND period_key = ?",
                (task_id, period_key),
            ).fetchone()

            if completed and existing is None:
                pending_sub = conn.execute(
                    "SELECT COUNT(*) FROM subtasks WHERE task_id = ? AND user_id = ? AND completed = 0",
                    (task_id, user_id),
                ).fetchone()[0]
                if int(pending_sub) > 0:
                    raise ValueError(
                        "Complete all subtasks before completing the main task."
                    )

                base_pts = int(row["points"])
                penalty = 0
                if row["late_penalty_enabled"]:
                    is_late = bool(row["late_penalty_pending"])
                    if not is_late and row["deadline_at"]:
                        deadline = _parse_iso_datetime(row["deadline_at"])
                        if deadline is not None:
                            is_late = now > deadline
                    if is_late:
                        penalty = min(base_pts, max(0, int(row["late_penalty_points"])))
                awarded = max(0, base_pts - penalty)

                # Update streak (24h/period continuity check)
                prev_streak = int(row["streak_count"]) if "streak_count" in row.keys() else 0
                last_comp = _parse_iso_datetime(
                    row["last_completed_at"] if "last_completed_at" in row.keys() else ""
                )
                if prev_streak <= 0 or last_comp is None:
                    new_streak = 1
                elif row["frequency"] == "daily" and (now - last_comp) > timedelta(hours=48):
                    new_streak = 1
                elif bool(row["late_penalty_pending"]):
                    new_streak = 1
                else:
                    new_streak = prev_streak + 1

                conn.execute(
                    "UPDATE tasks SET late_penalty_pending = 0, streak_count = ?, last_completed_at = ? WHERE id = ?",
                    (new_streak, now.isoformat(timespec="seconds"), task_id),
                )

                conn.execute(
                    """
                    INSERT INTO task_completions (
                        task_id, user_id, task_title_enc, task_icon, task_priority,
                        task_frequency, task_is_recurring, period_key, points_awarded, penalty_applied, completed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task_id,
                        user_id,
                        row["title_enc"],
                        row["icon"],
                        row["priority"],
                        row["frequency"],
                        int(bool(row["is_recurring"])),
                        period_key,
                        awarded,
                        penalty,
                        now.isoformat(timespec="seconds"),
                    ),
                )
                conn.execute(
                    "UPDATE users SET points_balance = points_balance + ? WHERE id = ?",
                    (awarded, user_id),
                )
            elif not completed and existing is not None:
                if row["is_recurring"]:
                    raise ValueError("Completed recurring tasks cannot be reopened.")
                pts = existing["points_awarded"]
                conn.execute(
                    "DELETE FROM task_completions WHERE id = ?",
                    (existing["id"],),
                )
                conn.execute(
                    "UPDATE users SET points_balance = MAX(0, points_balance - ?) WHERE id = ?",
                    (pts, user_id),
                )
                conn.execute(
                    "UPDATE tasks SET streak_count = MAX(0, streak_count - 1) WHERE id = ?",
                    (task_id,),
                )

            bal_row = conn.execute(
                "SELECT points_balance FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            return int(bal_row["points_balance"])

    def list_completed_tasks(
        self, user_id: int, limit: int = 100
    ) -> List[TaskCompletionRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM task_completions
                WHERE user_id = ?
                ORDER BY completed_at DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            TaskCompletionRecord(
                id=r["id"],
                task_id=r["task_id"],
                user_id=r["user_id"],
                task_title=self.cipher.decrypt(r["task_title_enc"]) if r["task_title_enc"] else f"Task #{r['task_id']}",
                task_icon=r["task_icon"] or "📝",
                task_priority=r["task_priority"] or "medium",
                task_frequency=r["task_frequency"] or "daily",
                is_recurring=bool(r["task_is_recurring"]),
                period_key=r["period_key"],
                points_awarded=r["points_awarded"],
                penalty_applied=r["penalty_applied"],
                completed_at=r["completed_at"],
            )
            for r in rows
        ]

    def list_expired_tasks(
        self, user_id: int, limit: int = 100
    ) -> List[TaskExpirationRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM task_expirations
                WHERE user_id = ?
                ORDER BY applied_at DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            TaskExpirationRecord(
                id=r["id"],
                task_id=r["task_id"],
                user_id=r["user_id"],
                task_title=(
                    self.cipher.decrypt(r["task_title_enc"])
                    if r["task_title_enc"]
                    else f"Task #{r['task_id']}"
                ),
                task_icon=r["task_icon"] or "📝",
                task_priority=r["task_priority"] or "medium",
                task_frequency=r["task_frequency"] or "daily",
                deadline_at=r["deadline_at"] or "",
                period_key=r["period_key"],
                points_deducted=r["points_deducted"],
                applied_at=r["applied_at"],
            )
            for r in rows
        ]

    def _row_to_task(
        self,
        row: sqlite3.Row,
        completed: bool,
        expired: bool = False,
        subtask_total: int = 0,
        subtask_done: int = 0,
    ) -> Task:
        keys = row.keys()
        return Task(
            id=row["id"],
            user_id=row["user_id"],
            title=self.cipher.decrypt(row["title_enc"]),
            description=self.cipher.decrypt(row["description_enc"]),
            frequency=row["frequency"],
            priority=row["priority"] or "medium",
            icon=row["icon"] or "📝",
            points=row["points"],
            scheduled_date=row["scheduled_date"],
            scheduled_time=row["scheduled_time"],
            late_penalty_enabled=bool(row["late_penalty_enabled"]),
            late_penalty_points=row["late_penalty_points"],
            expire_penalty_enabled=bool(row["expire_penalty_enabled"]),
            expire_penalty_points=row["expire_penalty_points"],
            deadline_at=row["deadline_at"] or "",
            is_recurring=bool(row["is_recurring"]),
            late_penalty_pending=bool(row["late_penalty_pending"]),
            completed_current_period=completed,
            expired_current_period=expired,
            created_at=row["created_at"],
            category=self.cipher.decrypt(row["category_enc"]) if row["category_enc"] else "",
            tags=_normalize_tags(self.cipher.decrypt(row["tags_enc"]) if row["tags_enc"] else ""),
            weekdays=_normalize_weekdays(row["weekdays"]),
            streak_count=int(row["streak_count"]) if "streak_count" in keys else 0,
            last_completed_at=row["last_completed_at"] if "last_completed_at" in keys else "",
            subtask_total=subtask_total,
            subtask_done=subtask_done,
        )

    # ------------------------------------------------------------------
    # Subtasks
    # ------------------------------------------------------------------

    def create_subtask(
        self,
        user_id: int,
        task_id: int,
        title: str,
        deadline_at: str = "",
    ) -> Subtask:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Subtask title cannot be empty.")
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            t_row = conn.execute(
                "SELECT id, title_enc, icon FROM tasks WHERE id = ? AND user_id = ? AND is_active = 1",
                (task_id, user_id),
            ).fetchone()
            if t_row is None:
                raise ValueError("Parent task not found.")
            cur = conn.execute(
                """
                INSERT INTO subtasks (task_id, user_id, title_enc, deadline_at, completed, completed_at, created_at)
                VALUES (?, ?, ?, ?, 0, '', ?)
                """,
                (task_id, user_id, self.cipher.encrypt(clean_title), deadline_at.strip(), now),
            )
            sub_id = int(cur.lastrowid)
        return Subtask(
            id=sub_id,
            task_id=task_id,
            user_id=user_id,
            title=clean_title,
            deadline_at=deadline_at.strip(),
            completed=False,
            completed_at="",
            created_at=now,
            task_title=self.cipher.decrypt(t_row["title_enc"]),
            task_icon=t_row["icon"] or "📝",
        )

    def replace_task_subtasks(
        self,
        user_id: int,
        task_id: int,
        items: Sequence[dict],
    ) -> None:
        """Replace subtasks for a task while preserving completion state for existing IDs."""
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            existing_rows = conn.execute(
                "SELECT id, completed, completed_at, created_at FROM subtasks WHERE task_id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchall()
            existing_map = {int(r["id"]): r for r in existing_rows}
            kept_ids: set[int] = set()
            for item in items:
                title = str(item.get("title", "")).strip()
                if not title:
                    continue
                dl = str(item.get("deadline_at", "")).strip()
                sub_id = item.get("id")
                if sub_id is not None and int(sub_id) in existing_map:
                    sid = int(sub_id)
                    kept_ids.add(sid)
                    conn.execute(
                        "UPDATE subtasks SET title_enc = ?, deadline_at = ? WHERE id = ? AND user_id = ?",
                        (self.cipher.encrypt(title), dl, sid, user_id),
                    )
                else:
                    comp = int(bool(item.get("completed", False)))
                    comp_at = now if comp else ""
                    cur = conn.execute(
                        """
                        INSERT INTO subtasks (task_id, user_id, title_enc, deadline_at, completed, completed_at, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (task_id, user_id, self.cipher.encrypt(title), dl, comp, comp_at, now),
                    )
                    kept_ids.add(int(cur.lastrowid))
            for sid in existing_map:
                if sid not in kept_ids:
                    conn.execute(
                        "DELETE FROM subtasks WHERE id = ? AND user_id = ?",
                        (sid, user_id),
                    )

    def set_subtask_completed(
        self, user_id: int, subtask_id: int, completed: bool
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds") if completed else ""
        with self._connect() as conn:
            conn.execute(
                "UPDATE subtasks SET completed = ?, completed_at = ? WHERE id = ? AND user_id = ?",
                (int(bool(completed)), now, subtask_id, user_id),
            )

    def delete_subtask(self, user_id: int, subtask_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM subtasks WHERE id = ? AND user_id = ?",
                (subtask_id, user_id),
            )

    def list_subtasks(
        self, user_id: int, task_id: Optional[int] = None
    ) -> List[Subtask]:
        with self._connect() as conn:
            if task_id is not None:
                rows = conn.execute(
                    """
                    SELECT s.*, t.title_enc AS parent_title_enc, t.icon AS parent_icon
                    FROM subtasks s
                    JOIN tasks t ON t.id = s.task_id
                    WHERE s.user_id = ? AND s.task_id = ? AND t.is_active = 1
                    ORDER BY s.completed ASC, s.deadline_at ASC, s.id ASC
                    """,
                    (user_id, task_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT s.*, t.title_enc AS parent_title_enc, t.icon AS parent_icon
                    FROM subtasks s
                    JOIN tasks t ON t.id = s.task_id
                    WHERE s.user_id = ? AND t.is_active = 1
                    ORDER BY s.completed ASC, s.deadline_at ASC, s.id ASC
                    """,
                    (user_id,),
                ).fetchall()
        return [
            Subtask(
                id=int(r["id"]),
                task_id=int(r["task_id"]),
                user_id=int(r["user_id"]),
                title=self.cipher.decrypt(r["title_enc"]),
                deadline_at=r["deadline_at"] or "",
                completed=bool(r["completed"]),
                completed_at=r["completed_at"] or "",
                created_at=r["created_at"],
                task_title=self.cipher.decrypt(r["parent_title_enc"]),
                task_icon=r["parent_icon"] or "📝",
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Portable Encrypted Backup & Restore
    # ------------------------------------------------------------------

    def export_user_backup(self, user_id: int, password: str) -> bytes:
        """Export all data for user_id as a password-encrypted portable backup."""
        user = self.get_user(user_id)
        if user is None:
            raise ValueError("User not found.")
        settings = self.get_settings(user_id)
        tasks = self.list_tasks(user_id)
        subtasks = self.list_subtasks(user_id)
        store_items = self.list_store_items(user_id)
        focus_sessions = self.list_focus_sessions(user_id, limit=5000)
        purchases = self.list_purchases(user_id, limit=5000)

        payload = {
            "version": 1,
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "points_balance": user.points_balance,
            "settings": {
                "language": settings.language,
                "theme": settings.theme,
                "notify_enabled": settings.notify_enabled,
                "notify_interval_minutes": settings.notify_interval_minutes,
            },
            "tasks": [
                {
                    "orig_id": t.id,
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
                    "tags": t.tags,
                    "weekdays": t.weekdays,
                    "streak_count": t.streak_count,
                    "last_completed_at": t.last_completed_at,
                }
                for t in tasks
            ],
            "subtasks": [
                {
                    "orig_task_id": s.task_id,
                    "title": s.title,
                    "deadline_at": s.deadline_at,
                    "completed": s.completed,
                }
                for s in subtasks
            ],
            "store_items": [
                {
                    "name": i.name,
                    "description": i.description,
                    "icon": i.icon,
                    "cost_points": i.cost_points,
                    "max_quantity": i.max_quantity,
                    "remaining_quantity": i.remaining_quantity,
                    "reset_interval_value": i.reset_interval_value,
                    "reset_interval_unit": i.reset_interval_unit,
                }
                for i in store_items
            ],
            "focus_sessions": [
                {
                    "task_title": f.task_title,
                    "duration_minutes": f.duration_minutes,
                    "points_awarded": f.points_awarded,
                    "completed_at": f.completed_at,
                }
                for f in focus_sessions
            ],
            "purchases": [
                {
                    "item_name": p.item_name,
                    "cost_points": p.cost_points,
                    "purchased_at": p.purchased_at,
                }
                for p in purchases
            ],
        }
        raw_json = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return encrypt_backup_bytes(raw_json, password)

    def import_user_backup(
        self, user_id: int, blob: bytes, password: str
    ) -> dict[str, int]:
        """Decrypt and restore tasks, subtasks, store items, and settings into user_id."""
        raw_json = decrypt_backup_bytes(blob, password)
        try:
            payload = json.loads(raw_json.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Corrupted backup payload.") from exc
        if not isinstance(payload, dict) or payload.get("version") != 1:
            raise ValueError("Unsupported backup version.")

        task_id_map: dict[int, int] = {}
        imported_tasks = 0
        imported_subtasks = 0
        imported_items = 0

        s_data = payload.get("settings") or {}
        if isinstance(s_data, dict):
            self.update_settings(
                user_id,
                language=s_data.get("language"),
                theme=s_data.get("theme"),
                notify_enabled=s_data.get("notify_enabled"),
                notify_interval_minutes=s_data.get("notify_interval_minutes"),
            )

        for t in payload.get("tasks", []):
            new_t = self.create_task(
                user_id=user_id,
                title=t.get("title", "Task"),
                frequency=t.get("frequency", "daily"),
                points=int(t.get("points", 10)),
                description=t.get("description", ""),
                scheduled_date=t.get("scheduled_date") or None,
                scheduled_time=t.get("scheduled_time", ""),
                priority=t.get("priority", "medium"),
                icon=t.get("icon", "📝"),
                late_penalty_enabled=bool(t.get("late_penalty_enabled", False)),
                late_penalty_points=int(t.get("late_penalty_points", 0)),
                expire_penalty_enabled=bool(t.get("expire_penalty_enabled", False)),
                expire_penalty_points=int(t.get("expire_penalty_points", 0)),
                deadline_at=t.get("deadline_at", ""),
                is_recurring=bool(t.get("is_recurring", False)),
                category=t.get("category", ""),
                tags=t.get("tags", []),
                weekdays=t.get("weekdays", []),
            )
            orig_id = t.get("orig_id")
            if orig_id is not None:
                task_id_map[int(orig_id)] = new_t.id
            streak_val = max(0, int(t.get("streak_count", 0)))
            last_comp = str(t.get("last_completed_at", ""))
            if streak_val > 0 or last_comp:
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE tasks SET streak_count = ?, last_completed_at = ? WHERE id = ?",
                        (streak_val, last_comp, new_t.id),
                    )
            imported_tasks += 1

        for sub in payload.get("subtasks", []):
            orig_tid = sub.get("orig_task_id")
            if orig_tid is None or int(orig_tid) not in task_id_map:
                continue
            created_sub = self.create_subtask(
                user_id=user_id,
                task_id=task_id_map[int(orig_tid)],
                title=sub.get("title", "Subtask"),
                deadline_at=sub.get("deadline_at", ""),
            )
            if sub.get("completed"):
                self.set_subtask_completed(user_id, created_sub.id, True)
            imported_subtasks += 1

        for item in payload.get("store_items", []):
            self.create_store_item(
                user_id=user_id,
                name=item.get("name", "Reward"),
                cost_points=int(item.get("cost_points", 10)),
                description=item.get("description", ""),
                icon=item.get("icon", "🎁"),
                max_quantity=int(item.get("max_quantity", 0)),
                reset_interval_value=int(item.get("reset_interval_value", 0)),
                reset_interval_unit=item.get("reset_interval_unit", "days"),
            )
            imported_items += 1

        bal = payload.get("points_balance")
        if isinstance(bal, int) and bal >= 0:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE users SET points_balance = MAX(points_balance, ?) WHERE id = ?",
                    (bal, user_id),
                )

        return {
            "tasks": imported_tasks,
            "subtasks": imported_subtasks,
            "store_items": imported_items,
        }

    def import_sync_completion(
        self,
        user_id: int,
        task_id: int,
        task_title: str,
        task_icon: str,
        task_priority: str,
        task_frequency: str,
        is_recurring: bool,
        period_key: str,
        points_awarded: int,
        penalty_applied: int,
        completed_at: str,
    ) -> bool:
        """Insert a synced task completion record, ignoring duplicates on (task_id, period_key)."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO task_completions (
                    task_id, user_id, task_title_enc, task_icon, task_priority,
                    task_frequency, task_is_recurring, period_key,
                    points_awarded, penalty_applied, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    user_id,
                    self.cipher.encrypt(task_title) if task_title else "",
                    task_icon or "📝",
                    task_priority or "medium",
                    task_frequency or "daily",
                    1 if is_recurring else 0,
                    period_key,
                    int(points_awarded),
                    int(penalty_applied),
                    completed_at,
                ),
            )
            return cur.rowcount > 0

    def import_sync_expiration(
        self,
        user_id: int,
        task_id: int,
        task_title: str,
        task_icon: str,
        task_priority: str,
        task_frequency: str,
        deadline_at: str,
        period_key: str,
        points_deducted: int,
        applied_at: str,
    ) -> bool:
        """Insert a synced task expiration record, ignoring duplicates on (task_id, period_key)."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO task_expirations (
                    task_id, user_id, task_title_enc, task_icon, task_priority,
                    task_frequency, deadline_at, period_key, points_deducted, applied_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    user_id,
                    self.cipher.encrypt(task_title) if task_title else "",
                    task_icon or "📝",
                    task_priority or "medium",
                    task_frequency or "daily",
                    deadline_at or "",
                    period_key,
                    int(points_deducted),
                    applied_at,
                ),
            )
            return cur.rowcount > 0

    def import_sync_focus_session(
        self,
        user_id: int,
        task_id: Optional[int],
        task_title: str,
        duration_minutes: int,
        points_awarded: int,
        completed_at: str,
    ) -> None:
        """Insert a synced Pomodoro focus session record."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO focus_sessions (
                    user_id, task_id, task_title_enc, duration_minutes, points_awarded, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    task_id,
                    self.cipher.encrypt(task_title) if task_title else "",
                    max(1, int(duration_minutes)),
                    max(0, int(points_awarded)),
                    completed_at,
                ),
            )

    def import_sync_purchase(
        self,
        user_id: int,
        item_id: Optional[int],
        item_name: str,
        cost_points: int,
        purchased_at: str,
    ) -> None:
        """Insert a synced store purchase record."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO store_purchases (
                    user_id, item_id, item_name_enc, cost_points, purchased_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    item_id,
                    self.cipher.encrypt(item_name),
                    int(cost_points),
                    purchased_at,
                ),
            )

    def update_task_sync_state(
        self,
        user_id: int,
        task_id: int,
        streak_count: int,
        last_completed_at: str,
        deadline_at: Optional[str] = None,
        late_penalty_pending: Optional[bool] = None,
    ) -> None:
        """Update streak, last completion timestamp, and optional rollover fields from cloud sync."""
        fields = ["streak_count = ?", "last_completed_at = ?"]
        params: list[object] = [max(0, int(streak_count)), str(last_completed_at or "")]
        if deadline_at is not None:
            fields.append("deadline_at = ?")
            params.append(str(deadline_at))
        if late_penalty_pending is not None:
            fields.append("late_penalty_pending = ?")
            params.append(1 if late_penalty_pending else 0)
        params.extend([task_id, user_id])
        with self._connect() as conn:
            conn.execute(
                f"UPDATE tasks SET {', '.join(fields)} WHERE id = ? AND user_id = ?",
                tuple(params),
            )

    # ------------------------------------------------------------------
    # Focus (Pomodoro) & Dashboard Stats
    # ------------------------------------------------------------------

    def record_focus_session(
        self,
        user_id: int,
        duration_minutes: int,
        task_id: Optional[int] = None,
        bonus_points: int = 0,
    ) -> tuple[FocusSession, int]:
        """Record a completed Pomodoro focus session and award bonus points."""
        mins = max(1, int(duration_minutes))
        pts = max(0, int(bonus_points))
        now = datetime.now().isoformat(timespec="seconds")
        task_title = ""
        resolved_task_id: Optional[int] = None

        with self._connect() as conn:
            if task_id is not None:
                t_row = conn.execute(
                    "SELECT id, title_enc FROM tasks WHERE id = ? AND user_id = ? AND is_active = 1",
                    (task_id, user_id),
                ).fetchone()
                if t_row is not None:
                    resolved_task_id = int(t_row["id"])
                    task_title = self.cipher.decrypt(t_row["title_enc"])

            cur = conn.execute(
                """
                INSERT INTO focus_sessions (
                    user_id, task_id, task_title_enc, duration_minutes, points_awarded, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    resolved_task_id,
                    self.cipher.encrypt(task_title) if task_title else "",
                    mins,
                    pts,
                    now,
                ),
            )
            session_id = int(cur.lastrowid)
            if pts > 0:
                conn.execute(
                    "UPDATE users SET points_balance = points_balance + ? WHERE id = ?",
                    (pts, user_id),
                )
            bal_row = conn.execute(
                "SELECT points_balance FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            new_balance = int(bal_row["points_balance"]) if bal_row else 0

        return (
            FocusSession(
                id=session_id,
                user_id=user_id,
                task_id=resolved_task_id,
                task_title=task_title,
                duration_minutes=mins,
                points_awarded=pts,
                completed_at=now,
            ),
            new_balance,
        )

    def list_focus_sessions(
        self, user_id: int, limit: int = 30
    ) -> List[FocusSession]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM focus_sessions
                WHERE user_id = ?
                ORDER BY completed_at DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            FocusSession(
                id=r["id"],
                user_id=r["user_id"],
                task_id=r["task_id"],
                task_title=self.cipher.decrypt(r["task_title_enc"]) if r["task_title_enc"] else "",
                duration_minutes=int(r["duration_minutes"]),
                points_awarded=int(r["points_awarded"]),
                completed_at=r["completed_at"],
            )
            for r in rows
        ]

    def get_dashboard_stats(self, user_id: int) -> DashboardStats:
        """Aggregate productivity, points, category, and focus statistics for a user."""
        tasks = self.list_tasks(user_id)
        completions = self.list_completed_tasks(user_id, limit=1000)
        expirations = self.list_expired_tasks(user_id, limit=1000)
        purchases = self.list_purchases(user_id, limit=1000)
        focus_sessions = self.list_focus_sessions(user_id, limit=1000)
        user = self.get_user(user_id)

        active_tasks = [
            t for t in tasks if not t.completed_current_period and not t.expired_current_period
        ]
        completed_count = len(completions)
        expired_count = len(expirations)
        denom = completed_count + expired_count
        completion_rate = (completed_count / denom * 100.0) if denom > 0 else 0.0

        points_earned = sum(c.points_awarded for c in completions) + sum(
            f.points_awarded for f in focus_sessions
        )
        points_penalized = sum(e.points_deducted for e in expirations) + sum(
            c.penalty_applied for c in completions
        )
        points_spent = sum(p.cost_points for p in purchases)

        by_frequency: Dict[str, Dict[str, int]] = {
            freq: {"active": 0, "completed": 0, "expired": 0}
            for freq in VALID_FREQUENCIES
        }
        for t in active_tasks:
            if t.frequency in by_frequency:
                by_frequency[t.frequency]["active"] += 1
        for c in completions:
            if c.task_frequency in by_frequency:
                by_frequency[c.task_frequency]["completed"] += 1
        for e in expirations:
            if e.task_frequency in by_frequency:
                by_frequency[e.task_frequency]["expired"] += 1

        by_category: Dict[str, int] = {}
        for t in active_tasks:
            cat_key = t.category.strip()
            by_category[cat_key] = by_category.get(cat_key, 0) + 1

        return DashboardStats(
            total_active_tasks=len(active_tasks),
            completed_count=completed_count,
            expired_count=expired_count,
            completion_rate=completion_rate,
            points_balance=user.points_balance if user else 0,
            points_earned=points_earned,
            points_penalized=points_penalized,
            points_spent=points_spent,
            focus_sessions_count=len(focus_sessions),
            focus_minutes_total=sum(f.duration_minutes for f in focus_sessions),
            by_frequency=by_frequency,
            by_category=by_category,
        )

    # ------------------------------------------------------------------
    # Custom Store
    # ------------------------------------------------------------------

    def create_store_item(
        self,
        user_id: int,
        name: str,
        cost_points: int,
        description: str = "",
        icon: str = "🎁",
        max_quantity: int = 0,
        reset_interval_value: int = 0,
        reset_interval_unit: str = "days",
        now_dt: Optional[datetime] = None,
    ) -> StoreItem:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Item name cannot be empty.")
        cost = max(1, int(cost_points))
        clean_icon = icon.strip() or "🎁"
        max_qty = max(0, int(max_quantity))
        res_val = max(0, int(reset_interval_value)) if max_qty > 0 else 0
        res_unit = reset_interval_unit if reset_interval_unit in VALID_RESET_UNITS else "days"
        now = now_dt or datetime.now()
        next_reset = (
            _advance_interval(now, res_val, res_unit).isoformat(timespec="seconds")
            if res_val > 0 and max_qty > 0
            else ""
        )

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO store_items (
                    user_id, name_enc, description_enc, icon, cost_points,
                    max_quantity, remaining_quantity, reset_interval_value,
                    reset_interval_unit, next_reset_at, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    user_id,
                    self.cipher.encrypt(clean_name),
                    self.cipher.encrypt(description.strip()),
                    clean_icon,
                    cost,
                    max_qty,
                    max_qty,
                    res_val,
                    res_unit,
                    next_reset,
                    now.isoformat(timespec="seconds"),
                ),
            )
            item_id = cur.lastrowid
        return self.get_store_item(user_id, item_id)  # type: ignore[return-value]

    def update_store_item(
        self,
        user_id: int,
        item_id: int,
        name: str,
        cost_points: int,
        description: str = "",
        icon: str = "🎁",
        max_quantity: int = 0,
        reset_interval_value: int = 0,
        reset_interval_unit: str = "days",
        now_dt: Optional[datetime] = None,
    ) -> Optional[StoreItem]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Item name cannot be empty.")
        cost = max(1, int(cost_points))
        clean_icon = icon.strip() or "🎁"
        max_qty = max(0, int(max_quantity))
        res_val = max(0, int(reset_interval_value)) if max_qty > 0 else 0
        res_unit = reset_interval_unit if reset_interval_unit in VALID_RESET_UNITS else "days"
        now = now_dt or datetime.now()
        next_reset = (
            _advance_interval(now, res_val, res_unit).isoformat(timespec="seconds")
            if res_val > 0 and max_qty > 0
            else ""
        )

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE store_items
                SET name_enc = ?, description_enc = ?, icon = ?, cost_points = ?,
                    max_quantity = ?, remaining_quantity = ?, reset_interval_value = ?,
                    reset_interval_unit = ?, next_reset_at = ?
                WHERE id = ? AND user_id = ? AND is_active = 1
                """,
                (
                    self.cipher.encrypt(clean_name),
                    self.cipher.encrypt(description.strip()),
                    clean_icon,
                    cost,
                    max_qty,
                    max_qty,
                    res_val,
                    res_unit,
                    next_reset,
                    item_id,
                    user_id,
                ),
            )
        return self.get_store_item(user_id, item_id)

    def delete_store_item(self, user_id: int, item_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM store_items WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            )

    def refresh_store_resets(
        self, user_id: int, now_dt: Optional[datetime] = None
    ) -> None:
        """Reset remaining_quantity for store items whose reset interval has elapsed."""
        now = now_dt or datetime.now()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM store_items
                WHERE user_id = ? AND is_active = 1
                  AND max_quantity > 0 AND reset_interval_value > 0 AND next_reset_at != ''
                """,
                (user_id,),
            ).fetchall()
            for row in rows:
                next_reset = _parse_iso_datetime(row["next_reset_at"])
                if next_reset is None:
                    continue
                if now >= next_reset:
                    anchor_day = next_reset.day
                    for _ in range(50_000):
                        if next_reset > now:
                            break
                        candidate = _advance_interval(
                            next_reset,
                            row["reset_interval_value"],
                            row["reset_interval_unit"],
                            anchor_day=anchor_day,
                        )
                        if candidate <= next_reset:
                            break
                        next_reset = candidate
                    conn.execute(
                        """
                        UPDATE store_items
                        SET remaining_quantity = max_quantity, next_reset_at = ?
                        WHERE id = ?
                        """,
                        (next_reset.isoformat(timespec="seconds"), row["id"]),
                    )

    def get_store_item(self, user_id: int, item_id: int) -> Optional[StoreItem]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM store_items WHERE id = ? AND user_id = ? AND is_active = 1",
                (item_id, user_id),
            ).fetchone()
        return self._row_to_store_item(row) if row else None

    def list_store_items(
        self, user_id: int, now_dt: Optional[datetime] = None
    ) -> List[StoreItem]:
        self.refresh_store_resets(user_id, now_dt=now_dt)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM store_items WHERE user_id = ? AND is_active = 1 ORDER BY cost_points ASC, id DESC",
                (user_id,),
            ).fetchall()
        return [self._row_to_store_item(r) for r in rows]

    def purchase_store_item(
        self, user_id: int, item_id: int, now_dt: Optional[datetime] = None
    ) -> int:
        """Redeem a store item and return the updated user points_balance."""
        self.refresh_store_resets(user_id, now_dt=now_dt)
        now = (now_dt or datetime.now()).isoformat(timespec="seconds")
        with self._connect() as conn:
            item_row = conn.execute(
                "SELECT * FROM store_items WHERE id = ? AND user_id = ? AND is_active = 1",
                (item_id, user_id),
            ).fetchone()
            if item_row is None:
                raise ValueError("Store item not found.")

            if item_row["max_quantity"] > 0 and item_row["remaining_quantity"] <= 0:
                raise ValueError("Item out of stock.")

            user_row = conn.execute(
                "SELECT points_balance FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if user_row is None:
                raise ValueError("User not found.")

            cost = int(item_row["cost_points"])
            balance = int(user_row["points_balance"])
            if balance < cost:
                raise ValueError("Insufficient points.")

            conn.execute(
                "UPDATE users SET points_balance = points_balance - ? WHERE id = ?",
                (cost, user_id),
            )
            if item_row["max_quantity"] > 0:
                conn.execute(
                    "UPDATE store_items SET remaining_quantity = MAX(0, remaining_quantity - 1) WHERE id = ?",
                    (item_id,),
                )
            conn.execute(
                """
                INSERT INTO store_purchases (user_id, item_id, item_name_enc, cost_points, purchased_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, item_id, item_row["name_enc"], cost, now),
            )
            new_bal = conn.execute(
                "SELECT points_balance FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            return int(new_bal["points_balance"])

    def list_purchases(self, user_id: int, limit: int = 30) -> List[StorePurchase]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM store_purchases
                WHERE user_id = ?
                ORDER BY purchased_at DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            StorePurchase(
                id=r["id"],
                user_id=r["user_id"],
                item_id=r["item_id"],
                item_name=self.cipher.decrypt(r["item_name_enc"]),
                cost_points=r["cost_points"],
                purchased_at=r["purchased_at"],
            )
            for r in rows
        ]

    def list_expired_tasks(
        self, user_id: int, limit: int = 100
    ) -> List[TaskExpirationRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM task_expirations
                WHERE user_id = ?
                ORDER BY applied_at DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            TaskExpirationRecord(
                id=r["id"],
                task_id=r["task_id"],
                user_id=r["user_id"],
                task_title=(
                    self.cipher.decrypt(r["task_title_enc"])
                    if r["task_title_enc"]
                    else f"Task #{r['task_id']}"
                ),
                task_icon=r["task_icon"] or "📝",
                task_priority=r["task_priority"] or "medium",
                task_frequency=r["task_frequency"] or "daily",
                deadline_at=r["deadline_at"] or "",
                period_key=r["period_key"],
                points_deducted=r["points_deducted"],
                applied_at=r["applied_at"],
            )
            for r in rows
        ]

    def _row_to_store_item(self, row: sqlite3.Row) -> StoreItem:
        return StoreItem(
            id=row["id"],
            user_id=row["user_id"],
            name=self.cipher.decrypt(row["name_enc"]),
            description=self.cipher.decrypt(row["description_enc"]),
            icon=row["icon"] or "🎁",
            cost_points=row["cost_points"],
            max_quantity=row["max_quantity"],
            remaining_quantity=row["remaining_quantity"],
            reset_interval_value=row["reset_interval_value"],
            reset_interval_unit=row["reset_interval_unit"] or "days",
            next_reset_at=row["next_reset_at"] or "",
            created_at=row["created_at"],
        )
