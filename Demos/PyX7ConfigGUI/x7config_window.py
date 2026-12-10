# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
X7 Configurator: calculates the X7 chip settings of a RadarDirect or ULPP radar (the RadarSource
section of a preset) from FPS, duty cycle, max range, pulse period and, for RadarDirect, the Tx and Rx
sequences, while you type. It runs on its own, or as a window of the demo launcher, which gives it the preset to save
into (PresetTarget).

    python Demos/PyX7ConfigGUI/PyX7ConfigGUI.py [preset.json]
"""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOVELDA_PY_DIR = HERE.parents[1] / "Nodes" / "Python" / "Novelda"
# NoveldaUtils comes from Nodes/Python/Novelda, as long as the repo is not installed as a package
if str(NOVELDA_PY_DIR) not in sys.path:
    sys.path.insert(1, str(NOVELDA_PY_DIR))

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut,
                           QSyntaxHighlighter, QTextCharFormat)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QSplitter,
                               QStackedWidget, QTabBar, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from NoveldaUtils import ui_theme
from NoveldaUtils.ui_theme import (ACCENT, ACCENT_DARK, BAD, BG, BORDER, DISABLED, ICON_FILE, LOGO_FILE, MUTED,
                                   SURFACE, SURFACE_2, TEXT, WARN, mono_font)

import x7config_core as core
from x7config_core import MODULES, PRODUCTS, Product, Result, SettingError, UserSettings

APP_ID = "Novelda.X7Demos.Configurator"

# the colors of the blocks, Mode 0 and Mode 1 as in the ULPP plotter
BLOCK_COLORS = {"": ACCENT, "Mode0": "#C98500", "Mode1": "#9085E9"}

PRODUCT_HINTS = {
    "RadarDirect": "RadarDirect streams the radar data of the X7 to the PC. Its radar runs in ILO mode, "
                   "where only some FPS values work with a pulse period, so the FPS you ask for can go up "
                   "to the next one that works.",
    "ULPP": "ULPP runs on the X7. In single mode it only runs Mode 0, in dual mode it switches between "
            "Mode 0 and Mode 1, and each mode has its own radar settings. Its radar runs in VCO mode, where "
            "every FPS works.",
}

# the output views: (key, tab text)
OUTPUT_VIEWS = (("json", "Preset JSON"), ("c", "C code"), ("details", "Details"), ("changes", "Changes"))
OUTPUT_HINTS = {
    "json": "The RadarSource section of a preset. Copy it into a preset, or save a whole preset.",
    "c": "The chip settings structs of the SDK: for RadarDirect as in its example app, for ULPP as in the "
         "preset headers of its example.",
    "details": "What pyx7configuration made of the values, the __repr__ of its configuration objects.",
    "changes": "The chip settings that saving changes in the preset.",
}

STYLE_SHEET = f"""
#ToolRoot {{ background: {BG}; }}
#Header {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#TargetBar {{ background: #1E3242; border-bottom: 1px solid {ACCENT_DARK}; }}
#BlockCard, #OutputCard, #EnginePanel {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
#BlockTitle {{ font-size: 13pt; font-weight: 600; }}
#Caption {{ color: {MUTED}; font-size: 8pt; font-weight: 600; }}
#Small {{ color: {MUTED}; font-size: 8pt; }}
#StatValue {{ font-size: 12pt; font-weight: 600; }}
#Used {{ color: {MUTED}; }}
#Used[changed="true"] {{ color: {ACCENT}; }}
QLabel:disabled, #Used:disabled {{ color: {DISABLED}; }}
#Error {{ color: {BAD}; }}
#Badge {{ background: {SURFACE_2}; color: {MUTED}; border-radius: 9px; padding: 2px 9px; }}
#Separator {{ background: {BORDER}; }}

QLineEdit, QPlainTextEdit, QTextBrowser, QSpinBox, QComboBox {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px;
    selection-background-color: {ACCENT_DARK}; selection-color: white;
}}
QLineEdit, QSpinBox, QComboBox {{ padding: 4px 6px; }}
QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus, QComboBox:focus, QComboBox:hover {{ border-color: {ACCENT}; }}
QLineEdit[error="true"], QSpinBox[error="true"] {{ border-color: {BAD}; }}
QLineEdit:disabled, QSpinBox:disabled {{ color: {DISABLED}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 16px; border: none; background: transparent; }}
QComboBox::drop-down {{ width: 22px; border: none; }}

QPushButton, QToolButton {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 12px;
}}
QToolButton::menu-indicator {{ image: none; }}
QPushButton#Primary {{ background: {ACCENT_DARK}; border-color: {ACCENT}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {ACCENT}; }}
QPushButton#Primary:disabled {{ background: {SURFACE}; border-color: {SURFACE_2}; color: {DISABLED}; }}
QPushButton#Segment {{ border-radius: 0px; padding: 5px 14px; }}
QPushButton#Segment[first="true"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QPushButton#Segment[last="true"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton#Segment:checked {{ background: {ACCENT_DARK}; border-color: {ACCENT}; color: white; }}
QPushButton#Segment:checked:disabled {{ background: #23465C; border-color: {ACCENT_DARK}; color: {MUTED}; }}

QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 6px 14px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}
QSplitter::handle {{ background: {BG}; }}
QSplitter::handle:hover {{ background: {BORDER}; }}
"""


@dataclass
class PresetTarget:
    """What the demo launcher gives the configurator: the demo and its shown preset, which the
    configurator saves into."""
    demo: str                        # title of the demo
    product: str                     # key in PRODUCTS
    preset: Path | None              # the preset shown in the launcher, the base of a new preset
    editable: bool                   # the user's own preset, so Update can change it
    playback: bool                   # the preset plays back a recording
    radar_in_playback: bool = False  # the demo uses the radar settings of playback presets
    limits: dict = field(default_factory=dict)  # the largest values the demo takes, by RadarSource key
    max_pulses: int = 0  # the largest PulsesPerIteration x IterationsPerFrame the demo takes, 0 for no limit


def _dot(color: str, text: str = "") -> str:
    html = f"<span style='color:{color}; font-size:9pt'>&#9679;</span>"
    return f"{html}&nbsp; {text}" if text else html


def _set_error(widget: QWidget, on: bool):
    if bool(widget.property("error")) != on:
        widget.setProperty("error", on)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def _label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _meters(value: float) -> str:
    """A range to the mm, for example "12.331 m"."""
    return f"{value:.3f}".rstrip("0").rstrip(".") + " m"


def _keys(sequence: str) -> str:
    """A shortcut as the platform writes it, for example "Ctrl+S" on Windows and "⌘S" on macOS."""
    return QKeySequence(sequence).toString(QKeySequence.NativeText)


# ------------------------------------------------------------------------------ painted widgets

class Switch(QAbstractButton):
    """An on / off switch."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.sizeHint())

    def sizeHint(self) -> QSize:
        return QSize(34, 18)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        track = QColor(ACCENT if on else BORDER)
        if not self.isEnabled():
            track.setAlpha(110)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 2, 34, 14), 7, 7)
        p.setBrush(QColor("white" if self.isEnabled() else DISABLED))
        p.drawEllipse(QRectF(17 if on else 1, 1, 16, 16))
        p.end()


class ComboBox(QComboBox):
    """A combo box with a painted arrow, because the style sheet hides the arrow of the style."""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(MUTED if self.isEnabled() else DISABLED), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width() - 14, self.height() / 2
        p.drawPolyline([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])
        p.end()


