# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Widgets of the demo launcher: preset editor, output log and small helpers."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import (QColor, QDesktopServices, QIcon, QPainter, QPixmap, QSyntaxHighlighter,
                           QTextCharFormat, QTextCursor, QTextFormat)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QTextEdit, QVBoxLayout, QWidget)

from NoveldaUtils.ui_theme import mono_font
from launcher_theme import ACCENT, MUTED, STATE_COLORS, TEXT, dot


def dot_icon(state: str, size: int = 10) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(STATE_COLORS.get(state, MUTED)))
    painter.drawEllipse(0, 0, size, size)
    painter.end()
    return QIcon(pix)


def open_externally(path: Path):
    """Open a file with its default application, or a folder in the file browser."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def open_web_page(url: str):
    """Open url in the default web browser."""
    QDesktopServices.openUrl(QUrl(url))


def format_duration(seconds: float) -> str:
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class _Call(QObject):
    done = Signal(object)

    def __init__(self, on_done):
        super().__init__()
        self._on_done = on_done
        self.done.connect(self._finish)

    @Slot(object)
    def _finish(self, result):
        _pending_calls.discard(self)
        self._on_done(result)


_pending_calls: set[_Call] = set()


def run_in_thread(fn, on_done):
    """Call fn() in a thread and then on_done(result) in the GUI thread. When fn raises, the
    exception is the result."""
    call = _Call(on_done)
    _pending_calls.add(call)

    def work():
        try:
            result = fn()
        except Exception as e:
            result = e
        call.done.emit(result)

    threading.Thread(target=work, daemon=True).start()


class Chip(QPushButton):
    """Rounded status button with a colored dot."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Chip")
        self.setCursor(Qt.PointingHandCursor)
        self.setIconSize(QSize(10, 10))

    def set_state(self, state: str, text: str, tooltip: str = ""):
        self.setIcon(dot_icon(state))
        self.setText(text)
        self.setToolTip(tooltip)


class InfoBanner(QFrame):
    """A warning line with one button, hidden until there is something to say."""

    def __init__(self, button_text: str, on_click, parent=None):
        super().__init__(parent)
        self.setObjectName("Banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        button = QPushButton(button_text)
        button.clicked.connect(on_click)
        lay.addWidget(self.label, 1)
        lay.addWidget(button)
        self.hide()

    def show_message(self, text: str):
        self.label.setText(dot("warn", text))
        self.show()


# ---------------------------------------------------------------------------- preset editor

class JsonHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)

        def fmt(color: str) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            return f

        # later rules win: a key is a string, a number can be inside a string
        self._rules = [
            (re.compile(r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), fmt("#F2A65A")),
            (re.compile(r"\b(?:true|false|null)\b"), fmt("#D2A8FF")),
            (re.compile(r'"(?:[^"\\]|\\.)*"'), fmt("#A5E075")),
            (re.compile(r'"(?:[^"\\]|\\.)*"(?=\s*:)'), fmt("#79C0FF")),
        ]

    def highlightBlock(self, text: str):
        for regex, f in self._rules:
            for m in regex.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), f)


