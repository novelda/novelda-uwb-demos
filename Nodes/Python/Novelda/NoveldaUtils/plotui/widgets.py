# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Small widgets of the plotter windows: cards in the side panel, switches, segmented buttons,
min / max editors, info tables, slice chips and the overlays on top of the plots."""

from __future__ import annotations

from html import escape

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QDoubleSpinBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from NoveldaUtils.plotui import theme as th
from NoveldaUtils.ui_theme import not_selectable


class Card(QFrame):
    """A titled box in the side panel. A click on the title folds it."""

    def __init__(self, title: str, parent=None, folded: bool = False):
        super().__init__(parent)
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 11)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.arrow = QToolButton()
        self.arrow.setObjectName("Flat")
        self.arrow.setArrowType(Qt.DownArrow)
        self.arrow.setFixedSize(16, 16)
        self.arrow.setFocusPolicy(Qt.NoFocus)
        self.arrow.clicked.connect(self.toggle)
        # a click on the title folds the card, so its text is not selectable
        self.title = not_selectable(QLabel(title.upper()))
        self.title.setObjectName("CardTitle")
        self.title.mousePressEvent = lambda _e: self.toggle()
        head.addWidget(self.title)
        head.addStretch(1)
        self.head_extra = QHBoxLayout()
        self.head_extra.setSpacing(4)
        head.addLayout(self.head_extra)
        head.addWidget(self.arrow)
        lay.addLayout(head)

        self.body = QWidget()
        self.body.setObjectName("CardBody")
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(7)
        self.grid.setColumnStretch(1, 1)
        lay.addWidget(self.body)
        self._rows = 0
        if folded:
            self.toggle()

    def toggle(self):
        self.body.setVisible(not self.body.isVisible())
        self.arrow.setArrowType(Qt.DownArrow if self.body.isVisible() else Qt.RightArrow)

    def add_row(self, name: str | None, widget: QWidget, tooltip: str = "") -> QWidget:
        """A row with a name on the left and the widget on the right, or the widget over the
        whole width without a name."""
        if name is None:
            self.grid.addWidget(widget, self._rows, 0, 1, 2)
            self.last_label = None
        else:
            label = QLabel(name)
            label.setObjectName("InfoName")
            if tooltip:
                label.setToolTip(tooltip)
                widget.setToolTip(tooltip)
            self.grid.addWidget(label, self._rows, 0)
            self.grid.addWidget(widget, self._rows, 1)
            # the name of the last row, for a plotter that renames it
            self.last_label = label
        self._rows += 1
        return widget

    def add_widget(self, widget: QWidget) -> QWidget:
        return self.add_row(None, widget)

    def add_header_widget(self, widget: QWidget):
        self.head_extra.addWidget(widget)

    def add_buttons(self, *buttons: tuple[str, object], tooltip: str = "") -> QWidget:
        """A row of buttons over the whole width, each given as (text, slot)."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        for text, slot in buttons:
            btn = QPushButton(text)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(slot)
            lay.addWidget(btn)
        if tooltip:
            row.setToolTip(tooltip)
        return self.add_widget(row)


class Switch(QAbstractButton):
    """An on / off switch."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(34, 18)
        self.setFocusPolicy(Qt.NoFocus)

    def sizeHint(self):
        return QSize(34, 18)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        enabled = self.isEnabled()
        track = QColor(th.ACCENT if on else th.BORDER)
        if not enabled:
            track.setAlpha(90)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 2, 34, 14), 7, 7)
        p.setBrush(QColor("white" if enabled else th.MUTED))
        x = 17 if on else 1
        p.drawEllipse(QRectF(x, 1, 16, 16))
        p.end()


def switch_row(text: str, checked: bool = False, tooltip: str = "") -> tuple[QWidget, Switch]:
    """A switch with its text on the left, a click on the text also toggles."""
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    label = not_selectable(QLabel(text))
    sw = Switch(checked)
    label.mousePressEvent = lambda _e: sw.isEnabled() and sw.toggle()
    if tooltip:
        row.setToolTip(tooltip)
    lay.addWidget(label, 1)
    lay.addWidget(sw)
    return row, sw


class Segmented(QWidget):
    """Buttons of which one is selected, like tabs. changed sends the key of the new one."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str = None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for i, (key, text) in enumerate(options):
            btn = QPushButton(text)
            btn.setObjectName("Segment")
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setProperty("first", i == 0)
            btn.setProperty("last", i == len(options) - 1)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _c=False, k=key: self._clicked(k))
            self.group.addButton(btn)
            self.buttons[key] = btn
            lay.addWidget(btn)
        self._current = None
        self.set_current(current if current is not None else options[0][0])

    def _clicked(self, key: str):
        if key != self._current:
            self._current = key
            self.changed.emit(key)

    def set_current(self, key: str, emit: bool = False):
        if key not in self.buttons:
            return
        self.buttons[key].setChecked(True)
        changed = key != self._current
        self._current = key
        if emit and changed:
            self.changed.emit(key)

    def current(self) -> str:
        return self._current