class PowerMeter(QWidget):
    """The estimated peak PSD of the four Tx power levels against the limit, the used level marked."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(38)
        self._data = None

    def set_data(self, psd: tuple[float, ...], limit: float, selected: int, color: str):
        self._data = (psd, limit, selected, QColor(color))
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(300, 38)

    def paintEvent(self, _event):
        if not self._data or not self._data[0]:
            return
        psd, limit, selected, color = self._data
        if not self.isEnabled():
            color = QColor(DISABLED)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gap = 5.0
        width = (self.width() - gap * (len(psd) - 1)) / len(psd)
        bold = QFont(self.font())
        bold.setBold(True)
        small = QFont(self.font())
        small.setPointSizeF(small.pointSizeF() * 0.85)
        for i, value in enumerate(psd):
            rect = QRectF(i * (width + gap), 1, width, 36)
            over = value >= limit
            chosen = i + 1 == selected
            if chosen:
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                text_color = QColor("white")
            else:
                fill = QColor(BAD if over else SURFACE_2)
                fill.setAlpha(55 if over else 255)
                p.setBrush(fill)
                p.setPen(QPen(QColor(BAD if over else BORDER), 1))
                text_color = QColor(BAD if over else MUTED)
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
            p.setPen(text_color)
            p.setFont(bold)
            p.drawText(rect.adjusted(8, 2, -6, -18), Qt.AlignLeft | Qt.AlignVCenter, str(i + 1))
            p.setFont(small)
            label = f"{value:.2f}" + ("  over" if over else "")
            p.drawText(rect.adjusted(8, 17, -6, -2), Qt.AlignLeft | Qt.AlignVCenter, label)
        p.end()


class Stat(QWidget):
    """A caption, a value and a short text below it."""

    def __init__(self, caption: str, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.value = _label("", "StatValue")
        self.sub = _label("", "Small")
        lay.addWidget(_label(caption.upper(), "Caption"))
        lay.addWidget(self.value)
        lay.addWidget(self.sub)

    def set(self, value: str, sub: str = ""):
        self.value.setText(value)
        self.sub.setText(sub)


# ------------------------------------------------------------------------------ one block

class BlockCard(QFrame):
    """The settings of one block and what pyx7configuration made of them."""

    edited = Signal()
    dual_mode_clicked = Signal(bool)

    def __init__(self, block: core.Block, product: Product, parent=None):
        super().__init__(parent)
        self.block = block
        self.product = product
        self.color = BLOCK_COLORS.get(block.key, ACCENT)
        self.setObjectName("BlockCard")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 14)
        outer.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = _label(f"<span style='color:{self.color}'>&#9679;</span>&nbsp; {block.title}", "BlockTitle")
        head.addWidget(title)
        section = _label(block.section, "Badge")
        section.setToolTip("The section of the preset these settings go into")
        head.addWidget(section, 0, Qt.AlignVCenter)
        # the blocks that single mode doesn't run have the switch between single and dual mode
        self.dual_switch = self.dual_label = None
        if block not in core.used_blocks(product, False):
            head.addSpacing(10)
            self.dual_switch = Switch()
            self.dual_switch.clicked.connect(lambda: self.dual_mode_clicked.emit(self.dual_switch.isChecked()))
            head.addWidget(self.dual_switch, 0, Qt.AlignVCenter)
            # a click on the text switches too, so it is not selectable
            self.dual_label = ui_theme.not_selectable(_label("Dual mode"))
            self.dual_label.mousePressEvent = lambda _e: self.dual_switch.click()
            head.addWidget(self.dual_label)
            self.lock_dual_mode("")
        head.addStretch(1)
        self.state = _label()
        head.addWidget(self.state)
        outer.addLayout(head)

        self.body = QWidget()
        body = QHBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(18)
        body.addWidget(self._build_inputs(), 0)
        line = QFrame()
        line.setObjectName("Separator")
        line.setFixedWidth(1)
        body.addWidget(line)
        self.results = self._build_results()
        body.addWidget(self.results, 1)
        outer.addWidget(self.body)

    def lock_dual_mode(self, preset: str):
        """The switch between single and dual mode follows the preset with this name, "" unlocks it."""
        if self.dual_switch is None:
            return
        first = self.product.blocks[0].title
        if not preset:
            tip = (f"Dual mode: the radar settings of {first} and {self.block.title}. Single mode: only the "
                   f"ones of {first}, and these values are not used.")
        elif self.dual_switch.isChecked():
            tip = f"{preset} has {self.block.section}, so it stays in dual mode."
        else:
            tip = f"{preset} has no {self.block.section}, so it stays in single mode."
        self.dual_switch.setEnabled(not preset)
        self.dual_label.setEnabled(not preset)
        self.dual_switch.setToolTip(tip)
        self.dual_label.setToolTip(tip)

    def set_in_use(self, in_use: bool):
        """Whether the radar runs this block. A block it doesn't run is grayed out and not calculated."""
        self.body.setEnabled(in_use)
        if self.dual_switch is not None:
            self.dual_switch.setChecked(in_use)
        if not in_use:
            self.state.setText(f"<span style='color:{MUTED}'>Not used in single mode</span>")
            self._clear_errors()

    def is_blank(self) -> bool:
        """No values yet: FPS, duty cycle and max range are empty."""
        return not any(self.edits[key].text().strip() for key in ("fps", "duty_cycle", "max_range"))

    def show_blank(self):
        """No errors and no results, until the values are typed in or loaded."""
        self._clear_errors()
        self.state.setText(f"<span style='color:{MUTED}'>Type the values or load a preset</span>")
        self.results.setEnabled(False)
        for label in (*self.used.values(), *self.chip_values.values()):
            label.setText("")
        for stat in self.stats.values():
            stat.set("", "")
        self.power_caption.hide()
        self.power.hide()
        self._show_fps_hint(None, None)

    def _clear_errors(self):
        for widget in self.edits.values():
            _set_error(widget, False)
        self.error.hide()

    # ---- inputs

    def _build_inputs(self) -> QWidget:
        box = QWidget()
        box.setFixedWidth(350)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        grid.addWidget(_label("ASK FOR", "Caption"), 0, 1)
        grid.addWidget(_label("USED", "Caption"), 0, 3)
        self.edits: dict[str, QWidget] = {}
        self.used: dict[str, QLabel] = {}
        tips = {
            "fps": "Frames per second. In ILO mode (RadarDirect) the next FPS that works with the pulse period is "
                   "used.",
            "duty_cycle": "The part of each frame the radar transmits, from 0 to 1. 0.03 is 3 %. It sets the "
                          "number of pulses N in a frame: duty cycle = N × PRI × FPS.",
            "max_range": "The end of the range window in meters. It is rounded up to whole microframes of "
                         "16 range bins.",
            "pulse_period": "Auto lets pyx7configuration choose the shortest pulse period for the max range. "
                            "A larger value lowers the pulse repetition frequency (PRF) and the power density.",
        }
        rows = (("fps", "FPS", ""), ("duty_cycle", "Duty cycle", ""), ("max_range", "Max range", "m"),
                ("pulse_period", "Pulse period", ""))
        for i, (key, name, unit) in enumerate(rows, start=1):
            if key == "pulse_period":
                edit = QSpinBox()
                edit.setRange(0, 32)
                edit.setSpecialValueText("Auto")
                edit.valueChanged.connect(lambda _v: self.edited.emit())
            else:
                edit = QLineEdit()
                edit.setAcceptDrops(False)  # a preset dropped here opens
                edit.textChanged.connect(lambda _t: self.edited.emit())
            edit.setFixedWidth(110)
            edit.setToolTip(tips[key])
            label = _label(name)
            label.setToolTip(tips[key])
            used = _label("", "Used")
            used.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(label, i, 0)
            grid.addWidget(edit, i, 1)
            grid.addWidget(_label(unit, "Small"), i, 2)
            grid.addWidget(used, i, 3)
            self.edits[key] = edit
            self.used[key] = used
        grid.setColumnStretch(3, 1)
        lay.addLayout(grid)

        self.fps_hint = _label("", "Small", wrap=True)
        self.fps_hint.setTextFormat(Qt.RichText)
        self.fps_hint.linkActivated.connect(self._pick_fps)
        lay.addWidget(self.fps_hint)

        # a product with fixed sequences (ULPP) doesn't show them
        seq_box = QWidget()
        seq_box.setVisible(self.product.sequences is None)
        seq_lay = QVBoxLayout(seq_box)
        seq_lay.setContentsMargins(0, 2, 0, 0)
        seq_lay.setSpacing(6)
        seq_lay.addWidget(_label("SEQUENCE", "Caption"))
        self.sequence_choice = ComboBox()
        self.sequence_choice.addItems([name for name, _tx, _rx in core.SEQUENCE_CHOICES])
        self.sequence_choice.setToolTip("Pre-made Tx and Rx sequences. Choosing one fills the Tx and Rx Mask "
                                        "fields, and you can still edit them.")
        self.sequence_choice.activated.connect(self._on_sequence_chosen)
        seq_lay.addWidget(self.sequence_choice)
        fields = QHBoxLayout()
        fields.setSpacing(6)
        for key, name, tip in (
                ("tx", "Tx", "The Tx channel of each step, for example [0, 1]. 65535 is all Tx off."),
                ("rx", "Rx Mask", "The Rx mask of each step, for example [3, 3]. Bit 0 is Rx 0, bit 1 is Rx 1.")):
            edit = QLineEdit()
            edit.setAcceptDrops(False)
            edit.setToolTip(tip)
            edit.textChanged.connect(lambda _t: self._on_sequence_text())
            if key == "rx":
                fields.addSpacing(8)
            fields.addWidget(_label(name, "Small"))
            fields.addWidget(edit, 1)
            self.edits[key] = edit
        seq_lay.addLayout(fields)
        self.seq_hint = _label("", "Small", wrap=True)
        seq_lay.addWidget(self.seq_hint)
        lay.addWidget(seq_box)
        self._show_sequence()

        self.error = _label("", "Error", wrap=True)
        self.error.hide()
        lay.addWidget(self.error)
        lay.addStretch(1)
        return box

    def texts(self) -> list[str]:
        """The fields in the order of core.USER_FIELDS."""
        return [str(self.edits["pulse_period"].value()) if key == "pulse_period" else self.edits[key].text()
                for key in core.USER_FIELDS]

    def set_texts(self, texts):
        for widget in self.edits.values():
            widget.blockSignals(True)
        try:
            for key, text in zip(core.USER_FIELDS, texts):
                if self.product.sequences and key in ("tx", "rx"):
                    text = list(self.product.sequences[0 if key == "tx" else 1])
                if key == "pulse_period":
                    try:
                        self.edits[key].setValue(core.parse_int(text))
                    except ValueError:
                        self.edits[key].setValue(0)
                else:
                    self.edits[key].setText(str(text))
        finally:
            for widget in self.edits.values():
                widget.blockSignals(False)
        self._on_sequence_text(emit=False)
        self.edited.emit()

    def set_settings(self, settings: UserSettings):
        self.set_texts(settings.texts())

    def _on_sequence_chosen(self, index: int):
        _name, tx, rx = core.SEQUENCE_CHOICES[index]
        for key, values in (("tx", tx), ("rx", rx)):
            self.edits[key].blockSignals(True)
            self.edits[key].setText(str(list(values)))
            self.edits[key].blockSignals(False)
        self._on_sequence_text()

    def _on_sequence_text(self, emit: bool = True):
        self._show_sequence()
        if emit:
            self.edited.emit()

    def _show_sequence(self):
        """Select the pre-made sequence that is in the Tx and Rx Mask fields, or show Custom sequence,
        and describe the sequences."""
        texts = [self.edits[key].text() for key in ("tx", "rx")]
        try:
            tx, rx = [core.parse_int_list(text) if text.strip() else () for text in texts]
        except ValueError:
            tx = rx = None
        index = next((i for i, (_name, *choice) in enumerate(core.SEQUENCE_CHOICES) if choice == [tx, rx]), -1)
        self.sequence_choice.setPlaceholderText("Custom sequence" if any(t.strip() for t in texts)
                                                else "Choose a sequence")
        self.sequence_choice.setCurrentIndex(index)
        if tx is None or len(tx) != len(rx):
            text = ""  # the calculation shows what is wrong
        elif not tx:
            text = "No sequence yet. Choose one, or type it in the Tx and Rx Mask fields."
        elif core.ALL_TX_OFF in tx:
            text = "All Tx off: the X7 only receives, for example to measure the noise."
        else:
            steps, channels = len(tx), core.channel_count(rx)
            text = (f"{steps} step{'s' if steps > 1 else ''}, {channels} radar channel"
                    f"{'s' if channels != 1 else ''} in each frame")
        self.seq_hint.setText(text)

    def _pick_fps(self, value: str):
        self.edits["fps"].setText(value)

    # ---- results

    def _build_results(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        stats = QGridLayout()
        stats.setHorizontalSpacing(14)
        stats.setVerticalSpacing(10)
        self.stats = {key: Stat(caption) for key, caption in (
            ("fps", "Frame rate"), ("range", "Max range"), ("bins", "Range bins"),
            ("duty", "Duty cycle"), ("power", "Tx power"), ("channels", "Channels"))}
        for i, stat in enumerate(self.stats.values()):
            stats.addWidget(stat, i // 3, i % 3)
        for column in range(3):
            stats.setColumnStretch(column, 1)
        lay.addLayout(stats)

        lay.addSpacing(4)
        self.power_caption = _label("TX POWER LEVELS", "Caption")
        lay.addWidget(self.power_caption)
        self.power = PowerMeter()
        self.power.setToolTip("The estimated peak power spectral density in dBm/MHz of each Tx power level "
                              "for these settings. pyx7configuration uses the highest level that stays below "
                              "the regulatory limit.")
        lay.addWidget(self.power)

        lay.addSpacing(4)
        self.chip_grid = QGridLayout()
        self.chip_grid.setHorizontalSpacing(10)
        self.chip_grid.setVerticalSpacing(3)
        self.chip_values: dict[str, QLabel] = {}
        names = [("pulse_period", "Pulse period"), ("mframes_per_pulse", "Mframes per pulse"),
                 ("pulses_per_iteration", "Pulses per iteration"), ("iterations_per_frame", "Iterations per frame"),
                 ("interleaved_frames", "Interleaved frames"), ("pulses", "Pulses per frame (N)")]
        for i, (key, name) in enumerate(names):
            value = _label()
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row, column = divmod(i, 2)
            self.chip_grid.addWidget(_label(name, "Small"), row, column * 2)
            self.chip_grid.addWidget(value, row, column * 2 + 1)
            self.chip_values[key] = value
        self.chip_values["pulses"].setToolTip(
            "The pulses the radar transmits in each frame: pulses per iteration × iterations per frame × the "
            "number of active Tx channels, and × interleaved frames in ILO mode")
        self.chip_grid.setColumnStretch(1, 1)
        self.chip_grid.setColumnStretch(3, 1)
        lay.addLayout(self.chip_grid)

        # the timing of the pulses, one row each because the names are long
        timing = QGridLayout()
        timing.setHorizontalSpacing(10)
        timing.setVerticalSpacing(3)
        for row, (key, name, tip) in enumerate((
                ("prf", "Pulse Repetition Frequency (PRF)", "The pulses per second while the radar transmits"),
                ("pri", "Pulse Repetition Interval (PRI)", "The time from one pulse to the next, PRI = 1 / PRF"),
                ("on_time", "Transmission per frame", "How long the radar transmits in each frame, N × PRI. "
                                                      "The duty cycle is this time × FPS."))):
            value = _label()
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            value.setToolTip(tip)
            label = _label(name, "Small")
            label.setToolTip(tip)
            timing.addWidget(label, row, 0)
            timing.addWidget(value, row, 1)
            self.chip_values[key] = value
        timing.setColumnStretch(1, 1)
        lay.addLayout(timing)
        lay.addStretch(1)
        return box

    def show_result(self, result: Result | None, error: SettingError | None, valid_fps: list[float] | None):
        for key, widget in self.edits.items():
            _set_error(widget, error is not None and error.field == key)
        if error is not None:
            name = {"fps": "FPS", "duty_cycle": "Duty cycle", "max_range": "Max range", "pulse_period":
                    "Pulse period", "tx": "Tx sequence", "rx": "Rx mask sequence"}.get(error.field, "")
            self.error.setText(f"{name}: {error}" if name else str(error))
            self.error.show()
            self.state.setText(_dot(BAD, "Check the values"))
        else:
            self.error.hide()
            self.state.setText("")
        # the last results stay, dimmed, until the values work again
        self.results.setEnabled(result is not None)
        for label in self.used.values():
            label.setEnabled(result is not None)
        self._show_fps_hint(result, valid_fps)
        if result is None:
            return

        asked, used, chip = result.asked, result.used, result.chip
        changed_fps = core.float32_text(asked.fps) != core.float32_text(used.fps)
        self._set_used("fps", core.float32_text(used.fps), changed_fps,
                       "The next FPS that works with the pulse period" if changed_fps else "")
        duty_changed = asked.duty_cycle > 0 and abs(used.duty_cycle - asked.duty_cycle) > 0.01 * asked.duty_cycle
        self._set_used("duty_cycle", core.number_text(used.duty_cycle, 4), duty_changed,
                       f"{core.number_text(used.duty_cycle * 100, 4)} %, from whole pulses and iterations")
        range_changed = abs(used.max_range - asked.max_range) > 0.0005
        self._set_used("max_range", _meters(used.max_range), range_changed,
                       "Rounded up to whole microframes of 16 range bins" if range_changed else "")
        if asked.pulse_period == 0:
            self._set_used("pulse_period", f"{chip.pulse_period}  (auto)", False, "")
        else:
            pp_changed = asked.pulse_period != chip.pulse_period
            self._set_used("pulse_period", str(chip.pulse_period), pp_changed,
                           "The pulse period is at least the number of mframes per pulse, and in ILO mode it "
                           "goes up until an FPS works" if pp_changed else "")

        self.stats["fps"].set(f"{core.number_text(used.fps, 6)} fps",
                              f"a frame every {core.number_text(1000 / used.fps, 4)} ms")
        self.stats["range"].set(_meters(used.max_range), f"window from {_meters(result.min_range)}")
        self.stats["bins"].set(str(result.range_bins), f"{core.number_text(result.bin_length * 100, 3)} cm each")
        self.stats["duty"].set(f"{core.number_text(used.duty_cycle * 100, 4)} %",
                               f"transmits {core.number_text(result.on_time * 1000, 4)} ms per frame")
        psd = result.psd[chip.tx_power - 1] if 0 < chip.tx_power <= len(result.psd) else None
        self.stats["power"].set(f"{chip.tx_power} of 4", f"{psd:.2f} dBm/MHz" if psd is not None else "")
        steps = len(chip.tx)
        self.stats["channels"].set(str(result.channels), "all Tx off" if core.ALL_TX_OFF in chip.tx
                                   else f"{steps} step{'s' if steps > 1 else ''}")

        if result.psd:
            self.power_caption.setText(f"TX POWER LEVELS  ·  PEAK PSD IN dBm/MHz, LIMIT {result.psd_limit:.2f}")
            self.power.set_data(result.psd, result.psd_limit, chip.tx_power, self.color)
        self.power_caption.setVisible(bool(result.psd))
        self.power.setVisible(bool(result.psd))

        pri = f"{core.number_text(result.pri * 1e9, 6)} ns"
        timing = {"pulses": str(result.pulses), "prf": f"{core.number_text(result.prf / 1e6, 6)} MHz", "pri": pri,
                  "on_time": f"N × PRI = {result.pulses} × {pri} = {core.number_text(result.on_time * 1000, 4)} ms"}
        for key, label in self.chip_values.items():
            label.setText(timing[key] if key in timing else str(getattr(chip, key)))
        self.chip_values["interleaved_frames"].setEnabled(self.product.ilo_mode)

    def _set_used(self, key: str, text: str, changed: bool, tip: str):
        label = self.used[key]
        label.setText(text)
        label.setToolTip(tip)
        if bool(label.property("changed")) != changed:
            label.setProperty("changed", changed)
            label.style().unpolish(label)
            label.style().polish(label)

    def _show_fps_hint(self, result: Result | None, valid_fps: list[float] | None):
        if not self.product.ilo_mode:
            self.fps_hint.setText("Any FPS works in VCO mode.")
            return
        if valid_fps is None:
            self.fps_hint.setText("")
            return
        pp = result.chip.pulse_period if result is not None else self.edits["pulse_period"].value()
        if not valid_fps:
            self.fps_hint.setText(f"No FPS works with pulse period {pp}.")
            return
        current = core.float32_text(result.used.fps) if result is not None else ""
        links = []
        for value in valid_fps:
            text = core.float32_text(value)
            style = (f"color:{TEXT}; font-weight:600; text-decoration:none" if text == current
                     else f"color:{ACCENT}; text-decoration:none")
            links.append(f"<a href='{text}' style='{style}'>{core.number_text(value, 6)}</a>")
        self.fps_hint.setText(f"FPS that work with pulse period {pp} (click one):&nbsp; " + "&nbsp; ".join(links))


# ------------------------------------------------------------------------------ output

class CodeHighlighter(QSyntaxHighlighter):
    """Colors for the JSON and C text of the output."""

    def __init__(self, document):
        super().__init__(document)

        def fmt(color: str, bold: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Bold)
            return f

        number = (re.compile(r"-?\b(?:0b[01]+|0x[0-9a-fA-F]+|\d+(?:\.\d+)?)(?:u16|f)?\b"), fmt("#F2A65A"))
        self.rules = {
            "json": [number, (re.compile(r'"(?:[^"\\]|\\.)*"'), fmt("#A5E075")),
                     (re.compile(r'"(?:[^"\\]|\\.)*"(?=\s*:)'), fmt("#79C0FF"))],
            "c": [number, (re.compile(r"\b(?:static|const|uint16_t|\w*x7_chip_config_t|\w*trx_config_t)\b"),
                           fmt("#D2A8FF")),
                  (re.compile(r"\.\w+(?=\s*=)"), fmt("#79C0FF")), (re.compile(r'#include|"[^"]*"'), fmt("#A5E075")),
                  (re.compile(r"//.*$"), fmt(MUTED))],
            "details": [(re.compile(r"^----.*----$"), fmt(TEXT, True)), (re.compile(r"^X7\w+$"), fmt("#79C0FF"))],
        }
        self.mode = "json"

    def set_mode(self, mode: str):
        if mode != self.mode:
            self.mode = mode
            self.rehighlight()

    def highlightBlock(self, text: str):
        for regex, f in self.rules.get(self.mode, []):
            for m in regex.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), f)


