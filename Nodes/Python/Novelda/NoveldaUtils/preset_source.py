# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The "Source" of a demo preset: where the radar data of a run comes from. The demo adapters
(NoveldaUtils/demo_adapter.py) and the demo launcher (Demos/Launcher) read it with
preset_source, and the launcher switches it between the live sources with with_source. A
preset gets "Playback" only from a recording (misc.prep_rec_dir) or from the user. Stdlib
only, so the launcher can import it without the packages of the demos.

    "Source" : "Live"         an X7 radar module on this computer, with BA22FirmwarePath and
                              optionally HostInterface and ChipInterface
    "Source" : "Playback"     a recording, PlaybackFile
    "Source" : "ZephyrUART"   a dev board with a serial firmware of the SDK, over the virtual
                              COM port of its debug probe, with the serialBoardComs section
    "Source" : "ZephyrUSB"    the same, over the USB connector of the MCU of the board

The value is compared without case, so "live" works too.

HostInterface and ChipInterface choose how a live run talks to the X7, see interface_problems.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from copy import deepcopy

from NoveldaUtils.preset_templates import SOURCE_KEYS

SOURCE_KEY = "Source"

LIVE = "Live"
PLAYBACK = "Playback"
ZEPHYR_UART = "ZephyrUART"
ZEPHYR_USB = "ZephyrUSB"

SOURCES = (LIVE, PLAYBACK, ZEPHYR_UART, ZEPHYR_USB)
SERIAL_SOURCES = (ZEPHYR_UART, ZEPHYR_USB)

# the preset section of the serialBoardComs node of the serial flows
SERIAL_SECTION = "serialBoardComs"

# SOURCE_KEYS of NoveldaUtils/preset_templates.py has the keys of the sources the launcher can
# switch a preset to, Playback is not one of them
ALL_SOURCE_KEYS = tuple(dict.fromkeys(key for keys in SOURCE_KEYS.values() for key in keys))

# the keys that chose the source before "Source", the demos don't read them anymore
OLD_KEYS = ("IsLive", "Serial")

# the values of "Framing" in the serialBoardComs section, without case as the node compares them
FRAMINGS = ("LengthPrefix", "COBS")

# The keys of a live preset that choose how the computer talks to the X7. The demos write them into
# the ConnectionParameters section of the flow, as HostInterfaceType and CommunicationInterface. A
# preset without them gets the SignalFlow defaults, default_host_interface() and SPI. Only live
# presets have them, with_source removes them for the other sources.
HOST_INTERFACE_KEY = "HostInterface"
CHIP_INTERFACE_KEY = "ChipInterface"
INTERFACE_KEYS = (HOST_INTERFACE_KEY, CHIP_INTERFACE_KEY)
# the FTDI FT4222 USB adapter, or the SPI or I2C device and the GPIO pins of a Linux computer
FT4222 = "FT4222"
LINUX_NATIVE = "LinuxNative"
HOST_INTERFACES = (FT4222, LINUX_NATIVE)
CHIP_INTERFACES = ("SPI", "I2C")
DEFAULT_CHIP_INTERFACE = "SPI"
# SignalFlow takes the host interface from this variable when the flow doesn't set it
HOST_INTERFACE_VAR = "SIGNALFLOW_HOST_INTERFACE_TYPE"
# LinuxNative only exists in the SignalFlow SDKs for Linux
ON_LINUX = sys.platform.startswith("linux")


class PresetError(ValueError):
    """A preset the demo can't run. The message tells the user what to change."""


def _text(value) -> str:
    """A preset value without its quotes, for a check."""
    return str(value).strip().strip('"').strip()


def _is_true(value) -> bool:
    return value is True or str(value).strip().lower() == "true"


def _quoted(names) -> str:
    return ", ".join(f'"{name}"' for name in names)


def find_source(value) -> str | None:
    """The source of SOURCES that value names, without case. None for any other value."""
    text = _text(value).lower()
    return next((s for s in SOURCES if s.lower() == text), None)


def old_source(stp: dict) -> str | None:
    """The source of a preset made before "Source", from its IsLive and Serial as the demos
    read them then. None for a preset without them."""
    if _is_true(stp.get("Serial", False)):
        sec = stp.get(SERIAL_SECTION)
        framing = _text(sec.get("Framing", "")) if isinstance(sec, dict) else ""
        return ZEPHYR_UART if framing.lower() == "cobs" else ZEPHYR_USB
    if _is_true(stp.get("IsLive", False)):
        return LIVE
    if any(key in stp for key in (*OLD_KEYS, "PlaybackFile")):
        return PLAYBACK
    return None


def preset_source(stp: dict, sources: tuple[str, ...] = SOURCES) -> str:
    """The "Source" of preset stp, spelled as in SOURCES. Raises PresetError when it is missing,
    unknown or not one of sources, the sources the demo has flows for."""
    if SOURCE_KEY not in stp:
        old = old_source(stp)
        if old is None:
            raise PresetError(f'The preset has no "{SOURCE_KEY}". Add "{SOURCE_KEY}" with one of '
                              f'{_quoted(sources)}.')
        keys = " and ".join(f'"{key}"' for key in OLD_KEYS if key in stp) or '"PlaybackFile"'
        raise PresetError(f'The preset has no "{SOURCE_KEY}". It was made for an older version of '
                          f'the demos, which read {keys}. Add "{SOURCE_KEY}" : "{old}" instead.')
    source = find_source(stp[SOURCE_KEY])
    if source is None:
        raise PresetError(f'"{SOURCE_KEY}" : "{_text(stp[SOURCE_KEY])}" is not a source. Use one of '
                          f'{_quoted(sources)}.')
    if source not in sources:
        raise PresetError(f'This demo can\'t run from "{source}". Use one of {_quoted(sources)}.')
    return source


