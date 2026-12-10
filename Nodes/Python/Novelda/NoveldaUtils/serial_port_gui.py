# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Serial port window, shown before a run with a dev board when the preset names no port. Lists
the serial ports of the PC, explains which one to choose, and starts or cancels the run. The
port and baud rate of a run are saved for each source in X7Plotters.ini, the settings file of
the demo windows, and selected again in the next window.

Started by choose_port in NoveldaUtils/serial_boards.py, which reads the result from stdout. Can
also be run alone to look at the serial ports.
argv:   --source ZephyrUSB | ZephyrUART
        --baud-rate N, the baud rate of the preset, for the first run (ZephyrUART only)
        --preset NAME, the preset name for the window
stdout: one json line, {"Result": "Run" | "Cancel", "Port": "...", "BaudRate": "..."},
        "Port" and "BaudRate" only with "Run"
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QIntValidator
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from NoveldaUtils import ui_theme
from NoveldaUtils.misc import set_windows_app_id
from NoveldaUtils.preset_source import SERIAL_SECTION, ZEPHYR_UART, ZEPHYR_USB
from NoveldaUtils.preset_templates import SOURCE_KEYS
from NoveldaUtils.serial_boards import (BOARD_PID, BOARD_VID, PORT_CANCEL, PORT_RUN, SerialPort, last_port,
                                        preselected_port, save_choice, saved_choice, serial_ports)
from NoveldaUtils.ui_theme import (ACCENT, ACCENT_DARK, BORDER, GOOD, ICON_FILE, MUTED, SURFACE, SURFACE_2,
                                   WARN)

DEFAULT_BAUD_RATE = SOURCE_KEYS[ZEPHYR_UART][SERIAL_SECTION]["BaudRate"]
BAUD_RATES = ("115200", "230400", "460800", "921600", "1000000")
BOARD_ID = f"{BOARD_VID:04X}:{BOARD_PID:04X}"
# the list follows boards that are connected or disconnected while the window is open
REFRESH_MS = 1000

COL_PORT, COL_DESCRIPTION, COL_USB_ID, COL_NOTE = range(4)

STYLE_SHEET = f"""
#Title {{ font-size: 14pt; font-weight: 600; }}
#Notes {{ background: #3A2F1C; border: 1px solid {WARN}; border-radius: 6px; }}
#NotesTitle {{ font-weight: 600; color: {WARN}; }}
#Warning {{ color: {WARN}; }}
QComboBox, QTreeWidget {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px;
    selection-background-color: {ACCENT_DARK}; selection-color: white;
}}
QComboBox {{ padding: 4px 6px; }}
QComboBox:focus, QTreeWidget:focus {{ border-color: {ACCENT}; }}
QPushButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 16px; }}
QPushButton#RunButton {{
    background: #238636; border: 1px solid #2EA043; color: white; font-weight: 600; padding: 7px 24px;
}}
QPushButton#RunButton:hover {{ background: #2EA043; }}
QPushButton#RunButton:disabled {{ background: #22392B; border-color: #2A4733; color: #8A9A8E; }}
QTreeWidget {{ padding: 2px; outline: none; }}
QTreeWidget::item {{ padding: 4px 2px; }}
QTreeWidget::item:hover:!selected {{ background: {BORDER}; }}
QTreeWidget::item:selected {{ background: {ACCENT_DARK}; color: white; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none; padding: 4px 6px; }}
"""


def intro_text(source: str) -> str:
    """How the board sends its data with this source."""
    if source == ZEPHYR_USB:
        return ("The board sends the radar data over the USB port of its MCU, as a firmware built with "
                "NOVELDA_HOST_LINK=USB (the default) does. On the nRF52840 DK this is the <b>nRF USB</b> "
                "connector, on the MIMXRT1170-EVK <b>J20</b>.")
    return ("The board sends the radar data over the console UART of its MCU, as a firmware built with "
            "NOVELDA_HOST_LINK=DEBUG_UART does. The UART reaches the PC through the virtual COM port of a "
            "debug probe, on the nRF52840 DK the <b>J-Link USB</b> connector and on the MIMXRT1170-EVK "
            "<b>J11</b>, or through a USB serial adapter on your own board.")