class RangeEdit(QWidget):
    """Two number fields for a min / max pair. changed is sent after Enter, a lost focus or
    an arrow step, a min that is not below the max goes back to the last valid pair."""

    changed = Signal(float, float)

    def __init__(self, unit: str = "", decimals: int = 2, step: float = 1.0,
                 bottom: float = -1e6, top: float = 1e6, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.min_box = self._box(decimals, step, bottom, top)
        self.max_box = self._box(decimals, step, bottom, top)
        to = QLabel("to")
        to.setObjectName("Muted")
        lay.addWidget(self.min_box, 1)
        lay.addWidget(to)
        lay.addWidget(self.max_box, 1)
        self.unit_label = QLabel(unit)
        self.unit_label.setObjectName("Muted")
        self.unit_label.setMinimumWidth(22)
        lay.addWidget(self.unit_label)
        self._last = (0.0, 1.0)
        self._defaults = (0.0, 1.0)
        self.min_box.valueChanged.connect(self._edited)
        self.max_box.valueChanged.connect(self._edited)

    @staticmethod
    def _box(decimals, step, bottom, top) -> QDoubleSpinBox:
        box = QDoubleSpinBox()
        box.setDecimals(decimals)
        box.setSingleStep(step)
        box.setRange(bottom, top)
        box.setKeyboardTracking(False)
        box.setButtonSymbols(QDoubleSpinBox.NoButtons)
        box.setAlignment(Qt.AlignRight)
        box.setMinimumWidth(60)
        return box

    def _edited(self, _value=None):
        lo, hi = self.min_box.value(), self.max_box.value()
        if lo >= hi:
            self.set_values(*self._last)
            return
        if (lo, hi) != self._last:
            self._last = (lo, hi)
            self.changed.emit(lo, hi)

    def set_values(self, lo: float, hi: float, emit: bool = False):
        for box, val in ((self.min_box, lo), (self.max_box, hi)):
            box.blockSignals(True)
            box.setValue(float(val))
            box.blockSignals(False)
        self._last = (self.min_box.value(), self.max_box.value())
        if emit:
            self.changed.emit(*self._last)

    def set_decimals(self, decimals: int):
        """Without changed: the boxes round their values to the new decimals."""
        for box in (self.min_box, self.max_box):
            box.blockSignals(True)
            box.setDecimals(decimals)
            box.blockSignals(False)
        self._last = (self.min_box.value(), self.max_box.value())

    def set_defaults(self, lo: float, hi: float, apply: bool = True):
        self._defaults = (float(lo), float(hi))
        if apply:
            self.set_values(lo, hi)

    def reset(self, emit: bool = True):
        self.set_values(*self._defaults, emit=emit)

    def values(self) -> tuple[float, float]:
        return self._last


class InfoTable(QWidget):
    """Name / value rows. Rows with a None value are left out, labels are only set when their
    text changes, so it can be updated on every drawn frame."""

    def __init__(self, parent=None, value_align=Qt.AlignRight):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(4)
        self.grid.setColumnStretch(1, 1)
        self._labels: list[tuple[QLabel, QLabel]] = []
        self._shown: list[tuple[str, str]] = []
        self._align = value_align

    def set_rows(self, rows):
        rows = [(str(name), str(value)) for name, value in rows if value is not None]
        if rows == self._shown:
            return
        while len(self._labels) < len(rows):
            name = QLabel()
            name.setObjectName("InfoName")
            value = QLabel()
            value.setAlignment(self._align | Qt.AlignVCenter)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            r = len(self._labels)
            self.grid.addWidget(name, r, 0)
            self.grid.addWidget(value, r, 1)
            self._labels.append((name, value))
        for i, (name_label, value_label) in enumerate(self._labels):
            if i < len(rows):
                name, value = rows[i]
                if i >= len(self._shown) or self._shown[i][0] != name:
                    name_label.setText(name)
                if i >= len(self._shown) or self._shown[i][1] != value:
                    value_label.setText(value)
                name_label.show()
                value_label.show()
            else:
                name_label.hide()
                value_label.hide()
        self._shown = rows


class Stat(QWidget):
    """A caption over a value, for the header."""

    def __init__(self, caption: str, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(0)
        cap = QLabel(caption.upper())
        cap.setObjectName("StatCaption")
        self.value = QLabel("-")
        self.value.setObjectName("StatValue")
        lay.addWidget(cap)
        lay.addWidget(self.value)
        self._text = "-"

    def set_value(self, text: str):
        if text != self._text:
            self._text = text
            self.value.setText(text)


class Pill(QLabel):
    """A rounded label with a colored background."""

    def __init__(self, text: str = "", color: str = th.ACCENT, parent=None):
        super().__init__(text, parent)
        self.setObjectName("Pill")
        self._state = None
        self.set_state(text, color)

    def set_state(self, text: str, color: str):
        if (text, color) == self._state:
            return
        self._state = (text, color)
        self.setText(text)
        self.setStyleSheet(f"background: {color};")


# ------------------------------------------------------------------------------ chips

class FlowLayout(QLayout):
    """Puts the widgets in rows and starts a new row when the width is used up."""

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _do_layout(self, rect, test_only):
        x, y, line_h = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._spacing
            if next_x - self._spacing > rect.right() and line_h > 0:
                x = rect.x()
                y += line_h + self._spacing
                next_x = x + hint.width() + self._spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


class SliceChips(QWidget):
    """The slices shown in the plots as removable chips, and a field to add one. The values are
    snapped to the axis values, changed sends the sorted axis indices."""

    changed = Signal(list)

    def __init__(self, unit: str, decimals: int = 1, max_slices: int = 16, colored: bool = False, parent=None):
        super().__init__(parent)
        self.unit = unit
        self.decimals = decimals
        self.max_slices = max_slices
        self.colored = colored
        self.axis_values = np.zeros(0)
        self.indices: list[int] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.chip_box = QWidget()
        self.flow = FlowLayout(self.chip_box)
        lay.addWidget(self.chip_box)

        add_row = QHBoxLayout()
        add_row.setSpacing(4)
        self.value_box = QDoubleSpinBox()
        self.value_box.setDecimals(decimals)
        self.value_box.setKeyboardTracking(False)
        self.value_box.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.value_box.setSuffix(unit if unit == "°" else f" {unit}")
        self.add_btn = QPushButton("Add")
        self.add_btn.setFocusPolicy(Qt.NoFocus)
        self.add_btn.clicked.connect(self._add_clicked)
        self.value_box.editingFinished.connect(self._add_on_enter)
        add_row.addWidget(self.value_box, 1)
        add_row.addWidget(self.add_btn)
        lay.addLayout(add_row)
        self._enter_pending = False

    def set_axis(self, axis_values: np.ndarray, indices: list[int]):
        self.axis_values = np.asarray(axis_values, dtype=float)
        if self.axis_values.size:
            self.value_box.setRange(float(self.axis_values.min()), float(self.axis_values.max()))
            step = float(np.median(np.abs(np.diff(self.axis_values)))) if self.axis_values.size > 1 else 1.0
            self.value_box.setSingleStep(step or 1.0)
        self.set_indices(indices, emit=False)

    def nearest_index(self, value: float) -> int:
        return int(np.abs(self.axis_values - value).argmin())

    def set_indices(self, indices, emit: bool = True):
        self.indices = sorted(set(int(i) for i in indices))[:self.max_slices]
        self._rebuild()
        if emit:
            self.changed.emit(list(self.indices))

    def _add_on_enter(self):
        if self.value_box.hasFocus():
            self._add_clicked()

    def _add_clicked(self):
        if not self.axis_values.size:
            return
        inx = self.nearest_index(self.value_box.value())
        if inx not in self.indices and len(self.indices) < self.max_slices:
            self.set_indices(self.indices + [inx])

    def _remove(self, inx: int):
        if inx in self.indices and len(self.indices) > 1:
            self.set_indices([i for i in self.indices if i != inx])

    def text_of(self, inx: int) -> str:
        sep = "" if self.unit == "°" else " "
        return f"{self.axis_values[inx]:.{self.decimals}f}{sep}{self.unit}"

    def _rebuild(self):
        while self.flow.count():
            item = self.flow.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for n, inx in enumerate(self.indices):
            chip = QPushButton(f"{self.text_of(inx)}   ×")
            chip.setObjectName("ChipButton")
            chip.setFocusPolicy(Qt.NoFocus)
            chip.setToolTip("Remove this slice" if len(self.indices) > 1 else "The last slice can not be removed")
            if self.colored:
                color = th.SERIES[n % len(th.SERIES)]
                chip.setStyleSheet(f"QPushButton#ChipButton {{ border-color: {color}; }}")
            chip.clicked.connect(lambda _c=False, i=inx: self._remove(i))
            self.flow.addWidget(chip)
        self.chip_box.updateGeometry()


# ---------------------------------------------------------------------------- overlays

class _FollowParent(QObject):
    """Keeps an overlay widget placed in its parent when the parent is resized."""

    def __init__(self, widget, place):
        super().__init__(widget)
        self._place = place
        widget.parentWidget().installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Resize, QEvent.Show):
            self._place()
        return False


class MessageOverlay(QFrame):
    """A message in the middle of its parent, for example while waiting for the first data."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Overlay")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 20, 28, 20)
        lay.setSpacing(6)
        self.title = QLabel()
        self.title.setObjectName("OverlayTitle")
        self.title.setTextFormat(Qt.RichText)
        self.title.setAlignment(Qt.AlignCenter)
        self.sub = QLabel()
        self.sub.setObjectName("Muted")
        self.sub.setAlignment(Qt.AlignCenter)
        self.sub.setWordWrap(True)
        lay.addWidget(self.title)
        lay.addWidget(self.sub)
        self._follow = _FollowParent(self, self._place)
        self._dots = 0
        self._base_title = ""
        self._timer = QTimer(self, interval=450)
        self._timer.timeout.connect(self._animate)

    def show_message(self, title: str, sub: str = "", animate: bool = True):
        self._base_title = escape(title)
        self.sub.setText(sub)
        self.sub.setVisible(bool(sub))
        if animate:
            self._timer.start()
            self._set_title()
        else:
            self._timer.stop()
            self.title.setText(self._base_title)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()

    def hide_message(self):
        self._timer.stop()
        self.hide()

    def _animate(self):
        self._dots = (self._dots + 1) % 4
        self._set_title()

    def _set_title(self):
        # the dots not shown yet are transparent, so the text keeps its width and doesn't move
        hidden = "." * (3 - self._dots)
        self.title.setText(f"{self._base_title}{'.' * self._dots}"
                           f"<span style='color: transparent'>{hidden}</span>")

    def _place(self):
        parent = self.parentWidget()
        self.setMaximumWidth(max(200, parent.width() - 40))
        self.adjustSize()
        self.move((parent.width() - self.width()) // 2, (parent.height() - self.height()) // 2)


class Toast(QLabel):
    """A short message at the bottom of its parent that hides itself."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setWordWrap(True)
        self.hide()
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)
        self._follow = _FollowParent(self, self._place)

    def show_text(self, text: str, ms: int = 3500):
        self.setText(text)
        self._place()
        self.show()
        self.raise_()
        self._timer.start(ms)

    def _place(self):
        parent = self.parentWidget()
        self.setMaximumWidth(max(200, min(720, parent.width() - 60)))
        self.adjustSize()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 24)


