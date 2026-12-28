"""Integrated Schedule / Agenda view with themed calendar and task mapping for Lionia."""

from __future__ import annotations

from datetime import date
from typing import Callable, Optional

from PySide6.QtCore import QDate, QEvent, QObject, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF, QTextCharFormat, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCalendarWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from lionia.database import Database, Task
from lionia.i18n import Translator
from lionia.themes import get_palette


def tasks_for_date(tasks: list[Task], target_date: QDate) -> list[Task]:
    """Return all tasks that occur on target_date (exact date, deadline, or recurrence)."""
    matched: list[Task] = []
    seen_ids: set[int] = set()

    for task in tasks:
        start_qd = QDate.fromString(task.scheduled_date, "yyyy-MM-dd")
        dl_qd = (
            QDate.fromString(task.deadline_at[:10], "yyyy-MM-dd")
            if task.deadline_at
            else QDate()
        )

        applies = False
        if start_qd.isValid() and target_date == start_qd:
            applies = True
        elif dl_qd.isValid() and target_date == dl_qd:
            applies = True
        elif task.is_recurring and start_qd.isValid() and target_date > start_qd:
            if task.frequency == "daily":
                applies = True
            elif task.frequency == "weekly":
                if task.weekdays:
                    applies = target_date.dayOfWeek() in task.weekdays
                else:
                    applies = target_date.dayOfWeek() == start_qd.dayOfWeek()
            elif task.frequency == "monthly":
                applies = target_date.day() == start_qd.day()
            elif task.frequency == "annual":
                applies = (
                    target_date.month() == start_qd.month()
                    and target_date.day() == start_qd.day()
                )

        if applies and task.id not in seen_ids:
            seen_ids.add(task.id)
            matched.append(task)

    return matched


