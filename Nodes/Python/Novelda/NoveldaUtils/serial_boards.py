# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The serial port of a dev board with a serial firmware of the X7 SDK. The serial firmware runs on
Zephyr on the Nordic nRF52840 DK, the NXP MIMXRT1170-EVK or a board of the customer with the
same MCU, and the serialBoardComs node of the serial flows opens the port.

When the preset names no port, choose_port shows the serial port window (serial_port_gui.py)
before the run, where the user picks the port. The window selects the port of the last run with
the same source again. With "Source" : "ZephyrUSB" the board sends over a USB serial port of its
MCU, which has the USB IDs of the firmware, so without a last run the window selects that port.
With "Source" : "ZephyrUART" the board sends over its console UART, which reaches the PC through
a debug probe or a USB serial adapter with IDs of its own, so the window only selects the port of
the last run, and it also asks for the baud rate.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from NoveldaUtils.preset_source import SERIAL_SECTION, ZEPHYR_USB

# USB IDs of the serial port of the serial firmware: the Zephyr vendor ID (the default of
# CONFIG_USB_DEVICE_VID) and CONFIG_USB_DEVICE_PID in CAPI/sdk/Platform/zephyr/host_link_usb.conf
# of the SignalFlow repo. A firmware built for a product can have other IDs.
BOARD_VID = 0x2FE3
BOARD_PID = 0x0110

# USB IDs of the debug probes of the two dev boards, only to name them in the serial port window:
# the J-Link of the nRF52840 DK (its product ID changes with the J-Link settings) and the DAPLink
# of the MIMXRT1170-EVK
SEGGER_VID = 0x1366
DAPLINK_ID = (0x0D28, 0x0204)

# the serial port window and its "Result"
PORT_WINDOW_SCRIPT = Path(__file__).resolve().parent / "serial_port_gui.py"
PORT_RUN = "Run"
PORT_CANCEL = "Cancel"

# The window saves the choice of each run in the settings file of the demo windows, in this group
# with one subgroup per source
SETTINGS_APP = "X7Plotters"
SETTINGS_GROUP = "serial_port"


class PortChoiceCancelled(Exception):
    """The user cancelled the run in the serial port window."""


@dataclass(frozen=True)
class SavedChoice:
    """The port of the last run with a source, its USB ID and the baud rate, "" when not saved."""
    port: str = ""
    usb_id: str = ""
    baud_rate: str = ""


@dataclass(frozen=True)
class SerialPort:
    name: str           # what serialBoardComs opens, e.g. COM5 or /dev/ttyACM0
    description: str
    vid: int | None
    pid: int | None

    @property
    def is_board(self) -> bool:
        return (self.vid, self.pid) == (BOARD_VID, BOARD_PID)

    @property
    def usb_id(self) -> str:
        return f"{self.vid:04X}:{self.pid:04X}" if self.vid is not None and self.pid is not None else ""

    @property
    def probe(self) -> str:
        """The debug probe of a dev board that this port belongs to, "" for other ports."""
        if self.vid == SEGGER_VID:
            return "SEGGER J-Link"
        if (self.vid, self.pid) == DAPLINK_ID:
            return "Arm DAPLink"
        return ""


def serial_ports() -> list[SerialPort]:
    """The serial ports of this PC."""
    # imported here, so the modules that only read presets don't load Qt
    from PySide6.QtSerialPort import QSerialPortInfo

    ports = []
    for info in QSerialPortInfo.availablePorts():
        name = info.portName() if sys.platform == "win32" else info.systemLocation()
        # macOS lists every port twice, and opening the /dev/tty.* one waits for a carrier
        if sys.platform == "darwin" and name.startswith("/dev/tty."):
            continue
        ports.append(SerialPort(name, info.description(),
                                info.vendorIdentifier() if info.hasVendorIdentifier() else None,
                                info.productIdentifier() if info.hasProductIdentifier() else None))
    return ports


