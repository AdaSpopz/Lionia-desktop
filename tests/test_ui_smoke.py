"""Offscreen UI smoke tests for Lionia."""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QPushButton, QTableView

from lionia.database import Database
from lionia.i18n import Translator, format_date_display, format_datetime_display
from lionia.notifications import NotificationManager
from lionia.ui.auth_dialog import AuthDialog
from lionia.ui.cursor_helper import install_disabled_cursor_filter
from lionia.ui.main_window import MainWindow
from lionia.ui.schedule_view import tasks_for_date
from lionia.ui.tasks_view import TaskEditorDialog


def test_ui_smoke(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    install_disabled_cursor_filter(app)
    db = Database(tmp_path / "ui_test.db")
    user = db.register_user("tester", "pass1234", display_name="Tester")
    db.create_task(user.id, "Daily task", "daily", 15, scheduled_date="2026-12-08", is_recurring=True)
    db.create_store_item(user.id, "Coffee", 10)

    tr = Translator("pt_BR")
    auth = AuthDialog(db, tr, theme_name="dark")
    assert not hasattr(auth, "reg_email_input")
    assert hasattr(auth, "remember_chk")
    auth._on_toggle_theme()
    assert auth.theme_name == "light"
    auth.close()

    notifier = NotificationManager(
        db=db,
        translator=tr,
        on_show_window=lambda: None,
        on_quit=lambda: None,
    )
    win = MainWindow(
        db=db,
        user=user,
        translator=tr,
        notifier=notifier,
        on_logout=lambda: None,
    )
    assert "Tema escuro" in win.quick_theme_btn.text()
    assert not hasattr(win.settings_view, "cloud_email_input")
    assert not hasattr(win.settings_view, "cloud_pass_input")
    assert "@tester" in win.settings_view.cloud_account_lbl.text()
    assert not win.store_view.hist_card.isVisibleTo(win.store_view)
    win.store_view.history_btn.click()
    assert win.store_view.hist_card.isVisibleTo(win.store_view)

    win._toggle_sidebar()
    assert win.sidebar.isHidden()
    win._toggle_sidebar()
    assert not win.sidebar.isHidden()

    win._on_settings_applied("en_US", "light", True, 30)
    assert tr.language == "en_US"
    assert win.theme_name == "light"
    assert win.schedule_view.calendar.theme_name == "light"
    assert "Light Theme" in win.quick_theme_btn.text()

    # Verify calendar day matching for daily/weekly/monthly/annual
    db.create_task(user.id, "Weekly", "weekly", 20, scheduled_date="2026-12-08", is_recurring=True)
    db.create_task(user.id, "Monthly", "monthly", 30, scheduled_date="2026-12-08", is_recurring=True)
    db.create_task(user.id, "Annual", "annual", 50, scheduled_date="2026-12-08", is_recurring=True)
    db.create_task(user.id, "One-off 08/12", "daily", 10, deadline_at="2026-12-08T10:00", is_recurring=False)
    all_tasks = db.list_tasks(user.id)
    # 7 days later (same weekday) -> Daily + Weekly (NOT one-off non-recurring task)
    titles_dec_15 = {t.title for t in tasks_for_date(all_tasks, QDate(2026, 12, 15))}
    assert len(titles_dec_15) >= 2
    assert "One-off 08/12" not in titles_dec_15
    assert any(t.title == "One-off 08/12" for t in tasks_for_date(all_tasks, QDate(2026, 12, 8)))
    # Next month day 8 -> Daily + Monthly
    titles_next_month = {t.title for t in tasks_for_date(all_tasks, QDate(2027, 1, 8))}
    assert "Monthly" in titles_next_month
    # Next year Dec 8 -> Annual
    titles_next_year = {t.title for t in tasks_for_date(all_tasks, QDate(2027, 12, 8))}
    assert "Annual" in titles_next_year

    # Verify dd/mm/yyyy hh:mm formatting
    assert format_date_display("2026-12-08") == "08/12/2026"
    assert format_datetime_display("2026-12-08T14:12:09") == "08/12/2026 14:12"

    # Verify disabled widget gets ForbiddenCursor and reverts when enabled
    probe_btn = QPushButton("Probe")
    probe_btn.setEnabled(False)
    app.processEvents()
    assert probe_btn.cursor().shape() == Qt.CursorShape.ForbiddenCursor
    probe_btn.setEnabled(True)
    app.processEvents()
    assert probe_btn.cursor().shape() == Qt.CursorShape.ArrowCursor

    # Verify calendar ignores mouse wheel scroll
    cal = win.schedule_view.calendar
    month_before = cal.monthShown()
    cal_view = cal.findChild(QTableView, "qt_calendar_calendarview")
    assert cal_view is not None
    wheel = QWheelEvent(
        QPointF(10, 10),
        QPointF(10, 10),
        QPointF(0, 0).toPoint(),
        QPointF(0, 120).toPoint(),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    app.sendEvent(cal_view.viewport(), wheel)
    app.sendEvent(cal, wheel)
    assert cal.monthShown() == month_before

    # Verify notifications exclude expired tasks
    db.create_task(
        user.id,
        "Expired Task",
        "daily",
        10,
        deadline_at="2020-01-01T00:00",
    )
    db.apply_expired_penalties(user.id)
    active_pending = [
        t
        for t in db.list_tasks(user.id)
        if not t.completed_current_period and not t.expired_current_period
    ]
    assert all(t.title != "Expired Task" for t in active_pending)

    # Verify Dashboard, Search/Tags/Categories, Focus Pomodoro, Weekdays, and Shortcuts Glossary
    db.create_task(
        user.id,
        "Estudar Python",
        "weekly",
        25,
        scheduled_date="2026-12-07",
        is_recurring=True,
        category="Estudos",
        tags="python, foco",
        weekdays=[1, 3, 5],
    )
    # 2026-12-09 is Wednesday (3) -> matches weekdays=[1,3,5]; 2026-12-10 is Thursday (4) -> does not
    all_tasks_2 = db.list_tasks(user.id)
    assert any(t.title == "Estudar Python" for t in tasks_for_date(all_tasks_2, QDate(2026, 12, 9)))
    assert all(t.title != "Estudar Python" for t in tasks_for_date(all_tasks_2, QDate(2026, 12, 10)))

    win.tasks_view.refresh()
    win.tasks_view.search_input.setText("python")
    assert len(win.tasks_view._active_cards) == 1
    win.tasks_view.search_input.setText("")

    win._switch_page(1)  # Dashboard
    assert win.dashboard_view.kpi_cards[0][2].text() != ""

    win._switch_page(2)  # Focus (Pomodoro)
    win.focus_view._finish_session(show_dialog=False)
    assert win.user.points_balance >= 5

    # Settings Shortcuts Glossary tab & registered shortcuts
    assert win.settings_view.tabs.count() == 2
    assert win.settings_view.shortcuts_table.rowCount() >= 12
    assert len(win.shortcuts) >= 12

    # Schedule historical completion status for selected past date
    from datetime import date as py_date
    daily_t = next(t for t in all_tasks_2 if t.title == "Daily task")
    db.set_task_completed(user.id, daily_t.id, True, ref_date=py_date(2026, 12, 9))
    win.schedule_view.calendar.setSelectedDate(QDate(2026, 12, 9))
    win.schedule_view._refresh_day_list()
    assert win.schedule_view.day_layout.count() >= 1

    # Verify restart notice banner visibility toggle
    assert win.restart_notice_btn.isHidden()
    win.show_restart_notice()
    assert not win.restart_notice_btn.isHidden()

    # Verify TaskEditorDialog uses selectable category combo (without tags) and has Subtasks tab
    dlg = TaskEditorDialog(tr)
    dlg.title_input.setText("Sample")
    assert dlg.category_combo.count() >= 5
    dlg.category_combo.setCurrentIndex(1)
    assert not hasattr(dlg, "tag_buttons")
    assert dlg.tabs.count() == 3
    dlg.sub_title_input.setText("Sub 1")
    dlg._add_subtask_item()
    vals = dlg.values()
    assert vals["category"] != ""
    assert "tags" not in vals
    assert len(vals["subtasks"]) == 1
    dlg.close()

    # Verify TasksView has 4 tabs (Active, Completed, Expired, Subtasks)
    assert win.tasks_view.main_tabs.count() == 4

    # Verify FocusView keeps custom duration & custom focus points across mode & tab switches
    win._switch_page(2)
    win.focus_view.duration_spin.setValue(42)
    win.focus_view.points_spin.setValue(35)
    win.focus_view._set_mode("short")
    win.focus_view._set_mode("focus")
    win._switch_page(0)
    win._switch_page(2)
    assert win.focus_view.duration_spin.value() == 42
    assert win.focus_view.points_spin.value() == 35
    assert db.get_settings(user.id).focus_minutes == 42
    assert db.get_settings(user.id).focus_points == 35

    # Stopping early (_complete_now) must NOT award points
    bal_before_stop = win.user.points_balance
    win.focus_view.toggle_start_pause()
    win.focus_view._complete_now()
    assert win.user.points_balance == bal_before_stop

    # Verify FocusView auto-cycle and compact mini-window
    win.focus_view.auto_cycle_chk.setChecked(True)
    win.focus_view.sound_chk.setChecked(False)
    win.focus_view._finish_session(show_dialog=False)
    assert win.focus_view._mode == "short"
    assert win.focus_view._running is True
    win.focus_view.open_mini_window()
    assert win.focus_view._mini_window is not None
    win.focus_view.close_mini_window()

    # Verify SettingsView has startup checkbox and backup buttons
    assert hasattr(win.settings_view, "startup_chk")
    assert hasattr(win.settings_view, "export_btn")
    assert hasattr(win.settings_view, "import_btn")

    win.force_quit()
    notifier.tray.hide()
    assert app is not None
