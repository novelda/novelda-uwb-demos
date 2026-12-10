# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

# import this file in all plotters before pyqtgraph

from pathlib import Path
import os
import time

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")

from PySide6.QtCore import QLocale
import shiboken6
import numpy as np

from NoveldaUtils.misc import format_play_time

QLocale.setDefault(QLocale(QLocale.English, QLocale.UnitedStates))
os.environ['QT_LOGGING_RULES'] = "qt.core.qobject.connect=false"

import pyqtgraph.Qt.QtGui as qg
import pyqtgraph.Qt.QtCore as qc
import pyqtgraph.Qt.QtWidgets as qw

def apply_dark_theme(app):
        # the text of all labels can be copied, as in the windows on NoveldaUtils/ui_theme.py
        from NoveldaUtils.ui_theme import select_label_text
        select_label_text(app)
        app.setStyle('Fusion')
        pal = qg.QPalette()
        base_bg = qg.QColor("#3A3E44")   # window/background
        alt_bg  = qg.QColor("#2A2D30")   # alternate
        text_fg = qg.QColor('#E6E6E6')   # text/fg

        pal.setColor(qg.QPalette.Window, base_bg)
        pal.setColor(qg.QPalette.Base, base_bg)
        pal.setColor(qg.QPalette.AlternateBase, alt_bg)
        pal.setColor(qg.QPalette.Button, base_bg)
        pal.setColor(qg.QPalette.ToolTipBase, base_bg)

        pal.setColor(qg.QPalette.WindowText, text_fg)
        pal.setColor(qg.QPalette.Text, text_fg)
        pal.setColor(qg.QPalette.ButtonText, text_fg)
        pal.setColor(qg.QPalette.ToolTipText, text_fg)

        pal.setColor(qg.QPalette.Disabled, qg.QPalette.WindowText, qg.QColor('#8C8C8C'))
        pal.setColor(qg.QPalette.Disabled, qg.QPalette.Text,       qg.QColor('#8C8C8C'))
        pal.setColor(qg.QPalette.Disabled, qg.QPalette.ButtonText, qg.QColor('#8C8C8C'))
        pal.setColor(qg.QPalette.Disabled, qg.QPalette.Base,       qg.QColor('#2E3238'))
        pal.setColor(qg.QPalette.Disabled, qg.QPalette.Button,     qg.QColor('#2E3238'))

        app.setPalette(pal)

def set_novelda_icon(win: qw.QMainWindow):
    icon_fp = Path(__file__).resolve().parent.parent.parent.parent.parent / "Demos" \
            / "Resources" / "Images" / "cropped-NOVELDA-icon-192x192.png"

    icon = qg.QIcon(str(icon_fp))
    win.setWindowIcon(icon)

def set_novelda_logo(label: qw.QLabel):
    logo_img_fp = Path(__file__).resolve().parent.parent.parent.parent.parent / "Demos" \
        / "Resources" / "Images" / "Novelda_logo_hvit_150dpi.png"
    
    label.setPixmap(qg.QPixmap.fromImage(qg.QImage(str(logo_img_fp))).scaledToWidth(100, qc.Qt.SmoothTransformation))

class KeyPressFilter(qc.QObject):
    """
    Installed on the QApplication, it hands every key press to callback(event), which
    returns True when it used the key. While a modal dialog is open the dialog gets
    all keys, and Left / Right in a line edit move the cursor.
    """
    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def eventFilter(self, obj, event):
        if event.type() != qc.QEvent.KeyPress:
            return False

        if qw.QApplication.activeModalWidget() is not None:
            return False

        if isinstance(qw.QApplication.focusWidget(), qw.QLineEdit) and \
            event.key() in (qc.Qt.Key_Left, qc.Qt.Key_Right):
            return False

        return self._callback(event)

