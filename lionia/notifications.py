"""Windows System Tray and periodic task notification manager for Lionia."""

from __future__ import annotations

from datetime import datetime
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from lionia.database import Database, _parse_iso_datetime
from lionia.i18n import Translator


def create_lionia_icon() -> QIcon:
    """Create a crisp Lionia emblem icon in Black, Gold, and Blue."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Outer black circle with gold border
    painter.setBrush(QColor("#0B0D12"))
    painter.setPen(QColor("#D4AF37"))
    painter.drawEllipse(3, 3, size - 6, size - 6)

    # Inner blue accent ring
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QColor("#2563EB"))
    painter.drawEllipse(8, 8, size - 16, size - 16)

    # Gold "L" monogram
    painter.setPen(QColor("#D4AF37"))
    font = QFont("Segoe UI", 28, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "L")
    painter.end()

    return QIcon(pixmap)


class NotificationManager(QObject):
    """Manages Windows system tray icon and periodic task reminders."""

    def __init__(
        self,
        db: Database,
        translator: Translator,
        on_show_window: Callable[[], None],
        on_quit: Callable[[], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.on_show_window = on_show_window
        self.on_quit = on_quit
        self.user_id: Optional[int] = None

        self.icon = create_lionia_icon()
        self.tray = QSystemTrayIcon(self.icon, self)
        self.tray.setToolTip("Lionia")

        self.menu = QMenu()
        self.act_show = QAction(self.tr.tr("tray_show"), self.menu)
        self.act_check = QAction(self.tr.tr("tray_notify_now"), self.menu)
        self.act_quit = QAction(self.tr.tr("tray_quit"), self.menu)

        self.act_show.triggered.connect(self.on_show_window)
        self.act_check.triggered.connect(self.notify_pending_tasks)
        self.act_quit.triggered.connect(self.on_quit)

        self.menu.addAction(self.act_show)
        self.menu.addAction(self.act_check)
        self.menu.addSeparator()
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.notify_pending_tasks)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.on_show_window()

    def refresh_language(self) -> None:
        self.act_show.setText(self.tr.tr("tray_show"))
        self.act_check.setText(self.tr.tr("tray_notify_now"))
        self.act_quit.setText(self.tr.tr("tray_quit"))

    def configure(self, user_id: Optional[int], enabled: bool, interval_minutes: int) -> None:
        self.user_id = user_id
        self.timer.stop()
        if user_id is not None and enabled and interval_minutes > 0:
            self.timer.start(max(1, interval_minutes) * 60_000)

    def notify_pending_tasks(self) -> None:
        if self.user_id is None or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        now = datetime.now()
        self.db.apply_expired_penalties(self.user_id, now_dt=now)
        tasks = self.db.list_tasks(self.user_id, ref_date=now.date())
        pending = []
        for t in tasks:
            if t.completed_current_period or t.expired_current_period:
                continue
            if not t.is_recurring and t.deadline_at:
                dl_dt = _parse_iso_datetime(t.deadline_at)
                if dl_dt is not None and now >= dl_dt:
                    continue
            pending.append(t)
        title = self.tr.tr("notif_title")
        if pending:
            next_title = pending[0].title
            body = self.tr.tr(
                "notif_body_pending", count=len(pending), next_task=next_title
            )
        else:
            body = self.tr.tr("notif_body_all_done")
        self.tray.showMessage(
            title, body, QSystemTrayIcon.MessageIcon.Information, 7000
        )

    def send_test_notification(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.showMessage(
                self.tr.tr("notif_title"),
                self.tr.tr("notif_test_body"),
                QSystemTrayIcon.MessageIcon.Information,
                5000,
            )
