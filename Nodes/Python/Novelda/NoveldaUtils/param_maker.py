# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

import numpy as np
import math
import re

from NoveldaUtils.fnv1a_py import fnv1a_py

# the parts of a .par value between braces, commas and whitespace, the numbers of an array
_PAR_TOKEN_RE = re.compile(r'[^{},\s]+')

# a number of the .par grammar (SignalFlow Core/Parameter/Parser.hpp): decimal, 0x hex or
# 0b binary, with its optional type suffix; a float has a dot (or exponent) or the d suffix
_PAR_NUMBER_RE = re.compile(
    r'([+-]?)(0x[0-9a-fA-F]+|0b[01]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(u8|u16|u32|s16|s32|d)?'
)


def _parse_par_number(token: str) -> tuple[int | float, bool, str, str]:
    """(value, is it a float, "0x" / "0b" / "", type suffix or "") of one .par number.
    Raises ValueError if token isn't a number."""
    num = _PAR_NUMBER_RE.fullmatch(token)
    if num is None:
        raise ValueError(f"'{token}' is not a number")

    sign, body, suffix = num.groups()
    prefix = body[:2] if body[:2] in ("0x", "0b") else ""

    if prefix:
        is_float = False
        val = int(body[2:], 16 if prefix == "0x" else 2)
    else:
        is_float = suffix == "d" or any(c in body for c in ".eE")
        val = float(body) if is_float else int(body)

    return (-val if sign == "-" else val), is_float, prefix, suffix or ""


def par_number(value: str) -> int | float:
    """The number of a .par value that is one number, like "486", "486u16" or "4.0".
    Raises ValueError for anything else."""
    return _parse_par_number(value.strip())[0]


def _limit_par_value(value: str, min_val=None, max_val=None) -> tuple[str, bool]:
    """
    value with every number in it limited to [min_val, max_val], None skips that side.
    Numbers keep their notation and suffix, the ones in range keep their exact text.
    Returns (new value, was anything out of range). Raises ValueError if value isn't
    only numbers (a string, bool, ...).
    """

    out_of_range = False

    def limit_token(token_match: re.Match) -> str:
        nonlocal out_of_range

        token = token_match.group()
        val, is_float, prefix, suffix = _parse_par_number(token)

        # an int that is limited stays an int, rounded to the inside of the range
        if max_val is not None and val > max_val:
            new_val = float(max_val) if is_float else math.floor(max_val)
        elif min_val is not None and val < min_val:
            new_val = float(min_val) if is_float else math.ceil(min_val)
        else:
            return token

        out_of_range = True

        if is_float:
            # always with a dot, the parser doesn't take a float without one
            text = np.format_float_positional(new_val, trim="0")
        elif prefix and new_val >= 0:
            text = f"{prefix}{new_val:{'x' if prefix == '0x' else 'b'}}"
        else:
            text = str(new_val)

        return text + (suffix or "")

    return _PAR_TOKEN_RE.sub(limit_token, value), out_of_range


def par_string(value: str) -> str:
    """
    value as a .par string, in double quotes: COM5 becomes "COM5". A value that already has the
    quotes, a hashed string ("LowPower"_ID32) and an array ({...}) stay as they are. Without
    quotes the .par parser only takes a plain name as a string, not /dev/ttyACM0 or a path.
    Raises ValueError for a value with a double quote inside, which a .par string can't have.
    """
    text = value.strip()
    if "_ID32" in text or text.startswith("{") or (len(text) >= 2 and text[0] == text[-1] == '"'):
        return text
    if '"' in text:
        raise ValueError(f"a string can't have a double quote in it: {value}")
    return f'"{text}"'


def _out_of_range_text(min_val, max_val) -> str:
    """the 'is out of ...' part of the message, names only the limits that are set"""
    if min_val is None:
        return f"is greater than max of {max_val}"
    if max_val is None:
        return f"is less than min of {min_val}"
    return f"is out of range [{min_val}, {max_val}]"


