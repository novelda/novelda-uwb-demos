# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Dialog for the settings in local_settings.json, with live checks of each setting."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from NoveldaUtils import local_settings

import launcher_catalog as cat
from launcher_theme import dot
from launcher_widgets import open_externally, run_in_thread

IC_VERSIONS = ["IC004", "IC003"]


def load_settings_or_warn(parent: QWidget | None) -> dict:
    """local_settings.json, or {} after a warning when the file is not valid JSON."""
    try:
        return local_settings.load_local_settings()
    except (OSError, json.JSONDecodeError) as e:
        QMessageBox.warning(parent, "local_settings.json",
                            f"Can't read {local_settings.SETTINGS_FILE}:\n{e}\n\n"
                            f"The launcher starts without settings. Saving the settings "
                            f"replaces the file.")
        return {}


class SettingsDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(760)
        self._file_settings = load_settings_or_warn(self)
        self._check_id = 0

        intro = QLabel(
            "These settings are for this PC. They are saved in "
            f"<a href='file'>{local_settings.SETTINGS_FILE}</a>, and every demo reads them, "
            "also when you start a demo from a terminal.")
        intro.setWordWrap(True)
        intro.setObjectName("Muted")
        intro.linkActivated.connect(self._open_settings_file)

        self.sdk_edit = QLineEdit(self._file_settings.get("SDKDir", ""))
        self.sdk_edit.setPlaceholderText("Folder of the SignalFlow SDK, e.g. C:/Novelda/X7_SDK_x64-win")
        self.fw_edit = QLineEdit(self._file_settings.get("FirmwareDir", ""))
        self.rec_edit = QLineEdit(self._file_settings.get("RecordingsDir", ""))
        self.rec_edit.setPlaceholderText(f"Not set: {local_settings.DEFAULT_RECORDINGS_DIR.as_posix()}")
        self.ic_combo = QComboBox()
        self.ic_combo.addItem("Not set", "")
        for ic in IC_VERSIONS:
            self.ic_combo.addItem(ic, ic)
        ic = str(self._file_settings.get("ICVersion", "")).strip().upper()
        if ic and self.ic_combo.findData(ic) < 0:
            self.ic_combo.addItem(ic, ic)
        self.ic_combo.setCurrentIndex(max(self.ic_combo.findData(ic), 0))
        self.dev_boards_check = QCheckBox("Enable dev board sources")
        self.dev_boards_check.setToolTip(
            "Lists ZephyrUSB and ZephyrUART in the Source box, for a dev board (nRF52840 DK or "
            "MIMXRT1170-EVK) with the X7 radar module and a serial firmware of the SDK.")
        self.dev_boards_check.setChecked(cat.dev_boards_enabled(self._file_settings))

        self.sdk_status = self._status_label()
        self.fw_status = self._status_label()
        self.rec_status = self._status_label()
        self.python_status = self._status_label()

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(1, 1)
        row = 0
        for title, edit, status, hint in (
                ("SDK folder", self.sdk_edit, self.sdk_status,
                 "Has PySignalFlow in its bin folder (Windows) or lib folder (Linux, macOS)."),
                ("Firmware folder", self.fw_edit, self.fw_status,
                 "The BA22 firmware (.app files) that live demos load on the X7. Used for "
                 "presets without BA22FirmwarePath."),
                ("Recordings folder", self.rec_edit, self.rec_status,
                 "Live runs record here when the preset has no RecordingDirectory. The "
                 "launcher lists the recordings in it. Without a value it is the "
                 "DemoRecordings folder next to the repo folder.")):
            label = QLabel(title)
            label.setToolTip(hint)
            edit.setToolTip(hint)
            browse = QPushButton("Browse\u2026")
            browse.clicked.connect(lambda _=False, e=edit, t=title: self._browse(e, t))
            grid.addWidget(label, row, 0)
            grid.addWidget(edit, row, 1)
            grid.addWidget(browse, row, 2)
            grid.addWidget(status, row + 1, 1, 1, 2)
            grid.setRowMinimumHeight(row + 2, 10)
            row += 3
            if edit is self.fw_edit:
                ic_label = QLabel("IC version")
                ic_label.setToolTip("The IC version of your X7 radar module. It selects the "
                                    "firmware when the firmware folder has more than one.")
                ic_row = QHBoxLayout()
                ic_row.addWidget(self.ic_combo)
                ic_row.addStretch(1)
                grid.addWidget(ic_label, row, 0)
                grid.addLayout(ic_row, row, 1)
                grid.setRowMinimumHeight(row + 1, 10)
                row += 2
        grid.addWidget(QLabel("Sources"), row, 0)
        grid.addWidget(self.dev_boards_check, row, 1, 1, 2)
        grid.setRowMinimumHeight(row + 1, 10)
        row += 2
        grid.addWidget(QLabel("Python"), row, 0, Qt.AlignTop)
        grid.addWidget(self.python_status, row, 1, 1, 2)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(14)
        lay.addWidget(intro)
        lay.addLayout(grid)
        lay.addStretch(1)
        lay.addWidget(buttons)

        self._timer = QTimer(self, singleShot=True, interval=400)
        self._timer.timeout.connect(self._recheck)
        for edit in (self.sdk_edit, self.fw_edit, self.rec_edit):
            edit.textChanged.connect(self._timer.start)
        self.ic_combo.currentIndexChanged.connect(self._timer.start)

        self._show_python()
        self._recheck()

    @staticmethod
    def _status_label() -> QLabel:
        label = QLabel()
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label.setObjectName("Muted")
        return label

    def settings(self) -> dict:
        """The settings of the file with the values of the dialog, empty values are removed
        when saved."""
        s = dict(self._file_settings)
        s["SDKDir"] = self._clean_path(self.sdk_edit.text())
        s["FirmwareDir"] = self._clean_path(self.fw_edit.text())
        s["RecordingsDir"] = self._clean_path(self.rec_edit.text())
        s["ICVersion"] = self.ic_combo.currentData()
        s[cat.DEV_BOARDS_KEY] = True if self.dev_boards_check.isChecked() else ""
        return s

    @staticmethod
    def _clean_path(text: str) -> str:
        text = text.strip().strip("\"")
        return Path(text).as_posix() if text else ""

    def accept(self):
        try:
            local_settings.save_local_settings(self.settings())
        except OSError as e:
            QMessageBox.warning(self, "Settings not saved", f"Can't write "
                                f"{local_settings.SETTINGS_FILE}:\n{e}")
            return
        super().accept()

    def _open_settings_file(self, _link: str):
        if local_settings.SETTINGS_FILE.is_file():
            open_externally(local_settings.SETTINGS_FILE)
        else:
            open_externally(local_settings.SETTINGS_FILE.parent)

    def _browse(self, edit: QLineEdit, title: str):
        start = edit.text().strip() or str(Path.home())
        if edit is self.fw_edit and not edit.text().strip():
            default = local_settings.firmware_dir(self.settings())
            start = str(default) if default is not None and default.is_dir() else start
        folder = QFileDialog.getExistingDirectory(self, f"Choose the {title.lower()}", start)
        if folder:
            edit.setText(Path(folder).as_posix())

    def _show_python(self):
        problems = cat.requirement_problems()
        lines = []
        if cat.python_version_ok():
            lines.append(dot("ok", cat.python_label()))
        else:
            lines.append(dot("warn", f"{cat.python_label()}. The demos are made for Python 3.12 to 3.15."))
        if problems:
            lines.append(dot("warn", "; ".join(problems)
                             + ". Run <code>pip install -e .</code> in the repo folder."))
        else:
            lines.append(dot("ok", "All packages the demos need are installed"))
        self.python_status.setText("<br>".join(lines))

    def _recheck(self):
        s = self.settings()
        self._check_id += 1
        check_id = self._check_id

        # SDK: the folder check right away, the import in a thread
        lib_dir = local_settings.sdk_lib_dir(s)
        if lib_dir is not None and not lib_dir.is_dir():
            self.sdk_status.setText(dot("error", f"No '{lib_dir.name}' folder in {lib_dir.parent}"))
        else:
            prefix = "" if lib_dir is not None else "Not set, PySignalFlow must come from your " \
                                                    "own Python environment. "
            self.sdk_status.setText(dot("pending", f"{prefix}Checking PySignalFlow\u2026"))
            run_in_thread(lambda: cat.check_pysignalflow(s),
                          lambda result: self._show_sdk_check(check_id, lib_dir is None, result))

        default_fw = local_settings.firmware_dir(dict(s, FirmwareDir=""))
        self.fw_edit.setPlaceholderText(f"Not set: {default_fw.as_posix()}" if default_fw
                                        else "Folder with the BA22 firmware files")
        fw_lines = [dot(state, f"{app}: {text}") for app, state, text in cat.firmware_checks(s)]
        self.fw_status.setText("<br>".join(fw_lines))

        rec_dir = local_settings.recordings_dir(s)
        if rec_dir.is_dir():
            self.rec_status.setText(dot("ok", str(rec_dir)))
        else:
            self.rec_status.setText(dot("info", f"{rec_dir} doesn't exist yet. The first recording makes it."))

    def _show_sdk_check(self, check_id: int, not_set: bool, result):
        if check_id != self._check_id:
            return  # the settings changed while this check ran
        ok, text = result if isinstance(result, tuple) else (False, str(result))
        where = " from your own Python environment" if not_set else ""
        try:
            if ok:
                lines = [dot("ok", f"PySignalFlow imports{where}: {text}")]
                lines += [dot("error", p) for p in cat.x7_connection_problems(self.settings())]
                self.sdk_status.setText("<br>".join(lines))
            else:
                self.sdk_status.setText(dot("error", f"PySignalFlow doesn't import: {text}"))
        except RuntimeError:
            pass  # the dialog was closed before the check ended
