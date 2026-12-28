"""Custom Store view (task-style card grid, icons, quantities, timed resets) for Lionia."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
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
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from lionia.database import STORE_ICONS, Database, StoreItem
from lionia.i18n import Translator, format_datetime_display

_TRASH_ICON_PATH = str(
    Path(__file__).resolve().parent.parent.parent / "assets" / "trash.svg"
)


class StoreItemDialog(QDialog):
    """Modal dialog for creating or editing a custom store reward."""

    def __init__(
        self,
        translator: Translator,
        item: Optional[StoreItem] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.tr = translator
        self.setMinimumWidth(440)
        self.setModal(True)
        self.setWindowTitle(
            self.tr.tr("edit_item_btn") if item else self.tr.tr("add_item_btn")
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(10)

        root.addWidget(QLabel(self.tr.tr("item_name_label")))
        self.name_input = QLineEdit(item.name if item else "")
        root.addWidget(self.name_input)

        root.addWidget(QLabel(self.tr.tr("item_desc_label")))
        self.desc_input = QTextEdit(item.description if item else "")
        self.desc_input.setMaximumHeight(65)
        root.addWidget(self.desc_input)

        # Product icon picker
        root.addWidget(QLabel(self.tr.tr("item_icon_label")))
        icon_grid = QGridLayout()
        icon_grid.setSpacing(6)
        self.icon_group = QButtonGroup(self)
        self.icon_group.setExclusive(True)
        selected_icon = item.icon if item else STORE_ICONS[0]
        for idx, ico in enumerate(STORE_ICONS):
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
        root.addLayout(icon_grid)

        root.addWidget(QLabel(self.tr.tr("item_cost_label")))
        self.cost_spin = QSpinBox()
        self.cost_spin.setRange(1, 1000000)
        self.cost_spin.setSingleStep(10)
        self.cost_spin.setValue(item.cost_points if item else 50)
        root.addWidget(self.cost_spin)

        # Quantity limit
        self.limit_qty_chk = QCheckBox(self.tr.tr("item_limit_qty_chk"))
        has_limit = bool(item and item.max_quantity > 0)
        self.limit_qty_chk.setChecked(has_limit)
        root.addWidget(self.limit_qty_chk)

        qty_row = QHBoxLayout()
        qty_row.addWidget(QLabel(self.tr.tr("item_qty_label")))
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, 10000)
        self.qty_spin.setValue(item.max_quantity if has_limit else 1)
        self.qty_spin.setEnabled(has_limit)
        qty_row.addWidget(self.qty_spin)
        root.addLayout(qty_row)

        # Timed quantity reset
        self.reset_chk = QCheckBox(self.tr.tr("item_reset_chk"))
        has_reset = bool(item and item.max_quantity > 0 and item.reset_interval_value > 0)
        self.reset_chk.setChecked(has_reset)
        self.reset_chk.setEnabled(has_limit)
        root.addWidget(self.reset_chk)

        reset_row = QHBoxLayout()
        reset_row.addWidget(QLabel(self.tr.tr("item_reset_every")))
        self.reset_val_spin = QSpinBox()
        self.reset_val_spin.setRange(1, 3650)
        self.reset_val_spin.setValue(item.reset_interval_value if has_reset else 1)
        self.reset_unit_combo = QComboBox()
        for u_key in ("days", "weeks", "months", "years"):
            self.reset_unit_combo.addItem(self.tr.tr(f"unit_{u_key}"), u_key)
        if item:
            idx = self.reset_unit_combo.findData(item.reset_interval_unit)
            if idx >= 0:
                self.reset_unit_combo.setCurrentIndex(idx)

        self.reset_val_spin.setEnabled(has_limit and has_reset)
        self.reset_unit_combo.setEnabled(has_limit and has_reset)
        reset_row.addWidget(self.reset_val_spin)
        reset_row.addWidget(self.reset_unit_combo)
        root.addLayout(reset_row)

        self.limit_qty_chk.toggled.connect(self._sync_qty_controls)
        self.reset_chk.toggled.connect(self._sync_qty_controls)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton(self.tr.tr("cancel_btn"))
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton(self.tr.tr("save_btn"))
        save_btn.setObjectName("GoldButton")
        save_btn.clicked.connect(self._on_save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addSpacing(6)
        root.addLayout(btns)

    def _sync_qty_controls(self) -> None:
        limited = self.limit_qty_chk.isChecked()
        self.qty_spin.setEnabled(limited)
        self.reset_chk.setEnabled(limited)
        can_reset = limited and self.reset_chk.isChecked()
        self.reset_val_spin.setEnabled(can_reset)
        self.reset_unit_combo.setEnabled(can_reset)

    def _on_save(self) -> None:
        if not self.name_input.text().strip():
            QMessageBox.warning(
                self, self.tr.tr("app_name"), self.tr.tr("item_name_label")
            )
            return
        self.accept()

    def values(self) -> dict:
        checked_btn = self.icon_group.checkedButton()
        icon = checked_btn.text() if checked_btn else STORE_ICONS[0]
        limited = self.limit_qty_chk.isChecked()
        can_reset = limited and self.reset_chk.isChecked()
        return {
            "name": self.name_input.text().strip(),
            "description": self.desc_input.toPlainText().strip(),
            "icon": icon,
            "cost_points": self.cost_spin.value(),
            "max_quantity": self.qty_spin.value() if limited else 0,
            "reset_interval_value": self.reset_val_spin.value() if can_reset else 0,
            "reset_interval_unit": self.reset_unit_combo.currentData(),
        }


class StoreView(QWidget):
    """Displays custom user rewards in a task-style card grid, with redemption and history."""

    def __init__(
        self,
        db: Database,
        translator: Translator,
        user_id: int,
        on_points_changed: Callable[[int], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.user_id = user_id
        self.on_points_changed = on_points_changed
        self._item_cards: list[QWidget] = []
        self._cols = 2

        self._build_ui()
        self.retranslate()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header_row = QHBoxLayout()
        title_col = QVBoxLayout()
        self.header_lbl = QLabel()
        self.header_lbl.setObjectName("PageTitle")
        self.subtitle_lbl = QLabel()
        self.subtitle_lbl.setObjectName("Muted")
        title_col.addWidget(self.header_lbl)
        title_col.addWidget(self.subtitle_lbl)

        self.history_btn = QPushButton()
        self.history_btn.setObjectName("BlueButton")
        self.history_btn.setCheckable(True)
        self.history_btn.setChecked(False)
        self.history_btn.toggled.connect(self._toggle_history)

        self.add_btn = QPushButton()
        self.add_btn.setObjectName("GoldButton")
        self.add_btn.clicked.connect(self._create_item)

        header_row.addLayout(title_col, 1)
        header_row.addWidget(self.history_btn)
        header_row.addWidget(self.add_btn)
        root.addLayout(header_row)

        content = QSplitter(Qt.Orientation.Horizontal)

        # Store items card grid
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_container = QWidget()
        self.grid_layout = QGridLayout(self.grid_container)
        self.grid_layout.setContentsMargins(0, 0, 6, 0)
        self.grid_layout.setSpacing(12)
        self.scroll.setWidget(self.grid_container)
        content.addWidget(self.scroll)

        # Redemption history card (toggled via history_btn)
        self.hist_card = QFrame()
        self.hist_card.setObjectName("Card")
        self.hist_card.setMinimumWidth(260)
        self.hist_card.setVisible(False)
        h_layout = QVBoxLayout(self.hist_card)
        h_layout.setContentsMargins(14, 14, 14, 14)
        h_layout.setSpacing(10)
        self.history_title_lbl = QLabel()
        self.history_title_lbl.setObjectName("SectionTitle")
        h_layout.addWidget(self.history_title_lbl)

        self.hist_scroll = QScrollArea()
        self.hist_scroll.setWidgetResizable(True)
        self.hist_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.hist_container = QWidget()
        self.hist_layout = QVBoxLayout(self.hist_container)
        self.hist_layout.setContentsMargins(0, 2, 4, 2)
        self.hist_layout.setSpacing(8)
        self.hist_scroll.setWidget(self.hist_container)
        h_layout.addWidget(self.hist_scroll, 1)

        content.addWidget(self.hist_card)
        content.setStretchFactor(0, 2)
        content.setStretchFactor(1, 1)
        root.addWidget(content, 1)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        new_cols = 1 if self.width() < 500 else (2 if self.width() < 780 else 3)
        if new_cols != self._cols:
            self._cols = new_cols
            self._relayout_cards()

    def _toggle_history(self, checked: bool) -> None:
        self.hist_card.setVisible(checked)

    def retranslate(self) -> None:
        self.header_lbl.setText(self.tr.tr("store_header"))
        self.subtitle_lbl.setText(self.tr.tr("store_subtitle"))
        self.history_btn.setText(self.tr.tr("purchase_history"))
        self.add_btn.setText(self.tr.tr("add_item_btn"))
        self.history_title_lbl.setText(self.tr.tr("purchase_history"))
        self.refresh()

    def refresh(self) -> None:
        user = self.db.get_user(self.user_id)
        balance = user.points_balance if user else 0

        self._item_cards.clear()
        while self.grid_layout.count() > 0:
            item = self.grid_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        items = self.db.list_store_items(self.user_id)
        if not items:
            empty = QLabel(self.tr.tr("no_store_items"))
            empty.setObjectName("Muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid_layout.addWidget(empty, 0, 0)
        else:
            for item in items:
                self._item_cards.append(self._build_item_card(item, balance))
            self._relayout_cards()

        while self.hist_layout.count() > 0:
            item = self.hist_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        purchases = self.db.list_purchases(self.user_id)
        if not purchases:
            empty_h = QLabel(self.tr.tr("no_purchases"))
            empty_h.setObjectName("Muted")
            self.hist_layout.addWidget(empty_h)
            self.hist_layout.addStretch()
        else:
            for p in purchases:
                entry = QFrame()
                entry.setObjectName("Card")
                el = QVBoxLayout(entry)
                el.setContentsMargins(10, 8, 10, 8)
                el.setSpacing(4)

                top = QHBoxLayout()
                top.setSpacing(6)
                name_lbl = QLabel(p.item_name)
                name_lbl.setWordWrap(True)
                name_lbl.setStyleSheet("font-weight: 600;")
                cost_lbl = QLabel(f"-{p.cost_points} pts")
                cost_lbl.setObjectName("GoldTag")
                top.addWidget(name_lbl, 1)
                top.addWidget(cost_lbl)

                dt_lbl = QLabel(format_datetime_display(p.purchased_at))
                dt_lbl.setObjectName("Muted")

                el.addLayout(top)
                el.addWidget(dt_lbl)
                self.hist_layout.addWidget(entry)
            self.hist_layout.addStretch()

    def _relayout_cards(self) -> None:
        if not self._item_cards:
            return
        cols = max(1, self._cols)
        while self.grid_layout.count() > 0:
            self.grid_layout.takeAt(0)
        for idx, card in enumerate(self._item_cards):
            self.grid_layout.addWidget(card, idx // cols, idx % cols)
        for c in range(cols):
            self.grid_layout.setColumnStretch(c, 1)
        self.grid_layout.setRowStretch((len(self._item_cards) // cols) + 1, 1)

    def _build_item_card(self, item: StoreItem, balance: int) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        # Top row: Icon + Name + Delete SVG icon button
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        icon_lbl = QLabel(item.icon)
        icon_lbl.setStyleSheet("font-size: 18px;")

        name_lbl = QLabel(item.name)
        name_lbl.setWordWrap(True)
        name_lbl.setStyleSheet("font-size: 14px; font-weight: 700;")

        del_btn = QPushButton()
        del_btn.setIcon(QIcon(_TRASH_ICON_PATH))
        del_btn.setIconSize(QSize(15, 15))
        del_btn.setObjectName("DangerButton")
        del_btn.setFixedSize(28, 28)
        del_btn.setStyleSheet("padding: 0px;")
        del_btn.setToolTip(self.tr.tr("delete_item_btn"))
        del_btn.clicked.connect(lambda _=False, it=item: self._delete_item(it))

        top_row.addWidget(icon_lbl)
        top_row.addWidget(name_lbl, 1)
        top_row.addWidget(del_btn)
        layout.addLayout(top_row)

        if item.description:
            desc = QLabel(item.description)
            desc.setObjectName("Muted")
            desc.setWordWrap(True)
            layout.addWidget(desc)

        # Badges row: Cost + Stock quantity
        tags_row = QHBoxLayout()
        tags_row.setSpacing(5)
        cost_lbl = QLabel(self.tr.tr("points_badge", pts=item.cost_points))
        cost_lbl.setObjectName("GoldTag")
        tags_row.addWidget(cost_lbl)

        in_stock = item.max_quantity == 0 or item.remaining_quantity > 0
        if item.max_quantity == 0:
            qty_lbl = QLabel(self.tr.tr("qty_unlimited"))
            qty_lbl.setObjectName("BlueTag")
        elif item.remaining_quantity > 0:
            qty_lbl = QLabel(
                self.tr.tr("qty_available", rem=item.remaining_quantity, max=item.max_quantity)
            )
            qty_lbl.setObjectName("BlueTag")
        else:
            qty_lbl = QLabel(self.tr.tr("qty_out_of_stock", max=item.max_quantity))
            qty_lbl.setObjectName("DangerTag")
        tags_row.addWidget(qty_lbl)
        tags_row.addStretch()
        layout.addLayout(tags_row)

        if item.max_quantity > 0 and item.reset_interval_value > 0 and item.next_reset_at:
            unit_lbl = self.tr.tr(f"unit_{item.reset_interval_unit}")
            reset_lbl = QLabel(
                self.tr.tr(
                    "reset_info_tag",
                    val=item.reset_interval_value,
                    unit=unit_lbl,
                    dt=format_datetime_display(item.next_reset_at),
                )
            )
            reset_lbl.setObjectName("Muted")
            reset_lbl.setWordWrap(True)
            layout.addWidget(reset_lbl)

        layout.addStretch()

        # Bottom action row: Edit + Redeem
        actions = QHBoxLayout()
        actions.setSpacing(6)
        edit_btn = QPushButton(self.tr.tr("edit_item_btn"))
        edit_btn.setStyleSheet("padding: 5px 10px;")
        edit_btn.clicked.connect(lambda _=False, it=item: self._edit_item(it))

        redeem_btn = QPushButton(self.tr.tr("redeem_btn"))
        redeem_btn.setObjectName("GoldButton")
        redeem_btn.setStyleSheet("padding: 5px 10px;")
        redeem_btn.setEnabled(balance >= item.cost_points and in_stock)
        redeem_btn.clicked.connect(lambda _=False, it=item: self._redeem_item(it))

        actions.addWidget(edit_btn)
        actions.addWidget(redeem_btn, 1)
        layout.addLayout(actions)
        return card

    def _create_item(self) -> None:
        dlg = StoreItemDialog(self.tr, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.create_store_item(self.user_id, **dlg.values())
            self.refresh()

    def _edit_item(self, item: StoreItem) -> None:
        dlg = StoreItemDialog(self.tr, item=item, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.db.update_store_item(self.user_id, item.id, **dlg.values())
            self.refresh()

    def _delete_item(self, item: StoreItem) -> None:
        reply = QMessageBox.question(
            self,
            self.tr.tr("confirm_delete_title"),
            self.tr.tr("confirm_delete_item", name=item.name),
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.db.delete_store_item(self.user_id, item.id)
            self.refresh()

    def _redeem_item(self, item: StoreItem) -> None:
        try:
            new_balance = self.db.purchase_store_item(self.user_id, item.id)
        except ValueError as exc:
            msg_key = (
                "redeem_out_of_stock"
                if "stock" in str(exc).lower()
                else "redeem_insufficient"
            )
            QMessageBox.warning(
                self,
                self.tr.tr("app_name"),
                self.tr.tr(msg_key, cost=item.cost_points),
            )
            self.refresh()
            return
        self.on_points_changed(new_balance)
        self.refresh()
        QMessageBox.information(
            self,
            self.tr.tr("redeem_success_title"),
            self.tr.tr("redeem_success_msg", name=item.name, cost=item.cost_points),
        )