class PresetEditor(QWidget):
    """Text editor for one preset file, which checks the JSON while you type. A locked preset
    (an example preset) is only shown."""

    saved = Signal(Path)
    dirty_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._path: Path | None = None
        self._locked = False
        # why the file can't be shown, "" when it can
        self._read_error = ""

        self.edit = QPlainTextEdit()
        self.edit.setFont(mono_font())
        self.edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.edit.setTabStopDistance(4 * self.edit.fontMetrics().horizontalAdvance(" "))
        self._highlighter = JsonHighlighter(self.edit.document())

        self.save_btn = QPushButton("Save")
        self.save_btn.setToolTip("Save the preset (Ctrl+S)")
        self.revert_btn = QPushButton("Revert")
        self.format_btn = QPushButton("Format")
        self.format_btn.setToolTip("Indent the JSON with 4 spaces")
        self.open_btn = QPushButton("Open in editor")
        self.open_btn.setToolTip("Open the file with the default application for .json files")
        self.status = QLabel()
        self.status.setObjectName("Muted")

        bar = QHBoxLayout()
        for b in (self.save_btn, self.revert_btn, self.format_btn, self.open_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.status)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addLayout(bar)
        lay.addWidget(self.edit, 1)

        self._check_timer = QTimer(self, singleShot=True, interval=300)
        self._check_timer.timeout.connect(self._check)
        self.edit.textChanged.connect(self._check_timer.start)
        self.edit.document().modificationChanged.connect(self._on_modified)
        self.save_btn.clicked.connect(self.save)
        self.revert_btn.clicked.connect(self.revert)
        self.format_btn.clicked.connect(self._format)
        self.open_btn.clicked.connect(lambda: self._path and open_externally(self._path))
        self.load(None)

    def path(self) -> Path | None:
        return self._path

    def is_dirty(self) -> bool:
        return self.edit.document().isModified()

    def text(self) -> str:
        return self.edit.toPlainText()

    def load(self, path: Path | None, locked: bool = False):
        text, error = "", ""
        if path is not None:
            try:
                text = path.read_text(encoding="utf-8-sig")
            except OSError as e:
                error = f"Can't read {path}: {e.strerror or e}"
            except UnicodeDecodeError:
                error = f"Can't read {path}: it is not UTF-8 text"
        # the same file with the same text, for example after a run: the cursor and the undo
        # history stay
        if (path is not None and path == self._path and locked == self._locked and not error
                and not self._read_error and not self.is_dirty() and text == self.text()):
            return
        # the same file with new text, for example after a recording check box changed it: the
        # cursor and the scroll position stay
        same_file = path is not None and path == self._path and not error
        cursor_pos = self.edit.textCursor().position()
        h_scroll = self.edit.horizontalScrollBar().value()
        v_scroll = self.edit.verticalScrollBar().value()
        self._path = path
        self._locked = locked
        self._read_error = error
        self.edit.setPlainText(text)
        if same_file:
            cursor = self.edit.textCursor()
            cursor.setPosition(min(cursor_pos, self.edit.document().characterCount() - 1))
            self.edit.setTextCursor(cursor)
            self.edit.horizontalScrollBar().setValue(h_scroll)
            self.edit.verticalScrollBar().setValue(v_scroll)
        self.edit.document().setModified(False)
        self.edit.setReadOnly(path is None or bool(error) or locked)
        for b in (self.revert_btn, self.format_btn):
            b.setEnabled(path is not None and not error and not locked)
        self.open_btn.setEnabled(path is not None and not error)
        self.save_btn.setEnabled(False)
        self._check()

    def save(self) -> bool:
        """Save the text when it is valid JSON. Returns False when it was not saved."""
        if self._path is None:
            return False
        try:
            json.loads(self.text())
        except json.JSONDecodeError as e:
            QMessageBox.warning(self, "Preset not saved",
                                f"The preset is not valid JSON, so the demos can't read it.\n\n"
                                f"Line {e.lineno}, column {e.colno}: {e.msg}")
            return False
        try:
            self._path.write_text(self.text(), encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(self, "Preset not saved", f"Can't write {self._path}:\n{e}")
            return False
        self.edit.document().setModified(False)
        self.saved.emit(self._path)
        return True

    def revert(self):
        self.load(self._path, self._locked)

    def _format(self):
        try:
            data = json.loads(self.text())
        except json.JSONDecodeError:
            return
        cursor = self.edit.textCursor()
        cursor.select(QTextCursor.Document)
        # through the cursor, so Ctrl+Z undoes it
        cursor.insertText(json.dumps(data, indent=4) + "\n")

    def _on_modified(self, modified: bool):
        self.save_btn.setEnabled(modified)
        self.dirty_changed.emit(modified)

    def _set_status(self, state: str, text: str):
        self.status.setText(dot(state, text))

    def _check(self):
        self.edit.setExtraSelections([])
        if self._path is None:
            self.status.setText("")
            return
        if self._read_error:
            self._set_status("error", self._read_error)
            return
        try:
            json.loads(self.text())
        except json.JSONDecodeError as e:
            self._set_status("error", f"Line {e.lineno}, column {e.colno}: {e.msg}")
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor(STATE_COLORS["error"]).darker(300))
            sel.format.setProperty(QTextFormat.FullWidthSelection, True)
            sel.cursor = QTextCursor(self.edit.document().findBlockByNumber(e.lineno - 1))
            self.edit.setExtraSelections([sel])
            return
        if self._locked:
            self._set_status("info", "Example preset, it can't be changed. Duplicate it to make your own.")
            return
        self._set_status("ok", "Valid JSON")


# ---------------------------------------------------------------------------- output log

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class LogView(QPlainTextEdit):
    """Read-only output of the demo. Keeps the end in view unless you scroll up."""

    COLORS = {"out": TEXT, "err": "#F28B82", "info": ACCENT, "ok": STATE_COLORS["ok"],
              "warn": STATE_COLORS["warn"], "error": STATE_COLORS["error"], "muted": MUTED}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(mono_font())
        self.setMaximumBlockCount(20000)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self._formats = {}
        for kind, color in self.COLORS.items():
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            self._formats[kind] = f
        # per stream: its last text ended with "\r", which can be the first half of a "\r\n"
        self._pending_cr: dict[str, bool] = {}
        self._last_kind = None

    def append_text(self, text: str, kind: str = "out"):
        """Adds text at the end. A "\\r" replaces the current line like in a terminal, so a demo
        can show a countdown on one line (NOVELDA_REWRITE_LINE, see launcher_process.py)."""
        text = _ANSI.sub("", text)
        if self._pending_cr.pop(kind, False):
            text = "\r" + text
        if text.endswith("\r"):
            self._pending_cr[kind] = True
            text = text[:-1]
        text = text.replace("\r\n", "\n")
        if not text:
            return
        bar = self.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        fmt = self._formats.get(kind, self._formats["out"])
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        # text of the other stream starts on a line of its own, so it doesn't end up behind a
        # countdown and the next "\r" doesn't remove it
        if kind != self._last_kind and self.document().lastBlock().text() and not text.startswith("\n"):
            cursor.insertText("\n", fmt)
        self._last_kind = kind
        for i, part in enumerate(text.split("\r")):
            if i:
                cursor.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
                cursor.removeSelectedText()
            cursor.insertText(part, fmt)
        if at_end:
            bar.setValue(bar.maximum())

    def append_line(self, text: str, kind: str = "info"):
        """Text on a line of its own."""
        if self.document().lastBlock().text():
            self.append_text("\n", kind)
        self.append_text(text + "\n", kind)
