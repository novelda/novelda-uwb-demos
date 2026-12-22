# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
X7 demo launcher: choose a demo and a preset, see what the run will do, run and stop the
demo, and read its output.

    python Demos/Launcher/launcher.py [preset.json or recording folder]
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOVELDA_PY_DIR = HERE.parents[1] / "Nodes" / "Python" / "Novelda"
# NoveldaUtils comes from Nodes/Python/Novelda, as long as the repo is not installed as a package
if str(NOVELDA_PY_DIR) not in sys.path:
    sys.path.insert(1, str(NOVELDA_PY_DIR))

try:
    from PySide6.QtCore import QByteArray, QFile, QObject, QSettings, QSignalBlocker, Qt, QTimer, Signal, Slot
    from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
    from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog,
                                   QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog,
                                   QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                                   QPushButton, QSplitter, QTabWidget,
                                   QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                                   QWidget)
except ImportError:
    sys.exit("The launcher needs PySide6. Install the demos with their packages, from the "
             "repo folder:\n    pip install -e .")

from NoveldaUtils.ui_theme import ICON_FILE, LOGO_FILE

import launcher_catalog as cat
from launcher_catalog import Demo
from launcher_process import DemoProcess, python_for_demos
from launcher_settings import SettingsDialog, load_settings_or_warn
from launcher_theme import MUTED, STATE_COLORS, apply_theme, dot
from launcher_widgets import (Chip, InfoBanner, LogView, PresetEditor, format_duration, open_externally,
                              open_web_page, run_in_thread)

PATH_ROLE = Qt.UserRole
KIND_ROLE = Qt.UserRole + 1   # "example", "user", "added" or "recording" for preset items
KEY_ROLE = Qt.UserRole + 2    # demo key for demo items
FOLDER_ROLE = Qt.UserRole + 3  # folder path for the items of subfolders of Presets and UserPresets

MODE_COLORS = {"Live": "#3BA7E0", "ZephyrUART": "#B48EF0", "ZephyrUSB": "#B48EF0", "Playback": MUTED,
               cat.NO_SOURCE: STATE_COLORS["error"], "Invalid": STATE_COLORS["error"],
               "Missing": STATE_COLORS["error"]}
MAX_HISTORY = 100
EXPAND_TEXT, RESTORE_TEXT = "Expand", "Show presets"  # the button that gives the output more height

RADAR_CHECK_TIP = ("Live runs save the radar data in the recordings folder, so you can play them back. "
                    "Sets \"DoRecording\" in the preset, and adds \"RecordingDirectory\" and "
                    "\"RecordingPrefix\" when the preset doesn't have them.")
CAMERA_CHECK_TIP = ("Live runs also record a camera next to the radar data. Sets \"Enabled\" in the "
                     "\"RecordVideo\" section of the preset, and adds the camera settings the section "
                     "doesn't have. Needs Save radar data.")
SOURCE_TIP = ("Where the radar data of a run comes from: an X7 radar module on this computer (Live), or a dev "
              "board with a serial firmware over its debug probe (ZephyrUART) or over the USB connector "
              "of its MCU (ZephyrUSB). The dev board sources are listed when \"Enable dev board sources\" "
              "is on in the settings. Sets \"Source\" in the preset, adds the keys this source needs and "
              "removes the keys of the other sources.")
PLAYBACK_TIP = ("This preset plays back the recording in \"PlaybackFile\". Every recording saves such a "
                "preset. To change its source, edit \"Source\" in the editor.")
HOST_INTERFACE_TIP = (f"How this computer connects to the X7 radar module: {cat.FT4222} is the USB adapter, "
                      f"{cat.LINUX_NATIVE} uses the SPI or I2C device and the GPIO pins of a Linux computer, for "
                      f"example a Raspberry Pi. {cat.LINUX_NATIVE} is only listed on Linux. Sets "
                      f"\"{cat.HOST_INTERFACE_KEY}\" in the preset. A preset without it uses {cat.FT4222}, or the "
                      f"value of SIGNALFLOW_HOST_INTERFACE_TYPE when that variable is set.")
CHIP_INTERFACE_TIP = (f"The bus between the host interface and the X7: SPI or I2C. Sets \"{cat.CHIP_INTERFACE_KEY}\" "
                      f"in the preset. A preset without it uses SPI.")
# SignalFlow reads its log level from this variable when the demo starts (Novelda::LogLevel)
LOG_LEVEL_VAR = "SIGNALFLOW_REPORTING_LEVEL"
LOG_LEVELS = ("Error", "Warning", "Info", "Debug", "Debug1", "Debug2", "Debug3", "Debug4")
DEFAULT_LOG_LEVEL = "Warning"  # what SignalFlow uses when the variable is not set
LOG_LEVEL_TIP = (f"The SignalFlow log level of the next run, set as {LOG_LEVEL_VAR}. Error shows the "
                 f"fewest messages, Debug4 the most. {DEFAULT_LOG_LEVEL} is the SignalFlow default.")
# characters a file name can't have on Windows, Linux or macOS
BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*]')
# the X7 Configurator, which calculates the radar settings of the presets (x7config_window.py)
CONFIGURATOR_DIR = cat.DEMOS_DIR / "PyX7ConfigGUI"
CONFIGURATOR_TIP = ("Calculate the X7 radar settings of the presets from FPS, duty cycle, max range and the Tx "
                    "and Rx sequences, and save them into a preset of the demo")


def _path_key(path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def _set_item_mode(item: QTreeWidgetItem, mode: str):
    """The mode column of a preset in the list."""
    item.setText(1, mode)
    item.setForeground(1, QColor(MODE_COLORS.get(mode, MUTED)))


def _tree_items(tree: QTreeWidget):
    """All items of tree, depth first in the order they are shown."""
    stack = [tree.topLevelItem(i) for i in reversed(range(tree.topLevelItemCount()))]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.child(i) for i in reversed(range(item.childCount())))


def _json_setting(store: QSettings, key: str, default):
    try:
        return json.loads(store.value(key, "")) if store.value(key, "") else default
    except (TypeError, ValueError):
        return default


class NoWheelComboBox(QComboBox):
    """A combo box that the mouse wheel doesn't change, for a box that changes the preset file."""

    def wheelEvent(self, event):
        event.ignore()