def notes(source: str) -> list[str]:
    """What to look out for when choosing the port, as rich text."""
    if source == ZEPHYR_USB:
        items = [
            f"The port of the serial firmware has the USB ID <b>{BOARD_ID}</b> and is marked in the list. "
            f"A firmware that was built with its own USB IDs shows those instead.",
            "Don't choose the port of the debug probe (J-Link, DAPLink, MCU-Link). With this firmware it "
            "only carries the console text of the board, so the run gets no radar data.",
        ]
    else:
        items = [
            "A debug probe can have more than one virtual COM port, and only one of them is wired to the "
            "console UART of the MCU. The documentation of the board or the probe says which one.",
            f"The baud rate must be the one the firmware was built with (NOVELDA_HOST_UART_BAUDRATE, "
            f"{DEFAULT_BAUD_RATE} by default).",
        ]
    items += [
        f"The source must match the firmware: <b>{ZEPHYR_USB}</b> for a firmware built with "
        f"NOVELDA_HOST_LINK=USB, <b>{ZEPHYR_UART}</b> for one built with NOVELDA_HOST_LINK=DEBUG_UART. "
        f"With the wrong source the run gets no radar data.",
    ]
    if sys.platform.startswith("linux"):
        items.append("On Linux your user needs access to the port, usually through the group dialout.")
    return items