class PasteDialog(QDialog):
    """Chip settings pasted as preset JSON or C structs, turned into user settings."""

    def __init__(self, parent, engine: core.Engine, module: str, product: Product, text: str = ""):
        super().__init__(parent)
        self.engine, self.module, self.product = engine, module, product
        self.settings: list[UserSettings] = []
        self.setWindowTitle("Paste chip settings")
        self.resize(640, 520)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        sections = " and ".join(block.section for block in product.blocks)
        sections += " sections" if len(product.blocks) > 1 else " section"
        structs = (product.chip_struct if product.trx_struct is None
                   else f"{product.chip_struct} and {product.trx_struct}")
        single = (f" Without settings of {product.blocks[1].title} it switches to single mode, when no preset "
                  f"is open."
                  if product.single_mode else "")
        lay.addWidget(_label(
            f"Paste the chip settings of {product.title}: the {sections} of a preset (or the whole "
            f"preset), or the {structs} structs of C code. The configurator finds the "
            f"values that give these settings and puts them in the fields.{single}", "", wrap=True))
        self.edit = QPlainTextEdit()
        self.edit.setFont(mono_font())
        self.edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.edit.setPlainText(text)
        self._highlighter = CodeHighlighter(self.edit.document())
        self._highlighter.set_mode("c" if "x7_chip_config_t" in text else "json")
        lay.addWidget(self.edit, 1)
        self.error = _label("", "Error", wrap=True)
        self.error.hide()
        lay.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Find the values")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        ok.clicked.connect(self._calculate)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        lay.addLayout(buttons)

    def _calculate(self):
        text = self.edit.toPlainText()
        try:
            if "x7_chip_config_t" in text:
                chips = core.read_c_chip_settings(text, self.product)
            else:
                chips = core.read_preset_chip_settings(core.parse_preset_text(text), self.product)
            self.settings = [self.engine.reverse(chip, self.module, self.product) for chip in chips]
        except ValueError as e:
            self.error.setText(str(e))
            self.error.show()
            return
        self.accept()