class LioniaCalendar(QCalendarWidget):
    """Themed QCalendarWidget that renders task indicators inside corresponding day cells."""

    def __init__(
        self, theme_name: str = "dark", parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(parent)
        self.theme_name = theme_name
        self._tasks: list[Task] = []
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(
            QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader
        )
        self._apply_weekday_formats()
        self._disable_calendar_scroll()

    def _disable_calendar_scroll(self) -> None:
        self.installEventFilter(self)
        for child in self.findChildren(QWidget):
            child.installEventFilter(self)
        cal_view = self.findChild(QTableView, "qt_calendar_calendarview")
        if cal_view is not None:
            cal_view.viewport().installEventFilter(self)
            cal_view.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            cal_view.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.accept()

    @staticmethod
    def _make_arrow_icon(color_hex: str, direction: str) -> QIcon:
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(
            QColor(color_hex),
            2.2,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        if direction == "left":
            painter.drawPolyline(
                QPolygonF([QPointF(10.5, 3.0), QPointF(5.5, 8.0), QPointF(10.5, 13.0)])
            )
        else:
            painter.drawPolyline(
                QPolygonF([QPointF(5.5, 3.0), QPointF(10.5, 8.0), QPointF(5.5, 13.0)])
            )
        painter.end()
        return QIcon(pm)

    def set_theme(self, theme_name: str) -> None:
        self.theme_name = theme_name
        self._apply_weekday_formats()
        self.updateCells()

    def set_tasks(self, tasks: list[Task]) -> None:
        self._tasks = tasks
        self.updateCells()

    def _apply_weekday_formats(self) -> None:
        p = get_palette(self.theme_name)
        header_fmt = QTextCharFormat()
        header_fmt.setForeground(QColor(p.gold))
        header_fmt.setBackground(QColor(p.bg_secondary))
        header_fmt.setFontWeight(QFont.Weight.Bold)
        self.setHeaderTextFormat(header_fmt)

        weekend_fmt = QTextCharFormat()
        weekend_fmt.setForeground(QColor(p.blue))
        self.setWeekdayTextFormat(Qt.DayOfWeek.Saturday, weekend_fmt)
        self.setWeekdayTextFormat(Qt.DayOfWeek.Sunday, weekend_fmt)

        prev_btn = self.findChild(QToolButton, "qt_calendar_prevmonth")
        next_btn = self.findChild(QToolButton, "qt_calendar_nextmonth")
        if prev_btn is not None:
            prev_btn.setIcon(self._make_arrow_icon(p.gold, "left"))
        if next_btn is not None:
            next_btn.setIcon(self._make_arrow_icon(p.gold, "right"))

    def paintCell(self, painter: QPainter, rect: QRect, qdate: QDate) -> None:
        p = get_palette(self.theme_name)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        in_month = (
            qdate.month() == self.monthShown() and qdate.year() == self.yearShown()
        )
        is_selected = qdate == self.selectedDate()
        is_today = qdate == QDate.currentDate()

        cell_rect = rect.adjusted(2, 2, -2, -2)

        # Background
        if is_selected:
            bg = QColor(p.gold)
            bg.setAlpha(42)
            painter.setBrush(bg)
            painter.setPen(QPen(QColor(p.gold), 2))
        elif is_today:
            bg = QColor(p.blue)
            bg.setAlpha(32)
            painter.setBrush(bg)
            painter.setPen(QPen(QColor(p.blue), 1.5))
        else:
            painter.setBrush(QColor(p.bg_card if in_month else p.bg_secondary))
            painter.setPen(QPen(QColor(p.border), 0.7))

        painter.drawRoundedRect(cell_rect, 6, 6)

        # Day number
        if is_selected:
            day_color = QColor(p.gold)
        elif is_today:
            day_color = QColor(p.blue)
        elif in_month:
            day_color = QColor(p.text_primary)
        else:
            day_color = QColor(p.text_secondary)

        painter.setPen(day_color)
        day_font = QFont("Segoe UI", 10, QFont.Weight.Bold if (is_selected or is_today) else QFont.Weight.DemiBold)
        painter.setFont(day_font)
        num_rect = QRect(cell_rect.left() + 6, cell_rect.top() + 3, cell_rect.width() - 10, 18)
        painter.drawText(num_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, str(qdate.day()))

        painter.restore()


class ScheduleView(QWidget):
    """Compiled agenda with themed calendar, day tasks, frequency summary, and Windows reminder status."""

    def __init__(
        self,
        db: Database,
        translator: Translator,
        user_id: int,
        theme_name: str = "dark",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.user_id = user_id
        self.theme_name = theme_name

        self._build_ui()
        self.retranslate()
        self.refresh()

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

        body = QSplitter(Qt.Orientation.Horizontal)

        # Left column: Themed Calendar + Reminder card
        left_widget = QWidget()
        left_col = QVBoxLayout(left_widget)
        left_col.setContentsMargins(0, 0, 6, 0)
        left_col.setSpacing(12)

        cal_card = QFrame()
        cal_card.setObjectName("Card")
        cal_layout = QVBoxLayout(cal_card)
        cal_layout.setContentsMargins(10, 10, 10, 10)
        self.calendar = LioniaCalendar(theme_name=self.theme_name)
        self.calendar.setMinimumHeight(300)
        self.calendar.selectionChanged.connect(lambda: self._refresh_day_list())
        cal_layout.addWidget(self.calendar)
        left_col.addWidget(cal_card, 1)

        # Right column: Selected Day Tasks + Frequency Summary
        right_widget = QWidget()
        right_col = QVBoxLayout(right_widget)
        right_col.setContentsMargins(6, 0, 0, 0)
        right_col.setSpacing(12)

        day_card = QFrame()
        day_card.setObjectName("Card")
        d_layout = QVBoxLayout(day_card)
        d_layout.setContentsMargins(14, 14, 14, 14)
        self.day_title_lbl = QLabel()
        self.day_title_lbl.setObjectName("SectionTitle")
        d_layout.addWidget(self.day_title_lbl)

        self.day_scroll = QScrollArea()
        self.day_scroll.setWidgetResizable(True)
        self.day_container = QWidget()
        self.day_layout = QVBoxLayout(self.day_container)
        self.day_layout.setContentsMargins(0, 4, 4, 0)
        self.day_layout.setSpacing(8)
        self.day_scroll.setWidget(self.day_container)
        d_layout.addWidget(self.day_scroll, 1)
        right_col.addWidget(day_card, 2)

        summary_card = QFrame()
        summary_card.setObjectName("Card")
        s_layout = QVBoxLayout(summary_card)
        s_layout.setContentsMargins(14, 14, 14, 14)
        self.summary_title_lbl = QLabel()
        self.summary_title_lbl.setObjectName("SectionTitle")
        s_layout.addWidget(self.summary_title_lbl)
        self.summary_labels: dict[str, QLabel] = {}
        for freq in ("daily", "weekly", "monthly", "annual"):
            lbl = QLabel()
            self.summary_labels[freq] = lbl
            s_layout.addWidget(lbl)
        right_col.addWidget(summary_card, 1)

        body.addWidget(left_widget)
        body.addWidget(right_widget)
        body.setStretchFactor(0, 1)
        body.setStretchFactor(1, 1)
        root.addWidget(body, 1)

    def set_theme(self, theme_name: str) -> None:
        self.theme_name = theme_name
        self.calendar.set_theme(theme_name)

    def retranslate(self) -> None:
        self.header_lbl.setText(self.tr.tr("schedule_header"))
        self.subtitle_lbl.setText(self.tr.tr("schedule_subtitle"))
        self.summary_title_lbl.setText(self.tr.tr("all_upcoming_tasks"))
        self.refresh()

    def refresh(self) -> None:
        tasks = self.db.list_tasks(self.user_id)
        self.calendar.set_tasks(tasks)
        self._refresh_day_list()
        self._refresh_summary(tasks)

    def _refresh_day_list(self, _tasks: Optional[list[Task]] = None) -> None:
        selected_qd = self.calendar.selectedDate()
        selected_py = date(selected_qd.year(), selected_qd.month(), selected_qd.day())
        tasks = self.db.list_tasks(self.user_id, ref_date=selected_py)
        selected_str = selected_qd.toString("dd/MM/yyyy")
        self.day_title_lbl.setText(
            self.tr.tr("selected_day_tasks", date=selected_str)
        )

        while self.day_layout.count() > 0:
            item = self.day_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        day_tasks = tasks_for_date(tasks, selected_qd)
        if not day_tasks:
            empty = QLabel(self.tr.tr("no_tasks_day"))
            empty.setObjectName("Muted")
            self.day_layout.addWidget(empty)
            self.day_layout.addStretch()
            return

        today_py = date.today()
        prio_obj = {"low": "PrioLow", "medium": "PrioMedium", "high": "PrioHigh"}
        for task in day_tasks:
            row_frame = QFrame()
            row_frame.setObjectName("Card")
            rl = QHBoxLayout(row_frame)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(8)

            ico_lbl = QLabel(task.icon)
            ico_lbl.setStyleSheet("font-size: 16px;")

            time_str = f"[{task.scheduled_time}] " if task.scheduled_time else ""
            t_lbl = QLabel(f"{time_str}{task.title}")
            t_lbl.setWordWrap(True)
            t_lbl.setStyleSheet("font-weight: 600;")

            freq_lbl = QLabel(self.tr.tr(f"freq_{task.frequency}"))
            freq_lbl.setObjectName("BlueTag")

            prio_lbl = QLabel(self.tr.tr(f"prio_{task.priority}"))
            prio_lbl.setObjectName(prio_obj.get(task.priority, "PrioMedium"))

            if task.completed_current_period:
                status_lbl = QLabel(self.tr.tr("day_status_completed"))
                status_lbl.setObjectName("BlueTag")
            elif task.expired_current_period:
                status_lbl = QLabel(self.tr.tr("day_status_expired"))
                status_lbl.setObjectName("DangerTag")
            elif selected_py < today_py:
                status_lbl = QLabel(self.tr.tr("day_status_missed"))
                status_lbl.setObjectName("DangerTag")
            else:
                status_lbl = QLabel(self.tr.tr("task_pts_tag", pts=task.points))
                status_lbl.setObjectName("GoldTag")

            rl.addWidget(ico_lbl)
            rl.addWidget(t_lbl, 1)
            rl.addWidget(freq_lbl)
            rl.addWidget(prio_lbl)
            rl.addWidget(status_lbl)
            self.day_layout.addWidget(row_frame)

        self.day_layout.addStretch()

    def _refresh_summary(self, tasks: list[Task]) -> None:
        for freq, lbl in self.summary_labels.items():
            subset = [t for t in tasks if t.frequency == freq]
            done = sum(1 for t in subset if t.completed_current_period)
            lbl.setText(
                f"• {self.tr.tr(f'freq_{freq}')}: {done}/{len(subset)} "
                f"({self.tr.tr('task_completed').lower()})"
            )
