# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""The main window of a plotter: a header with the state of the run, the plots, a side panel with
settings and information, and the playback controls at the bottom."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMainWindow, QScrollArea, QSplitter,
                               QToolButton, QVBoxLayout, QWidget)

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.plotui.transport import TransportBar
from NoveldaUtils.plotui.widgets import Card, HelpOverlay, MessageOverlay, Pill, Stat, Toast
from NoveldaUtils.ui_theme import ICON_FILE, LOGO_FILE


def _header_button(icon_name: str, tooltip: str, checkable: bool = False) -> QToolButton:
    btn = QToolButton()
    btn.setObjectName("Flat")
    btn.setIcon(th.icon(icon_name, th.TEXT, 18))
    btn.setToolTip(tooltip)
    btn.setCheckable(checkable)
    btn.setFocusPolicy(Qt.NoFocus)
    btn.setFixedSize(32, 32)
    return btn


class PlotterWindow(QMainWindow):

    def __init__(self, title: str, on_close):
        super().__init__()
        self._on_close = on_close
        self.setWindowTitle(title)
        self.setWindowIcon(QIcon(str(ICON_FILE)))

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header(title))

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.plot_area = QWidget()
        self.plot_area.setObjectName("PlotArea")
        self.plot_area.setAttribute(Qt.WA_StyledBackground, True)
        self.plot_lay = QVBoxLayout(self.plot_area)
        self.plot_lay.setContentsMargins(10, 10, 10, 10)
        self.plot_lay.setSpacing(8)

        self.side_scroll = QScrollArea()
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side = QWidget()
        side.setObjectName("SidePanel")
        side.setAttribute(Qt.WA_StyledBackground, True)
        self.side_lay = QVBoxLayout(side)
        self.side_lay.setContentsMargins(10, 10, 10, 10)
        self.side_lay.setSpacing(10)
        self.side_lay.addStretch(1)
        self.side_scroll.setWidget(side)
        self.side_scroll.setMinimumWidth(300)

        self.splitter.addWidget(self.plot_area)
        self.splitter.addWidget(self.side_scroll)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([1300, 365])
        root.addWidget(self.splitter, 1)

        self.transport_bar = TransportBar()
        root.addWidget(self.transport_bar)

        self.hint = QLabel("Space play / pause    ← → frames    L live    R reset view    "
                           "H side panel    P screenshot    F1 all keys")
        self.statusBar().addWidget(self.hint, 1)
        self.statusBar().setSizeGripEnabled(True)

        self.waiting = MessageOverlay(self.plot_area)
        self.toast = Toast(self.plot_area)
        self.help = HelpOverlay(central)

        self.panel_btn.toggled.connect(self.side_scroll.setVisible)
        self.full_btn.clicked.connect(self.toggle_full_screen)
        self.help_btn.clicked.connect(self.help.toggle)

    def _build_header(self, title: str) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        lay = QHBoxLayout(header)
        lay.setContentsMargins(14, 8, 10, 8)
        lay.setSpacing(10)

        logo = QLabel()
        pix = QPixmap(str(LOGO_FILE))
        if not pix.isNull():
            logo.setPixmap(pix.scaledToHeight(24, Qt.SmoothTransformation))
        lay.addWidget(logo)
        line = QFrame()
        line.setFixedSize(1, 26)
        line.setStyleSheet(f"background: {th.BORDER};")
        lay.addWidget(line)

        names = QVBoxLayout()
        names.setSpacing(0)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("HeaderTitle")
        self.sub_label = QLabel("")
        self.sub_label.setObjectName("HeaderSub")
        names.addWidget(self.title_label)
        names.addWidget(self.sub_label)
        lay.addLayout(names)
        lay.addSpacing(8)

        self.state_pill = Pill("WAITING", th.MUTED)
        lay.addWidget(self.state_pill, 0, Qt.AlignVCenter)
        self.extra_pills = QHBoxLayout()
        self.extra_pills.setSpacing(6)
        lay.addLayout(self.extra_pills)
        self.rec_badge = QLabel()
        self.rec_badge.setObjectName("RecBadge")
        self.rec_badge.hide()
        lay.addWidget(self.rec_badge, 0, Qt.AlignVCenter)
        lay.addStretch(1)

        self.stats_lay = QHBoxLayout()
        self.stats_lay.setSpacing(4)
        lay.addLayout(self.stats_lay)
        lay.addSpacing(10)

        self.shot_btn = _header_button("camera", "Save a screenshot of the plots and copy it (P)")
        self.panel_btn = _header_button("panel", "Show / hide the side panel (H)", checkable=True)
        self.panel_btn.setChecked(True)
        self.full_btn = _header_button("fullscreen", "Full screen (F11)")
        self.help_btn = _header_button("help", "Keyboard and mouse (F1)")
        for btn in (self.shot_btn, self.panel_btn, self.full_btn, self.help_btn):
            lay.addWidget(btn)
        return header

    def toggle_full_screen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def add_card(self, card: Card) -> Card:
        self.side_lay.insertWidget(self.side_lay.count() - 1, card)
        return card

    def add_stat(self, caption: str) -> Stat:
        stat = Stat(caption)
        self.stats_lay.addWidget(stat)
        return stat

    def add_pill(self, pill: Pill) -> Pill:
        self.extra_pills.addWidget(pill, 0, Qt.AlignVCenter)
        return pill

    def add_header_button(self, icon_name: str, tooltip: str) -> QToolButton:
        """A button of the plotter in the header, before the screenshot button."""
        btn = _header_button(icon_name, tooltip)
        lay = self.shot_btn.parentWidget().layout()
        lay.insertWidget(lay.indexOf(self.shot_btn), btn)
        return btn

    def closeEvent(self, event):
        self._on_close()
        event.accept()