def _natural_key(name: str) -> list:
    """COM3 before COM10."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


class SerialPortWindow(QDialog):

    def __init__(self, source: str, baud_rate: str = "", preset: str = ""):
        super().__init__()
        self.source = source
        self.result_data = {"Result": PORT_CANCEL}
        # the port to select, kept while it is disconnected so it is selected again when it returns
        self._chosen: str | None = None
        self._ports: list[SerialPort] = []
        # the choice of the last run with this source, and the port that is now
        self._saved = saved_choice(source)
        self._last_now: str | None = None

        self.setWindowTitle("Serial port")
        self.setWindowIcon(QIcon(str(ICON_FILE)))
        self.resize(1040, 620)

        title = QLabel("Choose the serial port of the board")
        title.setObjectName("Title")
        subtitle = QLabel((f"Preset {preset}, " if preset else "") + f"\"Source\" : \"{source}\"")
        subtitle.setObjectName("Muted")
        subtitle.setTextFormat(Qt.PlainText)
        intro = QLabel(intro_text(source))
        intro.setTextFormat(Qt.RichText)
        intro.setWordWrap(True)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Port", "Description", "USB ID", "Note"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        # the note says the most, so the description gives way when the list is narrow
        header.setStretchLastSection(False)
        for col in (COL_PORT, COL_USB_ID, COL_NOTE):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_DESCRIPTION, QHeaderView.Stretch)

        self.warning = QLabel()
        self.warning.setObjectName("Warning")
        self.warning.setTextFormat(Qt.RichText)
        self.warning.setWordWrap(True)
        self.warning.hide()

        left = QVBoxLayout()
        left.addWidget(self.tree, 1)
        left.addWidget(self.warning)

        self.baud_combo = None
        if source == ZEPHYR_UART:
            self.baud_combo = QComboBox()
            self.baud_combo.setEditable(True)
            self.baud_combo.addItems(BAUD_RATES)
            self.baud_combo.setValidator(QIntValidator(1, 2**31 - 1, self))
            self.baud_combo.setCurrentText(self._saved.baud_rate or baud_rate or DEFAULT_BAUD_RATE)
            self.baud_combo.setMinimumWidth(130)
            baud_hint = QLabel("Must match the firmware")
            baud_hint.setObjectName("Muted")
            baud_row = QHBoxLayout()
            baud_row.addWidget(QLabel("Baud rate"))
            baud_row.addWidget(self.baud_combo)
            baud_row.addWidget(baud_hint)
            baud_row.addStretch(1)
            left.addLayout(baud_row)

        notes_frame = QFrame()
        notes_frame.setObjectName("Notes")
        notes_frame.setFixedWidth(400)
        notes_title = QLabel("Before you choose")
        notes_title.setObjectName("NotesTitle")
        notes_label = QLabel("<ul style='-qt-list-indent: 1'>" +
                             "".join(f"<li style='margin-bottom: 6px'>{n}</li>" for n in notes(source)) +
                             "</ul>")
        notes_label.setTextFormat(Qt.RichText)
        notes_label.setWordWrap(True)
        notes_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        notes_layout = QVBoxLayout(notes_frame)
        notes_layout.setContentsMargins(14, 12, 14, 12)
        notes_layout.addWidget(notes_title)
        notes_layout.addWidget(notes_label, 1)

        middle = QHBoxLayout()
        middle.addLayout(left, 1)
        middle.addWidget(notes_frame)

        self.cancel_btn = QPushButton("Cancel")
        self.run_btn = QPushButton("Run")
        self.run_btn.setObjectName("RunButton")
        self.run_btn.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.run_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(intro)
        layout.addLayout(middle, 1)
        layout.addLayout(buttons)

        self.tree.itemSelectionChanged.connect(self._on_selection)
        self.tree.itemDoubleClicked.connect(lambda *_: self._run())
        if self.baud_combo is not None:
            self.baud_combo.currentTextChanged.connect(lambda *_: self._update())
        self.cancel_btn.clicked.connect(self.reject)
        self.run_btn.clicked.connect(self._run)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(REFRESH_MS)
        self._refresh(force=True)

    def _refresh(self, force: bool = False):
        ports = serial_ports()
        if ports == self._ports and not force:
            return
        self._ports = ports
        self._last_now = last_port(ports, self._saved)
        # until the user chooses a port
        if self._chosen is None:
            self._chosen = preselected_port(self.source, ports, self._saved)
        self._fill()

    def _sort_key(self, port: SerialPort):
        return (not (port.is_board and self.source == ZEPHYR_USB), _natural_key(port.name))

    def _note(self, port: SerialPort) -> str:
        notes = []
        if port.is_board:
            notes.append("Serial firmware, USB link")
        elif port.probe:
            notes.append(f"Debug probe, {port.probe}")
        if port.name == self._last_now:
            notes.append("used in the last run" if notes else "Used in the last run")
        return "; ".join(notes)

    def _fill(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        for port in sorted(self._ports, key=self._sort_key):
            item = QTreeWidgetItem([port.name, port.description, port.usb_id, self._note(port)])
            item.setData(COL_PORT, Qt.UserRole, port.name)
            if port.is_board and self.source == ZEPHYR_USB:
                item.setForeground(COL_NOTE, QColor(GOOD))
            self.tree.addTopLevelItem(item)
            if port.name == self._chosen:
                self.tree.setCurrentItem(item)
                item.setSelected(True)
        self.tree.blockSignals(False)
        self._update()

    def _selected_port(self) -> SerialPort | None:
        items = self.tree.selectedItems()
        if not items:
            return None
        name = items[0].data(COL_PORT, Qt.UserRole)
        return next((p for p in self._ports if p.name == name), None)

    def _on_selection(self):
        port = self._selected_port()
        if port is not None:
            self._chosen = port.name
        self._update()

    def _baud_rate(self) -> str:
        return self.baud_combo.currentText().strip() if self.baud_combo is not None else ""

    def _warning_text(self) -> str:
        """A warning about the ports or the selected port, "" when there is none."""
        if not self._ports:
            return "No serial ports found. Connect the board, the list updates by itself."
        boards = [p.name for p in self._ports if p.is_board]
        if self.source == ZEPHYR_UART and boards:
            verb = "has" if len(boards) == 1 else "have"
            return (f"{', '.join(boards)} {verb} the USB ID {BOARD_ID} of a firmware built for "
                    f"{ZEPHYR_USB}. If that is this board, run the preset with "
                    f"\"Source\" : \"{ZEPHYR_USB}\" instead.")
        port = self._selected_port()
        if self.source == ZEPHYR_USB and port is not None and not port.is_board:
            if port.probe:
                return (f"{port.name} is a debug probe ({port.probe}). With {ZEPHYR_USB} the board "
                        f"sends over the USB port of its MCU, not over the debug probe.")
            return (f"{port.name} doesn't have the USB ID {BOARD_ID} of the serial firmware. Choose it "
                    f"only when your firmware was built with its own USB IDs.")
        if self.source == ZEPHYR_UART and not self._baud_rate().isdigit():
            return "Enter the baud rate of the firmware."
        return ""

    def _update(self):
        text = self._warning_text()
        self.warning.setText(f"&#9679;&nbsp; {html.escape(text)}" if text else "")
        self.warning.setVisible(bool(text))
        baud_ok = self.baud_combo is None or self._baud_rate().isdigit()
        self.run_btn.setEnabled(self._selected_port() is not None and baud_ok)

    def _run(self):
        port = self._selected_port()
        if port is None or not self.run_btn.isEnabled():
            return
        self.result_data = {"Result": PORT_RUN, "Port": port.name}
        if self.baud_combo is not None:
            self.result_data["BaudRate"] = self._baud_rate()
        save_choice(self.source, port, self._baud_rate())
        self.accept()

    def done(self, result: int):
        self._timer.stop()
        super().done(result)


def main():
    parser = argparse.ArgumentParser(description="Serial port window before a run with a dev board")
    parser.add_argument("--source", choices=(ZEPHYR_USB, ZEPHYR_UART), default=ZEPHYR_USB,
                        help="the Source of the preset")
    parser.add_argument("--baud-rate", default="", help=f"start value, {ZEPHYR_UART} only")
    parser.add_argument("--preset", default="", help="name of the preset")
    args = parser.parse_args()

    # in the taskbar with the plotter window that follows
    set_windows_app_id("Novelda.X7Demos.Plotter")
    app = QApplication(sys.argv[:1])
    ui_theme.apply_theme(app, STYLE_SHEET, base=SURFACE_2, alternate_base=SURFACE)

    win = SerialPortWindow(args.source, args.baud_rate, args.preset)
    win.show()
    win.raise_()
    win.activateWindow()
    win.exec()

    print(json.dumps(win.result_data), flush=True)


if __name__ == "__main__":
    main()
