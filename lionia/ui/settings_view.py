"""Settings view for Lionia (language, theme, Windows notifications, security info)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from lionia.config import AppConfig, load_app_config
from lionia.database import Database
from lionia.i18n import Translator
from lionia.startup import is_windows_startup_enabled, set_windows_startup
from lionia.sync import SupabaseSyncClient, SyncWorker
from lionia.updater import UpdateCheckWorker, UpdateInfo


class SettingsView(QWidget):
    """User preferences view."""

    def __init__(
        self,
        db: Database,
        translator: Translator,
        user_id: int,
        on_settings_applied: Callable[[str, str, bool, int], None],
        on_test_notification: Callable[[], None],
        on_points_changed: Optional[Callable[[int], None]] = None,
        on_data_restored: Optional[Callable[[], None]] = None,
        config: Optional[AppConfig] = None,
        on_update_found: Optional[Callable[[UpdateInfo], None]] = None,
        username: str = "",
        get_sync_password: Optional[Callable[[], Optional[str]]] = None,
        set_sync_password: Optional[Callable[[str], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.user_id = user_id
        self.on_settings_applied = on_settings_applied
        self.on_test_notification = on_test_notification
        self.on_points_changed = on_points_changed
        self.on_data_restored = on_data_restored
        self.config = config or load_app_config()
        self.on_update_found = on_update_found
        self._username = username
        self.get_sync_password = get_sync_password
        self.set_sync_password = set_sync_password
        self._sync_worker: Optional[SyncWorker] = None
        self._update_worker: Optional[UpdateCheckWorker] = None

        self._build_ui()
        self.load_from_db()
        self.retranslate()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(14)

        self.header_lbl = QLabel()
        self.header_lbl.setObjectName("PageTitle")
        self.subtitle_lbl = QLabel()
        self.subtitle_lbl.setObjectName("Muted")
        root.addWidget(self.header_lbl)
        root.addWidget(self.subtitle_lbl)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # --- Tab 0: General ---
        gen_scroll = QScrollArea()
        gen_scroll.setWidgetResizable(True)
        gen_container = QWidget()
        gen_layout = QVBoxLayout(gen_container)
        gen_layout.setContentsMargins(12, 12, 12, 12)
        gen_layout.setSpacing(14)

        # Appearance & Language card
        app_card = QFrame()
        app_card.setObjectName("Card")
        al = QVBoxLayout(app_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(10)

        self.app_sec_lbl = QLabel()
        self.app_sec_lbl.setObjectName("SectionTitle")
        al.addWidget(self.app_sec_lbl)

        row_lang = QHBoxLayout()
        self.lang_lbl = QLabel()
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Português (PT-BR)", "pt_BR")
        self.lang_combo.addItem("English (ENG)", "en_US")
        row_lang.addWidget(self.lang_lbl, 1)
        row_lang.addWidget(self.lang_combo, 1)
        al.addLayout(row_lang)

        row_theme = QHBoxLayout()
        self.theme_lbl = QLabel()
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("", "dark")
        self.theme_combo.addItem("", "light")
        row_theme.addWidget(self.theme_lbl, 1)
        row_theme.addWidget(self.theme_combo, 1)
        al.addLayout(row_theme)

        root_target = gen_layout
        root_target.addWidget(app_card)

        # Notifications card
        notif_card = QFrame()
        notif_card.setObjectName("Card")
        nl = QVBoxLayout(notif_card)
        nl.setContentsMargins(16, 14, 16, 14)
        nl.setSpacing(10)

        self.notif_sec_lbl = QLabel()
        self.notif_sec_lbl.setObjectName("SectionTitle")
        nl.addWidget(self.notif_sec_lbl)

        self.notify_chk = QCheckBox()
        nl.addWidget(self.notify_chk)

        row_int = QHBoxLayout()
        self.interval_lbl = QLabel()
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 1440)
        self.interval_spin.setSingleStep(15)
        row_int.addWidget(self.interval_lbl, 1)
        row_int.addWidget(self.interval_spin, 1)
        nl.addLayout(row_int)

        self.test_btn = QPushButton()
        self.test_btn.setObjectName("BlueButton")
        self.test_btn.clicked.connect(self.on_test_notification)
        nl.addWidget(self.test_btn)

        gen_layout.addWidget(notif_card)

        # Deduct points card (subtraction only)
        deduct_card = QFrame()
        deduct_card.setObjectName("Card")
        dl = QVBoxLayout(deduct_card)
        dl.setContentsMargins(16, 14, 16, 14)
        dl.setSpacing(8)
        self.deduct_title_lbl = QLabel()
        self.deduct_title_lbl.setObjectName("SectionTitle")
        self.deduct_desc_lbl = QLabel()
        self.deduct_desc_lbl.setObjectName("Muted")
        self.deduct_desc_lbl.setWordWrap(True)
        dl.addWidget(self.deduct_title_lbl)
        dl.addWidget(self.deduct_desc_lbl)

        deduct_row = QHBoxLayout()
        self.deduct_lbl = QLabel()
        self.deduct_spin = QSpinBox()
        self.deduct_spin.setRange(1, 1000000)
        self.deduct_spin.setSingleStep(5)
        self.deduct_spin.setValue(10)
        self.deduct_btn = QPushButton()
        self.deduct_btn.setObjectName("DangerButton")
        self.deduct_btn.clicked.connect(self._deduct_points)
        deduct_row.addWidget(self.deduct_lbl, 1)
        deduct_row.addWidget(self.deduct_spin)
        deduct_row.addWidget(self.deduct_btn)
        dl.addLayout(deduct_row)
        gen_layout.addWidget(deduct_card)

        # Security card
        sec_card = QFrame()
        sec_card.setObjectName("GoldCard")
        sl = QVBoxLayout(sec_card)
        sl.setContentsMargins(16, 14, 16, 14)
        sl.setSpacing(6)
        self.sec_title_lbl = QLabel()
        self.sec_title_lbl.setObjectName("SectionTitle")
        self.sec_info_lbl = QLabel()
        self.sec_info_lbl.setObjectName("Muted")
        self.sec_info_lbl.setWordWrap(True)
        sl.addWidget(self.sec_title_lbl)
        sl.addWidget(self.sec_info_lbl)
        gen_layout.addWidget(sec_card)

        # Windows Startup card
        startup_card = QFrame()
        startup_card.setObjectName("Card")
        stl = QVBoxLayout(startup_card)
        stl.setContentsMargins(16, 14, 16, 14)
        stl.setSpacing(8)
        self.startup_title_lbl = QLabel()
        self.startup_title_lbl.setObjectName("SectionTitle")
        self.startup_chk = QCheckBox()
        self.startup_chk.toggled.connect(self._on_startup_toggled)
        stl.addWidget(self.startup_title_lbl)
        stl.addWidget(self.startup_chk)
        gen_layout.addWidget(startup_card)

        # Backup & Restore card
        backup_card = QFrame()
        backup_card.setObjectName("Card")
        bl = QVBoxLayout(backup_card)
        bl.setContentsMargins(16, 14, 16, 14)
        bl.setSpacing(8)
        self.backup_title_lbl = QLabel()
        self.backup_title_lbl.setObjectName("SectionTitle")
        self.backup_desc_lbl = QLabel()
        self.backup_desc_lbl.setObjectName("Muted")
        self.backup_desc_lbl.setWordWrap(True)
        bl.addWidget(self.backup_title_lbl)
        bl.addWidget(self.backup_desc_lbl)
        bk_btns = QHBoxLayout()
        self.export_btn = QPushButton()
        self.export_btn.setObjectName("BlueButton")
        self.export_btn.clicked.connect(self._export_backup)
        self.import_btn = QPushButton()
        self.import_btn.clicked.connect(self._import_backup)
        bk_btns.addWidget(self.export_btn)
        bk_btns.addWidget(self.import_btn)
        bk_btns.addStretch()
        bl.addLayout(bk_btns)
        gen_layout.addWidget(backup_card)

        # Cloud Sync (Supabase E2E) & Online Updates card
        cloud_card = QFrame()
        cloud_card.setObjectName("Card")
        cl = QVBoxLayout(cloud_card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)
        self.cloud_title_lbl = QLabel()
        self.cloud_title_lbl.setObjectName("SectionTitle")
        self.cloud_env_lbl = QLabel()
        self.cloud_env_lbl.setObjectName("Muted")
        cl.addWidget(self.cloud_title_lbl)
        cl.addWidget(self.cloud_env_lbl)

        self.cloud_unconf_lbl = QLabel()
        self.cloud_unconf_lbl.setObjectName("Muted")
        self.cloud_unconf_lbl.setWordWrap(True)
        self.cloud_unconf_lbl.setVisible(not self.config.cloud_configured)
        cl.addWidget(self.cloud_unconf_lbl)

        self.cloud_account_lbl = QLabel()
        self.cloud_account_lbl.setObjectName("Muted")
        cl.addWidget(self.cloud_account_lbl)

        cloud_btns = QHBoxLayout()
        self.cloud_sync_btn = QPushButton()
        self.cloud_sync_btn.setObjectName("GoldButton")
        self.cloud_sync_btn.setEnabled(self.config.cloud_configured)
        self.cloud_sync_btn.clicked.connect(self._start_cloud_sync)
        self.update_check_btn = QPushButton()
        self.update_check_btn.setObjectName("BlueButton")
        self.update_check_btn.setEnabled(bool(self.config.update_manifest_url))
        self.update_check_btn.clicked.connect(self._check_updates_now)
        cloud_btns.addWidget(self.cloud_sync_btn)
        cloud_btns.addStretch()
        cloud_btns.addWidget(self.update_check_btn)
        cl.addLayout(cloud_btns)
        gen_layout.addWidget(cloud_card)

        # Save button
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("GoldButton")
        self.save_btn.clicked.connect(self._save)
        btn_row.addWidget(self.save_btn)
        gen_layout.addLayout(btn_row)
        gen_layout.addStretch()

        gen_scroll.setWidget(gen_container)

        # --- Tab 1: Shortcuts Glossary ---
        sc_tab = QWidget()
        sc_layout = QVBoxLayout(sc_tab)
        sc_layout.setContentsMargins(12, 12, 12, 12)
        sc_layout.setSpacing(10)

        self.sc_title_lbl = QLabel()
        self.sc_title_lbl.setObjectName("SectionTitle")
        self.sc_sub_lbl = QLabel()
        self.sc_sub_lbl.setObjectName("Muted")
        self.sc_sub_lbl.setWordWrap(True)
        sc_layout.addWidget(self.sc_title_lbl)
        sc_layout.addWidget(self.sc_sub_lbl)

        self.shortcuts_table = QTableWidget(12, 2)
        self.shortcuts_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.shortcuts_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.shortcuts_table.verticalHeader().setVisible(False)
        self.shortcuts_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.shortcuts_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        sc_layout.addWidget(self.shortcuts_table, 1)

        self.tabs.addTab(gen_scroll, "")
        self.tabs.addTab(sc_tab, "")

    def load_from_db(self) -> None:
        s = self.db.get_settings(self.user_id)
        idx_l = self.lang_combo.findData(s.language)
        if idx_l >= 0:
            self.lang_combo.setCurrentIndex(idx_l)
        idx_t = self.theme_combo.findData(s.theme)
        if idx_t >= 0:
            self.theme_combo.setCurrentIndex(idx_t)
        self.notify_chk.setChecked(s.notify_enabled)
        self.interval_spin.setValue(s.notify_interval_minutes)
        self.startup_chk.blockSignals(True)
        self.startup_chk.setChecked(is_windows_startup_enabled())
        self.startup_chk.blockSignals(False)

    def retranslate(self) -> None:
        self.header_lbl.setText(self.tr.tr("settings_header"))
        self.subtitle_lbl.setText(self.tr.tr("settings_subtitle"))
        self.app_sec_lbl.setText(self.tr.tr("appearance_section"))
        self.lang_lbl.setText(self.tr.tr("language_label"))
        self.theme_lbl.setText(self.tr.tr("theme_label"))
        self.theme_combo.setItemText(0, self.tr.tr("theme_dark"))
        self.theme_combo.setItemText(1, self.tr.tr("theme_light"))
        self.notif_sec_lbl.setText(self.tr.tr("notifications_section"))
        self.notify_chk.setText(self.tr.tr("notify_enable_chk"))
        self.interval_lbl.setText(self.tr.tr("notify_interval_label"))
        self.test_btn.setText(self.tr.tr("test_notify_btn"))
        self.sec_title_lbl.setText(self.tr.tr("security_section"))
        self.sec_info_lbl.setText(self.tr.tr("security_info"))
        self.deduct_title_lbl.setText(self.tr.tr("deduct_points_section"))
        self.deduct_desc_lbl.setText(self.tr.tr("deduct_points_desc"))
        self.deduct_lbl.setText(self.tr.tr("deduct_points_label"))
        self.deduct_btn.setText(self.tr.tr("deduct_points_btn"))
        self.startup_title_lbl.setText(self.tr.tr("startup_section"))
        self.startup_chk.setText(self.tr.tr("startup_chk"))
        self.backup_title_lbl.setText(self.tr.tr("backup_section"))
        self.backup_desc_lbl.setText(self.tr.tr("backup_desc"))
        self.export_btn.setText(self.tr.tr("backup_export_btn"))
        self.import_btn.setText(self.tr.tr("backup_import_btn"))
        self.cloud_title_lbl.setText(self.tr.tr("cloud_section"))
        self.cloud_env_lbl.setText(
            self.tr.tr(
                "cloud_env_label",
                env=self.config.env.upper(),
                ver=self.config.app_version,
            )
        )
        self.cloud_unconf_lbl.setText(self.tr.tr("cloud_unconfigured"))
        self.cloud_account_lbl.setText(
            self.tr.tr("cloud_account_label", username=self._resolved_username())
        )
        self.cloud_sync_btn.setText(self.tr.tr("cloud_sync_btn"))
        self.update_check_btn.setText(self.tr.tr("update_check_btn"))
        self.save_btn.setText(self.tr.tr("save_settings_btn"))

        self.tabs.setTabText(0, self.tr.tr("settings_tab_general"))
        self.tabs.setTabText(1, self.tr.tr("settings_tab_shortcuts"))
        self.sc_title_lbl.setText(self.tr.tr("shortcuts_title"))
        self.sc_sub_lbl.setText(self.tr.tr("shortcuts_subtitle"))
        self.shortcuts_table.setHorizontalHeaderLabels(
            [self.tr.tr("shortcut_col_key"), self.tr.tr("shortcut_col_action")]
        )
        shortcuts = [
            ("Ctrl + 1", "shortcut_nav_1"),
            ("Ctrl + 2", "shortcut_nav_2"),
            ("Ctrl + 3", "shortcut_nav_3"),
            ("Ctrl + 4", "shortcut_nav_4"),
            ("Ctrl + 5", "shortcut_nav_5"),
            ("Ctrl + 6", "shortcut_nav_6"),
            ("Ctrl + N", "shortcut_new_task"),
            ("Ctrl + F", "shortcut_search_tasks"),
            ("Ctrl + B", "shortcut_toggle_sidebar"),
            ("Ctrl + T", "shortcut_toggle_theme"),
            ("Ctrl + Space", "shortcut_focus_toggle"),
            ("Ctrl + ,", "shortcut_open_settings"),
        ]
        self.shortcuts_table.setRowCount(len(shortcuts))
        for row_idx, (combo, action_key) in enumerate(shortcuts):
            key_item = QTableWidgetItem(combo)
            key_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            act_item = QTableWidgetItem(self.tr.tr(action_key))
            self.shortcuts_table.setItem(row_idx, 0, key_item)
            self.shortcuts_table.setItem(row_idx, 1, act_item)

    def _resolved_username(self) -> str:
        if self._username:
            return self._username
        user = self.db.get_user(self.user_id)
        if user is not None:
            self._username = user.username
        return self._username

    def _start_cloud_sync(self) -> None:
        username = self._resolved_username()
        if not username:
            QMessageBox.warning(
                self, self.tr.tr("app_name"), self.tr.tr("auth_missing_fields")
            )
            return
        password = self.get_sync_password() if self.get_sync_password is not None else None
        if not password:
            pwd, ok = QInputDialog.getText(
                self,
                self.tr.tr("app_name"),
                self.tr.tr("cloud_password_prompt", username=username),
                QLineEdit.EchoMode.Password,
            )
            if not ok or not pwd:
                return
            password = pwd
            if self.set_sync_password is not None:
                self.set_sync_password(password)
        client = SupabaseSyncClient(
            self.config.supabase_url, self.config.supabase_anon_key
        )
        self.cloud_sync_btn.setEnabled(False)
        self._sync_worker = SyncWorker(
            client, self.db, self.user_id, username, password
        )
        self._sync_worker.finished_ok.connect(self._on_sync_ok)
        self._sync_worker.failed.connect(self._on_sync_err)
        self._sync_worker.start()

    def _on_sync_ok(self, pulled: int, pushed: int) -> None:
        self.cloud_sync_btn.setEnabled(self.config.cloud_configured)
        if pulled > 0 and self.on_data_restored is not None:
            self.on_data_restored()
        QMessageBox.information(
            self,
            self.tr.tr("app_name"),
            self.tr.tr("cloud_sync_ok", pulled=pulled, pushed=pushed),
        )

    def _on_sync_err(self, err: str) -> None:
        self.cloud_sync_btn.setEnabled(self.config.cloud_configured)
        QMessageBox.warning(
            self, self.tr.tr("app_name"), self.tr.tr("cloud_sync_err", err=err)
        )

    def _check_updates_now(self) -> None:
        if not self.config.update_manifest_url:
            return
        self.update_check_btn.setEnabled(False)
        self._update_worker = UpdateCheckWorker(
            self.config.update_manifest_url, self.config.app_version
        )
        if self.on_update_found is not None:
            self._update_worker.update_available.connect(self.on_update_found)
        self._update_worker.check_finished.connect(self._on_update_check_done)
        self._update_worker.start()

    def _on_update_check_done(self, found: bool, _msg: str) -> None:
        self.update_check_btn.setEnabled(bool(self.config.update_manifest_url))
        if not found:
            QMessageBox.information(
                self,
                self.tr.tr("app_name"),
                self.tr.tr("update_none_msg", ver=self.config.app_version),
            )

    def _on_startup_toggled(self, checked: bool) -> None:
        set_windows_startup(checked)

    def _export_backup(self) -> None:
        pwd, ok1 = QInputDialog.getText(
            self,
            self.tr.tr("backup_pwd_title"),
            self.tr.tr("backup_pwd_prompt"),
            QLineEdit.EchoMode.Password,
        )
        if not ok1 or not pwd:
            return
        pwd2, ok2 = QInputDialog.getText(
            self,
            self.tr.tr("backup_pwd_title"),
            self.tr.tr("backup_pwd_confirm"),
            QLineEdit.EchoMode.Password,
        )
        if not ok2:
            return
        if pwd != pwd2:
            QMessageBox.warning(
                self, self.tr.tr("app_name"), self.tr.tr("backup_pwd_mismatch")
            )
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr.tr("backup_export_btn"),
            "lionia-backup.lionia-backup",
            "Lionia Backup (*.lionia-backup);;All Files (*)",
        )
        if not file_path:
            return
        try:
            blob = self.db.export_user_backup(self.user_id, pwd)
            Path(file_path).write_bytes(blob)
            QMessageBox.information(
                self, self.tr.tr("app_name"), self.tr.tr("backup_export_ok")
            )
        except Exception as exc:
            QMessageBox.warning(
                self,
                self.tr.tr("app_name"),
                self.tr.tr("backup_error", err=str(exc)),
            )

    def _import_backup(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr.tr("backup_import_btn"),
            "",
            "Lionia Backup (*.lionia-backup);;All Files (*)",
        )
        if not file_path:
            return
        pwd, ok = QInputDialog.getText(
            self,
            self.tr.tr("backup_pwd_title"),
            self.tr.tr("backup_pwd_prompt"),
            QLineEdit.EchoMode.Password,
        )
        if not ok or not pwd:
            return
        try:
            blob = Path(file_path).read_bytes()
            counts = self.db.import_user_backup(self.user_id, blob, pwd)
            if self.on_data_restored is not None:
                self.on_data_restored()
            QMessageBox.information(
                self,
                self.tr.tr("app_name"),
                self.tr.tr(
                    "backup_import_ok",
                    tasks=counts["tasks"],
                    subtasks=counts["subtasks"],
                    items=counts["store_items"],
                ),
            )
        except Exception as exc:
            QMessageBox.warning(
                self,
                self.tr.tr("app_name"),
                self.tr.tr("backup_error", err=str(exc)),
            )

    def _deduct_points(self) -> None:
        pts = self.deduct_spin.value()
        new_bal = self.db.deduct_points(self.user_id, pts)
        if self.on_points_changed is not None:
            self.on_points_changed(new_bal)
        QMessageBox.information(
            self,
            self.tr.tr("app_name"),
            self.tr.tr("deduct_points_done", pts=pts, bal=new_bal),
        )

    def _save(self) -> None:
        lang = self.lang_combo.currentData()
        theme = self.theme_combo.currentData()
        enabled = self.notify_chk.isChecked()
        interval = self.interval_spin.value()

        self.db.update_settings(
            self.user_id,
            language=lang,
            theme=theme,
            notify_enabled=enabled,
            notify_interval_minutes=interval,
        )
        self.on_settings_applied(lang, theme, enabled, interval)
        QMessageBox.information(
            self, self.tr.tr("app_name"), self.tr.tr("settings_saved")
        )