def serial_problems(stp: dict) -> list[str]:
    """What is wrong in the serialBoardComs section of a serial preset. The port is checked
    by NoveldaUtils/serial_boards.py, which can list the serial ports of the PC."""
    sec = stp.get(SERIAL_SECTION, {})
    if not isinstance(sec, dict):
        return [f'"{SERIAL_SECTION}" must be a section, for example "{SERIAL_SECTION}" : {{ "Port" : "" }}']
    problems = []
    framing = sec.get("Framing")
    if framing is not None and _text(framing).lower() not in (f.lower() for f in FRAMINGS):
        framings = " or ".join(f'"{f}"' for f in FRAMINGS)
        problems.append(f'"Framing" : "{_text(framing)}" in "{SERIAL_SECTION}" must be {framings}.')
    baud = sec.get("BaudRate")
    if baud is not None and not (_text(baud).isdigit() and int(_text(baud)) > 0):
        problems.append(f'"BaudRate" : "{_text(baud)}" in "{SERIAL_SECTION}" must be a whole number, '
                        f'for example "460800".')
    return problems


def _either(names) -> str:
    return " or ".join(f'"{name}"' for name in names)


def _find(value, names: tuple[str, ...]) -> str | None:
    """The name of names that value is, without case. None for any other value."""
    text = _text(value).lower()
    return next((name for name in names if name.lower() == text), None)


def default_host_interface(env: Mapping[str, str] | None = None) -> str:
    """The host interface of a live preset without HostInterface: HOST_INTERFACE_VAR of env
    (os.environ when None), else FT4222, as SignalFlow chooses it."""
    env = os.environ if env is None else env
    return _find(env.get(HOST_INTERFACE_VAR, ""), HOST_INTERFACES) or FT4222


def host_interface(stp: dict, env: Mapping[str, str] | None = None) -> str | None:
    """The host interface of live preset stp as spelled in HOST_INTERFACES, default_host_interface
    without HostInterface. None for an unknown value."""
    if HOST_INTERFACE_KEY not in stp:
        return default_host_interface(env)
    return _find(stp[HOST_INTERFACE_KEY], HOST_INTERFACES)


def chip_interface(stp: dict) -> str | None:
    """The chip interface of live preset stp as spelled in CHIP_INTERFACES, SPI without
    ChipInterface. None for an unknown value."""
    if CHIP_INTERFACE_KEY not in stp:
        return DEFAULT_CHIP_INTERFACE
    return _find(stp[CHIP_INTERFACE_KEY], CHIP_INTERFACES)


def interface_problems(stp: dict, env: Mapping[str, str] | None = None) -> list[str]:
    """What is wrong with the HostInterface and ChipInterface of live preset stp."""
    problems = []
    host = host_interface(stp, env)
    if host is None:
        problems.append(f'"{HOST_INTERFACE_KEY}" : "{_text(stp[HOST_INTERFACE_KEY])}" is not a host interface. '
                        f'Use {_either(HOST_INTERFACES)}.')
    elif host == LINUX_NATIVE and not ON_LINUX:
        source = f'"{HOST_INTERFACE_KEY}"' if HOST_INTERFACE_KEY in stp else HOST_INTERFACE_VAR
        problems.append(f'{source} is "{LINUX_NATIVE}", which only works on Linux. Use "{FT4222}", the USB '
                        f'adapter, on this computer.')
    if chip_interface(stp) is None:
        problems.append(f'"{CHIP_INTERFACE_KEY}" : "{_text(stp[CHIP_INTERFACE_KEY])}" is not a chip interface. '
                        f'Use {_either(CHIP_INTERFACES)}.')
    return problems


def with_source(stp: dict, source: str) -> dict:
    """A copy of preset stp that runs from source, one of SOURCE_KEYS: "Source" first, then the
    keys of source, then the rest of the preset without the keys of the other sources of
    SOURCE_KEYS and without OLD_KEYS. Values the preset already has stay. A serialBoardComs
    section only stays when the preset already ran from the same serial source, with the keys of
    SOURCE_KEYS it doesn't have added. INTERFACE_KEYS only stay for a live source."""
    if source not in SOURCE_KEYS:
        raise ValueError(f'The launcher can\'t switch a preset to "{source}".')
    current = find_source(stp.get(SOURCE_KEY, "")) or old_source(stp)
    out = {SOURCE_KEY: source}
    for key, default in SOURCE_KEYS[source].items():
        value = stp.get(key)
        if isinstance(default, dict):
            value = {**default, **value} if current == source and isinstance(value, dict) else default
        elif value is None:
            value = default
        out[key] = deepcopy(value)
    for key, value in stp.items():
        if key in out or key in ALL_SOURCE_KEYS or key in OLD_KEYS or (key in INTERFACE_KEYS and source != LIVE):
            continue
        out[key] = deepcopy(value)
    return out
