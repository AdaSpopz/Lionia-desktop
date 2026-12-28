"""Entry point for the Lionia desktop application."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QFileSystemWatcher, QProcess, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QDialog

from lionia.config import AppConfig, load_app_config
from lionia.database import Database
from lionia.i18n import Translator
from lionia.notifications import NotificationManager, create_lionia_icon
from lionia.sync import SupabaseSyncClient, SyncWorker
from lionia.ui.auth_dialog import AuthDialog
from lionia.ui.cursor_helper import install_disabled_cursor_filter
from lionia.ui.main_window import MainWindow
from lionia.updater import UpdateCheckWorker, UpdateInfo


class LioniaController:
    """Coordinates authentication, main window lifecycle, and system tray."""

    def __init__(self, app: QApplication, config: AppConfig) -> None:
        self.app = app
        self.config = config
        self.db = Database(
            config.data_dir / "lionia.db", key_path=config.data_dir / ".lionia.key"
        )
        self.translator = Translator("pt_BR")
        self.theme_name = "dark"
        self.main_window: MainWindow | None = None
        self._server: Optional[QLocalServer] = None
        self._update_pending = False
        self._online_update: Optional[UpdateInfo] = None
        self._restarting = False
        self._session_password: Optional[str] = None
        self._sync_worker: Optional[SyncWorker] = None

        self.notifier = NotificationManager(
            db=self.db,
            translator=self.translator,
            on_show_window=self._show_main_window,
            on_quit=self._quit_app,
        )

    def start(self) -> None:
        remembered = self.db.get_remembered_user()
        if remembered is not None:
            self._session_password = self.db.get_remembered_sync_password(remembered.id)
            self._open_main_window(
                remembered, auto_sync=bool(self._session_password)
            )
            return
        self._show_auth()

    def _get_session_password(self) -> Optional[str]:
        return self._session_password

    def _set_session_password(self, password: str) -> None:
        self._session_password = password

    def _open_main_window(
        self, user, auto_sync: bool = False, is_register: bool = False
    ) -> None:
        self.main_window = MainWindow(
            db=self.db,
            user=user,
            translator=self.translator,
            notifier=self.notifier,
            on_logout=self._on_logout,
            on_restart=self.restart_app,
            config=self.config,
            get_sync_password=self._get_session_password,
            set_sync_password=self._set_session_password,
            on_before_close=self._sync_on_minimize,
        )
        self.theme_name = self.main_window.theme_name
        if self._update_pending:
            self.main_window.show_restart_notice()
        if self._online_update is not None:
            self.main_window.show_online_update(self._online_update)
        self.main_window.show()
        if auto_sync and self.config.cloud_configured and self._session_password:
            self._start_auto_sync(user, self._session_password, is_register=is_register)

    def _start_auto_sync(self, user, password: str, is_register: bool = False) -> None:
        if self._sync_worker is not None and self._sync_worker.isRunning():
            return
        client = SupabaseSyncClient(
            self.config.supabase_url, self.config.supabase_anon_key
        )
        self._sync_worker = SyncWorker(
            client,
            self.db,
            user.id,
            user.username,
            password,
            register=is_register,
        )
        self._sync_worker.finished_ok.connect(self._on_auto_sync_ok)
        self._sync_worker.start()

    def _sync_on_minimize(self) -> None:
        if self.config.cloud_configured and self._session_password and self.main_window is not None:
            self._start_auto_sync(self.main_window.user, self._session_password)

    def _sync_on_exit_bounded(self) -> None:
        if not (self.config.cloud_configured and self._session_password and self.main_window is not None):
            return
        try:
            client = SupabaseSyncClient(
                self.config.supabase_url,
                self.config.supabase_anon_key,
                timeout=4.0,
            )
            session = client.authenticate_or_register_username(
                self.main_window.user.username, self._session_password
            )
            cipher = client.get_or_create_cipher(session, self._session_password)
            client.push_local_data(self.db, self.main_window.user.id, session, cipher)
        except Exception:
            pass

    def _on_auto_sync_ok(self, pulled: int, _pushed: int) -> None:
        if pulled > 0 and self.main_window is not None:
            self.main_window._on_data_restored()

    def _show_auth(self) -> None:
        dlg = AuthDialog(self.db, self.translator, theme_name=self.theme_name)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.authenticated_user is not None:
            self.theme_name = dlg.theme_name
            self._session_password = dlg.session_password
            if dlg.remember_login:
                self.db.set_remembered_user(
                    dlg.authenticated_user.id, sync_password=dlg.session_password
                )
            else:
                self.db.set_remembered_user(None)
            self._open_main_window(
                dlg.authenticated_user,
                auto_sync=True,
                is_register=dlg.is_registration,
            )
        else:
            self._quit_app()

    def _on_logout(self) -> None:
        if self.config.cloud_configured and self._session_password and self.main_window is not None:
            self._start_auto_sync(self.main_window.user, self._session_password)
        self._session_password = None
        self.db.set_remembered_user(None)
        if self.main_window is not None:
            self.theme_name = self.main_window.theme_name
            self.main_window.deleteLater()
            self.main_window = None
        self._show_auth()

    def _show_main_window(self) -> None:
        if self.main_window is not None:
            self.main_window.showNormal()
            self.main_window.activateWindow()
            self.main_window.raise_()

    def notify_online_update(self, info: UpdateInfo) -> None:
        self._online_update = info
        if self.main_window is not None:
            self.main_window.show_online_update(info)

    def notify_code_updated(self) -> None:
        self._update_pending = True
        if self.main_window is not None:
            self.main_window.show_restart_notice()

    def restart_app(self) -> None:
        if self._restarting:
            return
        self._restarting = True
        self._sync_on_exit_bounded()
        if self._sync_worker is not None and self._sync_worker.isRunning():
            self._sync_worker.wait(1500)
        if self._server is not None:
            self._server.close()
        QLocalServer.removeServer(self.config.single_instance_name)
        if self.main_window is not None:
            self.main_window.force_quit()
        self.notifier.tray.hide()
        script_path = str(Path(__file__).resolve())
        QProcess.startDetached(sys.executable, [script_path, *sys.argv[1:]])
        self.app.quit()

    def _quit_app(self) -> None:
        self._sync_on_exit_bounded()
        if self._sync_worker is not None and self._sync_worker.isRunning():
            self._sync_worker.wait(1500)
        if self.main_window is not None:
            self.main_window.force_quit()
        self.notifier.tray.hide()
        self.app.quit()


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--env", choices=("prod", "homolog"), default=None)
    parsed_args, _ = parser.parse_known_args(sys.argv[1:])

    config = load_app_config(env_override=parsed_args.env)

    app = QApplication(sys.argv)
    app.setApplicationName("Lionia")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(create_lionia_icon())
    install_disabled_cursor_filter(app)

    server_name = config.single_instance_name
    probe = QLocalSocket()
    probe.connectToServer(server_name)
    if probe.waitForConnected(250):
        probe.write(b"SHOW")
        probe.flush()
        probe.waitForBytesWritten(250)
        probe.disconnectFromServer()
        return 0

    QLocalServer.removeServer(server_name)
    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(server_name)

    controller = LioniaController(app, config)
    controller._server = server

    # Async online update check (GitHub version.json for prod/homolog)
    update_worker: Optional[UpdateCheckWorker] = None
    if config.update_manifest_url:
        update_worker = UpdateCheckWorker(
            config.update_manifest_url, config.app_version
        )
        update_worker.update_available.connect(controller.notify_online_update)
        update_worker.start()

    # Lightweight OS-native watcher for .py changes when running from source
    if not getattr(sys, "frozen", False):
        project_root = Path(__file__).resolve().parent
        watch_dirs = [project_root, project_root / "lionia", project_root / "lionia" / "ui"]

        def _snapshot_mtimes() -> dict[Path, int]:
            snap: dict[Path, int] = {}
            for d in watch_dirs:
                if d.is_dir():
                    for py_file in d.glob("*.py"):
                        try:
                            snap[py_file] = py_file.stat().st_mtime_ns
                        except OSError:
                            pass
            return snap

        initial_mtimes = _snapshot_mtimes()
        watcher = QFileSystemWatcher(app)
        for d in watch_dirs:
            if d.is_dir():
                watcher.addPath(str(d))
        for py_file in initial_mtimes:
            watcher.addPath(str(py_file))

        debounce = QTimer(app)
        debounce.setSingleShot(True)
        debounce.setInterval(700)

        def _check_source_changed() -> None:
            current = _snapshot_mtimes()
            if current != initial_mtimes:
                controller.notify_code_updated()

        debounce.timeout.connect(_check_source_changed)
        watcher.fileChanged.connect(lambda _p: debounce.start())
        watcher.directoryChanged.connect(lambda _p: debounce.start())

    def _on_new_connection() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readAll()
            conn.disconnectFromServer()
        controller._show_main_window()

    server.newConnection.connect(_on_new_connection)
    controller.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
