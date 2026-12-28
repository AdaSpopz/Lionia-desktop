"""Login and Registration dialog for Lionia."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from lionia.database import Database, User
from lionia.i18n import Translator
from lionia.notifications import create_lionia_icon
from lionia.themes import build_stylesheet


class AuthDialog(QDialog):
    """Authentication dialog supporting user sign-in and account creation."""

    def __init__(
        self,
        db: Database,
        translator: Translator,
        theme_name: str = "dark",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.theme_name = theme_name
        self.authenticated_user: Optional[User] = None
        self.remember_login: bool = False
        self.session_password: Optional[str] = None
        self.is_registration: bool = False

        self.setWindowIcon(create_lionia_icon())
        self.setMinimumWidth(440)
        self.setModal(True)

        self._build_ui()
        self._apply_theme()
        self._retranslate()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(16)

        # Top quick toggles (Language & Theme)
        top_bar = QHBoxLayout()
        top_bar.addStretch()

        self.lang_combo = QComboBox()
        self.lang_combo.addItem("PT-BR", "pt_BR")
        self.lang_combo.addItem("ENG", "en_US")
        self.lang_combo.setCurrentIndex(0 if self.tr.language == "pt_BR" else 1)
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)

        self.theme_btn = QPushButton()
        self.theme_btn.clicked.connect(self._on_toggle_theme)

        top_bar.addWidget(self.lang_combo)
        top_bar.addWidget(self.theme_btn)
        root.addLayout(top_bar)

        # Brand header
        header_card = QFrame()
        header_card.setObjectName("GoldCard")
        h_layout = QVBoxLayout(header_card)
        h_layout.setContentsMargins(18, 16, 18, 16)
        h_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_lbl = QLabel("LIONIA")
        self.title_lbl.setObjectName("BrandTitle")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.tagline_lbl = QLabel()
        self.tagline_lbl.setObjectName("Muted")
        self.tagline_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        h_layout.addWidget(self.title_lbl)
        h_layout.addWidget(self.tagline_lbl)
        root.addWidget(header_card)

        # Tabs: Sign In / Register
        self.tabs = QTabWidget()

        # Login Tab
        login_page = QWidget()
        l_layout = QVBoxLayout(login_page)
        l_layout.setContentsMargins(16, 18, 16, 18)
        l_layout.setSpacing(10)

        self.login_user_lbl = QLabel()
        self.login_user_input = QLineEdit()
        self.login_pass_lbl = QLabel()
        self.login_pass_input = QLineEdit()
        self.login_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_pass_input.returnPressed.connect(self._handle_login)

        self.remember_chk = QCheckBox()

        self.login_btn = QPushButton()
        self.login_btn.setObjectName("GoldButton")
        self.login_btn.clicked.connect(self._handle_login)

        l_layout.addWidget(self.login_user_lbl)
        l_layout.addWidget(self.login_user_input)
        l_layout.addWidget(self.login_pass_lbl)
        l_layout.addWidget(self.login_pass_input)
        l_layout.addWidget(self.remember_chk)
        l_layout.addSpacing(8)
        l_layout.addWidget(self.login_btn)
        l_layout.addStretch()

        # Register Tab
        reg_page = QWidget()
        r_layout = QVBoxLayout(reg_page)
        r_layout.setContentsMargins(16, 18, 16, 18)
        r_layout.setSpacing(8)

        self.reg_user_lbl = QLabel()
        self.reg_user_input = QLineEdit()
        self.reg_disp_lbl = QLabel()
        self.reg_disp_input = QLineEdit()
        self.reg_pass_lbl = QLabel()
        self.reg_pass_input = QLineEdit()
        self.reg_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.reg_pass_input.returnPressed.connect(self._handle_register)

        self.reg_btn = QPushButton()
        self.reg_btn.setObjectName("BlueButton")
        self.reg_btn.clicked.connect(self._handle_register)

        r_layout.addWidget(self.reg_user_lbl)
        r_layout.addWidget(self.reg_user_input)
        r_layout.addWidget(self.reg_disp_lbl)
        r_layout.addWidget(self.reg_disp_input)
        r_layout.addWidget(self.reg_pass_lbl)
        r_layout.addWidget(self.reg_pass_input)
        r_layout.addSpacing(8)
        r_layout.addWidget(self.reg_btn)

        self.tabs.addTab(login_page, "")
        self.tabs.addTab(reg_page, "")
        root.addWidget(self.tabs)

    def _on_lang_changed(self) -> None:
        lang = self.lang_combo.currentData()
        self.tr.set_language(lang)
        self._retranslate()

    def _on_toggle_theme(self) -> None:
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self._apply_theme()
        self._retranslate()

    def _apply_theme(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.theme_name))

    def _retranslate(self) -> None:
        self.setWindowTitle(f"{self.tr.tr('app_name')} — {self.tr.tr('login_tab')}")
        self.tagline_lbl.setText(self.tr.tr("app_tagline"))
        self.theme_btn.setText(
            self.tr.tr("theme_btn_dark")
            if self.theme_name == "dark"
            else self.tr.tr("theme_btn_light")
        )
        self.tabs.setTabText(0, self.tr.tr("login_tab"))
        self.tabs.setTabText(1, self.tr.tr("register_tab"))

        self.login_user_lbl.setText(self.tr.tr("username"))
        self.login_pass_lbl.setText(self.tr.tr("password"))
        self.remember_chk.setText(self.tr.tr("remember_login_chk"))
        self.login_btn.setText(self.tr.tr("login_btn"))

        self.reg_user_lbl.setText(self.tr.tr("username"))
        self.reg_disp_lbl.setText(self.tr.tr("display_name"))
        self.reg_pass_lbl.setText(self.tr.tr("password"))
        self.reg_btn.setText(self.tr.tr("register_btn"))

    def _handle_login(self) -> None:
        username = self.login_user_input.text().strip()
        password = self.login_pass_input.text()
        if not username or not password:
            QMessageBox.warning(
                self,
                self.tr.tr("auth_error_title"),
                self.tr.tr("auth_missing_fields"),
            )
            return

        user = self.db.authenticate_user(username, password)
        if user is None:
            QMessageBox.warning(
                self,
                self.tr.tr("auth_error_title"),
                self.tr.tr("auth_invalid_creds"),
            )
            return

        self.authenticated_user = user
        self.remember_login = self.remember_chk.isChecked()
        self.session_password = password
        self.is_registration = False
        self.accept()

    def _handle_register(self) -> None:
        username = self.reg_user_input.text().strip()
        password = self.reg_pass_input.text()
        disp = self.reg_disp_input.text().strip()

        if not username or not password:
            QMessageBox.warning(
                self,
                self.tr.tr("auth_error_title"),
                self.tr.tr("auth_missing_fields"),
            )
            return

        try:
            user = self.db.register_user(
                username=username,
                password=password,
                display_name=disp,
                language=self.tr.language,
                theme=self.theme_name,
            )
        except ValueError as exc:
            QMessageBox.warning(
                self,
                self.tr.tr("auth_error_title"),
                self.tr.tr("auth_reg_failed", err=str(exc)),
            )
            return

        self.authenticated_user = user
        self.remember_login = self.remember_chk.isChecked()
        self.session_password = password
        self.is_registration = True
        self.accept()
