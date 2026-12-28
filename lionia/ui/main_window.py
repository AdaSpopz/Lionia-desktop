"""Main application window for Lionia."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from lionia.config import AppConfig, load_app_config
from lionia.database import Database, User
from lionia.i18n import Translator
from lionia.notifications import NotificationManager, create_lionia_icon
from lionia.themes import build_stylesheet
from lionia.updater import UpdateInfo, download_and_verify_update
from lionia.ui.dashboard_view import DashboardView
from lionia.ui.focus_view import FocusView
from lionia.ui.schedule_view import ScheduleView
from lionia.ui.settings_view import SettingsView
from lionia.ui.store_view import StoreView
from lionia.ui.tasks_view import TasksView


class MainWindow(QMainWindow):
    """Primary desktop window for Lionia."""

    def __init__(
        self,
        db: Database,
        user: User,
        translator: Translator,
        notifier: NotificationManager,
        on_logout: Callable[[], None],
        on_restart: Optional[Callable[[], None]] = None,
        config: Optional[AppConfig] = None,
        get_sync_password: Optional[Callable[[], Optional[str]]] = None,
        set_sync_password: Optional[Callable[[str], None]] = None,
        on_before_close: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self.db = db
        self.user = user
        self.tr = translator
        self.notifier = notifier
        self.on_logout = on_logout
        self.on_restart = on_restart
        self.config = config or load_app_config()
        self.get_sync_password = get_sync_password
        self.set_sync_password = set_sync_password
        self.on_before_close = on_before_close
        self._online_update_info: Optional[UpdateInfo] = None
        self._force_quit = False

        settings = self.db.get_settings(user.id)
        self.tr.set_language(settings.language)
        self.theme_name = settings.theme

        self.setWindowIcon(create_lionia_icon())
        self.resize(1080, 700)
        self.setMinimumSize(720, 500)

        self._build_ui()
        self._apply_theme()
        self._retranslate()
        self.notifier.configure(
            user.id, settings.notify_enabled, settings.notify_interval_minutes
        )

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sidebar
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setMinimumWidth(190)
        self.sidebar.setMaximumWidth(230)
        sb_layout = QVBoxLayout(self.sidebar)
        sb_layout.setContentsMargins(16, 20, 16, 16)
        sb_layout.setSpacing(8)

        brand_lbl = QLabel("LIONIA")
        brand_lbl.setObjectName("BrandTitle")
        sb_layout.addWidget(brand_lbl)

        # User card
        user_card = QFrame()
        user_card.setObjectName("GoldCard")
        uc_layout = QVBoxLayout(user_card)
        uc_layout.setContentsMargins(12, 10, 12, 10)
        uc_layout.setSpacing(4)
        self.user_name_lbl = QLabel(self.user.display_name)
        self.user_name_lbl.setStyleSheet("font-weight: 700; font-size: 14px;")
        self.user_handle_lbl = QLabel(f"@{self.user.username}")
        self.user_handle_lbl.setObjectName("Muted")
        self.user_handle_lbl.setStyleSheet("font-size: 12px;")
        self.points_badge = QLabel()
        self.points_badge.setObjectName("PointsBadge")
        self.points_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        uc_layout.addWidget(self.user_name_lbl)
        uc_layout.addWidget(self.user_handle_lbl)
        uc_layout.addWidget(self.points_badge)
        sb_layout.addWidget(user_card)
        sb_layout.addSpacing(8)

        # Nav buttons
        self.nav_buttons: list[QPushButton] = []
        for idx in range(6):
            btn = QPushButton()
            btn.setObjectName("NavButton")
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            self.nav_buttons.append(btn)
            sb_layout.addWidget(btn)

        sb_layout.addStretch()

        self.logout_btn = QPushButton()
        self.logout_btn.setObjectName("DangerButton")
        self.logout_btn.clicked.connect(self._handle_logout)
        sb_layout.addWidget(self.logout_btn)

        root.addWidget(self.sidebar)

        # Right area: TopBar + Pages stack
        right_area = QWidget()
        right_layout = QVBoxLayout(right_area)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        tb_layout = QHBoxLayout(top_bar)
        tb_layout.setContentsMargins(16, 10, 16, 10)
        tb_layout.setSpacing(10)

        self.sidebar_toggle_btn = QPushButton("☰")
        self.sidebar_toggle_btn.setObjectName("IconButton")
        self.sidebar_toggle_btn.clicked.connect(self._toggle_sidebar)

        self.top_brand_lbl = QLabel("LIONIA")
        self.top_brand_lbl.setStyleSheet("font-weight: 700; letter-spacing: 1px;")
        self.top_brand_lbl.setVisible(False)

        self.quick_theme_btn = QPushButton()
        self.quick_theme_btn.clicked.connect(self._toggle_theme_quick)

        self.restart_notice_btn = QPushButton()
        self.restart_notice_btn.setObjectName("GoldButton")
        self.restart_notice_btn.setVisible(False)
        self.restart_notice_btn.clicked.connect(self._handle_restart)

        self.online_update_btn = QPushButton()
        self.online_update_btn.setObjectName("BlueButton")
        self.online_update_btn.setVisible(False)
        self.online_update_btn.clicked.connect(self._handle_online_update)

        self.homolog_badge = QLabel()
        self.homolog_badge.setObjectName("DangerTag")
        self.homolog_badge.setVisible(self.config.is_homolog)

        tb_layout.addWidget(self.sidebar_toggle_btn)
        tb_layout.addWidget(self.top_brand_lbl)
        tb_layout.addWidget(self.homolog_badge)
        tb_layout.addStretch()
        tb_layout.addWidget(self.online_update_btn)
        tb_layout.addWidget(self.restart_notice_btn)
        tb_layout.addWidget(self.quick_theme_btn)
        right_layout.addWidget(top_bar)

        # Pages stack
        self.stack = QStackedWidget()
        self.tasks_view = TasksView(
            self.db,
            self.tr,
            self.user.id,
            on_points_changed=self._update_points_display,
            on_tasks_changed=self._on_tasks_updated,
        )
        self.dashboard_view = DashboardView(
            self.db,
            self.tr,
            self.user.id,
        )
        self.focus_view = FocusView(
            self.db,
            self.tr,
            self.user.id,
            on_points_changed=self._update_points_display,
            on_session_completed=self._on_tasks_updated,
        )
        self.schedule_view = ScheduleView(
            self.db,
            self.tr,
            self.user.id,
            theme_name=self.theme_name,
        )
        self.store_view = StoreView(
            self.db,
            self.tr,
            self.user.id,
            on_points_changed=self._update_points_display,
        )
        self.settings_view = SettingsView(
            self.db,
            self.tr,
            self.user.id,
            on_settings_applied=self._on_settings_applied,
            on_test_notification=self.notifier.send_test_notification,
            on_points_changed=self._update_points_display,
            on_data_restored=self._on_data_restored,
            config=self.config,
            on_update_found=self.show_online_update,
            username=self.user.username,
            get_sync_password=self.get_sync_password,
            set_sync_password=self.set_sync_password,
        )

        self.stack.addWidget(self.tasks_view)
        self.stack.addWidget(self.dashboard_view)
        self.stack.addWidget(self.focus_view)
        self.stack.addWidget(self.schedule_view)
        self.stack.addWidget(self.store_view)
        self.stack.addWidget(self.settings_view)
        right_layout.addWidget(self.stack, 1)
        root.addWidget(right_area, 1)

        self._setup_shortcuts()
        self._switch_page(0)
        self._update_points_display(self.user.points_balance)

    def _setup_shortcuts(self) -> None:
        self.shortcuts: list[QShortcut] = []
        for idx in range(6):
            sc = QShortcut(QKeySequence(f"Ctrl+{idx + 1}"), self)
            sc.activated.connect(lambda i=idx: self._switch_page(i))
            self.shortcuts.append(sc)

        bindings = [
            ("Ctrl+N", self._shortcut_new_task),
            ("Ctrl+F", self._shortcut_search_tasks),
            ("Ctrl+B", self._toggle_sidebar),
            ("Ctrl+T", self._toggle_theme_quick),
            ("Ctrl+Space", self._shortcut_focus_toggle),
            ("Ctrl+,", lambda: self._switch_page(5)),
        ]
        for seq, handler in bindings:
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(handler)
            self.shortcuts.append(sc)

    def _shortcut_new_task(self) -> None:
        self._switch_page(0)
        self.tasks_view.open_create_task()

    def _shortcut_search_tasks(self) -> None:
        self._switch_page(0)
        self.tasks_view.focus_search()

    def _shortcut_focus_toggle(self) -> None:
        if self.stack.currentWidget() is self.focus_view:
            self.focus_view.toggle_start_pause()
        else:
            self._switch_page(2)

    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 1:
            self.dashboard_view.refresh()
        elif index == 2:
            self.focus_view.refresh()
        elif index == 3:
            self.schedule_view.refresh()
        elif index == 4:
            self.store_view.refresh()

    def _update_points_display(self, points: int) -> None:
        self.user.points_balance = points
        self.points_badge.setText(self.tr.tr("points_badge", pts=points))
        current = self.stack.currentWidget()
        if current is self.store_view:
            self.store_view.refresh()
        elif current is self.dashboard_view:
            self.dashboard_view.refresh()

    def _on_data_restored(self) -> None:
        user = self.db.get_user(self.user.id)
        if user is not None:
            self.user = user
        self.settings_view.load_from_db()
        s = self.db.get_settings(self.user.id)
        self._on_settings_applied(
            s.language, s.theme, s.notify_enabled, s.notify_interval_minutes
        )
        self.tasks_view.refresh()
        self._update_points_display(self.user.points_balance)
        self._on_tasks_updated()

    def _on_tasks_updated(self) -> None:
        current = self.stack.currentWidget()
        if current is self.schedule_view:
            self.schedule_view.refresh()
        elif current is self.dashboard_view:
            self.dashboard_view.refresh()
        elif current is self.focus_view:
            self.focus_view.refresh()

    def _apply_theme(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.theme_name))
        if hasattr(self, "schedule_view"):
            self.schedule_view.set_theme(self.theme_name)

    def _toggle_sidebar(self) -> None:
        visible = self.sidebar.isHidden()
        self.sidebar.setVisible(visible)
        self.top_brand_lbl.setVisible(not visible)

    def _toggle_theme_quick(self) -> None:
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self.db.update_settings(self.user.id, theme=self.theme_name)
        self.settings_view.load_from_db()
        self._apply_theme()
        self._retranslate()

    def _on_settings_applied(
        self, language: str, theme: str, notify_enabled: bool, interval_minutes: int
    ) -> None:
        self.tr.set_language(language)
        self.theme_name = theme
        self._apply_theme()
        self._retranslate()
        self.notifier.refresh_language()
        self.notifier.configure(self.user.id, notify_enabled, interval_minutes)

    def _retranslate(self) -> None:
        self.setWindowTitle(f"{self.tr.tr('app_name')} — {self.user.display_name}")
        nav_keys = (
            "nav_tasks",
            "nav_dashboard",
            "nav_focus",
            "nav_schedule",
            "nav_store",
            "nav_settings",
        )
        for btn, key in zip(self.nav_buttons, nav_keys):
            btn.setText(self.tr.tr(key))

        self.sidebar_toggle_btn.setToolTip(self.tr.tr("toggle_sidebar_tooltip"))
        self.quick_theme_btn.setText(
            self.tr.tr("theme_btn_dark")
            if self.theme_name == "dark"
            else self.tr.tr("theme_btn_light")
        )
        self.logout_btn.setText(self.tr.tr("logout_btn"))
        self.homolog_badge.setText(self.tr.tr("env_homolog_badge"))
        self.restart_notice_btn.setText(self.tr.tr("restart_update_btn"))
        if self._online_update_info is not None:
            self.online_update_btn.setText(
                self.tr.tr("online_update_btn", ver=self._online_update_info.version)
            )
        self.points_badge.setText(
            self.tr.tr("points_badge", pts=self.user.points_balance)
        )

        self.tasks_view.retranslate()
        self.dashboard_view.retranslate()
        self.focus_view.retranslate()
        self.schedule_view.retranslate()
        self.store_view.retranslate()
        self.settings_view.retranslate()

    def show_online_update(self, info: UpdateInfo) -> None:
        self._online_update_info = info
        self.online_update_btn.setText(
            self.tr.tr("online_update_btn", ver=info.version)
        )
        self.online_update_btn.setVisible(True)

    def _handle_online_update(self) -> None:
        if self._online_update_info is None:
            return
        info = self._online_update_info
        reply = QMessageBox.question(
            self,
            self.tr.tr("app_name"),
            self.tr.tr("update_found_msg", ver=info.version, notes=info.notes),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self,
            self.tr.tr("app_name"),
            f"Lionia-{info.version}.exe",
            "Executable (*.exe);;All Files (*)",
        )
        if not dest:
            return
        try:
            saved = download_and_verify_update(info, Path(dest))
            QMessageBox.information(
                self,
                self.tr.tr("app_name"),
                self.tr.tr("update_downloaded_msg", path=str(saved)),
            )
        except Exception as exc:
            QMessageBox.warning(self, self.tr.tr("app_name"), str(exc))

    def show_restart_notice(self) -> None:
        self.restart_notice_btn.setVisible(True)

    def _handle_restart(self) -> None:
        if self.on_restart is not None:
            self.on_restart()

    def _stop_timers(self) -> None:
        self.tasks_view._expiry_timer.stop()
        self.focus_view._timer.stop()
        self.focus_view.close_mini_window()

    def _handle_logout(self) -> None:
        self.notifier.configure(None, False, 60)
        self._stop_timers()
        self._force_quit = True
        self.close()
        self.on_logout()

    def force_quit(self) -> None:
        self._stop_timers()
        self._force_quit = True
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_quit and self.notifier.tray.isVisible():
            if self.on_before_close is not None:
                self.on_before_close()
            # Minimize to tray so Windows notifications keep running
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)