class ControlsToggle:
    """
    A thin arrow strip between the plots and the controls, it hides / shows the controls.
    Hidden, their height goes to the plots, shown again they get the same height back
    from the layout. The plotters also toggle it with the H key.
    """
    def __init__(self, layout: qw.QBoxLayout, index: int, controls: qw.QWidget):
        self.controls = controls

        btn = qw.QToolButton(layout.parentWidget())
        btn.setArrowType(qc.Qt.DownArrow)
        btn.setAutoRaise(True)
        btn.setFixedHeight(12)
        btn.setSizePolicy(qw.QSizePolicy.Expanding, qw.QSizePolicy.Fixed)
        btn.setFocusPolicy(qc.Qt.NoFocus)
        btn.setToolTip("Hide / show controls (H)")
        btn.clicked.connect(self.toggle)

        # stretch 0, the plots and the controls keep their stretch
        layout.insertWidget(index, btn)
        self.button = btn

    def toggle(self):
        self.controls.setHidden(not self.controls.isHidden())
        self.button.setArrowType(
            qc.Qt.UpArrow if self.controls.isHidden() else qc.Qt.DownArrow)

def set_live_label(label: qw.QLabel, is_live: bool):
    """Green "Live" or blue "Playback"."""
    color = "#82f17e" if is_live else "#369ee4"
    label.setStyleSheet(f"QLabel {{ color: {color}; font-size: 14pt; }}")
    label.setText("Live" if is_live else "Playback")

def set_name_value_labels(names_label: qw.QLabel, values_label: qw.QLabel, rows):
    """An info box of two labels, one row per (name, value) in rows. A None value shows "-"."""
    names_label.setText("\n".join(name for name, _ in rows))
    values_label.setText("\n".join("-" if value is None else str(value) for _, value in rows))

