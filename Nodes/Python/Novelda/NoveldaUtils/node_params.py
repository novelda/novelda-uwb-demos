# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Reading the parameters a Python node gets in set_parameters(context, params, sections).

A node lists its parameters once, as name -> reader, and read_params sets the fields of the
same names on its params object:

    PARAM_READERS = {"FPS": as_float, "IsLive": as_bool, "XLimVec": as_pair, "ModuleType": as_text}

    def set_parameters(self, context, params, sections):
        for section in sections:
            if section in params:
                read_params(self.params, params[section], PARAM_READERS)

A parameter value of PySignalFlow gives its numbers through np.array(value), also a single
number. A string parameter is a list of strings in value.values.
"""

from __future__ import annotations

import numpy as np


def as_float(value) -> float:
    return float(np.array(value).ravel()[0])


def as_int(value) -> int:
    return int(np.array(value).ravel()[0])


def as_bool(value) -> bool:
    return bool(np.array(value).ravel()[0])


def as_text(value) -> str:
    return str(value.values[0])


def as_array(value) -> np.ndarray:
    """All values with their own number type, for example the int indices of the detection zones."""
    return np.array(value).ravel()


def as_floats(value) -> np.ndarray:
    return np.array(value).ravel().astype(float)


def as_ints(value) -> np.ndarray:
    return np.array(value).ravel().astype(int)


def as_pair(value) -> np.ndarray | None:
    """A (min, max) pair of limits. None for anything else, the node then keeps its default."""
    try:
        values = as_floats(value)
    except (TypeError, ValueError):
        return None
    return values if values.size == 2 else None


def read_params(target, section, readers: dict, suffix: str = ""):
    """Set target.<name> from section[name + suffix] for every name in readers that the section
    has. A reader that returns None leaves the field as it is."""
    for name, reader in readers.items():
        key = name + suffix
        if key in section:
            value = reader(section[key])
            if value is not None:
                setattr(target, name, value)
