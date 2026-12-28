"""Tasks management view (card grid, priorities, icons, penalties, completed tab) for Lionia."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QDate, QDateTime, QSize, QTime, QTimer, Qt
from PySide6.QtGui import QIcon, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from lionia.database import (
    TASK_ICONS,
    Database,
    Task,
    TaskCompletionRecord,
    TaskExpirationRecord,
)
from lionia.i18n import Translator, format_date_display, format_datetime_display

_TRASH_ICON_PATH = str(
    Path(__file__).resolve().parent.parent.parent / "assets" / "trash.svg"
)


def _priority_object_name(priority: str) -> str:
    return {
        "low": "PrioLow",
        "medium": "PrioMedium",
        "high": "PrioHigh",
    }.get(priority, "PrioMedium")


class TaskEditorDialog(QDialog):
    """Modal dialog for creating or editing a task with General and Penalties tabs."""

    def __init__(
        self,
        translator: Translator,
        task: Optional[Task] = None,
        parent: Optional[QWidget] = None,
        db: Optional[Database] = None,
        user_id: Optional[int] = None,
    ) -> None:
        super().__init__(parent)
        self.tr = translator
        self.task = task
        self.db = db
        self.user_id = user_id
        self._subtasks_data: list[dict] = []
        if task is not None and db is not None and user_id is not None:
            for s in db.list_subtasks(user_id, task_id=task.id):
                self._subtasks_data.append(
                    {
                        "id": s.id,
                        "title": s.title,
                        "deadline_at": s.deadline_at,
                        "completed": s.completed,
                    }
                )
        self.setMinimumWidth(480)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        self.setWindowTitle(
            self.tr.tr("edit_task_btn") if task else self.tr.tr("add_task_btn")
        )

        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        # --- Tab 1: General ---
        gen_page = QWidget()
        g_layout = QVBoxLayout(gen_page)
        g_layout.setContentsMargins(14, 14, 14, 14)
        g_layout.setSpacing(10)

        g_layout.addWidget(QLabel(self.tr.tr("task_title_label")))
        self.title_input = QLineEdit(task.title if task else "")
        g_layout.addWidget(self.title_input)

        g_layout.addWidget(QLabel(self.tr.tr("task_desc_label")))
        self.desc_input = QTextEdit(task.description if task else "")
        self.desc_input.setMaximumHeight(68)
        g_layout.addWidget(self.desc_input)

        # Icon picker
        g_layout.addWidget(QLabel(self.tr.tr("task_icon_label")))
        icon_grid = QGridLayout()
        icon_grid.setSpacing(6)
        self.icon_group = QButtonGroup(self)
        self.icon_group.setExclusive(True)
        selected_icon = task.icon if task else TASK_ICONS[0]
        for idx, ico in enumerate(TASK_ICONS):
            btn = QPushButton(ico)
            btn.setObjectName("IconChoice")
            btn.setCheckable(True)
            btn.setFixedSize(40, 36)
            if ico == selected_icon:
                btn.setChecked(True)
            self.icon_group.addButton(btn, idx)
            icon_grid.addWidget(btn, idx // 8, idx % 8)
        if self.icon_group.checkedButton() is None:
            self.icon_group.button(0).setChecked(True)
        g_layout.addLayout(icon_grid)

        # Frequency + Priority + Points
        row_fpp = QHBoxLayout()
        col_f = QVBoxLayout()
        col_f.addWidget(QLabel(self.tr.tr("task_freq_label")))
        self.freq_combo = QComboBox()
        for freq_key, label_key in (
            ("daily", "freq_daily"),
            ("weekly", "freq_weekly"),
            ("monthly", "freq_monthly"),
            ("annual", "freq_annual"),
        ):
            self.freq_combo.addItem(self.tr.tr(label_key), freq_key)
        if task:
            idx = self.freq_combo.findData(task.frequency)
            if idx >= 0:
                self.freq_combo.setCurrentIndex(idx)
        col_f.addWidget(self.freq_combo)

        col_pr = QVBoxLayout()
        col_pr.addWidget(QLabel(self.tr.tr("task_priority_label")))
        self.prio_combo = QComboBox()
        for pr_key, label_key in (
            ("low", "prio_low"),
            ("medium", "prio_medium"),
            ("high", "prio_high"),
        ):
            self.prio_combo.addItem(self.tr.tr(label_key), pr_key)
        if task:
            idx = self.prio_combo.findData(task.priority)
            if idx >= 0:
                self.prio_combo.setCurrentIndex(idx)
        else:
            self.prio_combo.setCurrentIndex(1)
        col_pr.addWidget(self.prio_combo)

        col_pt = QVBoxLayout()
        col_pt.addWidget(QLabel(self.tr.tr("task_points_label")))
        self.points_spin = QSpinBox()
        self.points_spin.setRange(0, 100000)
        self.points_spin.setSingleStep(5)
        self.points_spin.setValue(task.points if task else 10)
        col_pt.addWidget(self.points_spin)

        row_fpp.addLayout(col_f, 1)
        row_fpp.addLayout(col_pr, 1)
        row_fpp.addLayout(col_pt, 1)
        g_layout.addLayout(row_fpp)

        # Mandatory Deadline (also used as Schedule date & time)
        g_layout.addWidget(QLabel(self.tr.tr("deadline_label")))
        dl_row = QHBoxLayout()
        self.dl_date_edit = QDateEdit()
        self.dl_date_edit.setCalendarPopup(True)
        self.dl_date_edit.setDisplayFormat("dd/MM/yyyy")
        self.dl_time_edit = QTimeEdit()
        self.dl_time_edit.setDisplayFormat("HH:mm")

        if task and task.deadline_at:
            qdt = QDateTime.fromString(task.deadline_at[:16], "yyyy-MM-ddTHH:mm")
            if qdt.isValid():
                self.dl_date_edit.setDate(qdt.date())
                self.dl_time_edit.setTime(qdt.time())
            else:
                self.dl_date_edit.setDate(QDate.currentDate())
                self.dl_time_edit.setTime(QTime(23, 59))
        elif task and task.scheduled_date:
            qd = QDate.fromString(task.scheduled_date, "yyyy-MM-dd")
            self.dl_date_edit.setDate(qd if qd.isValid() else QDate.currentDate())
            qt = QTime.fromString(task.scheduled_time, "HH:mm") if task.scheduled_time else QTime(23, 59)
            self.dl_time_edit.setTime(qt if qt.isValid() else QTime(23, 59))
        else:
            self.dl_date_edit.setDate(QDate.currentDate())
            self.dl_time_edit.setTime(QTime(23, 59))

        dl_row.addWidget(self.dl_date_edit, 1)
        dl_row.addWidget(self.dl_time_edit, 1)
        g_layout.addLayout(dl_row)

        self.recurring_chk = QCheckBox(self.tr.tr("task_recurring_chk"))
        self.recurring_chk.setChecked(bool(task.is_recurring) if task else False)
        g_layout.addWidget(self.recurring_chk)

        # Specific weekdays selector (shown for weekly tasks)
        self.weekdays_widget = QWidget()
        wd_outer = QVBoxLayout(self.weekdays_widget)
        wd_outer.setContentsMargins(0, 0, 0, 0)
        wd_outer.setSpacing(4)
        wd_outer.addWidget(QLabel(self.tr.tr("task_weekdays_label")))
        wd_row = QHBoxLayout()
        wd_row.setSpacing(4)
        self.weekday_buttons: dict[int, QPushButton] = {}
        selected_days = set(task.weekdays) if task else set()
        for day_num in range(1, 8):
            btn = QPushButton(self.tr.tr(f"weekday_{day_num}"))
            btn.setObjectName("FilterButton")
            btn.setCheckable(True)
            btn.setChecked(day_num in selected_days)
            btn.setMinimumWidth(42)
            self.weekday_buttons[day_num] = btn
            wd_row.addWidget(btn)
        wd_row.addStretch()
        wd_outer.addLayout(wd_row)
        g_layout.addWidget(self.weekdays_widget)

        def _sync_weekdays_visibility() -> None:
            self.weekdays_widget.setVisible(self.freq_combo.currentData() == "weekly")

        self.freq_combo.currentIndexChanged.connect(_sync_weekdays_visibility)
        _sync_weekdays_visibility()

        # Category (selectable dropdown)
        g_layout.addWidget(QLabel(self.tr.tr("task_category_label")))
        self.category_combo = QComboBox()
        self.category_combo.addItem(self.tr.tr("task_category_none"), "")
        preset_cats = [
            c.strip() for c in self.tr.tr("task_categories_preset").split(",") if c.strip()
        ]
        for cat in preset_cats:
            self.category_combo.addItem(f"📁 {cat}", cat)
        if task and task.category:
            idx_cat = self.category_combo.findData(task.category)
            if idx_cat < 0:
                self.category_combo.addItem(f"📁 {task.category}", task.category)
                idx_cat = self.category_combo.findData(task.category)
            self.category_combo.setCurrentIndex(idx_cat)
        g_layout.addWidget(self.category_combo)

        # --- Tab 2: Penalties ---
        pen_page = QWidget()
        p_layout = QVBoxLayout(pen_page)
        p_layout.setContentsMargins(14, 14, 14, 14)
        p_layout.setSpacing(12)

        hint_lbl = QLabel(self.tr.tr("deadline_hint"))
        hint_lbl.setObjectName("Muted")
        hint_lbl.setWordWrap(True)
        p_layout.addWidget(hint_lbl)

        # Late completion reduction
        self.late_chk = QCheckBox(self.tr.tr("late_penalty_chk"))
        self.late_chk.setChecked(bool(task.late_penalty_enabled) if task else False)
        p_layout.addWidget(self.late_chk)

        late_pts_row = QHBoxLayout()
        late_pts_row.addWidget(QLabel(self.tr.tr("late_penalty_pts_label")))
        self.late_spin = QSpinBox()
        self.late_spin.setRange(0, 100000)
        self.late_spin.setSingleStep(5)
        self.late_spin.setValue(task.late_penalty_points if task else 5)
        self.late_spin.setEnabled(self.late_chk.isChecked())
        self.late_chk.toggled.connect(self.late_spin.setEnabled)
        late_pts_row.addWidget(self.late_spin)
        p_layout.addLayout(late_pts_row)

        # Expiration balance deduction
        self.expire_chk = QCheckBox(self.tr.tr("expire_penalty_chk"))
        self.expire_chk.setChecked(bool(task.expire_penalty_enabled) if task else False)
        p_layout.addWidget(self.expire_chk)

        exp_pts_row = QHBoxLayout()
        exp_pts_row.addWidget(QLabel(self.tr.tr("expire_penalty_pts_label")))
        self.expire_spin = QSpinBox()
        self.expire_spin.setRange(0, 100000)
        self.expire_spin.setSingleStep(5)
        self.expire_spin.setValue(task.expire_penalty_points if task else 10)
        self.expire_spin.setEnabled(self.expire_chk.isChecked())
        self.expire_chk.toggled.connect(self.expire_spin.setEnabled)
        exp_pts_row.addWidget(self.expire_spin)
        p_layout.addLayout(exp_pts_row)

        p_layout.addStretch()

        # --- Tab 3: Subtasks ---
        sub_page = QWidget()
        s_layout = QVBoxLayout(sub_page)
        s_layout.setContentsMargins(14, 14, 14, 14)
        s_layout.setSpacing(10)

        sub_add_row = QHBoxLayout()
        sub_add_row.setSpacing(6)
        self.sub_title_input = QLineEdit()
        self.sub_title_input.setPlaceholderText(self.tr.tr("subtask_title_placeholder"))
        self.sub_dl_date = QDateEdit()
        self.sub_dl_date.setCalendarPopup(True)
        self.sub_dl_date.setDisplayFormat("dd/MM/yyyy")
        self.sub_dl_date.setDate(QDate.currentDate())
        self.sub_dl_time = QTimeEdit()
        self.sub_dl_time.setDisplayFormat("HH:mm")
        self.sub_dl_time.setTime(QTime(23, 59))
        sub_add_btn = QPushButton(self.tr.tr("subtask_add_btn"))
        sub_add_btn.setObjectName("BlueButton")
        sub_add_btn.clicked.connect(self._add_subtask_item)
        sub_add_row.addWidget(self.sub_title_input, 1)
        sub_add_row.addWidget(self.sub_dl_date)
        sub_add_row.addWidget(self.sub_dl_time)
        sub_add_row.addWidget(sub_add_btn)
        s_layout.addLayout(sub_add_row)

        sub_scroll = QScrollArea()
        sub_scroll.setWidgetResizable(True)
        self.sub_list_container = QWidget()
        self.sub_list_layout = QVBoxLayout(self.sub_list_container)
        self.sub_list_layout.setContentsMargins(0, 0, 4, 0)
        self.sub_list_layout.setSpacing(6)
        sub_scroll.setWidget(self.sub_list_container)
        s_layout.addWidget(sub_scroll, 1)

        self.tabs.addTab(gen_page, self.tr.tr("task_tab_general"))
        self.tabs.addTab(pen_page, self.tr.tr("task_tab_penalties"))
        self.tabs.addTab(sub_page, self.tr.tr("task_tab_subtasks"))
        self._render_subtask_rows()

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton(self.tr.tr("cancel_btn"))
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton(self.tr.tr("save_btn"))
        save_btn.setObjectName("GoldButton")
        save_btn.clicked.connect(self._on_save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _add_subtask_item(self) -> None:
        title = self.sub_title_input.text().strip()
        if not title:
            return
        dl = (
            f"{self.sub_dl_date.date().toString('yyyy-MM-dd')}T"
            f"{self.sub_dl_time.time().toString('HH:mm')}"
        )
        self._subtasks_data.append(
            {"id": None, "title": title, "deadline_at": dl, "completed": False}
        )
        self.sub_title_input.clear()
        self._render_subtask_rows()

    def _remove_subtask_item(self, index: int) -> None:
        if 0 <= index < len(self._subtasks_data):
            self._subtasks_data.pop(index)
            self._render_subtask_rows()

    def _render_subtask_rows(self) -> None:
        while self.sub_list_layout.count() > 0:
            item = self.sub_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not self._subtasks_data:
            empty = QLabel(self.tr.tr("no_subtasks"))
            empty.setObjectName("Muted")
            self.sub_list_layout.addWidget(empty)
            self.sub_list_layout.addStretch()
            return
        for idx, item in enumerate(self._subtasks_data):
            row_f = QFrame()
            row_f.setObjectName("Card")
            rl = QHBoxLayout(row_f)
            rl.setContentsMargins(8, 6, 8, 6)
            rl.setSpacing(8)
            t_lbl = QLabel(item["title"])
            t_lbl.setWordWrap(True)
            dl_lbl = QLabel(
                format_datetime_display(item["deadline_at"]) if item["deadline_at"] else ""
            )
            dl_lbl.setObjectName("Muted")
            rm_btn = QPushButton("✕")
            rm_btn.setObjectName("DangerButton")
            rm_btn.setFixedSize(26, 26)
            rm_btn.clicked.connect(lambda _=False, i=idx: self._remove_subtask_item(i))
            rl.addWidget(t_lbl, 1)
            rl.addWidget(dl_lbl)
            rl.addWidget(rm_btn)
            self.sub_list_layout.addWidget(row_f)
        self.sub_list_layout.addStretch()

    def _on_save(self) -> None:
        if not self.title_input.text().strip():
            self.tabs.setCurrentIndex(0)
            QMessageBox.warning(
                self, self.tr.tr("app_name"), self.tr.tr("task_title_label")
            )
            return
        self.accept()

    def values(self) -> dict:
        checked_btn = self.icon_group.checkedButton()
        icon = checked_btn.text() if checked_btn else TASK_ICONS[0]
        dl_date = self.dl_date_edit.date().toString("yyyy-MM-dd")
        dl_time = self.dl_time_edit.time().toString("HH:mm")
        deadline_str = f"{dl_date}T{dl_time}"
        return {
            "title": self.title_input.text().strip(),
            "description": self.desc_input.toPlainText().strip(),
            "frequency": self.freq_combo.currentData(),
            "priority": self.prio_combo.currentData(),
            "icon": icon,
            "points": self.points_spin.value(),
            "scheduled_date": dl_date,
            "scheduled_time": dl_time,
            "late_penalty_enabled": self.late_chk.isChecked(),
            "late_penalty_points": self.late_spin.value(),
            "expire_penalty_enabled": self.expire_chk.isChecked(),
            "expire_penalty_points": self.expire_spin.value(),
            "deadline_at": deadline_str,
            "is_recurring": self.recurring_chk.isChecked(),
            "category": self.category_combo.currentData() or "",
            "weekdays": (
                [d for d, b in self.weekday_buttons.items() if b.isChecked()]
                if self.freq_combo.currentData() == "weekly"
                else []
            ),
            "subtasks": list(self._subtasks_data),
        }


class TasksView(QWidget):
    """Displays active tasks in a responsive card grid and completed tasks in a dedicated tab."""

    def __init__(
        self,
        db: Database,
        translator: Translator,
        user_id: int,
        on_points_changed: Callable[[int], None],
        on_tasks_changed: Callable[[], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.user_id = user_id
        self.on_points_changed = on_points_changed
        self.on_tasks_changed = on_tasks_changed
        self.current_filter: Optional[str] = None
        self._active_cards: list[QWidget] = []
        self._cols = 2

        self._build_ui()
        self.retranslate()
        self.refresh()

        self._expiry_timer = QTimer(self)
        self._expiry_timer.timeout.connect(self.refresh)
        self._expiry_timer.start(15_000)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header row
        header_row = QHBoxLayout()
        title_col = QVBoxLayout()
        self.header_lbl = QLabel()
        self.header_lbl.setObjectName("PageTitle")
        self.subtitle_lbl = QLabel()
        self.subtitle_lbl.setObjectName("Muted")
        title_col.addWidget(self.header_lbl)
        title_col.addWidget(self.subtitle_lbl)

        self.add_btn = QPushButton()
        self.add_btn.setObjectName("GoldButton")
        self.add_btn.clicked.connect(self._create_task)

        header_row.addLayout(title_col, 1)
        header_row.addWidget(self.add_btn)
        root.addLayout(header_row)

        # Main Tabs: Active Tasks vs Completed Tasks
        self.main_tabs = QTabWidget()

        # --- Tab 0: Active Tasks ---
        active_tab = QWidget()
        a_layout = QVBoxLayout(active_tab)
        a_layout.setContentsMargins(12, 12, 12, 12)
        a_layout.setSpacing(12)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.filter_buttons: dict[Optional[str], QPushButton] = {}
        for key in (None, "daily", "weekly", "monthly", "annual"):
            btn = QPushButton()
            btn.setObjectName("FilterButton")
            btn.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self.filter_buttons[key] = btn
            filter_row.addWidget(btn)
        filter_row.addStretch()
        a_layout.addLayout(filter_row)

        # Search + Category filter row
        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._refresh_active_cards)
        self.category_combo = QComboBox()
        self.category_combo.setMinimumWidth(160)
        self.category_combo.currentIndexChanged.connect(self._refresh_active_cards)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(self.category_combo)
        a_layout.addLayout(search_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_container = QWidget()
        self.grid_layout = QGridLayout(self.grid_container)
        self.grid_layout.setContentsMargins(0, 0, 6, 0)
        self.grid_layout.setSpacing(12)
        self.scroll.setWidget(self.grid_container)
        a_layout.addWidget(self.scroll, 1)

        # --- Tab 1: Completed Tasks ---
        completed_tab = QWidget()
        c_layout = QVBoxLayout(completed_tab)
        c_layout.setContentsMargins(12, 12, 12, 12)
        c_layout.setSpacing(10)

        self.comp_scroll = QScrollArea()
        self.comp_scroll.setWidgetResizable(True)
        self.comp_container = QWidget()
        self.comp_layout = QVBoxLayout(self.comp_container)
        self.comp_layout.setContentsMargins(0, 0, 6, 0)
        self.comp_layout.setSpacing(10)
        self.comp_scroll.setWidget(self.comp_container)
        c_layout.addWidget(self.comp_scroll, 1)

        # --- Tab 2: Expired Tasks ---
        expired_tab = QWidget()
        e_layout = QVBoxLayout(expired_tab)
        e_layout.setContentsMargins(12, 12, 12, 12)
        e_layout.setSpacing(10)

        self.exp_scroll = QScrollArea()
        self.exp_scroll.setWidgetResizable(True)
        self.exp_container = QWidget()
        self.exp_layout = QVBoxLayout(self.exp_container)
        self.exp_layout.setContentsMargins(0, 0, 6, 0)
        self.exp_layout.setSpacing(10)
        self.exp_scroll.setWidget(self.exp_container)
        e_layout.addWidget(self.exp_scroll, 1)

        # --- Tab 3: Subtasks ---
        subtasks_tab = QWidget()
        s_layout = QVBoxLayout(subtasks_tab)
        s_layout.setContentsMargins(12, 12, 12, 12)
        s_layout.setSpacing(10)

        self.sub_scroll = QScrollArea()
        self.sub_scroll.setWidgetResizable(True)
        self.sub_container = QWidget()
        self.sub_layout = QVBoxLayout(self.sub_container)
        self.sub_layout.setContentsMargins(0, 0, 6, 0)
        self.sub_layout.setSpacing(10)
        self.sub_scroll.setWidget(self.sub_container)
        s_layout.addWidget(self.sub_scroll, 1)

        self.main_tabs.addTab(active_tab, "")
        self.main_tabs.addTab(completed_tab, "")
        self.main_tabs.addTab(expired_tab, "")
        self.main_tabs.addTab(subtasks_tab, "")
        root.addWidget(self.main_tabs, 1)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        new_cols = 1 if self.width() < 500 else (2 if self.width() < 780 else 3)
        if new_cols != self._cols:
            self._cols = new_cols
            self._relayout_cards()

    def _set_filter(self, freq: Optional[str]) -> None:
        self.current_filter = freq
        self._update_filter_styles()
        self.refresh()

    def _update_filter_styles(self) -> None:
        for key, btn in self.filter_buttons.items():
            btn.setProperty("active", key == self.current_filter)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def retranslate(self) -> None:
        self.header_lbl.setText(self.tr.tr("tasks_header"))
        self.subtitle_lbl.setText(self.tr.tr("tasks_subtitle"))
        self.add_btn.setText(self.tr.tr("add_task_btn"))
        self.main_tabs.setTabText(0, self.tr.tr("tab_active_tasks"))
        self.main_tabs.setTabText(1, self.tr.tr("tab_completed_tasks"))
        self.main_tabs.setTabText(2, self.tr.tr("tab_expired_tasks"))
        self.main_tabs.setTabText(3, self.tr.tr("tab_subtasks"))

        labels = {
            None: "filter_all",
            "daily": "freq_daily",
            "weekly": "freq_weekly",
            "monthly": "freq_monthly",
            "annual": "freq_annual",
        }
        for key, btn in self.filter_buttons.items():
            btn.setText(self.tr.tr(labels[key]))
        self.search_input.setPlaceholderText(self.tr.tr("search_tasks_placeholder"))
        self._update_filter_styles()
        self.refresh()

    def refresh(self) -> None:
        new_bal, expired_count = self.db.apply_expired_penalties(self.user_id)
        if expired_count > 0:
            self.on_points_changed(new_bal)

        self._refresh_active_cards()
        self._refresh_completed_list()
        self._refresh_expired_list()
        self._refresh_subtasks_list()

    def _refresh_active_cards(self) -> None:
        self._active_cards.clear()
        while self.grid_layout.count() > 0:
            item = self.grid_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        all_active = [
            t
            for t in self.db.list_tasks(self.user_id, frequency=self.current_filter)
            if not t.completed_current_period and not t.expired_current_period
        ]

        # Sync category dropdown while preserving current selection
        prev_cat = self.category_combo.currentData()
        categories = sorted({t.category.strip() for t in all_active if t.category.strip()})
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem(self.tr.tr("filter_all_categories"), None)
        for cat in categories:
            self.category_combo.addItem(f"📁 {cat}", cat)
        if prev_cat is not None:
            idx_c = self.category_combo.findData(prev_cat)
            if idx_c >= 0:
                self.category_combo.setCurrentIndex(idx_c)
        self.category_combo.blockSignals(False)

        query = self.search_input.text().strip().lower()
        selected_cat = self.category_combo.currentData()
        tasks = []
        for t in all_active:
            if selected_cat is not None and t.category.strip() != selected_cat:
                continue
            if query:
                haystack = " ".join(
                    [t.title, t.description, t.category]
                ).lower()
                if query not in haystack:
                    continue
            tasks.append(t)

        if not tasks:
            empty = QLabel(self.tr.tr("no_tasks"))
            empty.setObjectName("Muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid_layout.addWidget(empty, 0, 0)
            return

        for task in tasks:
            self._active_cards.append(self._build_task_card(task))
        self._relayout_cards()

    def _relayout_cards(self) -> None:
        if not self._active_cards:
            return
        cols = max(1, self._cols)
        while self.grid_layout.count() > 0:
            self.grid_layout.takeAt(0)
        for idx, card in enumerate(self._active_cards):
            self.grid_layout.addWidget(card, idx // cols, idx % cols)
        for c in range(cols):
            self.grid_layout.setColumnStretch(c, 1)
        self.grid_layout.setRowStretch((len(self._active_cards) // cols) + 1, 1)

    def _build_task_card(self, task: Task) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        # Top row: Icon + Title + Delete icon button
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        icon_lbl = QLabel(task.icon)
        icon_lbl.setStyleSheet("font-size: 18px;")

        title_lbl = QLabel(task.title)
        title_lbl.setWordWrap(True)
        title_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")

        del_btn = QPushButton()
        del_btn.setIcon(QIcon(_TRASH_ICON_PATH))
        del_btn.setIconSize(QSize(15, 15))
        del_btn.setObjectName("DangerButton")
        del_btn.setFixedSize(28, 28)
        del_btn.setStyleSheet("padding: 0px;")
        del_btn.setToolTip(self.tr.tr("delete_task_btn"))
        del_btn.clicked.connect(lambda _=False, t=task: self._delete_task(t))

        top_row.addWidget(icon_lbl)
        top_row.addWidget(title_lbl, 1)
        top_row.addWidget(del_btn)
        layout.addLayout(top_row)

        if task.description:
            desc_lbl = QLabel(task.description)
            desc_lbl.setObjectName("Muted")
            desc_lbl.setWordWrap(True)
            layout.addWidget(desc_lbl)

        # Badges row: Frequency + Priority + Points
        tags_row = QHBoxLayout()
        tags_row.setSpacing(5)
        freq_lbl = QLabel(self.tr.tr(f"freq_{task.frequency}"))
        freq_lbl.setObjectName("BlueTag")

        prio_lbl = QLabel(self.tr.tr(f"prio_{task.priority}"))
        prio_lbl.setObjectName(_priority_object_name(task.priority))

        pts_lbl = QLabel(self.tr.tr("task_pts_tag", pts=task.points))
        pts_lbl.setObjectName("GoldTag")

        tags_row.addWidget(freq_lbl)
        tags_row.addWidget(prio_lbl)
        tags_row.addWidget(pts_lbl)
        if task.is_recurring:
            rec_lbl = QLabel(self.tr.tr("recurring_tag"))
            rec_lbl.setObjectName("BlueTag")
            tags_row.addWidget(rec_lbl)
        if task.streak_count > 0:
            st_lbl = QLabel(self.tr.tr("streak_tag", count=task.streak_count))
            st_lbl.setObjectName("GoldTag")
            tags_row.addWidget(st_lbl)
        if task.subtask_total > 0:
            sb_lbl = QLabel(
                self.tr.tr(
                    "subtask_progress_tag",
                    done=task.subtask_done,
                    total=task.subtask_total,
                )
            )
            sb_lbl.setObjectName("BlueTag")
            tags_row.addWidget(sb_lbl)
        tags_row.addStretch()
        layout.addLayout(tags_row)

        if task.category or task.weekdays:
            meta_row = QHBoxLayout()
            meta_row.setSpacing(5)
            if task.category:
                cat_lbl = QLabel(f"📁 {task.category}")
                cat_lbl.setObjectName("GoldTag")
                meta_row.addWidget(cat_lbl)
            if task.weekdays and task.frequency == "weekly":
                wd_text = " · ".join(self.tr.tr(f"weekday_{d}") for d in task.weekdays)
                wd_lbl = QLabel(f"📅 {wd_text}")
                wd_lbl.setObjectName("BlueTag")
                meta_row.addWidget(wd_lbl)
            meta_row.addStretch()
            layout.addLayout(meta_row)

        # Deadline / Schedule info (unified)
        if task.deadline_at:
            dl_fmt = format_datetime_display(task.deadline_at)
            if task.expired_current_period:
                dl_lbl = QLabel(
                    self.tr.tr("expired_tag", pts=task.expire_penalty_points)
                )
                dl_lbl.setObjectName("DangerTag")
            else:
                dl_lbl = QLabel(self.tr.tr("deadline_tag", dt=dl_fmt))
                dl_lbl.setObjectName("Muted")
            layout.addWidget(dl_lbl)
        else:
            sched_text = format_date_display(task.scheduled_date)
            if task.scheduled_time:
                sched_text += f" {task.scheduled_time}"
            sched_lbl = QLabel(sched_text)
            sched_lbl.setObjectName("Muted")
            layout.addWidget(sched_lbl)

        if task.late_penalty_enabled or task.expire_penalty_enabled:
            pen_row = QHBoxLayout()
            pen_row.setSpacing(5)
            if task.late_penalty_enabled:
                lp = QLabel(
                    self.tr.tr("card_late_penalty", pts=task.late_penalty_points)
                )
                lp.setObjectName("DangerTag")
                pen_row.addWidget(lp)
            if task.expire_penalty_enabled:
                ep = QLabel(
                    self.tr.tr("card_expire_penalty", pts=task.expire_penalty_points)
                )
                ep.setObjectName("DangerTag")
                pen_row.addWidget(ep)
            pen_row.addStretch()
            layout.addLayout(pen_row)

        layout.addStretch()

        # Bottom action row: Edit + Complete Task button
        actions = QHBoxLayout()
        actions.setSpacing(6)
        edit_btn = QPushButton(self.tr.tr("edit_task_btn"))
        edit_btn.setStyleSheet("padding: 5px 10px;")
        edit_btn.clicked.connect(lambda _=False, t=task: self._edit_task(t))

        complete_btn = QPushButton(self.tr.tr("complete_task_btn"))
        complete_btn.setObjectName("GoldButton")
        complete_btn.setStyleSheet("padding: 5px 10px;")
        if task.subtask_total > 0 and task.subtask_done < task.subtask_total:
            complete_btn.setEnabled(False)
            complete_btn.setToolTip(
                self.tr.tr(
                    "subtasks_required_hint",
                    done=task.subtask_done,
                    total=task.subtask_total,
                )
            )
        complete_btn.clicked.connect(lambda _=False, t_id=task.id: self._complete_task(t_id))

        actions.addWidget(edit_btn)
        actions.addWidget(complete_btn, 1)
        layout.addLayout(actions)
        return card

    def _refresh_completed_list(self) -> None:
        while self.comp_layout.count() > 0:
            item = self.comp_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        records = self.db.list_completed_tasks(self.user_id)
        if not records:
            empty = QLabel(self.tr.tr("no_completed_tasks"))
            empty.setObjectName("Muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.comp_layout.addSpacing(32)
            self.comp_layout.addWidget(empty)
            self.comp_layout.addStretch()
            return

        for rec in records:
            self.comp_layout.addWidget(self._build_completed_card(rec))
        self.comp_layout.addStretch()

    def _build_completed_card(self, rec: TaskCompletionRecord) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        ico = QLabel(rec.task_icon)
        ico.setStyleSheet("font-size: 22px;")
        layout.addWidget(ico)

        info = QVBoxLayout()
        info.setSpacing(4)

        top = QHBoxLayout()
        title_lbl = QLabel(rec.task_title)
        title_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        freq_lbl = QLabel(self.tr.tr(f"freq_{rec.task_frequency}"))
        freq_lbl.setObjectName("BlueTag")
        prio_lbl = QLabel(self.tr.tr(f"prio_{rec.task_priority}"))
        prio_lbl.setObjectName(_priority_object_name(rec.task_priority))
        pts_lbl = QLabel(self.tr.tr("points_received_label", pts=rec.points_awarded))
        pts_lbl.setObjectName("GoldTag")

        top.addWidget(title_lbl)
        top.addSpacing(6)
        top.addWidget(freq_lbl)
        top.addWidget(prio_lbl)
        top.addWidget(pts_lbl)
        if rec.penalty_applied > 0:
            pen_lbl = QLabel(self.tr.tr("penalty_applied_label", pts=rec.penalty_applied))
            pen_lbl.setObjectName("DangerTag")
            top.addWidget(pen_lbl)
        top.addStretch()
        info.addLayout(top)

        dt_str = format_datetime_display(rec.completed_at)
        meta_lbl = QLabel(
            f"{self.tr.tr('completed_at_label', dt=dt_str)}  •  {rec.period_key}"
        )
        meta_lbl.setObjectName("Muted")
        info.addWidget(meta_lbl)
        layout.addLayout(info, 1)

        reopen_btn = QPushButton(self.tr.tr("reopen_task_btn"))
        if rec.is_recurring:
            reopen_btn.setEnabled(False)
            reopen_btn.setToolTip(self.tr.tr("recurring_completed_locked"))
            card.setEnabled(False)
        else:
            reopen_btn.clicked.connect(
                lambda _=False, t_id=rec.task_id: self._reopen_task(t_id)
            )
        layout.addWidget(reopen_btn)
        return card

    def _refresh_expired_list(self) -> None:
        while self.exp_layout.count() > 0:
            item = self.exp_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        records = self.db.list_expired_tasks(self.user_id)
        if not records:
            empty = QLabel(self.tr.tr("no_expired_tasks"))
            empty.setObjectName("Muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.exp_layout.addSpacing(32)
            self.exp_layout.addWidget(empty)
            self.exp_layout.addStretch()
            return

        for rec in records:
            self.exp_layout.addWidget(self._build_expired_card(rec))
        self.exp_layout.addStretch()

    def _build_expired_card(self, rec: TaskExpirationRecord) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        ico = QLabel(rec.task_icon)
        ico.setStyleSheet("font-size: 22px;")
        layout.addWidget(ico)

        info = QVBoxLayout()
        info.setSpacing(4)

        top = QHBoxLayout()
        title_lbl = QLabel(rec.task_title)
        title_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        freq_lbl = QLabel(self.tr.tr(f"freq_{rec.task_frequency}"))
        freq_lbl.setObjectName("BlueTag")
        prio_lbl = QLabel(self.tr.tr(f"prio_{rec.task_priority}"))
        prio_lbl.setObjectName(_priority_object_name(rec.task_priority))

        top.addWidget(title_lbl)
        top.addSpacing(6)
        top.addWidget(freq_lbl)
        top.addWidget(prio_lbl)
        if rec.points_deducted > 0:
            pen_lbl = QLabel(self.tr.tr("points_deducted_label", pts=rec.points_deducted))
            pen_lbl.setObjectName("DangerTag")
            top.addWidget(pen_lbl)
        top.addStretch()
        info.addLayout(top)

        dt_exp = format_datetime_display(rec.applied_at)
        dl_str = format_datetime_display(rec.deadline_at) if rec.deadline_at else rec.period_key
        meta_lbl = QLabel(
            f"{self.tr.tr('expired_at_label', dt=dt_exp)}  •  {self.tr.tr('deadline_tag', dt=dl_str)}"
        )
        meta_lbl.setObjectName("Muted")
        info.addWidget(meta_lbl)
        layout.addLayout(info, 1)
        return card

    def _complete_task(self, task_id: int) -> None:
        try:
            new_balance = self.db.set_task_completed(self.user_id, task_id, True)
        except ValueError as exc:
            QMessageBox.warning(self, self.tr.tr("app_name"), str(exc))
            return
        self.on_points_changed(new_balance)
        self.on_tasks_changed()
        self.refresh()

    def _reopen_task(self, task_id: int) -> None:
        try:
            new_balance = self.db.set_task_completed(self.user_id, task_id, False)
            self.on_points_changed(new_balance)
            self.on_tasks_changed()
            self.refresh()
        except ValueError:
            pass

    def open_create_task(self) -> None:
        self._create_task()

    def focus_search(self) -> None:
        self.main_tabs.setCurrentIndex(0)
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _refresh_subtasks_list(self) -> None:
        while self.sub_layout.count() > 0:
            item = self.sub_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        subtasks = self.db.list_subtasks(self.user_id)
        if not subtasks:
            empty = QLabel(self.tr.tr("no_subtasks"))
            empty.setObjectName("Muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.sub_layout.addWidget(empty)
            self.sub_layout.addStretch()
            return

        for sub in subtasks:
            card = QFrame()
            card.setObjectName("Card")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(10)

            chk = QCheckBox(sub.title)
            chk.setChecked(sub.completed)
            chk.setStyleSheet("font-weight: 600;")
            chk.toggled.connect(
                lambda checked, sid=sub.id: self._toggle_subtask(sid, checked)
            )

            parent_lbl = QLabel(
                self.tr.tr("subtask_parent_label", icon=sub.task_icon, title=sub.task_title)
            )
            parent_lbl.setObjectName("BlueTag")

            dl_lbl = QLabel(
                self.tr.tr("deadline_tag", dt=format_datetime_display(sub.deadline_at))
                if sub.deadline_at
                else ""
            )
            dl_lbl.setObjectName("Muted")

            del_btn = QPushButton()
            del_btn.setIcon(QIcon(_TRASH_ICON_PATH))
            del_btn.setIconSize(QSize(14, 14))
            del_btn.setObjectName("DangerButton")
            del_btn.setFixedSize(28, 28)
            del_btn.setStyleSheet("padding: 0px;")
            del_btn.clicked.connect(lambda _=False, sid=sub.id: self._delete_subtask(sid))

            cl.addWidget(chk, 1)
            cl.addWidget(parent_lbl)
            if sub.deadline_at:
                cl.addWidget(dl_lbl)
            cl.addWidget(del_btn)
            self.sub_layout.addWidget(card)
        self.sub_layout.addStretch()

    def _toggle_subtask(self, subtask_id: int, completed: bool) -> None:
        self.db.set_subtask_completed(self.user_id, subtask_id, completed)
        self._refresh_active_cards()
        self._refresh_subtasks_list()

    def _delete_subtask(self, subtask_id: int) -> None:
        self.db.delete_subtask(self.user_id, subtask_id)
        self._refresh_active_cards()
        self._refresh_subtasks_list()

    def _create_task(self) -> None:
        dlg = TaskEditorDialog(self.tr, parent=self, db=self.db, user_id=self.user_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.values()
            subtasks = vals.pop("subtasks", [])
            created = self.db.create_task(self.user_id, **vals)
            if subtasks:
                self.db.replace_task_subtasks(self.user_id, created.id, subtasks)
            self.on_tasks_changed()
            self.refresh()

    def _edit_task(self, task: Task) -> None:
        dlg = TaskEditorDialog(
            self.tr, task=task, parent=self, db=self.db, user_id=self.user_id
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.values()
            subtasks = vals.pop("subtasks", [])
            self.db.update_task(self.user_id, task.id, **vals)
            self.db.replace_task_subtasks(self.user_id, task.id, subtasks)
            self.on_tasks_changed()
            self.refresh()

    def _delete_task(self, task: Task) -> None:
        reply = QMessageBox.question(
            self,
            self.tr.tr("confirm_delete_title"),
            self.tr.tr("confirm_delete_task", title=task.title),
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.db.delete_task(self.user_id, task.id)
            self.on_tasks_changed()
            self.refresh()