def board_ports(ports: list[SerialPort]) -> list[str]:
    """The names of the ports with the USB IDs of the serial firmware."""
    return [p.name for p in ports if p.is_board]


def _settings():
    from PySide6.QtCore import QSettings
    return QSettings(QSettings.IniFormat, QSettings.UserScope, "Novelda", SETTINGS_APP)


def saved_choice(source: str) -> SavedChoice:
    """The choice of the last run with this source in the serial port window."""
    settings = _settings()
    return SavedChoice(*(str(settings.value(f"{SETTINGS_GROUP}/{source}/{key}", "") or "")
                         for key in ("port", "usb_id", "baud_rate")))


def save_choice(source: str, port: SerialPort, baud_rate: str = ""):
    """Save the choice of a run, the baud rate only when there is one."""
    settings = _settings()
    values = {"port": port.name, "usb_id": port.usb_id}
    if baud_rate:
        values["baud_rate"] = baud_rate
    for key, value in values.items():
        settings.setValue(f"{SETTINGS_GROUP}/{source}/{key}", value)
    settings.sync()


def last_port(ports: list[SerialPort], saved: SavedChoice) -> str | None:
    """The port of the last run: the port with the saved name and USB ID, else the only port with
    the saved USB ID, whose name changed because the board is in another USB socket."""
    if not saved.port:
        return None
    if any(p.name == saved.port and p.usb_id == saved.usb_id for p in ports):
        return saved.port
    same_id = [p.name for p in ports if saved.usb_id and p.usb_id == saved.usb_id]
    return same_id[0] if len(same_id) == 1 else None


def preselected_port(source: str, ports: list[SerialPort], saved: SavedChoice) -> str | None:
    """The port the serial port window selects: the port of the last run, else for ZephyrUSB the
    only port with the USB IDs of the serial firmware. ZephyrUART never selects a port by its USB
    IDs alone, they are the IDs of the probe or adapter."""
    last = last_port(ports, saved)
    if last is not None:
        return last
    boards = board_ports(ports)
    return boards[0] if source == ZEPHYR_USB and len(boards) == 1 else None


def same_port(a: str, b: str) -> bool:
    """Two names of the same port. Windows also takes com5 and \\\\.\\COM5 for COM5."""
    if sys.platform == "win32":
        a, b = (n.upper().removeprefix("\\\\.\\") for n in (a, b))
    return a == b


def _section_text(stp: dict, key: str) -> str:
    sec = stp.get(SERIAL_SECTION)
    value = sec.get(key, "") if isinstance(sec, dict) else ""
    return str(value).strip().strip('"').strip()


def preset_port(stp: dict) -> str:
    """The "Port" in the serialBoardComs section of a preset, "" when it isn't set."""
    return _section_text(stp, "Port")


def preset_baud_rate(stp: dict) -> str:
    """The "BaudRate" in the serialBoardComs section of a preset, "" when it isn't set."""
    return _section_text(stp, "BaudRate")


def choose_port(source: str, baud_rate: str = "", preset_name: str = "") -> tuple[str, str]:
    """
    Show the serial port window for a preset with this source and wait until it is closed.
    Returns the chosen port and baud rate. Raises PortChoiceCancelled when the user cancels the
    run, and RuntimeError when the window ends without a result.
    """
    cmd = [sys.executable, str(PORT_WINDOW_SCRIPT), "--source", source, "--preset", preset_name]
    if baud_rate:
        cmd += ["--baud-rate", baud_rate]

    print("Waiting for the serial port window", flush=True)
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")

    # the result is the last stdout line, other lines are shown as they are
    lines = proc.stdout.strip().splitlines()
    for line in lines[:-1]:
        print(line)
    try:
        result = json.loads(lines[-1])
    except (IndexError, ValueError):
        raise RuntimeError(f"The serial port window ended with exit code {proc.returncode} and "
                           f"no result, see the output above.") from None
    if result.get("Result") != PORT_RUN:
        raise PortChoiceCancelled("Run cancelled in the serial port window")
    return result["Port"], result.get("BaudRate", baud_rate)