class ParamMaker:

    class Section:
        def __init__(self, name: str, precision: int) -> None:
            self.params = {}
            self.precision = precision

        def get_single_float_val_string(self, val: float) -> str:
            return f"{val:.{self.precision}f}"
        
        def get_single_int_val_string(self, val: int) -> str:
            return str(val)
        
        def get_single_bool_val_string(self, val: bool) -> str:
            return "true" if val else "false"
        
        def get_single_array_val_string(self, npArray: np.ndarray) -> str:
            out_str = "{"
            str_func = None
            if np.issubdtype(npArray.dtype, np.integer):
                str_func = self.get_single_int_val_string
            elif np.issubdtype(npArray.dtype, np.floating):
                str_func = self.get_single_float_val_string
            elif np.issubdtype(npArray.dtype, np.bool_):
                str_func = self.get_single_bool_val_string
            
            for i in range(len(npArray)):
                out_str += str_func(npArray[i])
                if i != len(npArray) - 1:
                    out_str += ", "
            
            out_str += "}"
            return out_str

        def handle_array(self, npArray: np.ndarray):
            str_out = ""

            if npArray.ndim == 1:
                return self.get_single_array_val_string(npArray)
            
            if npArray.ndim > 2:
                raise ValueError("ParamMaker: Arrays with more than 2 dimensions are not supported")

            for i in range(npArray.shape[0]):
                str_out += self.get_single_array_val_string(npArray[i])
                if i != npArray.shape[0] - 1:
                    str_out += ", \n"
            
            return str_out
        
        def __setitem__(self, key, value: str):

            if isinstance(value, np.ndarray): # use only for the things that work: int, float
                self.params[key] = self.handle_array(value)
                return

            if not isinstance(key, str):
                raise ValueError("ParamMaker: Key must be a string")
            
            if not isinstance(value, str):
                raise ValueError("ParamMaker: Value must be a string or numpy array")

            # replace every "..."_ID32 token with its FNV-1a hash, so both a
            # bare value ("\"LowPower\"_ID32") and array entries
            # ("{\"A\"_ID32, \"B\"_ID32}") are handled.
            # Emitted as hex: the .par grammar parses decimal u32 with a signed
            # int parser, so any hash >= 2**31 fails to parse. The 0x form goes
            # through the unsigned hex parser instead.
            if "_ID32" in value:
                value = re.sub(r'"([^"]*)"_ID32',
                               lambda m: f"0x{fnv1a_py(m.group(1)):08x}u32", value)

            self.params[key] = value

        def __getitem__(self, key):
            return self.params[key]

    def __init__(self, precision=5) -> None:
        self.sections: dict[str, ParamMaker.Section] = {}
        self.precision = precision

    def __getitem__(self, key):
        if not isinstance(key, str):
            raise ValueError("ParamMaker: Key must be a string")

        if key not in self.sections:
            self.sections[key] = ParamMaker.Section(key, self.precision)
        return self.sections[key]

    # -- value checks: they only see what was set on this ParamMaker, a param left at its
    #    .par default isn't checked. min_val / max_val None skips that side; for an array
    #    every number is checked on its own. A value that isn't numbers raises ValueError.

    def check_fix_param(self, section: str, name: str, min_val=None, max_val=None) -> bool:
        """
        Limits [section] name to [min_val, max_val]. Returns True if the value was changed,
        False if it was in range or isn't set.
        """
        return self._check_param(section, name, min_val, max_val, fix=True)

    def check_fix_param_all_sections(self, name: str, min_val=None, max_val=None) -> list[str]:
        """check_fix_param for name in every section, returns the sections where it was changed"""
        return [sec for sec in self.sections if self.check_fix_param(sec, name, min_val, max_val)]

    def numbers(self, name: str) -> dict[str, int | float]:
        """{section: value} of name in every section that sets it. Raises ValueError for a value
        that isn't one number, see par_number."""
        numbers = {}
        for section, sec in self.sections.items():
            if name in sec.params:
                try:
                    numbers[section] = par_number(sec.params[name])
                except ValueError as e:
                    raise ValueError(f"ParamMaker: [{section}] {name}={sec.params[name]}: {e}") from None
        return numbers

    def check_param(self, section: str, name: str, min_val=None, max_val=None):
        """Raises ValueError if [section] name is out of [min_val, max_val], nothing if it isn't set"""
        self._check_param(section, name, min_val, max_val, fix=False)

    def check_param_all_sections(self, name: str, min_val=None, max_val=None):
        """check_param for name in every section"""
        for sec in self.sections:
            self.check_param(sec, name, min_val, max_val)

    def _check_param(self, section: str, name: str, min_val, max_val, fix: bool) -> bool:

        if min_val is not None and max_val is not None and min_val > max_val:
            raise ValueError(f"ParamMaker: [{section}] {name}: min {min_val} is greater than max {max_val}")

        # not self[section], that would add the section
        sec = self.sections.get(section)
        if sec is None or name not in sec.params:
            return False

        value = sec.params[name]

        try:
            new_value, out_of_range = _limit_par_value(value, min_val, max_val)
        except ValueError as e:
            raise ValueError(f"ParamMaker: [{section}] {name}={value}: {e}") from None

        if not out_of_range:
            return False

        reason = _out_of_range_text(min_val, max_val)

        if not fix:
            raise ValueError(f"ParamMaker: [{section}] {name}={value} {reason}")

        print(f"ParamMaker: [{section}] {name}={value} {reason}, setting to {new_value}")
        sec[name] = new_value
        return True

    def get_as_string(self):
        ret = ""
        for key, sec in self.sections.items():
            ret += f"[{key}]\n"
            for k, v in sec.params.items():
                ret += f"{k}={v};\n"
        return ret
    
    def get_as_list_of_strings(self, max_length=900) -> list[str]:
        """The parameters as strings of less than max_length characters each, for one
        flow.set_parameters call per string. A section that is split over two strings has its
        [name] line in both. Raises ValueError for a parameter that is too long for a string."""
        strings = []
        current = ""
        for name, sec in self.sections.items():
            header = f"[{name}]\n"
            # the [name] line and the parameters of this section that go into current
            section_text = header
            for key, value in sec.params.items():
                param = f"{key}={value};\n"
                while len(current) + len(section_text) + len(param) >= max_length:
                    # no room for the parameter: this string is done, the parameter starts the next one
                    if section_text != header:
                        current += section_text
                    if not current:
                        raise ValueError("ParamMaker: Could not generate string with this max_length")
                    strings.append(current)
                    current = ""
                    section_text = header
                section_text += param
            if section_text != header:
                current += section_text
        if current:
            strings.append(current)
        return strings


# # example usage:
# test_arr = np.linspace(0, 1e7, 100)
# test_arr = test_arr.reshape((5, 20))

# pm = ParamMaker(precision=5)
# pm["Section1"]["param1"] = test_arr

# as_string = pm.get_as_string()