class HelpOverlay(QWidget):
    """The keyboard and mouse controls over the whole window. A click or any key closes it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("HelpDim")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("QWidget#HelpDim { background: rgba(10, 11, 13, 170); }")
        self.card = QFrame(self)
        self.card.setObjectName("Overlay")
        self.card.setStyleSheet(f"QFrame#Overlay {{ background: {th.SURFACE}; }}")
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(26, 20, 26, 20)
        lay.setSpacing(14)
        # a click anywhere closes the overlay, so its texts are not selectable
        title = not_selectable(QLabel("Keyboard and mouse"))
        title.setObjectName("OverlayTitle")
        lay.addWidget(title)
        self.cols = QHBoxLayout()
        self.cols.setSpacing(36)
        lay.addLayout(self.cols)
        hint = not_selectable(QLabel("Press any key or click to close"))
        hint.setObjectName("Hint")
        lay.addWidget(hint)
        self._follow = _FollowParent(self, self._place)
        self.hide()

    def set_sections(self, sections: list[tuple[str, list[tuple[str, str]]]]):
        """sections are (heading, [(key, what it does), ...]), shown in two columns."""
        while self.cols.count():
            item = self.cols.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        half = (len(sections) + 1) // 2
        for part in (sections[:half], sections[half:]):
            col = QWidget()
            grid = QGridLayout(col)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(5)
            r = 0
            for head, entries in part:
                head_label = not_selectable(QLabel(head.upper()))
                head_label.setObjectName("CardTitle")
                grid.addWidget(head_label, r, 0, 1, 2)
                r += 1
                for key, text in entries:
                    k = not_selectable(QLabel(key))
                    k.setObjectName("HelpKey")
                    k.setAlignment(Qt.AlignCenter)
                    grid.addWidget(k, r, 0)
                    grid.addWidget(not_selectable(QLabel(text)), r, 1)
                    r += 1
                grid.setRowMinimumHeight(r, 8)
                r += 1
            grid.setRowStretch(r, 1)
            self.cols.addWidget(col, 0, Qt.AlignTop)

    def toggle(self):
        if self.isVisible():
            self.hide()
        else:
            self._place()
            self.show()
            self.raise_()

    def mousePressEvent(self, _event):
        self.hide()

    def _place(self):
        parent = self.parentWidget()
        self.setGeometry(0, 0, parent.width(), parent.height())
        self.card.adjustSize()
        self.card.move((self.width() - self.card.width()) // 2, (self.height() - self.card.height()) // 2)
