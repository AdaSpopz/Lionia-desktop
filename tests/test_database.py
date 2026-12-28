"""Tests for encrypted SQLite database operations and multi-user isolation."""

import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

from lionia.database import Database, get_period_key


def test_period_keys() -> None:
    d = date(2026, 12, 8)
    assert get_period_key("daily", d) == "2026-12-08"
    assert get_period_key("weekly", d) == "2026-W50"
    assert get_period_key("monthly", d) == "2026-12"
    assert get_period_key("annual", d) == "2026"


def test_user_registration_auth_and_encryption(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    user = db.register_user(
        "gustavo",
        "SenhaForte99",
        display_name="Gustavo Silva",
        email="gustavo@example.com",
    )
    assert user.username == "gustavo"
    assert user.display_name == "Gustavo Silva"
    assert user.points_balance == 0

    assert db.authenticate_user("gustavo", "SenhaForte99") is not None
    assert db.authenticate_user("gustavo", "errada") is None

    with pytest.raises(ValueError):
        db.register_user("GUSTAVO", "OutraSenha")

    # Verify sensitive fields are encrypted in raw SQLite
    conn = sqlite3.connect(tmp_path / "test.db")
    row = conn.execute(
        "SELECT username_enc, display_name_enc, email_enc, password_hash FROM users"
    ).fetchone()
    conn.close()
    assert row[0].startswith("enc1$")
    assert "gustavo" not in row[0]
    assert "Gustavo Silva" not in row[1]
    assert "gustavo@example.com" not in row[2]
    assert row[3].startswith("pbkdf2_sha256$")


def test_tasks_points_store_and_isolation(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u1 = db.register_user("alice", "pass1234")
    u2 = db.register_user("bruno", "pass1234")

    t1 = db.create_task(
        u1.id,
        "Estudar Python",
        "daily",
        points=25,
        description="1 hora de estudo",
        scheduled_date="2026-12-08",
        scheduled_time="09:00",
    )
    db.create_task(u2.id, "Correr 5km", "weekly", points=50)

    # Multi-user isolation
    u1_tasks = db.list_tasks(u1.id)
    u2_tasks = db.list_tasks(u2.id)
    assert len(u1_tasks) == 1
    assert u1_tasks[0].title == "Estudar Python"
    assert len(u2_tasks) == 1
    assert u2_tasks[0].title == "Correr 5km"

    # Completing task awards points; unchecking deducts
    bal = db.set_task_completed(u1.id, t1.id, True)
    assert bal == 25
    bal = db.set_task_completed(u1.id, t1.id, False)
    assert bal == 0
    bal = db.set_task_completed(u1.id, t1.id, True)
    assert bal == 25

    # Store creation & redemption
    item = db.create_store_item(u1.id, "Assistir 1 episódio", 20, "Descanso merecido")
    expensive = db.create_store_item(u1.id, "Comprar jogo", 100)

    with pytest.raises(ValueError):
        db.purchase_store_item(u1.id, expensive.id)

    new_bal = db.purchase_store_item(u1.id, item.id)
    assert new_bal == 5
    purchases = db.list_purchases(u1.id)
    assert len(purchases) == 1
    assert purchases[0].item_name == "Assistir 1 episódio"
    assert purchases[0].cost_points == 20


def test_settings_update(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("maria", "pass1234")
    s = db.update_settings(
        u.id,
        language="en_US",
        theme="light",
        notify_enabled=False,
        notify_interval_minutes=30,
    )
    assert s.language == "en_US"
    assert s.theme == "light"
    assert s.notify_enabled is False
    assert s.notify_interval_minutes == 30


def test_priorities_icons_penalties_and_completed_history(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("carlos", "pass1234")

    # Give user initial points via a normal high-priority task
    t_seed = db.create_task(
        u.id, "Seed", "daily", points=50, priority="high", icon="🎯"
    )
    assert t_seed.priority == "high"
    assert t_seed.icon == "🎯"
    bal = db.set_task_completed(
        u.id, t_seed.id, True, now_dt=datetime(2026, 12, 8, 11, 0)
    )
    assert bal == 50

    # Late completion penalty task
    t_late = db.create_task(
        u.id,
        "Relatório",
        "weekly",
        points=30,
        priority="medium",
        icon="💼",
        late_penalty_enabled=True,
        late_penalty_points=12,
        deadline_at="2026-12-08T10:00",
    )
    bal = db.set_task_completed(
        u.id, t_late.id, True, now_dt=datetime(2026, 12, 8, 12, 0)
    )
    assert bal == 50 + (30 - 12)

    history = db.list_completed_tasks(u.id)
    assert len(history) == 2
    assert history[0].task_title == "Relatório"
    assert history[0].task_icon == "💼"
    assert history[0].task_priority == "medium"
    assert history[0].points_awarded == 18
    assert history[0].penalty_applied == 12

    # Expiration balance deduction task (only charged once per period)
    db.create_task(
        u.id,
        "Prazo crítico",
        "daily",
        points=20,
        priority="low",
        icon="⏰",
        expire_penalty_enabled=True,
        expire_penalty_points=15,
        deadline_at="2026-12-08T09:00",
    )
    new_bal, count = db.apply_expired_penalties(
        u.id, now_dt=datetime(2026, 12, 8, 14, 0)
    )
    assert count == 1
    assert new_bal == 68 - 15

    # Second call in same period must not double-deduct
    new_bal2, count2 = db.apply_expired_penalties(
        u.id, now_dt=datetime(2026, 12, 8, 15, 0)
    )
    assert count2 == 0
    assert new_bal2 == 53


def test_recurring_tasks_rollover_and_penalties(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("ana", "pass1234")

    # Seed 100 points
    seed = db.create_task(u.id, "Seed", "daily", points=100)
    db.set_task_completed(u.id, seed.id, True, now_dt=datetime(2026, 12, 8, 10, 0))

    # 1. Daily recurring task with 15:00 deadline + expire penalty
    t_daily = db.create_task(
        u.id,
        "Remédio",
        "daily",
        points=20,
        scheduled_date="2026-12-08",
        expire_penalty_enabled=True,
        expire_penalty_points=10,
        deadline_at="2026-12-08T15:00",
        is_recurring=True,
    )
    # 2. Daily recurring task with 15:00 deadline + late completion penalty
    t_late_rec = db.create_task(
        u.id,
        "Check-in",
        "daily",
        points=30,
        scheduled_date="2026-12-08",
        late_penalty_enabled=True,
        late_penalty_points=12,
        deadline_at="2026-12-08T15:00",
        is_recurring=True,
    )
    # 3. Weekly, Monthly (Jan 31 -> Feb 28), Annual recurring tasks
    t_weekly = db.create_task(
        u.id,
        "Semanal",
        "weekly",
        points=25,
        scheduled_date="2026-12-08",
        deadline_at="2026-12-08T15:00",
        is_recurring=True,
    )
    t_monthly = db.create_task(
        u.id,
        "Mensal",
        "monthly",
        points=40,
        scheduled_date="2026-01-31",
        deadline_at="2026-01-31T15:00",
        is_recurring=True,
    )
    t_annual = db.create_task(
        u.id,
        "Anual",
        "annual",
        points=100,
        scheduled_date="2026-12-08",
        deadline_at="2026-12-08T15:00",
        is_recurring=True,
    )
    # 4. Non-recurring task should NOT advance its deadline
    t_non_rec = db.create_task(
        u.id,
        "Única",
        "daily",
        points=15,
        scheduled_date="2026-12-08",
        deadline_at="2026-12-08T15:00",
        is_recurring=False,
    )

    # Simulate 2026-12-08 15:05 (5 minutes past 15:00)
    now_after = datetime(2026, 12, 8, 15, 5)
    bal, applied = db.apply_expired_penalties(u.id, now_dt=now_after)
    assert applied == 1
    assert bal == 90  # 100 - 10 from t_daily expiration

    # Deadlines rolled forward cleanly
    assert db.get_task(u.id, t_daily.id).deadline_at == "2026-12-09T15:00"
    assert db.get_task(u.id, t_daily.id).scheduled_date == "2026-12-09"
    assert db.get_task(u.id, t_weekly.id).deadline_at == "2026-12-15T15:00"
    assert db.get_task(u.id, t_monthly.id).deadline_at == "2026-12-31T15:00"
    assert db.get_task(u.id, t_annual.id).deadline_at == "2027-12-08T15:00"
    assert db.get_task(u.id, t_non_rec.id).deadline_at == "2026-12-08T15:00"

    # Completing t_late_rec at 15:10 still applies the missed late penalty (-12 pts)
    t_late_refreshed = db.get_task(u.id, t_late_rec.id)
    assert t_late_refreshed.late_penalty_pending is True
    bal_after_comp = db.set_task_completed(
        u.id, t_late_rec.id, True, now_dt=datetime(2026, 12, 8, 15, 10)
    )
    assert bal_after_comp == 90 + (30 - 12)
    assert db.get_task(u.id, t_late_rec.id).late_penalty_pending is False

    # Completing t_daily BEFORE its new 2026-12-09 15:00 deadline must NOT deduct penalty at 15:05
    db.set_task_completed(
        u.id, t_daily.id, True, now_dt=datetime(2026, 12, 9, 14, 0)
    )
    bal_next_day, applied_next = db.apply_expired_penalties(
        u.id, now_dt=datetime(2026, 12, 9, 15, 5)
    )
    assert applied_next == 0
    assert bal_next_day == 108 + 20
    assert db.get_task(u.id, t_daily.id).deadline_at == "2026-12-10T15:00"

    # Completed recurring task cannot be reopened
    with pytest.raises(ValueError):
        db.set_task_completed(
            u.id, t_daily.id, False, now_dt=datetime(2026, 12, 9, 14, 10)
        )
    comp_records = db.list_completed_tasks(u.id)
    assert any(r.task_id == t_daily.id and r.is_recurring for r in comp_records)


def test_deduct_points_only(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("lucas", "pass1234")
    t = db.create_task(u.id, "Task", "daily", points=50)
    assert db.set_task_completed(u.id, t.id, True) == 50

    assert db.deduct_points(u.id, 15) == 35
    assert db.deduct_points(u.id, 100) == 0  # clamped at 0

    with pytest.raises(ValueError):
        db.deduct_points(u.id, -10)
    with pytest.raises(ValueError):
        db.deduct_points(u.id, 0)


def test_store_icons_quantities_and_timed_reset(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("rafael", "pass1234")
    seed = db.create_task(u.id, "Seed", "daily", points=500)
    db.set_task_completed(u.id, seed.id, True)

    t0 = datetime(2026, 12, 8, 10, 0, 0)
    item = db.create_store_item(
        u.id,
        "Pizza",
        cost_points=50,
        description="Noite de pizza",
        icon="🍕",
        max_quantity=2,
        reset_interval_value=3,
        reset_interval_unit="days",
        now_dt=t0,
    )
    assert item.icon == "🍕"
    assert item.max_quantity == 2
    assert item.remaining_quantity == 2
    assert item.next_reset_at == "2026-12-11T10:00:00"

    # Redeem 2 times
    bal = db.purchase_store_item(u.id, item.id, now_dt=datetime(2026, 12, 8, 12, 0, 0))
    assert bal == 450
    bal = db.purchase_store_item(u.id, item.id, now_dt=datetime(2026, 12, 9, 12, 0, 0))
    assert bal == 400
    assert db.get_store_item(u.id, item.id).remaining_quantity == 0

    # 3rd redemption before reset fails
    with pytest.raises(ValueError):
        db.purchase_store_item(u.id, item.id, now_dt=datetime(2026, 12, 10, 12, 0, 0))

    # After 3 days (2026-12-11 10:05), quantity resets back to 2 and next_reset_at advances
    items = db.list_store_items(u.id, now_dt=datetime(2026, 12, 11, 10, 5, 0))
    assert items[0].remaining_quantity == 2
    assert items[0].next_reset_at == "2026-12-14T10:00:00"

    # Redeem again after reset succeeds
    bal = db.purchase_store_item(u.id, item.id, now_dt=datetime(2026, 12, 11, 11, 0, 0))
    assert bal == 350


def test_remembered_login_session(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("fernanda", "pass1234")
    assert db.get_remembered_user() is None

    db.set_remembered_user(u.id)
    remembered = db.get_remembered_user()
    assert remembered is not None
    assert remembered.id == u.id

    db.set_remembered_user(None)
    assert db.get_remembered_user() is None


def test_exact_deadline_expiration_and_expired_tab(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("pedro", "pass1234")

    # Non-recurring task with exact deadline 16:19 and no points penalty
    t = db.create_task(
        u.id,
        "Reunião",
        "daily",
        points=25,
        priority="high",
        icon="⏰",
        deadline_at="2026-12-08T16:19",
    )

    # 1 minute before deadline -> not expired
    db.apply_expired_penalties(u.id, now_dt=datetime(2026, 12, 8, 16, 18))
    assert db.get_task(u.id, t.id).expired_current_period is False
    assert len(db.list_expired_tasks(u.id)) == 0

    # At exact deadline 16:19 -> immediately expires and moves to Expiradas
    db.apply_expired_penalties(u.id, now_dt=datetime(2026, 12, 8, 16, 19))
    assert db.get_task(u.id, t.id).expired_current_period is True
    exp_list = db.list_expired_tasks(u.id)
    assert len(exp_list) == 1
    assert exp_list[0].task_title == "Reunião"
    assert exp_list[0].deadline_at == "2026-12-08T16:19"
    assert exp_list[0].points_deducted == 0


def test_categories_tags_weekdays_focus_and_dashboard(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u = db.register_user("nina", "pass1234")

    # Task with category, tags, and specific weekdays (Mon=1, Wed=3, Fri=5)
    t_gym = db.create_task(
        u.id,
        "Academia",
        "weekly",
        points=30,
        deadline_at="2026-12-07T18:00",  # 2026-12-07 is Monday (weekday=1)
        is_recurring=True,
        category="Saúde",
        tags="treino, foco, treino",
        weekdays=[1, 3, 5],
    )
    assert t_gym.category == "Saúde"
    assert t_gym.tags == ["treino", "foco"]
    assert t_gym.weekdays == [1, 3, 5]

    # Expire Monday -> recurring weekly with weekdays advances to Wednesday (2026-12-09)
    db.apply_expired_penalties(u.id, now_dt=datetime(2026, 12, 7, 18, 5))
    t_refreshed = db.get_task(u.id, t_gym.id)
    assert t_refreshed is not None
    assert t_refreshed.deadline_at == "2026-12-09T18:00"

    # Complete on Wednesday
    bal = db.set_task_completed(
        u.id,
        t_gym.id,
        True,
        ref_date=date(2026, 12, 9),
        now_dt=datetime(2026, 12, 9, 17, 0),
    )
    assert bal == 30

    # Record a Pomodoro focus session
    session, new_bal = db.record_focus_session(
        u.id, duration_minutes=25, task_id=t_gym.id, bonus_points=5
    )
    assert session.task_title == "Academia"
    assert session.duration_minutes == 25
    assert new_bal == 35
    assert len(db.list_focus_sessions(u.id)) == 1

    # Dashboard stats aggregation
    stats = db.get_dashboard_stats(u.id)
    assert stats.points_balance == 35
    assert stats.points_earned == 35
    assert stats.completed_count == 1
    assert stats.expired_count == 1
    assert stats.focus_sessions_count == 1
    assert stats.focus_minutes_total == 25
    assert stats.by_frequency["weekly"]["completed"] == 1
    assert stats.by_category.get("Saúde") == 1


def test_streaks_subtasks_and_encrypted_backup(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    u1 = db.register_user("owner", "pass1234")
    t = db.create_task(
        u1.id,
        "Ler 20 páginas",
        "daily",
        points=20,
        deadline_at="2026-12-08T22:00",
        is_recurring=True,
    )
    # Consecutive daily completions increment streak
    db.set_task_completed(
        u1.id, t.id, True, ref_date=date(2026, 12, 8), now_dt=datetime(2026, 12, 8, 20, 0)
    )
    assert db.get_task(u1.id, t.id).streak_count == 1
    db.set_task_completed(
        u1.id, t.id, True, ref_date=date(2026, 12, 9), now_dt=datetime(2026, 12, 9, 20, 0)
    )
    assert db.get_task(u1.id, t.id).streak_count == 2

    # Expiration resets streak to 0
    db.apply_expired_penalties(u1.id, now_dt=datetime(2026, 12, 11, 10, 0))
    assert db.get_task(u1.id, t.id).streak_count == 0

    # Subtasks with deadlines (mandatory before completing parent task)
    sub = db.create_subtask(u1.id, t.id, "Capítulo 1", deadline_at="2026-12-11T18:00")
    with pytest.raises(ValueError):
        db.set_task_completed(
            u1.id, t.id, True, ref_date=date(2026, 12, 11), now_dt=datetime(2026, 12, 11, 12, 0)
        )
    db.set_subtask_completed(u1.id, sub.id, True)
    db.set_task_completed(
        u1.id, t.id, True, ref_date=date(2026, 12, 11), now_dt=datetime(2026, 12, 11, 12, 5)
    )
    t_refreshed = db.get_task(u1.id, t.id, ref_date=date(2026, 12, 11))
    assert t_refreshed.subtask_total == 1
    assert t_refreshed.subtask_done == 1
    assert t_refreshed.completed_current_period is True

    db.create_store_item(u1.id, "Café", 15)

    # Encrypted portable backup & restore
    blob = db.export_user_backup(u1.id, "BackupPass123")
    with pytest.raises(ValueError):
        db.import_user_backup(u1.id, blob, "WrongPass")

    u2 = db.register_user("restored", "pass1234")
    counts = db.import_user_backup(u2.id, blob, "BackupPass123")
    assert counts["tasks"] == 1
    assert counts["subtasks"] == 1
    assert counts["store_items"] == 1
    assert len(db.list_subtasks(u2.id)) == 1
