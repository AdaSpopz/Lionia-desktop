"""Pomodoro Focus Timer view for Lionia."""

from __future__ import annotations

import sys
from typing import Callable, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from lionia.database import Database
from lionia.i18n import Translator, format_datetime_display


def _play_soft_alarm() -> None:
    """Play a subtle non-blocking system notification sound."""
    try:
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(
                "SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC
            )
        else:
            QApplication.beep()
    except Exception:
        pass


class FocusMiniWindow(QWidget):
    """Compact always-on-top Pomodoro floating window."""

    def __init__(
        self,
        on_toggle: Callable[[], None],
        on_expand: Callable[[], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setFixedSize(260, 140)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        self.mode_lbl = QLabel("Foco")
        self.mode_lbl.setObjectName("BlueTag")
        self.expand_btn = QPushButton("🗖")
        self.expand_btn.setFixedSize(28, 26)
        self.expand_btn.clicked.connect(on_expand)
        top_row.addWidget(self.mode_lbl)
        top_row.addStretch()
        top_row.addWidget(self.expand_btn)
        layout.addLayout(top_row)

        self.clock_lbl = QLabel("25:00")
        self.clock_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock_lbl.setStyleSheet("font-size: 28px; font-weight: 800;")
        layout.addWidget(self.clock_lbl)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)

        self.toggle_btn = QPushButton("▶")
        self.toggle_btn.setObjectName("GoldButton")
        self.toggle_btn.clicked.connect(on_toggle)
        layout.addWidget(self.toggle_btn)


class FocusView(QWidget):
    """Integrated Pomodoro focus timer with task linking and bonus points."""

    MODE_MINUTES = {
        "focus": 25,
        "short": 5,
        "long": 15,
    }

    def __init__(
        self,
        db: Database,
        translator: Translator,
        user_id: int,
        on_points_changed: Callable[[int], None],
        on_session_completed: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.user_id = user_id
        self.on_points_changed = on_points_changed
        self.on_session_completed = on_session_completed

        s = self.db.get_settings(self.user_id)
        self._mode_minutes = {
            "focus": s.focus_minutes,
            "short": s.short_break_minutes,
            "long": s.long_break_minutes,
        }
        self._initial_focus_points = s.focus_points
        self._mode = "focus"
        self._total_seconds = self._mode_minutes["focus"] * 60
        self._remaining_seconds = self._total_seconds
        self._running = False
        self._focus_cycle_count = 0
        self._mini_window: Optional[FocusMiniWindow] = None

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_tick)

        self._build_ui()
        self.retranslate()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        self.header_lbl = QLabel()
        self.header_lbl.setObjectName("PageTitle")
        self.subtitle_lbl = QLabel()
        self.subtitle_lbl.setObjectName("Muted")
        root.addWidget(self.header_lbl)
        root.addWidget(self.subtitle_lbl)

        # Timer Card
        timer_card = QFrame()
        timer_card.setObjectName("GoldCard")
        tl = QVBoxLayout(timer_card)
        tl.setContentsMargins(20, 18, 20, 18)
        tl.setSpacing(14)

        # Mode buttons
        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self.mode_buttons: dict[str, QPushButton] = {}
        for mode in ("focus", "short", "long"):
            btn = QPushButton()
            btn.setObjectName("FilterButton")
            btn.clicked.connect(lambda _=False, m=mode: self._set_mode(m))
            self.mode_buttons[mode] = btn
            mode_row.addWidget(btn)
        mode_row.addStretch()

        self.duration_lbl = QLabel()
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(1, 180)
        self.duration_spin.setSingleStep(5)
        self.duration_spin.setKeyboardTracking(True)
        self.duration_spin.setValue(self._mode_minutes["focus"])
        self.duration_spin.valueChanged.connect(self._on_duration_changed)

        self.points_lbl = QLabel()
        self.points_spin = QSpinBox()
        self.points_spin.setRange(0, 100000)
        self.points_spin.setSingleStep(5)
        self.points_spin.setKeyboardTracking(True)
        self.points_spin.setValue(self._initial_focus_points)
        self.points_spin.valueChanged.connect(self._on_points_changed)

        mode_row.addWidget(self.duration_lbl)
        mode_row.addWidget(self.duration_spin)
        mode_row.addWidget(self.points_lbl)
        mode_row.addWidget(self.points_spin)
        tl.addLayout(mode_row)

        # Countdown display
        self.clock_lbl = QLabel("25:00")
        self.clock_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock_lbl.setStyleSheet("font-size: 52px; font-weight: 800; letter-spacing: 2px;")
        tl.addWidget(self.clock_lbl)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        tl.addWidget(self.progress)

        # Task link selector
        link_row = QHBoxLayout()
        self.task_lbl = QLabel()
        self.task_combo = QComboBox()
        link_row.addWidget(self.task_lbl)
        link_row.addWidget(self.task_combo, 1)
        tl.addLayout(link_row)

        # Options: Auto-cycle + Soft sound + Compact Mini-window
        opts_row = QHBoxLayout()
        opts_row.setSpacing(12)
        self.auto_cycle_chk = QCheckBox()
        self.sound_chk = QCheckBox()
        self.sound_chk.setChecked(True)
        self.mini_btn = QPushButton()
        self.mini_btn.clicked.connect(self.open_mini_window)
        opts_row.addWidget(self.auto_cycle_chk)
        opts_row.addWidget(self.sound_chk)
        opts_row.addStretch()
        opts_row.addWidget(self.mini_btn)
        tl.addLayout(opts_row)

        # Controls
        ctrl_row = QHBoxLayout()
        ctrl_row.addStretch()
        self.start_pause_btn = QPushButton()
        self.start_pause_btn.setObjectName("GoldButton")
        self.start_pause_btn.clicked.connect(self.toggle_start_pause)

        self.reset_btn = QPushButton()
        self.reset_btn.clicked.connect(self.reset_timer)

        self.complete_btn = QPushButton()
        self.complete_btn.setObjectName("DangerButton")
        self.complete_btn.clicked.connect(self._complete_now)

        ctrl_row.addWidget(self.start_pause_btn)
        ctrl_row.addWidget(self.reset_btn)
        ctrl_row.addWidget(self.complete_btn)
        ctrl_row.addStretch()
        tl.addLayout(ctrl_row)

        root.addWidget(timer_card)

        # Recent Sessions History
        hist_card = QFrame()
        hist_card.setObjectName("Card")
        hl = QVBoxLayout(hist_card)
        hl.setContentsMargins(16, 14, 16, 14)
        hl.setSpacing(8)
        self.hist_title_lbl = QLabel()
        self.hist_title_lbl.setObjectName("SectionTitle")
        hl.addWidget(self.hist_title_lbl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.hist_container = QWidget()
        self.hist_layout = QVBoxLayout(self.hist_container)
        self.hist_layout.setContentsMargins(0, 0, 6, 0)
        self.hist_layout.setSpacing(6)
        scroll.setWidget(self.hist_container)
        hl.addWidget(scroll, 1)

        root.addWidget(hist_card, 1)
        self._update_mode_styles()

    def _set_mode(self, mode: str) -> None:
        self._timer.stop()
        self._running = False
        self._mode = mode
        mins = self._mode_minutes[mode]
        self.duration_spin.blockSignals(True)
        self.duration_spin.setValue(mins)
        self.duration_spin.blockSignals(False)
        self._total_seconds = mins * 60
        self._remaining_seconds = self._total_seconds
        self._update_mode_styles()
        self._update_clock_display()
        self._update_controls()

    def _on_duration_changed(self, mins: int) -> None:
        if self._running:
            return
        clean_mins = max(1, int(mins))
        self._mode_minutes[self._mode] = clean_mins
        if self._mode == "focus":
            self.db.update_settings(self.user_id, focus_minutes=clean_mins)
        elif self._mode == "short":
            self.db.update_settings(self.user_id, short_break_minutes=clean_mins)
        elif self._mode == "long":
            self.db.update_settings(self.user_id, long_break_minutes=clean_mins)
        self._total_seconds = clean_mins * 60
        self._remaining_seconds = self._total_seconds
        self._update_clock_display()

    def _on_points_changed(self, pts: int) -> None:
        self.db.update_settings(self.user_id, focus_points=max(0, int(pts)))

    def _update_mode_styles(self) -> None:
        for m, btn in self.mode_buttons.items():
            btn.setProperty("active", m == self._mode)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _format_clock_text(self, total_seconds: int) -> str:
        mins = total_seconds // 60
        secs = total_seconds % 60
        if secs == 0:
            unit = self.tr.tr("focus_unit_singular" if mins == 1 else "focus_unit_plural")
            return f"{mins} {unit}"
        return f"{mins}m {secs:02d}s"

    def _update_clock_display(self) -> None:
        text = self._format_clock_text(self._remaining_seconds)
        self.clock_lbl.setText(text)
        if self._total_seconds > 0:
            elapsed = self._total_seconds - self._remaining_seconds
            pct = int((elapsed / self._total_seconds) * 100)
            self.progress.setValue(pct)
        else:
            pct = 0
            self.progress.setValue(0)
        if self._mini_window is not None:
            self._mini_window.clock_lbl.setText(text)
            self._mini_window.progress.setValue(pct)

    def _update_controls(self) -> None:
        if self._running:
            label = self.tr.tr("focus_pause_btn")
        elif self._remaining_seconds < self._total_seconds:
            label = self.tr.tr("focus_resume_btn")
        else:
            label = self.tr.tr("focus_start_btn")
        self.start_pause_btn.setText(label)
        self.duration_spin.setEnabled(not self._running)
        self.points_spin.setEnabled(not self._running and self._mode == "focus")
        self.complete_btn.setEnabled(self._running or self._remaining_seconds < self._total_seconds)
        if self._mini_window is not None:
            self._mini_window.toggle_btn.setText(label)
            mode_key = {
                "focus": "focus_mode_focus",
                "short": "focus_mode_short",
                "long": "focus_mode_long",
            }[self._mode]
            self._mini_window.mode_lbl.setText(self.tr.tr(mode_key))

    def open_mini_window(self) -> None:
        if self._mini_window is None:
            self._mini_window = FocusMiniWindow(
                on_toggle=self.toggle_start_pause,
                on_expand=self._expand_from_mini,
            )
        self._mini_window.setWindowTitle(self.tr.tr("focus_mini_title"))
        self._mini_window.expand_btn.setToolTip(self.tr.tr("focus_expand_btn"))
        self._update_clock_display()
        self._update_controls()
        self._mini_window.show()
        self._mini_window.raise_()
        self._mini_window.activateWindow()

    def _expand_from_mini(self) -> None:
        self.close_mini_window()
        win = self.window()
        if win is not None:
            win.showNormal()
            win.raise_()
            win.activateWindow()

    def close_mini_window(self) -> None:
        if self._mini_window is not None:
            self._mini_window.hide()

    def toggle_start_pause(self) -> None:
        if self._running:
            self._timer.stop()
            self._running = False
        else:
            if self._remaining_seconds <= 0:
                self._remaining_seconds = self._total_seconds
            self._timer.start()
            self._running = True
        self._update_controls()

    def reset_timer(self) -> None:
        self._timer.stop()
        self._running = False
        self._total_seconds = self.duration_spin.value() * 60
        self._remaining_seconds = self._total_seconds
        self._update_clock_display()
        self._update_controls()

    def _on_tick(self) -> None:
        if self._remaining_seconds > 0:
            self._remaining_seconds -= 1
            self._update_clock_display()
        if self._remaining_seconds <= 0:
            self._timer.stop()
            self._running = False
            self._finish_session(show_dialog=True)

    def _complete_now(self) -> None:
        """Stop the current focus/break session early without awarding points."""
        self.reset_timer()

    def _finish_session(self, show_dialog: bool = True) -> None:
        mins = max(1, self.duration_spin.value())
        completed_mode = self._mode
        if self.sound_chk.isChecked():
            _play_soft_alarm()
        if completed_mode == "focus":
            self._focus_cycle_count += 1
            bonus = max(0, int(self.points_spin.value()))
            task_id = self.task_combo.currentData()
            _, new_bal = self.db.record_focus_session(
                self.user_id,
                duration_minutes=mins,
                task_id=task_id,
                bonus_points=bonus,
            )
            self.on_points_changed(new_bal)
            if self.on_session_completed is not None:
                self.on_session_completed()
            self.refresh()
            if show_dialog and not self.auto_cycle_chk.isChecked():
                QMessageBox.information(
                    self,
                    self.tr.tr("focus_done_title"),
                    self.tr.tr("focus_done_msg", mins=mins, pts=bonus),
                )
        else:
            if show_dialog and not self.auto_cycle_chk.isChecked():
                QMessageBox.information(
                    self,
                    self.tr.tr("focus_done_title"),
                    self.tr.tr("focus_break_done_msg", mins=mins),
                )

        if self.auto_cycle_chk.isChecked():
            if completed_mode == "focus":
                next_mode = "long" if (self._focus_cycle_count % 4 == 0) else "short"
            else:
                next_mode = "focus"
            self._set_mode(next_mode)
            self.toggle_start_pause()
        else:
            self.reset_timer()

    def retranslate(self) -> None:
        self.header_lbl.setText(self.tr.tr("focus_header"))
        self.subtitle_lbl.setText(self.tr.tr("focus_subtitle"))
        self.mode_buttons["focus"].setText(self.tr.tr("focus_mode_focus"))
        self.mode_buttons["short"].setText(self.tr.tr("focus_mode_short"))
        self.mode_buttons["long"].setText(self.tr.tr("focus_mode_long"))
        self.duration_lbl.setText(self.tr.tr("focus_duration_label"))
        self.duration_spin.setSuffix(self.tr.tr("focus_duration_suffix"))
        self.points_lbl.setText(self.tr.tr("focus_points_label"))
        self.points_spin.setSuffix(self.tr.tr("focus_points_suffix"))
        self.task_lbl.setText(self.tr.tr("focus_task_label"))
        self.reset_btn.setText(self.tr.tr("focus_reset_btn"))
        self.complete_btn.setText(self.tr.tr("focus_complete_btn"))
        self.auto_cycle_chk.setText(self.tr.tr("focus_auto_cycle_chk"))
        self.sound_chk.setText(self.tr.tr("focus_sound_chk"))
        self.mini_btn.setText(self.tr.tr("focus_mini_btn"))
        self.hist_title_lbl.setText(self.tr.tr("focus_history_title"))
        self._update_clock_display()
        self._update_controls()
        self.refresh()

    def refresh(self) -> None:
        current_task_id = self.task_combo.currentData()
        self.task_combo.blockSignals(True)
        self.task_combo.clear()
        self.task_combo.addItem(self.tr.tr("focus_no_task"), None)
        active_tasks = [
            t
            for t in self.db.list_tasks(self.user_id)
            if not t.completed_current_period and not t.expired_current_period
        ]
        for t in active_tasks:
            self.task_combo.addItem(f"{t.icon} {t.title}", t.id)
        if current_task_id is not None:
            idx = self.task_combo.findData(current_task_id)
            if idx >= 0:
                self.task_combo.setCurrentIndex(idx)
        self.task_combo.blockSignals(False)

        while self.hist_layout.count() > 0:
            item = self.hist_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        sessions = self.db.list_focus_sessions(self.user_id, limit=25)
        if not sessions:
            empty = QLabel(self.tr.tr("focus_no_history"))
            empty.setObjectName("Muted")
            self.hist_layout.addWidget(empty)
            return

        for s in sessions:
            lbl = QLabel(
                self.tr.tr(
                    "focus_session_item",
                    title=s.task_title or self.tr.tr("focus_mode_focus"),
                    mins=s.duration_minutes,
                    pts=s.points_awarded,
                    dt=format_datetime_display(s.completed_at),
                )
            )
            lbl.setWordWrap(True)
            self.hist_layout.addWidget(lbl)
        self.hist_layout.addStretch()
