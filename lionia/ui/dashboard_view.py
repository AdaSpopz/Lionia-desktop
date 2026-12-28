"""Productivity Dashboard view for Lionia."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from lionia.database import VALID_FREQUENCIES, Database
from lionia.i18n import Translator


class DashboardView(QWidget):
    """Analytics dashboard showing task completion, points economy, categories, and focus time."""

    def __init__(
        self,
        db: Database,
        translator: Translator,
        user_id: int,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.tr = translator
        self.user_id = user_id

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

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 6, 0)
        self.content_layout.setSpacing(14)

        # KPI Grid (2 rows x 4 cols)
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(10)

        self.kpi_cards: list[tuple[QFrame, QLabel, QLabel, QLabel]] = []
        for idx in range(8):
            card = QFrame()
            card.setObjectName("GoldCard" if idx in (3, 4) else "Card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(4)
            title_lbl = QLabel()
            title_lbl.setObjectName("Muted")
            val_lbl = QLabel("0")
            val_lbl.setStyleSheet("font-size: 20px; font-weight: 700;")
            sub_lbl = QLabel("")
            sub_lbl.setObjectName("Muted")
            sub_lbl.setVisible(False)
            cl.addWidget(title_lbl)
            cl.addWidget(val_lbl)
            cl.addWidget(sub_lbl)
            kpi_grid.addWidget(card, idx // 4, idx % 4)
            self.kpi_cards.append((card, title_lbl, val_lbl, sub_lbl))

        self.content_layout.addLayout(kpi_grid)

        # Focus Summary Banner
        focus_card = QFrame()
        focus_card.setObjectName("GoldCard")
        fl = QHBoxLayout(focus_card)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(12)
        self.focus_title_lbl = QLabel()
        self.focus_title_lbl.setObjectName("SectionTitle")
        self.focus_val_lbl = QLabel("0 min")
        self.focus_val_lbl.setObjectName("PointsBadge")
        self.focus_sub_lbl = QLabel()
        self.focus_sub_lbl.setObjectName("Muted")
        fl.addWidget(self.focus_title_lbl)
        fl.addWidget(self.focus_val_lbl)
        fl.addWidget(self.focus_sub_lbl)
        fl.addStretch()
        self.content_layout.addWidget(focus_card)

        # Bottom split: Frequency Breakdown + Categories
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)

        freq_card = QFrame()
        freq_card.setObjectName("Card")
        fql = QVBoxLayout(freq_card)
        fql.setContentsMargins(16, 14, 16, 14)
        fql.setSpacing(10)
        self.freq_section_lbl = QLabel()
        self.freq_section_lbl.setObjectName("SectionTitle")
        fql.addWidget(self.freq_section_lbl)
        self.freq_rows: dict[str, tuple[QLabel, QProgressBar]] = {}
        for freq in VALID_FREQUENCIES:
            lbl = QLabel()
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(True)
            bar.setFixedHeight(16)
            fql.addWidget(lbl)
            fql.addWidget(bar)
            self.freq_rows[freq] = (lbl, bar)
        fql.addStretch()

        cat_card = QFrame()
        cat_card.setObjectName("Card")
        ctl = QVBoxLayout(cat_card)
        ctl.setContentsMargins(16, 14, 16, 14)
        ctl.setSpacing(8)
        self.cat_section_lbl = QLabel()
        self.cat_section_lbl.setObjectName("SectionTitle")
        ctl.addWidget(self.cat_section_lbl)
        self.cat_list_layout = QVBoxLayout()
        self.cat_list_layout.setSpacing(6)
        ctl.addLayout(self.cat_list_layout)
        ctl.addStretch()

        bottom_row.addWidget(freq_card, 1)
        bottom_row.addWidget(cat_card, 1)
        self.content_layout.addLayout(bottom_row)
        self.content_layout.addStretch()

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

    def retranslate(self) -> None:
        self.header_lbl.setText(self.tr.tr("dashboard_header"))
        self.subtitle_lbl.setText(self.tr.tr("dashboard_subtitle"))
        kpi_keys = (
            "dash_kpi_active",
            "dash_kpi_completed",
            "dash_kpi_expired",
            "dash_kpi_rate",
            "dash_kpi_balance",
            "dash_kpi_earned",
            "dash_kpi_penalized",
            "dash_kpi_spent",
        )
        for (_, title_lbl, _, _), key in zip(self.kpi_cards, kpi_keys):
            title_lbl.setText(self.tr.tr(key))

        self.focus_title_lbl.setText(self.tr.tr("dash_kpi_focus"))
        self.freq_section_lbl.setText(self.tr.tr("dash_freq_section"))
        self.cat_section_lbl.setText(self.tr.tr("dash_cat_section"))
        self.refresh()

    def refresh(self) -> None:
        stats = self.db.get_dashboard_stats(self.user_id)
        values = (
            str(stats.total_active_tasks),
            str(stats.completed_count),
            str(stats.expired_count),
            f"{stats.completion_rate:.0f}%",
            f"{stats.points_balance} pts",
            f"+{stats.points_earned} pts",
            f"-{stats.points_penalized} pts",
            f"{stats.points_spent} pts",
        )
        for (_, _, val_lbl, _), val in zip(self.kpi_cards, values):
            val_lbl.setText(val)

        hours = stats.focus_minutes_total // 60
        mins = stats.focus_minutes_total % 60
        self.focus_val_lbl.setText(
            f"{hours}h {mins}m" if hours > 0 else f"{mins} min"
        )
        self.focus_sub_lbl.setText(
            self.tr.tr("dash_kpi_focus_sub", count=stats.focus_sessions_count)
        )

        for freq, (lbl, bar) in self.freq_rows.items():
            counts = stats.by_frequency.get(freq, {"active": 0, "completed": 0, "expired": 0})
            lbl.setText(
                self.tr.tr(
                    "dash_freq_row",
                    freq=self.tr.tr(f"freq_{freq}"),
                    active=counts["active"],
                    done=counts["completed"],
                    exp=counts["expired"],
                )
            )
            denom = counts["completed"] + counts["expired"]
            pct = int(round((counts["completed"] / denom) * 100)) if denom > 0 else 0
            bar.setValue(pct)
            bar.setFormat(f"{pct}%")

        while self.cat_list_layout.count() > 0:
            item = self.cat_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not stats.by_category:
            empty = QLabel(self.tr.tr("dash_no_categories"))
            empty.setObjectName("Muted")
            self.cat_list_layout.addWidget(empty)
            return

        for cat_name, count in sorted(
            stats.by_category.items(), key=lambda kv: (-kv[1], kv[0].lower())
        ):
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 2, 0, 2)
            name_lbl = QLabel(cat_name or self.tr.tr("dash_uncategorized"))
            cnt_lbl = QLabel(str(count))
            cnt_lbl.setObjectName("PointsBadge")
            rl.addWidget(name_lbl, 1)
            rl.addWidget(cnt_lbl)
            self.cat_list_layout.addWidget(row_w)