def frame_time_rows(ts, first_ts, seq_num, num_received, num_dropped):
    """Info box rows for the plotted frame, ts and first_ts are POSIX time in ms."""
    return (
        ("Time",                time.strftime('%Y.%m.%d %H:%M:%S', time.localtime(int(ts)//1000))),
        ("Since Start",         format_play_time(ts - first_ts, with_hours=ts - first_ts >= 3_600_000)),
        ("Sequence number",     seq_num),
        ("Num frames received", num_received),
        ("Num frames dropped",  num_dropped),
    )

# TxChannelSequence value with all Tx off
ALL_TX_OFF = 2**16 - 1

def radar_source_rows(params, with_tx_sequence=True):
    """Info box rows of the X7 RadarSource parameters, params has fields with the parameter names."""
    rows = [
        ("FPS",                f"{params.FPS:g}"),
        ("PulsePeriod",        params.PulsePeriod),
        ("MframesPerPulse",    params.MframesPerPulse),
        ("PulsesPerIteration", params.PulsesPerIteration),
        ("TxPower",            params.TxPower),
        ("IterationsPerFrame", params.IterationsPerFrame),
    ]
    if with_tx_sequence:
        seq = params.TxChannelSequence
        rows.append(("TxChannelSequence", None if seq is None else
                     ", ".join("Off" if tx == ALL_TX_OFF else str(tx) for tx in np.ravel(seq).tolist())))
    return rows

def format_vec(vals) -> str | None:
    """A parameter vector as text, "-30, 0, 30". More than 6 evenly spaced values
    give "-90 to 90, step 15 (13 values)", so the info box does not get too wide.
    None for an empty vector."""
    vals = np.ravel(vals).astype(float)
    if vals.size == 0:
        return None
    if vals.size > 6:
        steps = np.diff(vals)
        if np.allclose(steps, steps[0]):
            return f"{vals[0]:g} to {vals[-1]:g}, step {steps[0]:g} ({vals.size} values)"
    return ", ".join(f"{val:g}" for val in vals)

def frames_with_time(num_frames: int, fps: float) -> str:
    """A number of radar frames and their time, "50 (0.5 s)"."""
    return f"{num_frames} ({num_frames / fps:.3g} s)" if fps > 0 else f"{num_frames}"

def set_param_labels(win, rows):
    """
    The parameter info box of the RadarDirect plotters. A row with a None value is left out,
    for example the X7 RadarSource parameters in X4 flows.
    """
    set_name_value_labels(win.infoParamNamesLabel, win.infoParamValuesLabel,
                          [row for row in rows if row[1] is not None])

def _py_scalar(val):
    """NumPy scalar -> Python scalar. With NumPy 2, float32 values in pyqtgraph ranges
    give "overflow encountered in cast" warnings against its +-1E307 limits."""
    return val.item() if isinstance(val, np.generic) else val

class LEditGroup:
    """Commits every member helper when Enter is pressed in any of their fields.

    Each helper's val_edited() is idempotent (it short-circuits when the field
    text is unchanged), so committing the whole group only fires callbacks for
    the fields that were actually edited.
    """
    def __init__(self):
        self.members = []

    def add(self, helper):
        self.members.append(helper)
        helper._group = self
        return helper

    def commit_all(self):
        for helper in self.members:
            helper.val_edited()


class SingleLEditLineHelper:
    def __init__(self, ledit: qw.QLineEdit, default_val, validator, callback_func, precision=2):
        self.ledit = ledit
        self.default_val = default_val
        self.validator = validator
        self.callback_func = callback_func
        self.ledit.setValidator(validator)
        self.valtype = type(_py_scalar(default_val))
        self.precision = precision
        self._group = None

        self.last_valid_text = self.get_text()
        self.ledit.returnPressed.connect(self._on_return)
        self.ledit.setText(self.last_valid_text)

    def _on_return(self):
        if self._group is not None:
            self._group.commit_all()
        else:
            self.val_edited()
    
    def get_text(self, val=None):
        if val is None:
            val = self.default_val
        if self.valtype == float:
            return f"{val:.{self.precision}f}"
        elif self.valtype == int:
            return f"{val}"
        else:
            return f"{val}"
    
    def set_val(self, newval):
        self.ledit.setText(self.get_text(newval))
        self.last_valid_text = self.get_text(newval)
        self.callback_func(_py_scalar(newval))

    def val_edited(self):

        if self.ledit.text() != self.last_valid_text:
            newval = self.valtype(self.ledit.text())
            self.last_valid_text = self.ledit.text()
            self.callback_func(newval)
    
    def reset(self):
        if not shiboken6.isValid(self.ledit):
            return

        deftext = self.get_text()

        self.ledit.setText(deftext)
        self.last_valid_text = deftext
        self.callback_func(_py_scalar(self.default_val))


class MinMaxLEditLineHelper:
    def __init__(self, ledit_min: qw.QLineEdit, ledit_max: qw.QLineEdit, default_min, default_max, validator, callback_func, precision=2):
        self.ledit_min = ledit_min
        self.ledit_max = ledit_max
        self.default_min = default_min
        self.default_max = default_max
        self.validator = validator
        self.callback_func = callback_func
        self.ledit_min.setValidator(validator)
        self.ledit_max.setValidator(validator)

        self.valtype = type(_py_scalar(default_min))
        self.precision = precision
        self._group = None

        self.last_min_valid_text = self.get_text(default_min)
        self.last_max_valid_text = self.get_text(default_max)

        self.ledit_min.returnPressed.connect(self._on_return)
        self.ledit_max.returnPressed.connect(self._on_return)

        self.ledit_min.setText(self.last_min_valid_text)
        self.ledit_max.setText(self.last_max_valid_text)

    def _on_return(self):
        if self._group is not None:
            self._group.commit_all()
        else:
            self.val_edited()
    
    def get_text(self, val):
        if self.valtype == float:
            return f"{val:.{self.precision}f}"
        elif self.valtype == int:
            return f"{val}"
        else:
            return f"{val}"

    def current_lims(self):
        """The last applied (min, max), for plots made after the user changed the limits."""
        return self.valtype(self.last_min_valid_text), self.valtype(self.last_max_valid_text)

    def val_edited(self):

        if self.ledit_min.text() != self.last_min_valid_text or self.ledit_max.text() != self.last_max_valid_text:
            min_val = self.valtype(self.ledit_min.text())
            max_val = self.valtype(self.ledit_max.text())
            if min_val >= max_val:
                # revert both
                self.ledit_min.setText(self.last_min_valid_text)
                self.ledit_max.setText(self.last_max_valid_text)
                return
            self.last_min_valid_text = self.ledit_min.text()
            self.last_max_valid_text = self.ledit_max.text()
            self.callback_func(min_val, max_val)
    
    def reset(self):
        if not shiboken6.isValid(self.ledit_min) or not shiboken6.isValid(self.ledit_max):
            return

        mintext = self.get_text(self.default_min)
        maxtext = self.get_text(self.default_max)
        self.ledit_min.setText(mintext)
        self.ledit_max.setText(maxtext)
        self.last_min_valid_text = mintext
        self.last_max_valid_text = maxtext
        # default_min/max can be reassigned after __init__, so convert here too
        self.callback_func(_py_scalar(self.default_min), _py_scalar(self.default_max))