class MainWindow(QMainWindow):

    def __init__(self, start_path: Path | None = None):
        super().__init__()
        self.store = QSettings(QSettings.IniFormat, QSettings.UserScope, "Novelda", "X7DemoLauncher")
        self.local = load_settings_or_warn(None)

        self.added: dict[str, list[str]] = _json_setting(self.store, "added_presets", {})
        self.last_presets: dict[str, str] = _json_setting(self.store, "last_presets", {})
        self.history: list[dict] = _json_setting(self.store, "history", [])
        # _path_key of the preset folders that are open in the presets list
        self.open_folders: set[str] = set(_json_setting(self.store, "open_preset_folders", []))

        self.demo: Demo | None = None
        self.preset: Path | None = None
        self.run_info: dict | None = None
        self._stopping = False
        self._forced = False
        self._env_check_id = 0
        self._split_sizes: list[int] = []  # of right_split before the output was expanded
        self._last_result: tuple | None = None  # (result, state, seconds) of the last run
        self._demo_items: dict[str, QTreeWidgetItem] = {}
        # the X7 Configurator window and its module, imported when it is opened the first time
        self.configurator = None
        self._configurator_module = None

        self.process = DemoProcess(self)
        self.process.output.connect(self._on_output)
        self.process.finished.connect(self._on_finished)

        self._build_ui()
        self._fill_demo_list()
        self._fill_history()
        self._restore_state()

        self._tick_timer = QTimer(self, interval=1000)
        self._tick_timer.timeout.connect(self._update_status)

        self.select_demo(cat.demo_by_key(self.store.value("demo", "")) or cat.DEMOS[0])
        self.refresh_environment()
        self._update_status()
        if start_path is not None:
            QTimer.singleShot(0, lambda: self.open_preset_file(start_path))

    # ======================================================================== layout

    def _build_ui(self):
        self.setWindowTitle("X7 Demo Launcher")
        self.setWindowIcon(QIcon(str(ICON_FILE)))
        self.setAcceptDrops(True)
        self.resize(1400, 900)

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        self.body_split = QSplitter(Qt.Horizontal)
        self.body_split.addWidget(self._build_sidebar())
        self.right_split = QSplitter(Qt.Vertical)
        self.right_split.addWidget(self._build_demo_area())
        self.right_split.addWidget(self._build_run_area())
        self.right_split.setStretchFactor(0, 3)
        self.right_split.setStretchFactor(1, 2)
        self.body_split.addWidget(self.right_split)
        self.body_split.setStretchFactor(1, 1)
        self.body_split.setSizes([250, 1150])
        root.addWidget(self.body_split, 1)
        self.setCentralWidget(central)

        python = QLabel(f"{cat.python_label()}   {sys.executable}")
        python.setObjectName("Muted")
        self.statusBar().addWidget(python)

        for keys, slot in (("F5", self.run_selected), ("Shift+F5", self.stop_demo),
                           ("Ctrl+F", self._focus_search), ("Ctrl+S", self._save_editor),
                           ("Ctrl+,", self.open_settings)):
            QShortcut(QKeySequence(keys), self).activated.connect(slot)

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
        title = QLabel("X7 Demo Launcher")
        title.setObjectName("HeaderTitle")
        lay.addWidget(logo)
        lay.addSpacing(8)
        lay.addWidget(title)
        lay.addStretch(1)

        self.python_chip = Chip()
        self.sdk_chip = Chip()
        self.fw_chip = Chip()
        for chip in (self.python_chip, self.sdk_chip, self.fw_chip):
            chip.clicked.connect(self.open_settings)
            lay.addWidget(chip)
        configurator_btn = QPushButton("X7 Configurator")
        configurator_btn.setToolTip(CONFIGURATOR_TIP)
        configurator_btn.clicked.connect(self.open_configurator)
        lay.addSpacing(6)
        lay.addWidget(configurator_btn)
        settings_btn = QPushButton("Settings")
        settings_btn.setToolTip("SDK, firmware and recordings folders (Ctrl+,)")
        settings_btn.clicked.connect(self.open_settings)
        lay.addSpacing(6)
        lay.addWidget(settings_btn)
        return header

    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setMinimumWidth(210)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.setSpacing(8)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search demos")
        self.search.setClearButtonEnabled(True)
        self.search.setAcceptDrops(False)  # files dropped here open as presets
        self.search.textChanged.connect(self._filter_demos)

        self.demo_list = QTreeWidget()
        self.demo_list.setObjectName("DemoList")
        self.demo_list.setHeaderHidden(True)
        self.demo_list.setRootIsDecorated(False)
        self.demo_list.setIndentation(10)
        self.demo_list.setItemsExpandable(False)
        self.demo_list.currentItemChanged.connect(self._on_demo_item_changed)

        hint = QLabel("Drop a preset or a recording folder on the window to open it.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)

        lay.addWidget(self.search)
        lay.addWidget(self.demo_list, 1)
        lay.addWidget(hint)
        return side

    def _build_demo_area(self) -> QWidget:
        area = QWidget()
        lay = QVBoxLayout(area)
        lay.setContentsMargins(16, 12, 16, 6)
        lay.setSpacing(8)

        self.banner = InfoBanner("Open settings", self.open_settings)

        self.demo_title = QLabel()
        self.demo_title.setObjectName("DemoTitle")
        self.family_badge = QLabel()
        self.family_badge.setObjectName("Badge")
        folder_btn = QPushButton("Open folder")
        folder_btn.setToolTip("Open the demo folder in the file browser")
        folder_btn.clicked.connect(lambda: self.demo and open_externally(self.demo.folder))
        self.docs_btn = QPushButton("Open documentation")
        self.docs_btn.setToolTip(f"Open the documentation of the X7 demos, {cat.DOCS_URL}, in the web browser")
        self.docs_btn.clicked.connect(lambda: open_web_page(cat.DOCS_URL))

        title_row = QHBoxLayout()
        title_row.addWidget(self.demo_title)
        title_row.addWidget(self.family_badge, 0, Qt.AlignVCenter)
        title_row.addStretch(1)
        title_row.addWidget(self.docs_btn)
        title_row.addWidget(folder_btn)

        self.demo_summary = QLabel()
        self.demo_summary.setObjectName("Muted")
        self.demo_summary.setWordWrap(True)

        self.content_split = QSplitter(Qt.Horizontal)
        self.content_split.addWidget(self._build_preset_panel())
        self.content_split.addWidget(self._build_preset_view())
        self.content_split.setStretchFactor(1, 1)
        self.content_split.setSizes([370, 760])

        lay.addWidget(self.banner)
        lay.addLayout(title_row)
        lay.addWidget(self.demo_summary)
        lay.addSpacing(4)
        lay.addWidget(self.content_split, 1)
        return area

    def _build_preset_panel(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumWidth(240)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        head = QHBoxLayout()
        label = QLabel("Presets")
        label.setObjectName("SectionTitle")
        refresh = QToolButton()
        refresh.setText("↻")
        refresh.setToolTip("Read the presets and recordings again")
        refresh.clicked.connect(lambda: self._confirm_leave_editor() and self.refresh_presets())
        head.addWidget(label)
        head.addStretch(1)
        head.addWidget(refresh)

        self.preset_tree = QTreeWidget()
        self.preset_tree.setColumnCount(2)
        self.preset_tree.setHeaderHidden(True)
        self.preset_tree.setRootIsDecorated(False)
        self.preset_tree.setIndentation(12)
        # a single click opens or closes a folder, a double click runs a preset
        self.preset_tree.setExpandsOnDoubleClick(False)
        self.preset_tree.header().setStretchLastSection(False)
        self.preset_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.preset_tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.preset_tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.preset_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.preset_tree.customContextMenuRequested.connect(self._preset_menu)
        self.preset_tree.currentItemChanged.connect(self._on_preset_item_changed)
        self.preset_tree.itemDoubleClicked.connect(self._on_preset_double_clicked)
        self.preset_tree.itemClicked.connect(self._on_preset_clicked)
        self.preset_tree.itemSelectionChanged.connect(self._on_preset_selection_changed)
        self.preset_tree.itemExpanded.connect(self._on_preset_expanded)
        self.preset_tree.itemCollapsed.connect(self._on_preset_collapsed)

        add_btn = QPushButton("Add…")
        add_btn.setToolTip("Add preset files from another folder to this demo")
        add_btn.clicked.connect(self._add_presets)
        self.duplicate_btn = QPushButton("Duplicate…")
        self.duplicate_btn.setToolTip("Make your own copy of the selected preset in My presets, "
                                      "to change it")
        self.duplicate_btn.clicked.connect(self.duplicate_preset)
        buttons = QHBoxLayout()
        buttons.addWidget(add_btn)
        buttons.addWidget(self.duplicate_btn)

        lay.addLayout(head)
        lay.addWidget(self.preset_tree, 1)
        lay.addLayout(buttons)
        return card

    def _build_preset_view(self) -> QWidget:
        """What a run of the selected preset will do, and its JSON."""
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        self.preset_title = QLabel()
        self.preset_title.setObjectName("PresetTitle")
        # "Missing" or "Invalid" for a preset that can't be read, else the Source box shows the mode
        self.mode_badge = QLabel()
        self.mode_badge.setObjectName("Badge")
        self.source_label = QLabel("Source")
        self.source_label.setObjectName("Muted")
        self.source_combo = NoWheelComboBox()
        self.source_combo.setPlaceholderText("Choose a source")
        # activated, not currentIndexChanged: showing a preset must not change the file
        self.source_combo.activated.connect(self._set_source)
        # how a live run talks to the X7, HostInterface and ChipInterface of the preset
        self.host_label = QLabel("Host interface")
        self.host_combo = NoWheelComboBox()
        self.host_combo.activated.connect(lambda index: self._set_interface(cat.HOST_INTERFACE_KEY, index))
        self.chip_label = QLabel("Chip interface")
        self.chip_combo = NoWheelComboBox()
        self.chip_combo.activated.connect(lambda index: self._set_interface(cat.CHIP_INTERFACE_KEY, index))
        # only shown for live presets, below the name: next to it there is no room for long names
        self.interface_row = QWidget()
        interface_lay = QHBoxLayout(self.interface_row)
        interface_lay.setContentsMargins(0, 0, 0, 0)
        for label, combo in ((self.host_label, self.host_combo), (self.chip_label, self.chip_combo)):
            label.setObjectName("Muted")
            combo.setPlaceholderText("Choose")
            combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            interface_lay.addWidget(label, 0, Qt.AlignVCenter)
            interface_lay.addWidget(combo, 0, Qt.AlignVCenter)
            interface_lay.addSpacing(12)
        interface_lay.addStretch(1)
        self.radar_btn = QPushButton("Radar settings…")
        self.radar_btn.setToolTip("Open the X7 Configurator for this preset. Load its settings there to change "
                                  "them, then save them into the preset or as a new preset.")
        self.radar_btn.clicked.connect(self.open_configurator)
        head = QHBoxLayout()
        head.addWidget(self.preset_title)
        head.addWidget(self.mode_badge, 0, Qt.AlignVCenter)
        head.addSpacing(8)
        head.addWidget(self.source_label, 0, Qt.AlignVCenter)
        head.addWidget(self.source_combo, 0, Qt.AlignVCenter)
        head.addStretch(1)
        head.addWidget(self.radar_btn)
        self.preset_path = QLabel()
        self.preset_path.setObjectName("Muted")
        self.preset_path.setWordWrap(True)
        self.preset_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.rows_grid = QGridLayout()
        self.rows_grid.setHorizontalSpacing(12)
        self.rows_grid.setVerticalSpacing(6)
        self.rows_grid.setColumnMinimumWidth(0, 10)
        self.rows_grid.setColumnStretch(2, 1)

        self.editor = PresetEditor()
        self.editor.layout().setContentsMargins(0, 0, 0, 0)
        self.editor.edit.setAcceptDrops(False)  # files dropped here open as presets
        self.editor.saved.connect(lambda _path: self._update_preset_panel())
        self.editor.dirty_changed.connect(self._on_editor_dirty)

        lay.addLayout(head)
        lay.addWidget(self.interface_row)
        lay.addWidget(self.preset_path)
        lay.addSpacing(6)
        lay.addLayout(self.rows_grid)
        lay.addSpacing(10)
        lay.addWidget(self.editor, 1)
        return card

    def _build_run_area(self) -> QWidget:
        area = QWidget()
        lay = QVBoxLayout(area)
        lay.setContentsMargins(16, 6, 16, 12)
        lay.setSpacing(8)

        self.run_btn = QPushButton("▶  Run")
        self.run_btn.setObjectName("RunButton")
        self.run_btn.setToolTip("Run the selected preset (F5)")
        self.run_btn.clicked.connect(self.run_selected)
        self.stop_btn = QPushButton("■  Stop")
        self.stop_btn.setObjectName("StopButton")
        self.stop_btn.setToolTip("Stop the demo. It closes its windows and recordings (Shift+F5)")
        self.stop_btn.clicked.connect(self.stop_demo)
        for btn in (self.run_btn, self.stop_btn):
            # Segoe UI Symbol (Windows) draws ▶ as large as ■, Segoe UI draws it at half the size
            font = btn.font()
            font.setFamilies(["Segoe UI Symbol", *font.families()])
            btn.setFont(font)
        log_level_label = QLabel("Log level")
        log_level_label.setToolTip(LOG_LEVEL_TIP)
        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(LOG_LEVELS)
        self.log_level_combo.setToolTip(LOG_LEVEL_TIP)
        self.log_level_combo.setCurrentText(self._initial_log_level())
        self.log_level_combo.currentTextChanged.connect(lambda level: self.store.setValue("log_level", level))
        self.radar_check = QCheckBox("Save radar data")
        self.camera_check = QCheckBox("Save camera video")
        for check, key in ((self.radar_check, cat.RECORD_KEY), (self.camera_check, cat.VIDEO_KEY)):
            # clicked, not toggled: setChecked when a preset is shown must not change the file
            check.clicked.connect(lambda on, k=key: self._set_flag(k, on))
        self.dev_check = QCheckBox("Developer flows")
        self.dev_check.setToolTip("Run the _dev script of the demo, which builds the flow from "
                                  "MainFlows and Augment through Demos/DemoPresets.json, instead "
                                  "of the generated Flows/*.sfl")
        self._has_dev = any(d.has_dev_script() for d in cat.DEMOS)
        self.dev_check.setVisible(self._has_dev)
        self.dev_check.setChecked(self._has_dev and self.store.value("dev_flows", "false") == "true")
        self.dev_check.toggled.connect(self._on_dev_toggled)
        self.status_label = QLabel()

        bar = QHBoxLayout()
        bar.addWidget(self.run_btn)
        bar.addWidget(self.stop_btn)
        bar.addSpacing(12)
        bar.addWidget(log_level_label)
        bar.addWidget(self.log_level_combo)
        bar.addSpacing(12)
        bar.addWidget(self.radar_check)
        bar.addWidget(self.camera_check)
        bar.addSpacing(12)
        bar.addWidget(self.dev_check)
        bar.addStretch(1)
        bar.addWidget(self.status_label)

        self.log = LogView()
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self.log.clear)
        copy_btn = QPushButton("Copy")
        copy_btn.setToolTip("Copy the whole output to the clipboard")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.log.toPlainText()))
        out_tab = QWidget()
        out_lay = QVBoxLayout(out_tab)
        out_lay.setContentsMargins(8, 8, 8, 8)
        out_lay.addWidget(self.log, 1)
        out_row = QHBoxLayout()
        out_row.addStretch(1)
        out_row.addWidget(copy_btn)
        out_row.addWidget(clear_btn)
        out_lay.addLayout(out_row)

        self.history_tree = QTreeWidget()
        self.history_tree.setHeaderLabels(["Started", "Demo", "Preset", "Result", "Run time"])
        self.history_tree.setRootIsDecorated(False)
        self.history_tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.history_tree.header().setStretchLastSection(True)
        self.history_tree.setToolTip("Double-click a run to run it again")
        self.history_tree.itemDoubleClicked.connect(self._on_history_double_clicked)
        self.history_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history_tree.customContextMenuRequested.connect(self._history_menu)
        hist_tab = QWidget()
        hist_lay = QVBoxLayout(hist_tab)
        hist_lay.setContentsMargins(8, 8, 8, 8)
        hist_lay.addWidget(self.history_tree)

        self.expand_btn = QPushButton(EXPAND_TEXT)
        self.expand_btn.setCheckable(True)
        self.expand_btn.setToolTip("Use the whole height for the output and the history, and hide the "
                                   "presets until you press the button again. A double-click on the "
                                   "Output or History tab does the same.")
        self.expand_btn.toggled.connect(self._expand_output)

        self.bottom_tabs = QTabWidget()
        self.bottom_tabs.addTab(out_tab, "Output")
        self.bottom_tabs.addTab(hist_tab, "History")
        self.bottom_tabs.setCornerWidget(self.expand_btn, Qt.TopRightCorner)
        self.bottom_tabs.tabBarDoubleClicked.connect(lambda _index: self.expand_btn.toggle())

        lay.addLayout(bar)
        lay.addWidget(self.bottom_tabs, 1)
        return area

    # ======================================================================== demos

    def _fill_demo_list(self):
        for family in cat.FAMILIES:
            top = QTreeWidgetItem([family.upper()])
            top.setFlags(Qt.ItemIsEnabled)
            font = top.font(0)
            font.setBold(True)
            font.setPointSizeF(font.pointSizeF() * 0.85)
            top.setFont(0, font)
            top.setForeground(0, QColor(MUTED))
            self.demo_list.addTopLevelItem(top)
            for demo in (d for d in cat.DEMOS if d.family == family):
                item = QTreeWidgetItem([demo.title])
                item.setData(0, KEY_ROLE, demo.key)
                item.setToolTip(0, demo.summary)
                top.addChild(item)
                self._demo_items[demo.key] = item
        self.demo_list.expandAll()

    def _filter_demos(self, text: str):
        words = text.lower().split()
        for i in range(self.demo_list.topLevelItemCount()):
            top = self.demo_list.topLevelItem(i)
            visible = 0
            for j in range(top.childCount()):
                item = top.child(j)
                demo = cat.demo_by_key(item.data(0, KEY_ROLE))
                haystack = f"{demo.title} {demo.summary} {demo.family} {demo.key}".lower()
                hide = not all(w in haystack for w in words)
                item.setHidden(hide)
                visible += not hide
            top.setHidden(visible == 0)

    def _on_demo_item_changed(self, current: QTreeWidgetItem, previous: QTreeWidgetItem):
        demo = cat.demo_by_key(current.data(0, KEY_ROLE)) if current else None
        if demo is None and self.demo is not None:
            # a click on a family name: the shown demo stays the selected one
            QTimer.singleShot(0, lambda: self._select_demo_item(self.demo))
        if demo is None or demo is self.demo:
            return
        if self._confirm_leave_editor():
            self._show_demo(demo)
        else:
            with QSignalBlocker(self.demo_list):
                self.demo_list.setCurrentItem(previous)

    def _select_demo_item(self, demo: Demo):
        with QSignalBlocker(self.demo_list):
            self.demo_list.setCurrentItem(self._demo_items[demo.key])

    def select_demo(self, demo: Demo, preset: Path | None = None) -> bool:
        """Show demo with preset selected. False when the user stays with unsaved changes in the editor."""
        if not self._confirm_leave_editor():
            return False
        if demo is self.demo:
            self.refresh_presets(select=preset)
            return True
        item = self._demo_items[demo.key]
        if item.isHidden() or item.parent().isHidden():
            self.search.clear()
        self._select_demo_item(demo)
        self._show_demo(demo, preset)
        return True

    def _show_demo(self, demo: Demo, preset: Path | None = None):
        """Show demo with preset selected, else the preset that was shown last in it."""
        self.demo = demo
        self.store.setValue("demo", demo.key)
        self.demo_title.setText(demo.title)
        self.family_badge.setText(demo.family)
        self.demo_summary.setText(demo.summary)

        self.preset = None
        self.refresh_presets(select=preset or self.last_presets.get(demo.key))

    # ======================================================================== presets

    def refresh_presets(self, select: Path | str | None = None):
        """Read the presets and recordings of the demo again, then select and show select, else
        the shown preset, else the first one. Unsaved changes in the editor stay when the shown
        preset stays. A caller that may select another preset asks about them first."""
        if self.demo is None:
            return
        demo = self.demo
        select = select or self.preset
        with QSignalBlocker(self.preset_tree):
            item = self._fill_preset_tree(demo, select)
        self._show_preset(Path(item.data(0, PATH_ROLE)) if item is not None else None)

    def _fill_preset_tree(self, demo: Demo, select: Path | str | None) -> QTreeWidgetItem | None:
        """The presets and recordings of demo in the list, with select or the first preset as the
        current item, which is returned."""
        self.preset_tree.clear()

        def group(title: str) -> QTreeWidgetItem:
            item = QTreeWidgetItem([title, ""])
            item.setFlags(Qt.ItemIsEnabled)
            item.setForeground(0, QColor(MUTED))
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            self.preset_tree.addTopLevelItem(item)
            return item

        def hint(top: QTreeWidgetItem, text: str):
            item = QTreeWidgetItem([text, ""])
            item.setFlags(Qt.NoItemFlags)
            item.setForeground(0, QColor(MUTED))
            top.addChild(item)

        def add_folder(parent: QTreeWidgetItem, folder: cat.PresetFolder, kind: str):
            """The subfolders of folder, then its presets, under parent."""
            for sub in folder.folders:
                num = len(sub.all_presets())
                item = QTreeWidgetItem([sub.path.name, f"{num} preset" if num == 1 else f"{num} presets"])
                item.setFlags(Qt.ItemIsEnabled)
                item.setData(0, FOLDER_ROLE, str(sub.path))
                item.setToolTip(0, str(sub.path))
                item.setForeground(1, QColor(MUTED))
                parent.addChild(item)
                add_folder(item, sub, kind)
                item.setExpanded(_path_key(sub.path) in self.open_folders)
            for p in folder.presets:
                item = self._preset_item(p, kind)
                if kind == "example":
                    item.setToolTip(0, f"{example_tip}, it can't be changed here\n{p}")
                parent.addChild(item)

        # a demo can list the examples of another demo, which it runs in its own way
        other = cat.demo_by_key(demo.examples_from) if demo.examples_from else None
        example_tip = f"Example preset of the {other.title} demo" if other else "Example preset"
        example_tree = demo.example_tree()
        examples = example_tree.all_presets()
        add_folder(group(f"{other.title} examples" if other else "Examples"), example_tree, "example")

        user_tree = demo.user_tree()
        users = user_tree.all_presets()
        top = group("My presets")
        add_folder(top, user_tree, "user")
        if not users:
            hint(top, "Duplicate an example to make your own")

        added = [Path(p) for p in self.added.get(demo.key, [])]
        if added:
            top = group("Added")
            for p in added:
                top.addChild(self._preset_item(p, "added"))

        recordings = cat.find_recordings(demo, self.local)
        top = group(f"Recordings ({len(recordings)})" if recordings else "Recordings")
        for rec in recordings:
            item = self._preset_item(rec.preset, "recording", rec.name)
            size = f"{rec.sig_bytes / 1e6:.1f} MB"
            video = ", with camera video" if rec.has_video else ""
            item.setToolTip(0, f"Recorded {rec.time:%Y-%m-%d %H:%M}, {size}{video}\n{rec.preset}")
            top.addChild(item)
        if not recordings:
            hint(top, "Live runs that save radar data are listed here")

        # the groups are always open, the preset folders as the user left them
        for i in range(self.preset_tree.topLevelItemCount()):
            self.preset_tree.topLevelItem(i).setExpanded(True)

        item = self._find_preset_item(str(select)) if select else None
        if item is None and (users or examples):
            item = self._find_preset_item(str((users or examples)[0]))
        self._open_parent_folders(item)
        self.preset_tree.setCurrentItem(item)
        return item

    def _open_parent_folders(self, item: QTreeWidgetItem | None):
        """Open the folders a preset item is in, so it can be seen."""
        parent = item.parent() if item is not None else None
        while parent is not None:
            folder = parent.data(0, FOLDER_ROLE)
            if folder and not parent.isExpanded():
                parent.setExpanded(True)
                self._folder_opened(folder, True)
            parent = parent.parent()

    def _folder_opened(self, folder: str, is_open: bool):
        key = _path_key(folder)
        if is_open == (key in self.open_folders):
            return
        if is_open:
            self.open_folders.add(key)
        else:
            self.open_folders.discard(key)
        self.store.setValue("open_preset_folders", json.dumps(sorted(self.open_folders)))

    def _on_preset_clicked(self, item: QTreeWidgetItem, _column: int):
        if item.data(0, FOLDER_ROLE):
            item.setExpanded(not item.isExpanded())

    def _on_preset_selection_changed(self):
        """Going to a folder or a group clears the selection, but the shown preset stays selected."""
        if self.preset is None or self.preset_tree.selectedItems():
            return
        item = self._find_preset_item(str(self.preset))
        if item is not None:
            with QSignalBlocker(self.preset_tree):
                item.setSelected(True)

    def _on_preset_expanded(self, item: QTreeWidgetItem):
        folder = item.data(0, FOLDER_ROLE)
        if folder:
            self._folder_opened(folder, True)

    def _on_preset_collapsed(self, item: QTreeWidgetItem):
        folder = item.data(0, FOLDER_ROLE)
        if folder:
            self._folder_opened(folder, False)
        elif item.parent() is None:
            item.setExpanded(True)  # a group, for example closed with the Left key

    def _preset_item(self, path: Path, kind: str, name: str | None = None) -> QTreeWidgetItem:
        item = QTreeWidgetItem([name or path.stem, ""])
        item.setData(0, PATH_ROLE, str(path))
        item.setData(0, KIND_ROLE, kind)
        item.setToolTip(0, str(path))
        mode = cat.read_preset_file(path)[2]
        _set_item_mode(item, mode)
        if mode == "Missing":
            item.setForeground(0, QColor(MUTED))
        return item

    def _find_preset_item(self, path: str) -> QTreeWidgetItem | None:
        key = _path_key(path)
        for item in _tree_items(self.preset_tree):
            p = item.data(0, PATH_ROLE)
            if p and _path_key(p) == key:
                return item
        return None

    def _on_preset_item_changed(self, current: QTreeWidgetItem, previous: QTreeWidgetItem):
        path = current.data(0, PATH_ROLE) if current else None
        if not path or Path(path) == self.preset:
            return
        if self._confirm_leave_editor():
            self._show_preset(Path(path))
        else:
            with QSignalBlocker(self.preset_tree):
                self.preset_tree.setCurrentItem(previous)

    def _on_preset_double_clicked(self, item: QTreeWidgetItem, _column: int):
        if item.data(0, PATH_ROLE):
            self.run_selected()

    def _show_preset(self, path: Path | None):
        """Show the preset in the panel and the editor. Unsaved changes of the same preset in the
        editor stay."""
        self.preset = path
        if path is not None and self.demo is not None:
            self.last_presets[self.demo.key] = str(path)
        if not (self.editor.is_dirty() and path is not None and self.editor.path() == path):
            self.editor.load(path if path is not None and path.is_file() else None, self._is_example(path))
        self.duplicate_btn.setEnabled(path is not None and path.is_file())
        self._update_preset_panel()
        self._update_status()

    def _is_example(self, path: Path | None) -> bool:
        return path is not None and self.demo is not None and self.demo.is_example(path)

    def _update_record_checks(self, data: dict | None):
        """The recording check boxes show what a live run of the shown preset, data, saves. They
        are off and disabled for presets that play back, and disabled for examples."""
        path, demo = self.preset, self.demo
        mode = cat.preset_mode(data) if data is not None else None
        live = cat.runs_live(mode)
        if data is None:
            reason = "Choose a preset first."
        elif self._is_example(path):
            reason = "Example presets can't be changed. Press Duplicate… to make your own copy."
        elif mode == cat.NO_SOURCE:
            reason = "Choose the source of the preset first."
        elif not live:
            reason = "Only live runs record. This preset plays a recording back."
        else:
            reason = None
        radar_reason = reason
        if reason is None and demo.live_records:
            radar_reason = "This demo saves the radar data of every live run."

        self.radar_check.setChecked(live and (demo.live_records or cat.saves_radar_data(data)))
        self.camera_check.setChecked(live and cat.saves_camera_video(data))
        for check, why, tip in ((self.radar_check, radar_reason, RADAR_CHECK_TIP),
                                (self.camera_check, reason, CAMERA_CHECK_TIP)):
            check.setEnabled(why is None)
            check.setToolTip(tip if why is None else f"{tip}\n\n{why}")

    def _set_flag(self, key: str, on: bool):
        """A check box of the run bar was clicked: change the preset file."""
        path = self.preset
        if path is None or not self._confirm_leave_editor():
            self._update_preset_panel()
            return
        try:
            cat.set_preset_flag(path, key, on, self.demo)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Preset not changed", f"Can't change {path.name}:\n{e}")
        self.editor.load(path, self._is_example(path))
        self._update_preset_panel()

    def _update_source_box(self, data: dict | None):
        """The Source box shows the source of the shown preset, data. It switches a preset between
        the live sources of the demo (cat.source_choices). A playback preset only shows Playback,
        which comes from a recording or from the editor. Disabled for examples."""
        combo, demo = self.source_combo, self.demo
        shown = data is not None and demo is not None
        self.source_label.setVisible(shown)
        combo.setVisible(shown)
        if not shown:
            return
        mode = cat.preset_mode(data)
        playback = mode == cat.PLAYBACK
        sources = [mode] if playback else cat.source_choices(demo, mode, self.local)
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItems(sources)
            combo.setCurrentIndex(sources.index(mode) if mode in sources else -1)
        example = self._is_example(self.preset)
        combo.setEnabled(not example and not playback)
        tip = PLAYBACK_TIP if playback else SOURCE_TIP
        if example and not playback:
            tip += "\n\nExample presets can't be changed. Press Duplicate… to make your own copy."
        combo.setToolTip(tip)
        self.source_label.setToolTip(tip)

    def _set_source(self, index: int):
        """A source was chosen in the Source box: change the preset file."""
        path, demo = self.preset, self.demo
        source = self.source_combo.itemText(index)
        if (path is None or demo is None or source not in demo.sources or source not in cat.SOURCE_KEYS
                or not self._confirm_leave_editor()):
            self._update_preset_panel()
            return
        try:
            cat.set_preset_source(path, source)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Preset not changed", f"Can't change {path.name}:\n{e}")
        self.editor.load(path, self._is_example(path))
        self._update_preset_panel()

    def _update_interface_boxes(self, data: dict | None):
        """The Host interface and Chip interface boxes show how a live run of the shown preset, data,
        talks to the X7: its HostInterface and ChipInterface, or the defaults. Only shown for live
        presets, disabled for examples."""
        live = data is not None and self.demo is not None and cat.preset_mode(data) == cat.LIVE
        self.interface_row.setVisible(live)
        if not live:
            return
        example = self._is_example(self.preset)
        host = cat.host_interface(data, cat.BASE_ENV)
        boxes = ((self.host_label, self.host_combo, host, cat.host_interface_choices(host), HOST_INTERFACE_TIP),
                 (self.chip_label, self.chip_combo, cat.chip_interface(data), list(cat.CHIP_INTERFACES),
                  CHIP_INTERFACE_TIP))
        for label, combo, current, choices, tip in boxes:
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItems(choices)
                combo.setCurrentIndex(choices.index(current) if current in choices else -1)
            combo.setEnabled(not example)
            if example:
                tip += "\n\nExample presets can't be changed. Press Duplicate… to make your own copy."
            combo.setToolTip(tip)
            label.setToolTip(tip)

    def _set_interface(self, key: str, index: int):
        """A host or chip interface was chosen: change the preset file."""
        path = self.preset
        combo = self.host_combo if key == cat.HOST_INTERFACE_KEY else self.chip_combo
        if path is None or not self._confirm_leave_editor():
            self._update_preset_panel()
            return
        try:
            cat.set_preset_interface(path, key, combo.itemText(index))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Preset not changed", f"Can't change {path.name}:\n{e}")
        self.editor.load(path, self._is_example(path))
        self._update_preset_panel()

    def _update_preset_panel(self):
        """Read the shown preset and show what a run of it will do, its mode, also in the list, and
        its recording check boxes."""
        while self.rows_grid.count():
            w = self.rows_grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()

        path = self.preset
        self.radar_btn.setVisible(self.demo is not None and bool(self.demo.radar_product))
        self.radar_btn.setEnabled(path is not None and path.is_file())
        self._update_configurator_target()
        if path is None or self.demo is None:
            self.preset_title.setText("No preset selected")
            self.mode_badge.hide()
            self.preset_path.setText("Choose a preset on the left, or add one.")
            self._update_source_box(None)
            self._update_interface_boxes(None)
            self._update_record_checks(None)
            return

        data, err, mode = cat.read_preset_file(path)
        if mode == "Missing":
            rows = [cat.Row("Preset", "The file doesn't exist anymore", "error")]
        elif mode == "Invalid":
            rows = [cat.Row("Preset", f"Can't read the preset: {err}", "error")]
        else:
            rows = cat.preset_rows(self.demo, path, data, self.local)
        self._on_editor_dirty(self.editor.is_dirty())
        self.preset_path.setText(str(path))
        self.mode_badge.setText(mode)
        self.mode_badge.setVisible(data is None)
        self._update_source_box(data)
        self._update_interface_boxes(data)
        item = self._find_preset_item(str(path))
        if item is not None:
            _set_item_mode(item, mode)
        self._update_record_checks(data)

        for i, row in enumerate(rows):
            label = QLabel(row.label)
            label.setObjectName("Muted")
            text = QLabel(row.text)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            # the "info" state has no dot, only its space
            state = QLabel("" if row.state == "info" else dot(row.state))
            self.rows_grid.addWidget(state, i, 0, Qt.AlignTop)
            self.rows_grid.addWidget(label, i, 1, Qt.AlignTop)
            self.rows_grid.addWidget(text, i, 2)

    def _preset_menu(self, pos):
        item = self.preset_tree.itemAt(pos)
        folder = item.data(0, FOLDER_ROLE) if item else None
        if folder:
            menu = self._menu()
            menu.addAction("Open the folder", lambda: open_externally(Path(folder)))
            menu.exec(self.preset_tree.viewport().mapToGlobal(pos))
            return
        path = item.data(0, PATH_ROLE) if item else None
        if not path:
            return
        path = Path(path)
        kind = item.data(0, KIND_ROLE)
        menu = self._menu()
        menu.addAction("Run", self.run_selected).setEnabled(not self.process.is_running())
        menu.addAction("Duplicate…", self.duplicate_preset).setEnabled(path.is_file())
        if self.demo is not None and self.demo.radar_product:
            menu.addAction("Radar settings…", self.open_configurator).setEnabled(path.is_file())
        menu.addAction("Show in folder", lambda: open_externally(path.parent))
        if kind == "user":
            menu.addSeparator()
            menu.addAction("Rename…", lambda: self._rename_user_preset(path))
            menu.addAction("Delete", lambda: self._delete_user_preset(path))
        if kind == "added":
            menu.addSeparator()
            menu.addAction("Remove from the list", lambda: self._remove_added(path))
        menu.exec(self.preset_tree.viewport().mapToGlobal(pos))

    def _menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        return menu

    def _ask_preset_name(self, title: str, label: str, name: str, folder: Path,
                         current: Path | None = None, parent: QWidget | None = None) -> str | None:
        """A file name for a preset in folder, without .json. None when cancelled. The dialogs open
        over parent, the launcher by default."""
        parent = parent or self
        while True:
            name, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, name)
            if not ok:
                return None
            name = name.strip()
            if name.lower().endswith(".json"):
                name = name[:-5].strip()
            target = folder / f"{name}.json"
            if not name or BAD_NAME_CHARS.search(name):
                QMessageBox.information(parent, title, "The name can't be empty or have any of "
                                                       "these characters: < > : \" / \\ | ? *")
            elif target.exists() and (current is None or _path_key(target) != _path_key(current)):
                QMessageBox.information(parent, title, f"There is already a preset {target.name}.")
            else:
                return name

    def _rename_user_preset(self, path: Path):
        if self.preset == path and not self._confirm_leave_editor():
            return
        name = self._ask_preset_name("Rename the preset", "New name:", path.stem, path.parent, path)
        if name is None or name == path.stem:
            return
        target = path.with_name(f"{name}.json")
        try:
            path.rename(target)
        except OSError as e:
            QMessageBox.warning(self, "Not renamed", f"Can't rename {path.name}:\n{e}")
            return
        self.refresh_presets(select=target if self.preset == path else None)

    def _delete_user_preset(self, path: Path):
        answer = QMessageBox.question(self, "Delete the preset",
                                      f"Delete {path.name}? It goes to the trash, if your system has one.")
        if answer != QMessageBox.Yes:
            return
        if self.preset == path:
            self.editor.load(None)  # its unsaved changes go with it
            self.preset = None
        if not QFile.moveToTrash(str(path)):
            try:
                path.unlink()
            except OSError as e:
                QMessageBox.warning(self, "Not deleted", f"Can't delete {path.name}:\n{e}")
        self.refresh_presets()

    def _remove_added(self, path: Path):
        if self.preset == path and not self._confirm_leave_editor():
            return
        paths = self.added.get(self.demo.key, [])
        self.added[self.demo.key] = [p for p in paths if Path(p) != path]
        self._save_lists()
        if self.preset == path:
            self.preset = None
        self.refresh_presets()

    def _add_presets(self):
        start = str(self.demo.folder) if self.demo else str(Path.home())
        files, _ = QFileDialog.getOpenFileNames(self, "Add presets", start, "Presets (*.json)")
        for f in files:
            self.open_preset_file(Path(f), ask_demo=self.demo)

    def open_preset_file(self, path: Path, ask_demo: Demo | None = None):
        """Show a preset or a recording folder, under the demo it belongs to. A preset from
        outside the demo folders is added to the list of that demo."""
        path = Path(path).resolve()
        if path.is_dir():
            folder, path = path, cat.folder_preset(path)
            if path is None:
                QMessageBox.information(self, "No preset", f"{folder} has no preset (.json) file.")
                return
        if path.suffix.lower() != ".json" or not path.is_file():
            QMessageBox.information(self, "Not a preset", f"{path} is not a preset (.json) file.")
            return

        data, _ = cat.read_preset(path)
        demo = cat.demo_for_preset(path, data)
        if demo is None:
            demo = self._ask_demo(path, ask_demo or self.demo)
            if demo is None:
                return

        self.expand_btn.setChecked(False)  # show the preset that was opened
        self._select_listed(demo, path)

    def _select_listed(self, demo: Demo, path: Path) -> bool:
        """Show path under demo. A preset that is in none of the lists of the demo goes into its
        Added list first. False when the user stays with unsaved changes in the editor."""
        known = {_path_key(p) for p in demo.example_presets() + demo.user_presets()}
        known |= {_path_key(r.preset) for r in cat.find_recordings(demo, self.local)}
        known |= {_path_key(p) for p in self.added.get(demo.key, [])}
        if _path_key(path) not in known:
            self.added.setdefault(demo.key, []).append(str(path))
            self._save_lists()
        return self.select_demo(demo, path)

    def _ask_demo(self, path: Path, default: Demo | None) -> Demo | None:
        titles = [f"{d.family}: {d.title}" for d in cat.DEMOS]
        index = cat.DEMOS.index(default) if default in cat.DEMOS else 0
        title, ok = QInputDialog.getItem(
            self, "Choose the demo", f"{path.name} doesn't say which demo it is for.\n"
            f"Open it with:", titles, index, False)
        return cat.DEMOS[titles.index(title)] if ok else None

    def duplicate_preset(self):
        """Copy the selected preset into My presets, the UserPresets folder of the demo. A preset
        from a subfolder of Presets or UserPresets goes into the subfolder of the same name."""
        src = self.preset
        if src is None or not src.is_file() or self.demo is None:
            return
        # the text in the editor, with its unsaved changes
        text = self.editor.text() if self.editor.path() == src else src.read_text(encoding="utf-8")
        target = self._write_user_preset(src, text, "Duplicate the preset")
        if target is None:
            return
        if self.editor.is_dirty() and self.editor.path() == src:
            self.editor.revert()  # the changes went into the copy
        self.refresh_presets(select=target)
        self.editor.edit.setFocus()

    def _write_user_preset(self, src: Path | None, text: str, title: str,
                           parent: QWidget | None = None) -> Path | None:
        """Write text, a preset made from src, as a new preset in My presets of the demo, in the
        subfolder of src. Asks for the name. Returns the new file, None when cancelled or not written."""
        demo = self.demo
        folder = demo.user_folder / (demo.preset_group(src) if src is not None else Path())
        stem = src.stem if src is not None else "preset"
        name = f"{stem}_custom"
        n = 2
        while (folder / f"{name}.json").exists():
            name = f"{stem}_custom_{n}"
            n += 1
        name = self._ask_preset_name(title, f"Name of your copy of {stem}:" if src is not None else
                                     "Name of the preset:", name, folder, parent=parent)
        if name is None:
            return None
        target = folder / f"{name}.json"

        # relative paths stay relative inside the demo folder (Presets and UserPresets are both one
        # level down) and become absolute from other folders. A preset of another demo becomes the
        # preset this demo runs.
        if src is not None:
            text = cat.preset_text_as_run(demo, src, text)
            try:
                data = json.loads(text)
                in_demo = demo.folder.resolve() in src.resolve().parents
                rebased = cat.rebase_preset_paths(data, src.parent, folder, relative=in_demo)
                if rebased != data:
                    text = json.dumps(rebased, indent=4) + "\n"
            except json.JSONDecodeError:
                pass
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(parent or self, "Preset not saved", f"Can't write {target}:\n{e}")
            return None
        return target

    # ======================================================================== X7 Configurator

    def open_configurator(self):
        """Show the X7 Configurator for the shown demo and preset. It doesn't load the radar settings of
        the preset, its Load its settings button does that."""
        if self.configurator is None:
            try:
                if str(CONFIGURATOR_DIR) not in sys.path:
                    sys.path.insert(1, str(CONFIGURATOR_DIR))
                import x7config_window
            except Exception as e:
                QMessageBox.warning(self, "X7 Configurator", f"The X7 Configurator can't start:\n{e}")
                return
            self._configurator_module = x7config_window
            self.configurator = x7config_window.ConfigWindow()
            self.configurator.save_new_requested.connect(self._save_configurator_preset)
            self.configurator.update_requested.connect(self._update_configurator_preset)
        self._update_configurator_target()
        win = self.configurator
        if win.isMinimized():
            win.showNormal()
        win.show()
        win.raise_()
        win.activateWindow()

    def _update_configurator_target(self):
        """Tell the X7 Configurator which demo and preset the launcher shows, which it saves into."""
        win, demo, path = self.configurator, self.demo, self.preset
        if win is None:
            return
        if demo is None or not demo.radar_product:
            win.set_target(None)
            return
        exists = path is not None and path.is_file()
        data = cat.read_preset(path)[0] if exists else None
        win.set_target(self._configurator_module.PresetTarget(
            demo=demo.title, product=demo.radar_product, preset=path if exists else None,
            editable=exists and not self._is_example(path),
            playback=data is not None and cat.preset_mode(data) == cat.PLAYBACK,
            radar_in_playback=demo.radar_in_playback, limits=dict(demo.radar_limits),
            max_pulses=demo.radar_max_pulses))

    def _save_configurator_preset(self):
        """Save as new preset of the X7 Configurator: a copy of the shown preset with the radar settings
        of the configurator, in My presets."""
        win, src = self.configurator, self.preset
        if win is None or self.demo is None or not self._confirm_leave_editor():
            return
        src = src if src is not None and src.is_file() else None
        try:
            text = win.build_preset_text(src)
        except (OSError, ValueError) as e:
            QMessageBox.warning(win, "Preset not saved", str(e))
            return
        target = self._write_user_preset(src, text, "Save as new preset", parent=win)
        if target is None:
            return
        self.refresh_presets(select=target)
        win.saved(target)

    def _update_configurator_preset(self, path: str):
        """Update of the X7 Configurator: its radar settings go into the shown preset."""
        win, path = self.configurator, Path(path)
        if win is None or self.preset is None or _path_key(path) != _path_key(self.preset) or self._is_example(path):
            return
        if self.editor.is_dirty() and self.editor.path() == path and not self._confirm_leave_editor(
                f"Save the changes to {path.name} first? Then the radar settings go into the saved file."):
            return
        try:
            path.write_text(win.build_preset_text(path), encoding="utf-8")
        except (OSError, ValueError) as e:
            QMessageBox.warning(win, "Preset not changed", f"Can't change {path.name}:\n{e}")
            return
        self.editor.load(path, False)
        self._update_preset_panel()
        win.saved(path)

    # ======================================================================== editor

    def _confirm_leave_editor(self, question: str | None = None) -> bool:
        """Ask what to do with unsaved changes in the editor. False means stay."""
        if not self.editor.is_dirty():
            return True
        answer = QMessageBox.question(
            self, "Unsaved changes", question or f"Save the changes to {self.editor.path().name}?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if answer == QMessageBox.Save:
            return self.editor.save()
        if answer == QMessageBox.Discard:
            self.editor.revert()
            return True
        return False

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _save_editor(self):
        if self.editor.is_dirty():
            self.editor.save()

    def _on_editor_dirty(self, dirty: bool):
        if self.preset is not None:
            self.preset_title.setText(f"{self.preset.stem} •" if dirty else self.preset.stem)

    # ======================================================================== running

    def _dev_flows(self) -> bool:
        return self._has_dev and self.dev_check.isChecked()

    def _on_dev_toggled(self, on: bool):
        self.store.setValue("dev_flows", "true" if on else "false")

    def _initial_log_level(self) -> str:
        """The level chosen last time, else the one of the shell that started the launcher."""
        by_name = {level.lower(): level for level in LOG_LEVELS}
        for value in (self.store.value("log_level", ""), os.environ.get(LOG_LEVEL_VAR, "")):
            if str(value).strip().lower() in by_name:
                return by_name[str(value).strip().lower()]
        return DEFAULT_LOG_LEVEL

    def run_selected(self):
        if self.process.is_running() or self.demo is None or self.preset is None:
            return
        demo, preset = self.demo, self.preset
        if not self._confirm_leave_editor(f"Save the changes to {preset.name} before the run?"):
            return

        data, err = cat.read_preset(preset)
        if data is None:
            QMessageBox.warning(self, "Can't run", f"Can't read {preset.name}:\n{err}")
            return
        problems = [r for r in cat.preset_rows(demo, preset, data, self.local) if r.state == "error"]
        problems += cat.flow_problems(demo, self._dev_flows())
        if problems:
            text = "\n".join(f"• {r.label}: {r.text}" for r in problems)
            answer = QMessageBox.question(self, "Problems in the preset",
                                          f"The run will probably fail:\n\n{text}\n\nRun anyway?")
            if answer != QMessageBox.Yes:
                return

        dev = self._dev_flows() and demo.has_dev_script()
        script = demo.script_path(dev)
        if not script.is_file():
            QMessageBox.warning(self, "Can't run", f"The run script is missing:\n{script}")
            return
        env = cat.demo_environment(self.local)
        log_level = self.log_level_combo.currentText()
        env[LOG_LEVEL_VAR] = log_level

        self.log.append_line("")
        self.log.append_line(f"── {datetime.now():%H:%M:%S}  {demo.title}  ·  {preset.name}"
                             + ("  ·  developer flows" if dev else "")
                             + (f"  ·  log level {log_level}" if log_level != DEFAULT_LOG_LEVEL else ""),
                             "info")
        self.log.append_line(f"{Path(python_for_demos()).name} {script.name} {preset}", "muted")
        try:
            self.process.start(script, preset, demo.folder, env)
        except OSError as e:
            self.log.append_line(f"The demo didn't start: {e}", "error")
            return
        self.run_info = {"started": datetime.now().isoformat(timespec="seconds"),
                         "demo": demo.key, "preset": str(preset), "dev": dev}
        self._stopping = self._forced = False
        self.bottom_tabs.setCurrentIndex(0)
        self._tick_timer.start()
        self._update_status()

    def stop_demo(self):
        if not self.process.is_running():
            return
        if self._stopping:
            self._forced = True
            self.log.append_line("Force stop: ending the demo and its child processes.", "warn")
            self.process.kill()
        else:
            self._stopping = True
            self.log.append_line("Stopping the demo…", "warn")
            self.process.stop()
        self._update_status()

    @Slot(str, str)
    def _on_output(self, text: str, kind: str):
        self.log.append_text(text, kind)

    @Slot(object, float)
    def _on_finished(self, code: int, seconds: float):
        info = self.run_info or {}
        self._tick_timer.stop()
        exit_text, explanation = cat.describe_exit(code)
        if self._forced:
            result, state, explanation = "Force stopped", "warn", None
        elif self._stopping:
            result, state = ("Stopped", "ok") if code == 0 else (f"Stopped ({exit_text})", "warn")
        elif code == 0:
            result, state = "Finished", "ok"
        else:
            result, state = exit_text, "error"
        self.log.append_line(f"{result} after {format_duration(seconds)}", state)
        if explanation:
            self.log.append_line(explanation, state)

        if info:
            self.history.insert(0, dict(info, result=result, state=state, seconds=round(seconds, 1)))
            del self.history[MAX_HISTORY:]
            self._save_lists()
            self._fill_history()
        self.run_info = None
        self._last_result = (result, state, seconds)
        self._stopping = self._forced = False
        if self.demo is not None and info.get("demo") == self.demo.key:
            if not self.editor.is_dirty():
                self.refresh_presets()  # a new recording may be there
        self._update_status()

    def _update_status(self):
        running = self.process.is_running()
        self.run_btn.setEnabled(not running and self.preset is not None and self.preset.is_file())
        self.stop_btn.setEnabled(running)
        self.log_level_combo.setEnabled(not running)  # it only counts when a demo starts
        self.stop_btn.setText("■  Force stop" if self._stopping else "■  Stop")
        self.stop_btn.setToolTip(
            "End the demo and its child processes now. Recordings may not be closed properly."
            if self._stopping else "Stop the demo. It closes its windows and recordings (Shift+F5)")

        if running and self.run_info:
            demo = cat.demo_by_key(self.run_info["demo"])
            what = "Stopping" if self._stopping else "Running"
            text = dot("warn" if self._stopping else "ok",
                       f"{what} <b>{demo.title}</b> · {Path(self.run_info['preset']).stem} · "
                       f"{format_duration(self.process.elapsed())}")
        elif self._last_result is not None:
            result, state, seconds = self._last_result
            text = dot(state, f"{result} after {format_duration(seconds)}")
        else:
            text = dot("info", "Ready")
        self.status_label.setText(text)

    # ======================================================================== history

    def _fill_history(self):
        self.history_tree.clear()
        for i, h in enumerate(self.history):
            demo = cat.demo_by_key(h.get("demo", ""))
            started = h.get("started", "").replace("T", "  ")
            item = QTreeWidgetItem([started, demo.title if demo else h.get("demo", ""),
                                    Path(h.get("preset", "")).name, h.get("result", ""),
                                    format_duration(h.get("seconds", 0))])
            item.setData(0, PATH_ROLE, i)
            item.setToolTip(2, h.get("preset", ""))
            item.setForeground(3, QColor(STATE_COLORS.get(h.get("state", "info"), MUTED)))
            self.history_tree.addTopLevelItem(item)

    def _on_history_double_clicked(self, item: QTreeWidgetItem, _column: int):
        self._run_history(item.data(0, PATH_ROLE))

    def _run_history(self, index: int):
        h = self.history[index]
        demo = cat.demo_by_key(h.get("demo", ""))
        preset = Path(h.get("preset", ""))
        if demo is None or not preset.is_file():
            QMessageBox.information(self, "Can't run again", f"{preset} doesn't exist anymore.")
            return
        # a preset that is no longer in a list of the demo, like a removed one, is added again
        if self.process.is_running() or not self._select_listed(demo, preset):
            return
        self.dev_check.setChecked(bool(h.get("dev")) and self._has_dev)
        self.run_selected()

    def _history_menu(self, pos):
        item = self.history_tree.itemAt(pos)
        menu = self._menu()
        if item is not None:
            index = item.data(0, PATH_ROLE)
            menu.addAction("Run again", lambda: self._run_history(index)).setEnabled(
                not self.process.is_running())
            menu.addAction("Remove", lambda: self._remove_history(index))
            menu.addSeparator()
        menu.addAction("Clear history", self._clear_history).setEnabled(bool(self.history))
        menu.exec(self.history_tree.viewport().mapToGlobal(pos))

    def _remove_history(self, index: int):
        del self.history[index]
        self._save_lists()
        self._fill_history()

    def _clear_history(self):
        self.history.clear()
        self._save_lists()
        self._fill_history()

    # ======================================================================== environment

    def open_settings(self):
        dialog = SettingsDialog(self)
        if dialog.exec():
            self.local = load_settings_or_warn(self)
            self.refresh_environment()
            if not self.editor.is_dirty():
                self.refresh_presets()
        dialog.deleteLater()

    def refresh_environment(self):
        """Check Python, the firmware and PySignalFlow, and show the result in the header."""
        problems = cat.requirement_problems()
        if cat.python_version_ok() and not problems:
            self.python_chip.set_state("ok", cat.python_label(), sys.executable)
        else:
            tips = [] if cat.python_version_ok() else ["The demos are made for Python 3.12 to 3.15."]
            self.python_chip.set_state("warn", cat.python_label(), "\n".join(tips + problems))

        checks = cat.firmware_checks(self.local)
        ic = str(self.local.get("ICVersion", "")).strip().upper()
        tooltip = "\n".join(f"{app}: {text}" for app, _, text in checks)
        states = {state for _, state, _ in checks}
        if states == {"ok"}:
            self.fw_chip.set_state("ok", f"Firmware {ic}".strip(), tooltip)
        elif "warn" in states:
            self.fw_chip.set_state("warn", "Firmware not set",
                                   "Presets without BA22FirmwarePath need a firmware folder.")
        else:
            self.fw_chip.set_state("error", "Firmware missing", tooltip)

        self.sdk_chip.set_state("pending", "PySignalFlow", "Checking…")
        self._env_check_id += 1
        check_id = self._env_check_id
        settings = dict(self.local)
        run_in_thread(lambda: cat.check_pysignalflow(settings),
                      lambda result: self._on_sdk_check(check_id, result))
        self._update_preset_panel()

    def _on_sdk_check(self, check_id: int, result):
        if check_id != self._env_check_id:
            return
        ok, text = result if isinstance(result, tuple) else (False, str(result))
        usb_problems = cat.x7_connection_problems(self.local)
        if ok and usb_problems:
            self.sdk_chip.set_state("warn", "PySignalFlow", "\n".join([text] + usb_problems))
            self.banner.show_message("Live runs with the X7 over USB will not work: "
                                     + " ".join(usb_problems))
        elif ok:
            self.sdk_chip.set_state("ok", "PySignalFlow", text)
            self.banner.hide()
        else:
            self.sdk_chip.set_state("error", "PySignalFlow", text)
            self.banner.show_message(f"PySignalFlow can't be imported, so the demos can't run: "
                                     f"{text}<br>Set the SDK folder in the settings.")

    # ======================================================================== window

    def dragEnterEvent(self, event):
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.activateWindow()
            # after the drop: opening a preset can ask a question, and the program the files
            # were dragged from waits until the drop is done
            QTimer.singleShot(0, lambda: [self.open_preset_file(p) for p in paths])

    def _save_lists(self):
        self.store.setValue("added_presets", json.dumps(self.added))
        self.store.setValue("last_presets", json.dumps(self.last_presets))
        self.store.setValue("history", json.dumps(self.history))

    def _expand_output(self, on: bool):
        """Give the Output and History tabs the whole height, or show the presets again."""
        demo_area = self.right_split.widget(0)
        if on:
            self._split_sizes = self.right_split.sizes()
            demo_area.hide()
        else:
            demo_area.show()
            if self._split_sizes:
                self.right_split.setSizes(self._split_sizes)
        self.expand_btn.setText(RESTORE_TEXT if on else EXPAND_TEXT)

    def _splitters(self) -> dict[str, QSplitter]:
        """The splitters whose sizes are saved, by their key in the launcher settings."""
        return {"body_split": self.body_split, "right_split": self.right_split,
                "content_split": self.content_split}

    def _restore_state(self):
        geometry = self.store.value("geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        for key, splitter in self._splitters().items():
            state = self.store.value(key)
            if isinstance(state, QByteArray):
                splitter.restoreState(state)

    def closeEvent(self, event):
        if not self._confirm_leave_editor():
            event.ignore()
            return
        if self.process.is_running():
            answer = QMessageBox.question(self, "A demo is running",
                                          "Stop the demo and close the launcher?")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.process.stop()
            end = time.monotonic() + 8
            while self.process.is_running() and time.monotonic() < end:
                QApplication.processEvents()
                time.sleep(0.05)
            self.process.kill()

        self.expand_btn.setChecked(False)  # so the saved sizes have the presets
        self.store.setValue("geometry", self.saveGeometry())
        for key, splitter in self._splitters().items():
            self.store.setValue(key, splitter.saveState())
        self._save_lists()
        if self.configurator is not None:
            self.configurator.close()  # else the application stays open with its window
        event.accept()


class ErrorReporter(QObject):
    """Shows unexpected errors of the launcher, also from other threads, in the GUI thread:
    in the Output tab when the window exists, else in a dialog. The shortcuts and x7-demos start
    the launcher with pythonw.exe, without a console, so an error would otherwise not be seen."""

    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.window: MainWindow | None = None
        # queued when emitted from another thread, the receiver lives in the GUI thread
        self.error.connect(self._show)

    def excepthook(self, exc_type, exc, tb):
        if sys.stderr is not None:
            sys.__excepthook__(exc_type, exc, tb)
        self.error.emit("".join(traceback.format_exception(exc_type, exc, tb)))

    def thread_excepthook(self, args):
        if args.exc_type is not SystemExit:
            self.excepthook(args.exc_type, args.exc_value, args.exc_traceback)

    @Slot(str)
    def _show(self, text: str):
        if self.window is None:
            QMessageBox.critical(None, "X7 Demo Launcher", f"Unexpected error:\n\n{text}")
            return
        self.window.log.append_line("Unexpected error in the launcher:", "error")
        self.window.log.append_text(text, "err")
        self.window.bottom_tabs.setCurrentIndex(0)


def set_windows_app_id(app_id: str):
    """Without an app ID of its own, Windows shows the window in the taskbar with the icon of
    python.exe or a generic icon. With one, the taskbar uses the icon of the window."""
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except (AttributeError, OSError):
            pass


def main():
    set_windows_app_id("Novelda.X7Demos.Launcher")
    app = QApplication(sys.argv)
    app.setApplicationName("X7 Demo Launcher")
    app.setOrganizationName("Novelda")
    app.setWindowIcon(QIcon(str(ICON_FILE)))
    reporter = ErrorReporter()
    sys.excepthook = reporter.excepthook
    threading.excepthook = reporter.thread_excepthook
    apply_theme(app)
    start = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    win = MainWindow(start)
    reporter.window = win
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