class TargetBar(QFrame):
    """The preset of the demo launcher that the configurator saves into, with its buttons."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TargetBar")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.info = _label()
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.info, 1)
        self.load_btn = QPushButton("Load its settings")
        self.load_btn.setToolTip("Put the radar settings of this preset in the fields")
        self.new_btn = QPushButton("Save as new preset…")
        self.new_btn.setToolTip("Save a copy of this preset with these radar settings in My presets of the demo")
        self.update_btn = QPushButton("Update preset")
        self.update_btn.setObjectName("Primary")
        for b in (self.load_btn, self.new_btn, self.update_btn):
            row.addWidget(b)
        lay.addLayout(row)
        self.warnings = _label("", "", wrap=True)
        self.warnings.hide()
        lay.addWidget(self.warnings)

    def set_warnings(self, warnings: list[str]):
        self.warnings.setText("<br>".join(_dot(WARN, escape(w)) for w in warnings))
        self.warnings.setVisible(bool(warnings))


# ------------------------------------------------------------------------------ window

class ConfigWindow(QMainWindow):
    """The X7 Configurator. The demo launcher sets a PresetTarget and connects the two signals, and
    then writes the text of build_preset_text into its presets."""

    save_new_requested = Signal()
    update_requested = Signal(str)  # path of the preset

    def __init__(self, parent=None):
        super().__init__(parent)
        self.store = QSettings(QSettings.IniFormat, QSettings.UserScope, "Novelda", "X7Configurator")
        self.engine, self.engine_error = core.load_engine()
        self.module = MODULES[0]
        self.product = PRODUCTS.get(str(self.store.value("product", "")), PRODUCTS["RadarDirect"])
        # dual mode, or single mode where a product with single mode only runs its first block. The
        # reference preset fixes it, see _follow_reference_mode, else the user chooses.
        self.dual_mode = False
        self.target: PresetTarget | None = None
        self.results: list[Result] | None = None
        self.waiting_for_values = True  # a block in use has no values yet, see BlockCard.is_blank
        # the chip settings to compare with: (file, {block key: ChipSettings or None}), from the launcher's
        # preset or the preset opened last
        self.reference: tuple[Path, dict] | None = None
        self.reference_error = ""
        self.reference_data: dict = {}  # the parsed reference preset
        # by block key: why the section of the reference preset can't be used, see core.read_reference
        self.reference_problems: dict[str, str] = {}
        self.cards: dict[str, list[BlockCard]] = {}

        self._calc_timer = QTimer(self, singleShot=True, interval=60)
        self._calc_timer.timeout.connect(self.recalculate)
        self._build_ui()
        self._clear_fields()
        self._set_dual_mode(self.dual_mode, recalculate=False)
        self._set_product(self.product.key)
        geometry = self.store.value("geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        split = self.store.value("split")
        if isinstance(split, QByteArray):
            self.body.restoreState(split)

    # ---- layout

    def _build_ui(self):
        self.setWindowTitle("X7 Configurator")
        self.setWindowIcon(QIcon(str(ICON_FILE)))
        self.setAcceptDrops(True)
        self.resize(1360, 900)
        self.setStyleSheet(ui_theme.BASE_STYLE_SHEET + STYLE_SHEET)

        root = QWidget()
        root.setObjectName("ToolRoot")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_header())
        self.target_bar = TargetBar()
        self.target_bar.load_btn.clicked.connect(self.load_target_preset)
        self.target_bar.new_btn.clicked.connect(lambda: self.save_new_requested.emit())
        self.target_bar.update_btn.clicked.connect(
            lambda: self.target and self.target.preset and self.update_requested.emit(str(self.target.preset)))
        self.target_bar.hide()
        lay.addWidget(self.target_bar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_body())
        self.stack.addWidget(self._build_engine_panel())
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        where = self.engine.location if self.engine else "not loaded"
        location = _label(f"pyx7configuration   {where}", "Small")
        self.statusBar().addPermanentWidget(location)

        for keys, slot in (("Ctrl+O", self.open_preset_dialog), ("Ctrl+Shift+V", self._paste_from_clipboard),
                           ("Ctrl+S", self._save_shortcut), ("Ctrl+Shift+C", self.copy_output)):
            QShortcut(QKeySequence(keys), self).activated.connect(slot)
        self._show_engine_state()

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        lay = QHBoxLayout(header)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(10)
        logo = QLabel()
        pix = QPixmap(str(LOGO_FILE))
        if not pix.isNull():
            logo.setPixmap(pix.scaledToHeight(26, Qt.SmoothTransformation))
        lay.addWidget(logo)
        lay.addSpacing(8)
        lay.addWidget(_label("X7 Configurator", "HeaderTitle"))
        lay.addSpacing(16)

        self.product_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        segments = QHBoxLayout()
        segments.setSpacing(0)
        for i, product in enumerate(PRODUCTS.values()):
            btn = QPushButton(product.title)
            btn.setObjectName("Segment")
            btn.setCheckable(True)
            btn.setProperty("first", i == 0)
            btn.setProperty("last", i == len(PRODUCTS) - 1)
            btn.clicked.connect(lambda _c=False, k=product.key: self._set_product(k))
            group.addButton(btn)
            segments.addWidget(btn)
            self.product_buttons[product.key] = btn
        lay.addLayout(segments)
        self.module_badge = _label("", "Badge")
        lay.addWidget(self.module_badge, 0, Qt.AlignVCenter)
        lay.addStretch(1)

        open_btn = QToolButton()
        open_btn.setText("Open ▾")
        open_btn.setPopupMode(QToolButton.InstantPopup)
        self.open_menu = QMenu(open_btn)
        self.open_menu.aboutToShow.connect(self._fill_open_menu)
        open_btn.setMenu(self.open_menu)
        export_btn = QToolButton()
        export_btn.setText("Export ▾")
        export_btn.setPopupMode(QToolButton.InstantPopup)
        export_menu = QMenu(export_btn)
        self.export_preset_action = export_menu.addAction("Preset file…", self.export_preset)
        self.export_c_action = export_menu.addAction("C file…", self.export_c)
        export_btn.setMenu(export_menu)
        lay.addWidget(open_btn)
        lay.addWidget(export_btn)
        return header

    def _fill_open_menu(self):
        menu = self.open_menu
        menu.clear()
        enabled = self.engine is not None
        menu.addAction(f"Preset…\t{_keys('Ctrl+O')}", self.open_preset_dialog).setEnabled(enabled)
        menu.addAction(f"Paste chip settings…\t{_keys('Ctrl+Shift+V')}",
                       self._paste_from_clipboard).setEnabled(enabled)
        found = core.examples()
        if found:
            menu.addSection("Start from")
            for title, path in found:
                menu.addAction(title, lambda p=path: self.load_preset_file(p)).setEnabled(enabled)
        menu.addSeparator()
        menu.addAction("Start values of " + self.product.title, self._reset_fields).setEnabled(enabled)

    def _build_body(self) -> QWidget:
        self.body = QSplitter(Qt.Horizontal)
        self.body.setChildrenCollapsible(False)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setObjectName("ToolRoot")
        col = QVBoxLayout(content)
        col.setContentsMargins(16, 14, 8, 16)
        col.setSpacing(12)
        self.product_hint = _label("", "Small", wrap=True)
        col.addWidget(self.product_hint)
        for product in PRODUCTS.values():
            cards = []
            for block in product.blocks:
                card = BlockCard(block, product)
                card.edited.connect(self._calc_timer.start)
                card.dual_mode_clicked.connect(self._set_dual_mode)
                col.addWidget(card)
                cards.append(card)
            self.cards[product.key] = cards
        col.addStretch(1)
        scroll.setWidget(content)
        self.body.addWidget(scroll)
        self.body.addWidget(self._build_output())
        self.body.setStretchFactor(0, 1)
        self.body.setSizes([900, 440])
        return self.body

    def _build_output(self) -> QWidget:
        wrap = QWidget()
        wrap_lay = QVBoxLayout(wrap)
        wrap_lay.setContentsMargins(8, 14, 16, 16)
        card = QFrame()
        card.setObjectName("OutputCard")
        wrap_lay.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 8, 12, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        for _key, title in OUTPUT_VIEWS:
            self.tabs.addTab(title)
        self.tabs.setCurrentIndex(max(0, min(int(self.store.value("output_view", 0) or 0), len(OUTPUT_VIEWS) - 1)))
        self.tabs.currentChanged.connect(self._on_output_view)
        head.addWidget(self.tabs, 1)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setToolTip(f"Copy the text to the clipboard ({_keys('Ctrl+Shift+C')})")
        self.copy_btn.clicked.connect(self.copy_output)
        head.addWidget(self.copy_btn, 0, Qt.AlignVCenter)
        lay.addLayout(head)

        self.output_stack = QStackedWidget()
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setFont(mono_font())
        self.code.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.code.setAcceptDrops(False)
        self.highlighter = CodeHighlighter(self.code.document())
        self.changes = QTextBrowser()
        self.changes.setOpenLinks(False)
        self.output_stack.addWidget(self.code)
        self.output_stack.addWidget(self.changes)
        lay.addWidget(self.output_stack, 1)
        self.output_hint = _label("", "Small", wrap=True)
        lay.addWidget(self.output_hint)
        return wrap

    def _build_engine_panel(self) -> QWidget:
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(60, 60, 60, 60)
        panel = QFrame()
        panel.setObjectName("EnginePanel")
        panel.setMaximumWidth(720)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)
        lay.addWidget(_label("pyx7configuration is not available", "BlockTitle"))
        self.engine_text = _label("", "", wrap=True)
        self.engine_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.engine_text)
        retry = QPushButton("Try again")
        retry.clicked.connect(self._retry_engine)
        lay.addWidget(retry, 0, Qt.AlignLeft)
        outer.addWidget(panel, 0, Qt.AlignHCenter)
        outer.addStretch(1)
        return wrap

    def _show_engine_state(self):
        self.stack.setCurrentIndex(0 if self.engine else 1)
        self.engine_text.setText(self.engine_error)
        chips = self.engine.chips(self.module) if self.engine else 0
        self.module_badge.setText(f"{self.module}  ·  {chips} chip{'s' if chips != 1 else ''}" if self.engine
                                  else self.module)
        self.module_badge.setToolTip("The X7 module. Only X7F202 has predefined parameters in pyx7configuration.")

    def _retry_engine(self):
        self.engine, self.engine_error = core.load_engine()
        self._show_engine_state()
        self.set_target(self.target)

    # ---- product and fields

    def _all_cards(self) -> list[BlockCard]:
        return [card for cards in self.cards.values() for card in cards]

    def _set_product(self, key: str):
        if self.target is None and key != self.product.key:
            self._clear_reference()  # a preset of the other product
        self.product = PRODUCTS[key]
        if self.target is None:
            self.store.setValue("product", key)
        self.product_buttons[key].setChecked(True)
        for product_key, cards in self.cards.items():
            for card in cards:
                card.setVisible(product_key == key)
        self.product_hint.setText(PRODUCT_HINTS.get(key, ""))
        self._set_reference_from_target()
        self.recalculate()

    def _cards(self) -> list[BlockCard]:
        return self.cards[self.product.key]

    def _used_blocks(self) -> tuple[core.Block, ...]:
        """The blocks of the product that the radar runs in the mode of the window."""
        return core.used_blocks(self.product, self.dual_mode)

    def _set_dual_mode(self, dual: bool, recalculate: bool = True):
        """Dual mode, or single mode, where the blocks that a product with single mode doesn't run are
        grayed out and left out of the output and of saved presets."""
        self.dual_mode = dual
        for product in PRODUCTS.values():
            used = core.used_blocks(product, dual)
            for block, card in zip(product.blocks, self.cards[product.key]):
                card.set_in_use(block in used)
        if recalculate:
            self.recalculate()

    def _clear_reference(self):
        self.reference, self.reference_error, self.reference_problems, self.reference_data = None, "", {}, {}
        self._follow_reference_mode()

    def _follow_reference_mode(self):
        """The reference preset fixes single or dual mode: dual when it has the radar settings of all
        blocks, so saving never adds or leaves out a block. Without one the user chooses."""
        locked = self.product.single_mode and self.reference is not None and not self.reference_error
        if locked:
            self._set_dual_mode(core.read_dual_mode(self.reference_data, self.product), recalculate=False)
        for card in self._cards():
            card.lock_dual_mode(self.reference[0].name if locked else "")

    def _clear_fields(self):
        """Empty fields, with an automatic pulse period. A new window starts with them, so that the
        values come from the user or from a preset the user loads."""
        for card in self._all_cards():
            card.set_texts(["", "", "", "0", "", ""])
            card.show_blank()

    def _reset_fields(self):
        for block, card in zip(self.product.blocks, self._cards()):
            card.set_settings(block.start)
        self.statusBar().showMessage(f"Start values of {self.product.title}", 5000)

    # ---- calculation

    def recalculate(self):
        self._calc_timer.stop()
        if self.engine is None:
            self.results = None
            self._update_output()
            self._update_target_state()
            return
        results: list[Result] | None = []
        self.waiting_for_values = False
        for card in self._cards()[:len(self._used_blocks())]:
            if card.is_blank():
                card.show_blank()
                self.waiting_for_values, results = True, None
                continue
            result, error, valid = None, None, None
            try:
                result = self.engine.calculate(core.user_settings(card.texts()), self.module, self.product)
            except SettingError as e:
                error = e
            if self.product.ilo_mode:
                pp = result.chip.pulse_period if result else card.edits["pulse_period"].value()
                if pp > 0:
                    try:
                        valid = self.engine.valid_fps(pp, self.module, self.product)
                    except Exception:
                        valid = None
            card.show_result(result, error, valid)
            if result is None:
                results = None
            elif results is not None:
                results.append(result)
        self.results = results
        self._update_output()
        self._update_target_state()

    def current_results(self) -> list[Result] | None:
        """The results of the values in the fields now, None when a value is not valid. A change
        of a field is calculated a moment later, see _calc_timer, so saving and copying ask here."""
        if self._calc_timer.isActive():
            self.recalculate()
        return self.results

    def _output_kind(self) -> str:
        return OUTPUT_VIEWS[self.tabs.currentIndex()][0]

    def _on_output_view(self, index: int):
        self.store.setValue("output_view", index)
        self._update_output()

    def _update_output(self):
        kind = self._output_kind()
        ok = self.results is not None
        self.copy_btn.setEnabled(ok)
        self.export_preset_action.setEnabled(ok)
        self.export_c_action.setEnabled(ok)
        changes = self._changes()
        count = sum(len(c) for c in changes.values() if c)
        self.tabs.setTabText(3, f"Changes ({count})" if count else "Changes")
        self.output_hint.setText(OUTPUT_HINTS[kind])

        if kind == "changes":
            self.output_stack.setCurrentIndex(1)
            self.changes.setHtml(self._changes_html(changes))
            return
        self.output_stack.setCurrentIndex(0)
        self.highlighter.set_mode(kind)
        if not ok:
            self.code.setPlainText("" if self.engine is None else self._waiting_text())
            return
        bar = self.code.verticalScrollBar().value()
        self.code.setPlainText(core.output_text(kind, self.product, self.results))
        self.code.verticalScrollBar().setValue(bar)

    def _changes(self) -> dict[str, list | None]:
        """By block key: the changes from the reference preset, None when it has no such section."""
        if self.reference is None or self.results is None:
            return {}
        _path, chips = self.reference
        return {block.key: (core.chip_changes(chips[block.key], result.chip, self.product)
                            if chips.get(block.key) is not None else None)
                for block, result in zip(self.product.blocks, self.results)}

    def _waiting_text(self) -> str:
        """What the user has to do before there are results."""
        if self.waiting_for_values:
            return "Type the values or load a preset."
        return "Fix the values marked in red to see the chip settings."

    def _changes_html(self, changes: dict) -> str:
        muted = f"color:{MUTED}"
        if self.reference is None:
            return (f"<p style='{muted}'>Open a preset, or open the configurator from the demo launcher, to see "
                    f"what changes in it.</p>")
        path = self.reference[0]
        if self.reference_error:
            return f"<p style='color:{BAD}'>{escape(self.reference_error)}</p>"
        if self.results is None:
            return f"<p style='{muted}'>{escape(self._waiting_text())}</p>"
        parts = [f"<p style='{muted}'>Compared with {escape(path.name)}</p>"]
        used = self._used_blocks()
        for block in self.product.blocks:
            if block not in used:
                continue  # a single mode preset has no section of it
            color = BLOCK_COLORS.get(block.key, ACCENT)
            parts.append(f"<p style='margin-top:12px'><b style='color:{color}'>&#9679;</b>&nbsp; "
                         f"<b>{escape(block.section)}</b></p>")
            rows = changes.get(block.key)
            if block.key in self.reference_problems:
                parts.append(f"<p style='color:{WARN}'>{escape(self.reference_problems[block.key])}</p>")
            elif rows is None:
                parts.append(f"<p style='{muted}'>Not in the preset yet, saving adds it.</p>")
            elif not rows:
                parts.append(f"<p style='{muted}'>No changes</p>")
            else:
                cells = "".join(
                    f"<tr><td style='padding:2px 14px 2px 0'>{escape(key)}</td>"
                    f"<td style='padding:2px 8px; {muted}'>{escape(old)}</td><td style='{muted}'>&#8594;</td>"
                    f"<td style='padding:2px 8px; color:{ACCENT}'><b>{escape(new)}</b></td></tr>"
                    for key, old, new in rows)
                parts.append(f"<table cellspacing='0'>{cells}</table>")
        return "".join(parts)

    def copy_output(self):
        results = self.current_results()
        if self._output_kind() == "changes":
            QApplication.clipboard().setText(self.changes.toPlainText())
        elif results is not None:
            QApplication.clipboard().setText(self.code.toPlainText())
        else:
            return
        self.statusBar().showMessage("Copied to the clipboard", 3000)

    # ---- the preset of the launcher

    def set_target(self, target: PresetTarget | None):
        """The demo and preset of the launcher, or None on its own. The fields keep their values."""
        if target is None and self.target is not None:
            self._clear_reference()
        self.target = target
        for key, btn in self.product_buttons.items():
            btn.setEnabled(target is None)
            btn.setToolTip("" if target is None else f"{target.demo} uses {PRODUCTS[target.product].title}")
        self.setWindowTitle(f"X7 Configurator  ·  {target.demo}" if target else "X7 Configurator")
        self.target_bar.setVisible(target is not None)
        if target is not None and target.product in PRODUCTS and target.product != self.product.key:
            self._set_product(target.product)  # also sets the reference
        else:
            self._set_reference_from_target()
            self.recalculate()

    def _set_reference_from_target(self):
        if self.target is None:
            return
        self._clear_reference()
        path = self.target.preset
        if path is None:
            return
        chips = {}
        try:
            data = core.parse_preset_text(path.read_text(encoding="utf-8-sig"))
            chips, self.reference_problems = core.read_reference(data, self.product)
            self.reference_data = data
        except (OSError, ValueError) as e:
            self.reference_error = f"Can't read {path.name}: {e}"
        self.reference = (path, chips)
        self._follow_reference_mode()

    def _update_target_state(self):
        target = self.target
        if target is None:
            return
        bar = self.target_bar
        ok = self.results is not None
        preset = target.preset
        if preset is None:
            bar.info.setText(f"<b>{escape(target.demo)}</b>&nbsp; · &nbsp;<span style='color:{MUTED}'>no preset "
                             f"selected in the launcher</span>")
        else:
            # Ctrl+S updates your own preset and saves a new one from an example, see _save_shortcut
            if target.editable:
                action, kind = "saves into", "your preset"
            else:
                action, kind = "saves a new preset from", "example preset, it can't be changed"
            bar.info.setText(f"<span style='color:{MUTED}'>{escape(_keys('Ctrl+S'))} {action}</span>&nbsp; "
                             f"<b>{escape(target.demo)}</b>&nbsp; · &nbsp;<b>{escape(preset.stem)}</b>&nbsp; "
                             f"<span style='color:{MUTED}'>({kind})</span>")
            bar.info.setToolTip(str(preset))

        warnings = []
        chips = self.reference[1] if self.reference else {}
        if self.reference_error:
            warnings.append(self.reference_error)
        elif preset is not None:
            problems = self.reference_problems
            used = self._used_blocks()
            missing = [b.section for b in used if chips.get(b.key) is None and b.key not in problems]
            if missing:
                warnings.append(f"{preset.stem} has no {' or '.join(missing)} section, saving adds it.")
            for block in used:
                if block.key in problems:
                    warnings.append(f"{problems[block.key]}. Saving writes the values of the configurator "
                                    f"into {block.section}.")
            if target.playback and not target.radar_in_playback:
                warnings.append(f"{preset.stem} plays back a recording, which keeps the radar settings it was "
                                f"recorded with. Save the settings into a live preset.")
        if ok:
            for block, result in zip(self.product.blocks, self.results):
                for key, name in self.product.radar_source_keys():
                    limit = target.limits.get(key)
                    value = getattr(result.chip, name)
                    if limit is not None and not isinstance(value, tuple) and value > limit:
                        warnings.append(f"{block.title}: {key} {core.value_text(name, value)} is more than "
                                        f"{target.demo} takes ({limit:g}), it uses {limit:g}.")
                chip = result.chip
                pulses = chip.pulses_per_iteration * chip.iterations_per_frame
                if target.max_pulses and pulses > target.max_pulses:
                    # the demo lowers PulsesPerIteration, see limit_pulses in ulpp_onhost_demo.py
                    ppi = target.max_pulses // chip.iterations_per_frame
                    uses = (f"it uses PulsesPerIteration {ppi}, which gives "
                            f"{10*math.log10(chip.pulses_per_iteration/ppi):.1f} dB less SNR than on the chip"
                            if ppi else "it can't run these settings")
                    warnings.append(f"{block.title}: PulsesPerIteration × IterationsPerFrame = "
                                    f"{chip.pulses_per_iteration} × {chip.iterations_per_frame} = {pulses} is more "
                                    f"than {target.demo} takes ({target.max_pulses}), {uses}.")
        bar.set_warnings(warnings)

        # a preset in single mode has no settings of the other blocks, so the first block is enough
        has_settings = (preset is not None and not self.reference_error
                        and chips.get(self.product.blocks[0].key) is not None)
        bar.load_btn.setEnabled(has_settings and self.engine is not None)
        bar.new_btn.setEnabled(ok)
        bar.update_btn.setEnabled(ok and target.editable and preset is not None and preset.is_file()
                                  and not self.reference_error)
        name = preset.stem if preset is not None else "preset"
        bar.update_btn.setText(f"Update {name}")
        bar.update_btn.setToolTip(f"Write these radar settings into {name} ({_keys('Ctrl+S')})" if target.editable else
                                  "Example presets can't be changed. Use Save as new preset.")

    def build_preset_text(self, base: Path | None) -> str:
        """The text of a preset with these settings: base with its RadarSource sections and UserConfig
        section changed, or the example preset of templates/ without base. Raises ValueError."""
        results = self.current_results()
        if self.engine is None:
            raise ValueError("pyx7configuration is not available, so there are no radar settings to save.")
        if results is None and self.waiting_for_values:
            raise ValueError("There are no radar settings yet. Type the values, or load them from a preset.")
        if results is None:
            raise ValueError("Some values are not valid, they are marked in red.")
        base_text = base.read_text(encoding="utf-8-sig") if base is not None else None
        return core.preset_text(base_text, self.module, self.product, results)

    def saved(self, path: Path):
        """The launcher wrote a preset made with build_preset_text."""
        self.statusBar().showMessage(f"Saved {path}", 8000)

    def load_target_preset(self):
        """Put the settings of the launcher's preset in the fields, when it has radar settings."""
        if self.target is None or self.target.preset is None:
            return
        if self.target_bar.load_btn.isEnabled():
            self.load_preset_file(self.target.preset)
        else:
            why = self.reference_error or "; ".join(self.reference_problems.values()) or "it has no radar settings"
            self.statusBar().showMessage(f"The settings of {self.target.preset.name} are not loaded: {why}", 12000)

    def _save_shortcut(self):
        if self.current_results() is None:
            return
        if self.target is None:
            self.export_preset()
        elif self.target_bar.update_btn.isEnabled():
            self.target_bar.update_btn.click()
        else:
            self.save_new_requested.emit()

    # ---- open, paste and export

    def _start_folder(self) -> str:
        if self.reference is not None and self.reference[0].parent.is_dir():
            return str(self.reference[0].parent)
        return str(self.product.preset_dir) if self.product.preset_dir.is_dir() else ""

    def open_preset_dialog(self):
        if self.engine is None:
            return
        name, _ = QFileDialog.getOpenFileName(self, "Open a preset", self._start_folder(),
                                              "Presets (*.json);;All files (*)")
        if name:
            self.load_preset_file(Path(name))

    def load_preset_file(self, path: Path):
        """Put the settings of a preset in the fields: its UserConfig section, else the user settings
        that give its chip settings."""
        if self.engine is None:
            return
        path = Path(path)
        try:
            data = core.parse_preset_text(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Open", f"Can't read {path}:\n{e}")
            return

        try:
            example = core.read_example(data)
        except ValueError as e:
            QMessageBox.warning(self, "Open", f"Can't use {path.name}:\n{e}")
            return
        if example is not None:
            self._cards()[0].set_settings(example)
            self.statusBar().showMessage(f"Put the values of {path.name} in {self.product.blocks[0].title}", 8000)
            return

        product = core.detect_product(data)
        if product is None:
            sections = " or ".join(sorted({b.section for p in PRODUCTS.values() for b in p.blocks}))
            QMessageBox.information(self, "Open", f"{path.name} has no radar settings ({sections} section).")
            return
        if self.target is not None and product.key != self.target.product:
            QMessageBox.information(self, "Open", f"{path.name} has {product.title} settings, but "
                                                  f"{self.target.demo} uses "
                                                  f"{PRODUCTS[self.target.product].title} settings.")
            return
        try:
            by_key, problems = core.read_reference(data, product)
            # a ULPP preset without RadarSource.Mode1 is single mode, and only fills Mode 0
            dual = core.read_dual_mode(data, product)
            used = core.used_blocks(product, dual)
            chips = [by_key[block.key] for block in used]
            from_user_config = core.read_user_config(data, product)
            settings = from_user_config[1][:len(used)] if from_user_config is not None else None
            source = "its UserConfig section"
            if settings is not None and (None in settings or not self._gives_chip_settings(settings, chips, product)):
                # the radar settings were changed by hand after the configurator saved them
                settings = None
                source = "its chip settings, which are not the ones of its UserConfig section"
            elif settings is None:
                source = "its chip settings, it has no UserConfig section"
            if settings is None:
                for block, chip in zip(used, chips):
                    if chip is None:
                        core.read_chip_settings(data, product, block)  # raises the reason
                settings = [self.engine.reverse(chip, self.module, product) for chip in chips]
        except ValueError as e:
            QMessageBox.warning(self, "Open", f"Can't use the settings of {path.name}:\n{e}")
            return

        if product.key != self.product.key:
            self._set_product(product.key)
        # the opened preset becomes the reference and fixes the mode, the launcher's preset stays it
        if self.target is None:
            self.reference = (path, by_key)
            self.reference_error, self.reference_problems, self.reference_data = "", problems, data
            self._follow_reference_mode()
        for card, value in zip(self._cards(), settings):
            card.set_settings(value)
        self.recalculate()
        changed = sum(len(c) for c in self._changes().values() if c)
        note = (f" These values give other chip settings than the ones in the preset, see Changes ({changed})."
                if changed and self.reference is not None and self.reference[0] == path else "")
        mode = f" ({'dual' if self.dual_mode else 'single'} mode)" if product.single_mode else ""
        self.statusBar().showMessage(f"Loaded {path.name}{mode}, the values come from {source}.{note}", 12000)

    def _gives_chip_settings(self, settings: list, chips: list, product: Product) -> bool:
        """The user settings give the chip settings of the preset. A block without chip settings in
        the preset counts as the same."""
        for user, chip in zip(settings, chips):
            if chip is None:
                continue
            try:
                calculated = self.engine.calculate(user, self.module, product).chip
            except ValueError:
                return False
            if core.chip_changes(chip, calculated, product):
                return False
        return True

    def _paste_from_clipboard(self):
        if self.engine is None:
            return
        text = QApplication.clipboard().text()
        looks_right = "x7_chip_config_t" in text or "RadarSource" in text or "PulsesPerIteration" in text
        dialog = PasteDialog(self, self.engine, self.module, self.product, text if looks_right else "")
        if dialog.exec():
            # settings of only the first block are single mode, unless the reference preset fixes the mode
            locked = self.reference is not None and not self.reference_error
            if self.product.single_mode and not locked:
                self._set_dual_mode(len(dialog.settings) == len(self.product.blocks), recalculate=False)
            for card, value in zip(self._cards(), dialog.settings):
                card.set_settings(value)
            self.recalculate()
            mode = f" ({'dual' if self.dual_mode else 'single'} mode)" if self.product.single_mode else ""
            self.statusBar().showMessage(f"Put the values that give the pasted chip settings in the fields{mode}",
                                         8000)

    def export_preset(self):
        if self.current_results() is None:
            return
        base = self.reference[0] if self.reference is not None and not self.reference_error else None
        try:
            text = self.build_preset_text(base)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Export", str(e))
            return
        start = str(base.with_name(f"{base.stem}_x7config.json")) if base else self._start_folder()
        self._write_file("Export a preset", start, "Presets (*.json)", ".json", text)

    def export_c(self):
        results = self.current_results()
        if results is not None:
            self._write_file("Export C code", "", "C files (*.c)", ".c",
                             core.c_file_text(self.module, self.product, results))

    def _write_file(self, title: str, start: str, file_filter: str, suffix: str, text: str):
        name, _ = QFileDialog.getSaveFileName(self, title, start, f"{file_filter};;All files (*)")
        if not name:
            return
        path = Path(name)
        if not path.suffix:
            path = path.with_suffix(suffix)
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(self, title, f"Can't write {path}:\n{e}")
            return
        self.statusBar().showMessage(f"Saved {path}", 8000)

    # ---- window

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if len(urls) == 1 and urls[0].isLocalFile() and urls[0].toLocalFile().lower().endswith(".json"):
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            event.acceptProposedAction()
            self.activateWindow()
            self.load_preset_file(Path(urls[0].toLocalFile()))

    def closeEvent(self, event):
        self.store.setValue("geometry", self.saveGeometry())
        self.store.setValue("split", self.body.saveState())
        super().closeEvent(event)


def main():
    from NoveldaUtils.misc import set_windows_app_id

    set_windows_app_id(APP_ID)
    app = QApplication(sys.argv)
    app.setApplicationName("X7 Configurator")
    app.setOrganizationName("Novelda")
    app.setWindowIcon(QIcon(str(ICON_FILE)))
    ui_theme.apply_theme(app, "", base=SURFACE_2, alternate_base=SURFACE)
    window = ConfigWindow()
    window.show()
    if len(sys.argv) > 1:
        QTimer.singleShot(0, lambda: window.load_preset_file(Path(sys.argv[1])))
    code = app.exec()
    del window
    return code


if __name__ == "__main__":
    sys.exit(main())
