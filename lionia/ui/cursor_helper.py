"""Global event filter to apply ForbiddenCursor to all disabled widgets."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QWidget


class DisabledCursorFilter(QObject):
    """Sets ForbiddenCursor on disabled widgets and restores default cursor when enabled."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if isinstance(watched, QWidget):
            etype = event.type()
            if etype in (
                QEvent.Type.EnabledChange,
                QEvent.Type.Show,
                QEvent.Type.Polish,
                QEvent.Type.Enter,
            ):
                if not watched.isEnabled():
                    if watched.cursor().shape() != Qt.CursorShape.ForbiddenCursor:
                        watched.setCursor(Qt.CursorShape.ForbiddenCursor)
                elif watched.cursor().shape() == Qt.CursorShape.ForbiddenCursor:
                    watched.unsetCursor()
        return super().eventFilter(watched, event)


def install_disabled_cursor_filter(app: QApplication) -> DisabledCursorFilter:
    """Install DisabledCursorFilter once on the QApplication instance."""
    existing = getattr(app, "_lionia_disabled_cursor_filter", None)
    if existing is not None:
        return existing
    flt = DisabledCursorFilter(app)
    app.installEventFilter(flt)
    setattr(app, "_lionia_disabled_cursor_filter", flt)
    return flt
