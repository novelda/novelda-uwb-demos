# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
The calculations of the X7 Configurator, without Qt. pyx7configuration turns the user settings of a
radar (FPS, duty cycle, max range, pulse period and, for RadarDirect, the Tx and Rx sequences) into the
X7 chip settings of a RadarDirect or ULPP preset, and chip settings back into user settings. This module also
reads presets and C code, and writes the text of presets and C code.

All results are plain Python values. The pyx7configuration objects only live inside the functions,
so none of them is left when Python shuts down, which nanobind would report as leaked.
"""

from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass, replace
from pathlib import Path
from string import Template

TOOL_DIR = Path(__file__).resolve().parent
DEMOS_DIR = TOOL_DIR.parent
TEMPLATES_DIR = TOOL_DIR / "templates"
# user settings in the format of the first version of this tool, offered as starting points
EXAMPLES_DIR = TOOL_DIR / "UserConfigs"

# the limits of X7TxRxConfigHelper.h in SignalFlow. A product can take fewer steps, see Product.max_steps.
ALL_TX_OFF = 0xFFFF
MAX_STEPS = 4
TX_PER_CHIP = 2
RX_PER_CHIP = 2

# the pre-made sequences to choose from for RadarDirect: (name, Tx channel sequence, Rx mask sequence)
SEQUENCE_CHOICES = (
    ("Both Txs off, single Rx0", (ALL_TX_OFF,), (1,)),
    ("Both Txs off, dual Rx0/Rx1", (ALL_TX_OFF,), (3,)),
    ("Single Tx0, single Rx0", (0,), (1,)),
    ("Single Tx1, single Rx0", (1,), (1,)),
    ("Single Tx0, dual Rx0/Rx1", (0,), (3,)),
    ("Single Tx1, dual Rx0/Rx1", (1,), (3,)),
    ("Dual alternating Tx0/Tx1, single Rx0", (0, 1), (1, 1)),
    ("Dual alternating Tx0/Tx1, dual Rx0/Rx1", (0, 1), (3, 3)),
)

# the modules with predefined parameters in pyx7configuration
MODULES = ("X7F202",)

# keys of a block in the UserConfig section, in the order of the UserSettings fields
USER_CONFIG_KEYS = ("FPS", "DutyCycle", "MaxRange", "PulsePeriod", "TxChannelSequence", "RxMaskSequence")
USER_FIELDS = ("fps", "duty_cycle", "max_range", "pulse_period", "tx", "rx")
SEQUENCE_KEYS = ("TxChannelSequence", "RxMaskSequence")

# (key in the RadarSource section, ChipSettings field), in the order of the presets
RADAR_SOURCE_KEYS = (("FPS", "fps"), ("PulsePeriod", "pulse_period"), ("MframesPerPulse", "mframes_per_pulse"),
                     ("PulsesPerIteration", "pulses_per_iteration"), ("IterationsPerFrame", "iterations_per_frame"),
                     ("TxPower", "tx_power"), ("InterleavedFrames", "interleaved_frames"),
                     ("TxChannelSequence", "tx"), ("RxMaskSequence", "rx"))
INTERLEAVED_KEY = "InterleavedFrames"


# ------------------------------------------------------------------------------ settings

@dataclass(frozen=True)
class UserSettings:
    """What the user asks for: one block of the window and of the UserConfig section."""
    fps: float
    duty_cycle: float
    max_range: float           # m
    pulse_period: int          # 0: pyx7configuration chooses it
    tx: tuple[int, ...]        # Tx channel of each step, ALL_TX_OFF for all Tx off
    rx: tuple[int, ...]        # Rx mask of each step, bit 0 is Rx 0

    def texts(self) -> tuple[str, ...]:
        """The values as text, in the order of USER_CONFIG_KEYS, for example "4.0" and "[0, 1]"."""
        return (float32_text(self.fps), float32_text(self.duty_cycle), float32_text(self.max_range),
                str(self.pulse_period), str(list(self.tx)), str(list(self.rx)))


@dataclass(frozen=True)
class ChipSettings:
    """The X7ChipConfiguration of a block: the RadarSource section of a preset."""
    fps: float
    pulse_period: int
    mframes_per_pulse: int
    pulses_per_iteration: int
    iterations_per_frame: int
    tx_power: int
    interleaved_frames: int
    tx: tuple[int, ...]
    rx: tuple[int, ...]


@dataclass(frozen=True)
class Result:
    """One block calculated by pyx7configuration."""
    asked: UserSettings
    used: UserSettings         # what X7Configuration used. FPS, duty cycle, max range and pulse period can differ.
    chip: ChipSettings
    min_range: float           # m, where the range window starts
    bin_length: float          # m
    range_bins: int
    prf: float                 # Hz, pulse repetition frequency (PRF)
    pulses: int                # N, the pulses the radar transmits in each frame
    psd: tuple[float, ...]     # estimated peak power spectral density for Tx power 1 to 4 in dBm/MHz, () if unknown
    psd_limit: float           # dBm/MHz, the regulatory limit that sets the Tx power
    details: str               # __repr__ of the configuration objects

    @property
    def channels(self) -> int:
        return channel_count(self.chip.rx)

    @property
    def pri(self) -> float:
        """Pulse repetition interval (PRI) in seconds, 1 / PRF."""
        return 1.0 / self.prf if self.prf > 0 else 0.0

    @property
    def on_time(self) -> float:
        """Seconds the radar transmits in each frame, N x PRI. The duty cycle is this time x FPS."""
        return self.pulses * self.pri


class SettingError(ValueError):
    """A value that can't be used. field is the UserSettings field it belongs to, or ""."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


# ------------------------------------------------------------------------------ products

@dataclass(frozen=True)
class Block:
    """One radar configuration of a product, one card in the window."""
    key: str                   # "" for RadarDirect, "Mode0" or "Mode1" for ULPP
    title: str
    section: str               # RadarSource section of the preset
    suffix: str                # suffix of the keys in older presets, for example "FPS_Mode0"
    start: UserSettings        # the values of a new window

    @property
    def user_config_key(self) -> str:
        """Key of the block in the UserConfig section, for example "Mode0UserConfiguration"."""
        return f"{self.key}UserConfiguration"


@dataclass(frozen=True)
class Product:
    key: str                   # "Product" in the UserConfig section
    title: str
    template: str              # file name prefix in templates/
    chip_struct: str           # C type of the chip settings in the SDK
    trx_struct: str | None     # C type of the Tx/Rx sequences in the SDK, None: the SDK has none
    blocks: tuple[Block, ...]
    ilo5x_mode: int            # 1: ILO mode, only some FPS values are valid. 0: VCO mode, no interleaving.
    preset_dir: Path           # where Open starts
    max_steps: int = MAX_STEPS # steps in the Tx and Rx sequences
    # (tx, rx) that every block of the product uses. The user can't change them, and they are not
    # in the presets, the UserConfig section or the C code. None: the user chooses them.
    sequences: tuple[tuple[int, ...], tuple[int, ...]] | None = None
    # the product can run its first block alone (single mode), see used_blocks
    single_mode: bool = False

    @property
    def ilo_mode(self) -> bool:
        return self.ilo5x_mode == 1

    def radar_source_keys(self) -> tuple[tuple[str, str], ...]:
        """RADAR_SOURCE_KEYS of the presets of the product. VCO mode presets have no InterleavedFrames,
        and the presets of a product with fixed sequences have none."""
        return tuple(k for k in RADAR_SOURCE_KEYS if (self.ilo_mode or k[0] != INTERLEAVED_KEY)
                     and (self.sequences is None or k[0] not in SEQUENCE_KEYS))

    def user_config_keys(self) -> tuple[str, ...]:
        """USER_CONFIG_KEYS of the UserConfig section of the product."""
        if self.sequences is None:
            return USER_CONFIG_KEYS
        return tuple(key for key in USER_CONFIG_KEYS if key not in SEQUENCE_KEYS)

    def with_sequences(self, user: UserSettings) -> UserSettings:
        """user with the fixed sequences of the product, if it has them."""
        if self.sequences is None:
            return user
        return replace(user, tx=self.sequences[0], rx=self.sequences[1])


PRODUCTS = {
    "RadarDirect": Product(
        "RadarDirect", "RadarDirect", "radar_direct", "radar_direct_x7_chip_config_t", "radar_direct_trx_config_t",
        (Block("", "Radar", "RadarSource", "", UserSettings(10.0, 0.03, 12.0, 0, (0, 1), (3, 3))),),
        1, DEMOS_DIR / "RadarDirect" / "X7BasebandRaw" / "Presets"),
    # ULPP always uses both Tx and both Rx, the X7 firmware has them built in
    "ULPP": Product(
        "ULPP", "ULPP", "ulpp", "ulpp_x7_chip_config_t", None,
        (Block("Mode0", "Mode 0", "RadarSource.Mode0", "_Mode0", UserSettings(4.0, 0.001, 2.0, 0, (0, 1), (3, 3))),
         Block("Mode1", "Mode 1", "RadarSource.Mode1", "_Mode1", UserSettings(4.0, 0.03, 6.0, 0, (0, 1), (3, 3)))),
        0, DEMOS_DIR / "ULPP" / "ULPP" / "Presets", max_steps=2, sequences=((0, 1), (3, 3)), single_mode=True),
}


def used_blocks(product: Product, dual: bool) -> tuple[Block, ...]:
    """The blocks the radar runs: all of them in dual mode, only the first one in single mode. A product
    without single mode always runs all its blocks."""
    return product.blocks if dual or not product.single_mode else product.blocks[:1]


# ------------------------------------------------------------------------------ text helpers

def float32_text(value: float) -> str:
    """Shortest decimal text that reads back as the same float32 value, for example "4.0"."""
    f32 = struct.unpack("f", struct.pack("f", value))[0]
    for digits in range(1, 10):
        text = f"{f32:.{digits}g}"
        if struct.unpack("f", struct.pack("f", float(text)))[0] == f32:
            break
    return repr(float(text))


def number_text(value: float, digits: int = 3) -> str:
    """A number for the eye, for example 12.33 or 0.0294."""
    if value == 0 or not math.isfinite(value):
        return f"{value:g}"
    decimals = max(0, digits - 1 - int(math.floor(math.log10(abs(value)))))
    return f"{value:.{decimals}f}".rstrip("0").rstrip(".") if decimals else f"{value:.0f}"


def u16_array_text(values, binary: bool = False) -> str:
    """[0, 1] -> "{0u16, 1u16}", the array format of the SignalFlow presets."""
    return "{" + ", ".join(f"0b{v:b}u16" if binary else f"{v}u16" for v in values) + "}"


def parse_int(text) -> int:
    """Read an integer such as "12", "0b11", "0x3", "3u16" or "3u"."""
    if isinstance(text, bool):
        raise ValueError(text)
    if isinstance(text, int):
        return text
    return int(re.sub(r"([uUiI](8|16|32|64)|[uUlL]+)$", "", str(text).strip()), 0)


def parse_int_list(text) -> tuple[int, ...]:
    """Read a list such as "[0, 1]", "0, 1" or "{0b11u16, 0b11u16}"."""
    if isinstance(text, (list, tuple)):
        return tuple(parse_int(v) for v in text)
    items = [item for item in str(text).strip().strip("[]{}").split(",") if item.strip()]
    if not items:
        raise ValueError("empty list")
    return tuple(parse_int(item) for item in items)


def parse_c_float(text) -> float:
    """Read a C float such as "4.0f"."""
    return float(str(text).strip().rstrip("fF"))


def parse_c_array(text) -> tuple[int, ...]:
    """Read a C array such as "(const uint16_t[]) { 0b11, 0b11 }"."""
    return parse_int_list(text[text.index("{"):])


def channel_count(rx: tuple[int, ...]) -> int:
    """Radar channels in a frame: one for each active Rx in each step."""
    return sum(bin(mask).count("1") for mask in rx)


def tx_rule(chips: int) -> str:
    last = TX_PER_CHIP * chips - 1
    return f"Tx channels are 0 to {last}, or {ALL_TX_OFF} for all Tx off"


def rx_rule(chips: int) -> str:
    return f"Rx masks are 0 to {2 ** (RX_PER_CHIP * chips) - 1}, bit 0 is Rx 0 and bit 1 is Rx 1"


# ------------------------------------------------------------------------------ user settings

def _parse(field: str, text, convert, what: str):
    try:
        return convert(text)
    except (TypeError, ValueError):
        raise SettingError(field, f"'{str(text).strip()}' is not {what}") from None


def _number(text) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def _u16_list(text) -> tuple[int, ...]:
    values = parse_int_list(text)
    if any(not 0 <= value <= 0xFFFF for value in values):
        raise ValueError(text)
    return values


def user_settings(texts) -> UserSettings:
    """UserSettings from texts in the order of USER_FIELDS, from the window or a UserConfig section."""
    fps, duty_cycle, max_range, pulse_period, tx, rx = texts
    settings = UserSettings(
        fps=_parse("fps", fps, _number, "a number"),
        duty_cycle=_parse("duty_cycle", duty_cycle, _number, "a number"),
        max_range=_parse("max_range", max_range, _number, "a number"),
        pulse_period=_parse("pulse_period", pulse_period or "0", parse_int, "a whole number"),
        tx=_parse("tx", tx, _u16_list, "a list of Tx channels such as [0, 1]"),
        rx=_parse("rx", rx, _u16_list, "a list of Rx masks such as [3, 3]"),
    )
    check_sequences(settings.tx, settings.rx)
    return settings


def check_sequences(tx, rx, max_steps: int = MAX_STEPS):
    """X7TxRxConfiguration doesn't check that the sequences have the same length."""
    if len(tx) > max_steps:
        raise SettingError("tx", f"At most {max_steps} steps")
    if len(tx) != len(rx):
        raise SettingError("rx", f"Needs one Rx mask for each of the {len(tx)} Tx steps")


_X7_RANGE_ERROR = re.compile(r"^(\w+): (\S+) not in range \[([^,\]]+),\s*([^\]]+)\]")
_X7_FIELDS = {"FPS": ("fps", ""), "DutyCycle": ("duty_cycle", ""), "MaxRange": ("max_range", " m"),
              "PulsePeriod": ("pulse_period", "")}


def x7_error(error: Exception, chips: int) -> SettingError:
    """The exception of pyx7configuration for a value, with the field it belongs to."""
    text = str(error)
    m = _X7_RANGE_ERROR.match(text)
    if m and m.group(1) in _X7_FIELDS:
        field, unit = _X7_FIELDS[m.group(1)]
        low, high = (number_text(float(v), 5) for v in m.group(3, 4))
        return SettingError(field, f"Must be from {low} to {high}{unit}")
    if "TxChannelActive" in text:
        return SettingError("tx", tx_rule(chips))
    if "RxMaskActive" in text:
        return SettingError("rx", rx_rule(chips))
    return SettingError("", text)


# ------------------------------------------------------------------------------ pyx7configuration

REQUIRED_API = ("get_module_parameters", "X7Module", "get_radar_direct_configuration", "get_ulpp_configuration",
                "X7Configuration", "X7UserConfiguration", "X7TxRxConfiguration", "X7ChipConfiguration")


def load_engine() -> tuple[Engine | None, str]:
    """pyx7configuration from the SDK folder in local_settings.json, else the installed package.
    Returns (engine, "") or (None, the reason it can't be used)."""
    try:
        from NoveldaUtils import local_settings
        local_settings.setup_sdk_environment()
    except (ImportError, OSError, ValueError):
        pass  # no settings or no SDK folder, an installed pyx7configuration can still work
    try:
        import pyx7configuration
    except ImportError as e:
        return None, (f"pyx7configuration can't be imported ({e}). It is in the bin folder of the SignalFlow "
                      f"SDK (lib on Linux and macOS): set the SDK folder in the settings of the demo launcher, "
                      f"or install the pyx7configuration wheel of the SDK.")
    missing = [name for name in REQUIRED_API if not hasattr(pyx7configuration, name)]
    if not missing and not hasattr(pyx7configuration.X7Configuration, "find_user_configuration_from_chip_config"):
        missing = ["X7Configuration.find_user_configuration_from_chip_config"]
    if missing:
        return None, (f"The pyx7configuration in {getattr(pyx7configuration, '__file__', '?')} is too old for "
                      f"this tool, it has no {', '.join(missing)}. Use a newer SignalFlow SDK.")
    return Engine(pyx7configuration), ""


class Engine:
    """The calculations with pyx7configuration."""

    def __init__(self, module):
        self.x7 = module
        self.location = str(Path(getattr(module, "__file__", "")).parent)

    def _module_parameters(self, module: str):
        return self.x7.get_module_parameters(getattr(self.x7.X7Module, module))

    def _radar_source(self, product: Product):
        if product.ilo_mode:
            return self.x7.get_radar_direct_configuration()
        return self.x7.get_ulpp_configuration()

    def chips(self, module: str) -> int:
        return int(self._module_parameters(module).number_of_chips)

    def _configuration(self, user: UserSettings, module: str, product: Product):
        params = self._module_parameters(module)
        x7 = self.x7
        user_config = x7.X7UserConfiguration(user.fps, user.duty_cycle, user.max_range, user.pulse_period)
        txrx = x7.X7TxRxConfiguration(list(user.tx), list(user.rx), params.number_of_chips)
        return x7.X7Configuration(user_config, txrx, params, self._radar_source(product)), txrx

    def calculate(self, user: UserSettings, module: str, product: Product) -> Result:
        """The chip settings of user. Raises SettingError for a value that can't be used."""
        user = product.with_sequences(user)
        check_sequences(user.tx, user.rx, product.max_steps)
        try:
            config, txrx = self._configuration(user, module, product)
        except Exception as e:
            raise x7_error(e, self.chips(module)) from None

        c = config.get_chip_config()
        chip = ChipSettings(float(c.fps), int(c.pulse_period), int(c.mframes_per_pulse), int(c.pulses_per_iteration),
                            int(c.iterations_per_frame), int(c.tx_power), int(c.interleaved_frames),
                            tuple(c.tx_channel_sequence), tuple(c.rx_mask_sequence))
        u = config.get_user_config()
        used = UserSettings(float(u.fps), float(u.duty_cycle), float(u.max_range), chip.pulse_period, user.tx, user.rx)
        x7 = self.x7.X7Configuration
        try:
            density = x7.calculate_power_spectral_density_per_tx_power(
                chip.pulse_period, used.fps, used.duty_cycle, config.antenna_gain())
            # µW/MHz to dBm/MHz
            psd = tuple(10 * math.log10(v) - 30 if v > 0 else -math.inf for v in density)
            psd_limit = float(x7.max_allowed_psd_per_ms())
        except (AttributeError, TypeError, ValueError):
            psd, psd_limit = (), math.nan
        # counted as in X7Configuration.cpp: all Tx off counts as one Tx channel
        tx_channels = 1 if txrx.is_all_tx_off() else int(txrx.number_of_active_tx_channels())
        pulses = tx_channels * chip.pulses_per_iteration * chip.iterations_per_frame * max(chip.interleaved_frames, 1)
        return Result(
            asked=user, used=used, chip=chip,
            min_range=float(config.min_range()), bin_length=float(config.bin_length()),
            range_bins=int(config.number_of_radar_bins()), prf=float(config.prf()), pulses=pulses, psd=psd,
            psd_limit=psd_limit, details="".join(repr(obj) for obj in (u, txrx, c)).rstrip())

    def reverse(self, chip: ChipSettings, module: str, product: Product) -> UserSettings:
        """The user settings that give these chip settings. For chip settings written by hand they can
        give other chip settings."""
        try:
            c = self.x7.X7ChipConfiguration()
            for _key, name in RADAR_SOURCE_KEYS:
                value = getattr(chip, name)
                setattr(c, {"tx": "tx_channel_sequence", "rx": "rx_mask_sequence"}.get(name, name),
                        list(value) if isinstance(value, tuple) else value)
            user, _txrx = self.x7.X7Configuration.find_user_configuration_from_chip_config(
                chip.fps, self._module_parameters(module), self._radar_source(product), c)
        except Exception as e:
            raise ValueError(f"No user settings give these chip settings: {e}") from None
        return self._tidy(UserSettings(float(user.fps), float(user.duty_cycle), float(user.max_range),
                                       int(user.pulse_period), chip.tx, chip.rx), module, product)

    def _tidy(self, user: UserSettings, module: str, product: Product) -> UserSettings:
        """user with an automatic pulse period and the shortest numbers that give the same chip settings,
        for example 2.0 m instead of 2.18857 m."""
        def chip_of(candidate):
            try:
                return self.calculate(candidate, module, product).chip
            except ValueError:
                return None

        target = chip_of(user)
        automatic = replace(user, pulse_period=0)
        if target is None:
            # the pulse period of the chip settings does not calculate, the automatic one may
            target = chip_of(automatic)
            if target is None:
                return user
            user = automatic
        elif chip_of(automatic) == target:
            user = automatic
        for name in ("max_range", "fps", "duty_cycle"):
            value = getattr(user, name)
            if value <= 0:
                continue
            for digits in range(1, 8):
                scale = 10.0 ** (math.floor(math.log10(value)) - digits + 1)
                # rounded, and rounded down, which keeps the max range in the same microframe
                candidates = (float(f"{value:.{digits}g}"), float(f"{math.floor(value / scale) * scale:.{digits}g}"))
                found = next((c for c in candidates if c > 0 and chip_of(replace(user, **{name: c})) == target), None)
                if found is not None:
                    user = replace(user, **{name: found})
                    break
        return user

    def valid_fps(self, pulse_period: int, module: str, product: Product) -> list[float]:
        """The FPS values that work with a pulse period in ILO mode. VCO mode takes any FPS."""
        config, _ = self._configuration(UserSettings(4.0, 0.001, 0.5, 0, (0,), (1,)), module, product)
        return [float(v) for v in config.find_valid_fps_list_from_pulse_period(pulse_period)]


# ------------------------------------------------------------------------------ reading

def parse_preset_text(text: str) -> dict:
    """A whole preset, or preset sections without the outer braces, as a dict."""
    text = text.lstrip("\ufeff").strip()
    try:
        preset = json.loads(text)
    except json.JSONDecodeError as whole:
        try:
            if text.startswith("{"):
                raise whole
            preset = json.loads("{" + text.rstrip(",") + "}")
        except json.JSONDecodeError as e:
            raise ValueError(f"The text is not valid JSON: {e}") from None
    if not isinstance(preset, dict):
        raise ValueError("The text is not a preset or preset sections")
    return preset


def detect_product(preset: dict) -> Product | None:
    """The product of a preset: "Product" of its UserConfig section, else its RadarSource sections."""
    user_config = preset.get("UserConfig")
    if isinstance(user_config, dict) and user_config.get("Product") in PRODUCTS:
        return PRODUCTS[user_config["Product"]]
    for product in PRODUCTS.values():
        if isinstance(preset.get(product.blocks[0].section), dict):
            return product
    return None


def read_dual_mode(preset: dict, product: Product) -> bool:
    """Whether a preset has the radar settings of all blocks of the product, see used_blocks. Always True
    for a product without single mode."""
    return not product.single_mode or all(isinstance(preset.get(block.section), dict) for block in product.blocks)


def read_chip_settings(preset: dict, product: Product, block: Block) -> ChipSettings:
    """The RadarSource section of a block. Older ULPP presets have keys with the suffix, such as "FPS_Mode0".
    A section without TxChannelSequence or RxMaskSequence, like the ones of the beamforming demos, runs
    with the sequences of the flow, which are the start values of the block. A product with fixed
    sequences always gets them."""
    name = block.section
    section = preset.get(name)
    if not isinstance(section, dict):
        raise ValueError(f"No '{name}' section found")
    if "Ilo5xMode" in section and parse_int(section["Ilo5xMode"]) != product.ilo5x_mode:
        raise ValueError(f"{name} has Ilo5xMode {section['Ilo5xMode']}, but {product.title} uses Ilo5xMode "
                         f"{product.ilo5x_mode}")

    def read(key, convert, default=None):
        if key not in section and key + block.suffix in section:
            key += block.suffix
        if key not in section and default is None:
            raise ValueError(f"{name} has no '{key}'")
        try:
            return convert(section.get(key, default))
        except (TypeError, ValueError):
            raise ValueError(f"{name} {key}: '{section[key]}' is not valid") from None

    if product.sequences:
        tx, rx = product.sequences
    else:
        tx = read("TxChannelSequence", parse_int_list, list(block.start.tx))
        rx = read("RxMaskSequence", parse_int_list, list(block.start.rx))
    return ChipSettings(
        fps=read("FPS", float), pulse_period=read("PulsePeriod", parse_int),
        mframes_per_pulse=read("MframesPerPulse", parse_int),
        pulses_per_iteration=read("PulsesPerIteration", parse_int),
        iterations_per_frame=read("IterationsPerFrame", parse_int), tx_power=read("TxPower", parse_int),
        # VCO mode does not interleave, so ULPP presets have no InterleavedFrames
        interleaved_frames=read(INTERLEAVED_KEY, parse_int, None if product.ilo_mode else "0"),
        tx=tx, rx=rx)


def read_preset_chip_settings(preset: dict, product: Product) -> list[ChipSettings]:
    """The chip settings of the blocks a preset runs, see read_dual_mode."""
    return [read_chip_settings(preset, product, block)
            for block in used_blocks(product, read_dual_mode(preset, product))]


def read_reference(preset: dict, product: Product) -> tuple[dict, dict]:
    """The chip settings of every block of a preset, by block key, None for a block without them. And
    by block key why a section that is there can't be used."""
    chips, problems = {}, {}
    for block in product.blocks:
        try:
            chips[block.key] = read_chip_settings(preset, product, block)
        except ValueError as e:
            chips[block.key] = None
            if isinstance(preset.get(block.section), dict):
                problems[block.key] = str(e)
    return chips, problems


_C_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_C_FIELD = re.compile(r"\.(\w+)\s*=\s*(\([^)]*\)\s*\{[^}]*\}|[^,]+)")
# the struct names of older SDKs, the same for every product
_C_OLD_CHIP_STRUCT, _C_OLD_TRX_STRUCT = "x7_chip_config_t", "trx_config_t"


def read_c_chip_settings(text: str, product: Product) -> list[ChipSettings]:
    """The chip settings and Tx/Rx structs of the product in C code, in the order of the blocks. A
    product with fixed sequences only needs the chip settings structs, and a product with single mode
    only needs the first block. The names of older SDKs work too."""
    kinds = {product.chip_struct: "chip", _C_OLD_CHIP_STRUCT: "chip"}
    if product.trx_struct:
        kinds |= {product.trx_struct: "trx", _C_OLD_TRX_STRUCT: "trx"}
    c_struct = re.compile(r"\b(" + "|".join(kinds) + r")\s+\w+\s*=\s*\{(.*?)\}\s*;", re.DOTALL)
    structs = {"chip": [], "trx": []}
    for struct_name, body in c_struct.findall(_C_COMMENT.sub("", text)):
        structs[kinds[struct_name]].append({key: value.strip() for key, value in _C_FIELD.findall(body)})
    count = len(product.blocks)
    if product.sequences:
        fixed = {"tx_channel_sequence": "{" + ", ".join(map(str, product.sequences[0])) + "}",
                 "rx_mask_sequence": "{" + ", ".join(map(str, product.sequences[1])) + "}"}
        structs["trx"] = [fixed] * count
    needed = 1 if product.single_mode else count
    for kind, struct_name in (("chip", product.chip_struct), ("trx", product.trx_struct)):
        if len(structs[kind]) < needed:
            needs = f"1 in single mode or {count} in dual mode" if product.single_mode else str(count)
            raise ValueError(f"Found {len(structs[kind])} {struct_name} in the text, {product.title} needs {needs}")

    def read(fields, struct_name, key, convert, default=None):
        if key not in fields and default is None:
            raise ValueError(f"{struct_name} has no .{key}")
        try:
            return convert(fields.get(key, default))
        except (TypeError, ValueError):
            raise ValueError(f"{struct_name} .{key}: '{fields[key]}' is not valid") from None

    settings = []
    for chip, trx in zip(structs["chip"][:count], structs["trx"][:count]):
        name, trx_name = product.chip_struct, product.trx_struct
        settings.append(ChipSettings(
            fps=read(chip, name, "fps", parse_c_float), pulse_period=read(chip, name, "pulse_period", parse_int),
            mframes_per_pulse=read(chip, name, "mframes_per_pulse", parse_int),
            pulses_per_iteration=read(chip, name, "pulses_per_iteration", parse_int),
            iterations_per_frame=read(chip, name, "iterations_per_frame", parse_int),
            tx_power=read(chip, name, "tx_power", parse_int),
            # a field that is not written is 0 in C
            interleaved_frames=read(chip, name, "interleaved_frames", parse_int, "0"),
            tx=read(trx, trx_name, "tx_channel_sequence", parse_c_array),
            rx=read(trx, trx_name, "rx_mask_sequence", parse_c_array)))
    return settings


def read_user_config(preset: dict, product: Product) -> tuple[str, list[UserSettings | None]] | None:
    """(module, user settings of each block) from the UserConfig section, None without it. A block that
    a product with single mode can leave out is None when the section doesn't have it."""
    user_config = preset.get("UserConfig")
    if not isinstance(user_config, dict):
        return None
    module = str(user_config.get("Module", MODULES[0]))
    if module not in MODULES:
        raise ValueError(f"Unknown Module '{module}' in UserConfig, expected {', '.join(MODULES)}")
    settings = []
    for block in product.blocks:
        section = user_config.get(block.user_config_key)
        if not isinstance(section, dict) and block not in used_blocks(product, False):
            settings.append(None)
            continue
        if not isinstance(section, dict):
            raise ValueError(f"UserConfig has no '{block.user_config_key}'")
        missing = [key for key in product.user_config_keys() if key not in section]
        if missing:
            raise ValueError(f"UserConfig {block.user_config_key} has no {', '.join(missing)}")
        # the fixed sequences of a product are not in its UserConfig section
        start = dict(zip(USER_CONFIG_KEYS, block.start.texts()))
        try:
            settings.append(product.with_sequences(
                user_settings([section.get(key, start[key]) for key in USER_CONFIG_KEYS])))
        except SettingError as e:
            raise ValueError(f"UserConfig {block.user_config_key}: {e}") from None
    return module, settings


def read_example(data: dict) -> UserSettings | None:
    """User settings in the format of UserConfigs/*.json, None for other files."""
    user, txrx = data.get("X7UserConfiguration"), data.get("X7TxRxConfiguration")
    if not isinstance(user, dict) or not isinstance(txrx, dict):
        return None
    return user_settings([user.get("FPS"), user.get("DutyCycle"), user.get("MaxRange"), user.get("PulsePeriod", "0"),
                          txrx.get("TxChannelSequence"), txrx.get("RxMaskSequence")])


def examples() -> list[tuple[str, Path]]:
    """(title, file) of the starting points in UserConfigs, for example ("2d mode 10fps", ...)."""
    found = []
    for path in sorted(EXAMPLES_DIR.glob("*.json")):
        try:
            if read_example(json.loads(path.read_text(encoding="utf-8"))) is not None:
                found.append((path.stem.replace("_", " "), path))
        except (OSError, ValueError):
            pass
    return found


def chip_changes(old: ChipSettings, new: ChipSettings, product: Product) -> list[tuple[str, str, str]]:
    """(preset key, old value, new value) of the settings that differ."""
    changes = []
    for key, name in product.radar_source_keys():
        a, b = getattr(old, name), getattr(new, name)
        same = float32_text(a) == float32_text(b) if name == "fps" else a == b
        if not same:
            changes.append((key, value_text(name, a), value_text(name, b)))
    return changes


def value_text(name: str, value) -> str:
    if name == "fps":
        return float32_text(value)
    if isinstance(value, tuple):
        return str(list(value))
    return str(value)


# ------------------------------------------------------------------------------ writing

def _template(product: Product, kind: str) -> Template:
    path = TEMPLATES_DIR / f"{product.template}_{kind}.tmpl"
    return Template(path.read_text(encoding="utf-8").rstrip("\n"))


# the templates that are filled for each block the radar runs, with the text between the blocks
BLOCK_TEMPLATES = {"radar_source.json": ",\n\n", "structs.c": "\n\n"}


def chip_template_values(block: Block, chip: ChipSettings) -> dict:
    """Template values of one block."""
    return {
        "section": block.section,
        "mode": block.key.lower(),  # "mode0", "mode1", or "" for RadarDirect
        "fps": float32_text(chip.fps),
        "pulse_period": chip.pulse_period,
        "mframes_per_pulse": chip.mframes_per_pulse,
        "pulses_per_iteration": chip.pulses_per_iteration,
        "iterations_per_frame": chip.iterations_per_frame,
        "tx_power": chip.tx_power,
        "interleaved_frames": chip.interleaved_frames,
        # presets: "{0u16, 1u16}"
        "tx_channel_sequence": u16_array_text(chip.tx),
        "rx_mask_sequence": u16_array_text(chip.rx),
        # C arrays: "0, 1" and "0b11, 0b11", as in the SDK examples
        "tx_channel_sequence_c": ", ".join(str(v) for v in chip.tx),
        "rx_mask_sequence_c": ", ".join(f"0b{v:02b}" for v in chip.rx),
        "tx_channel_sequence_length": len(chip.tx),
        "rx_mask_sequence_length": len(chip.rx),
    }


def fill_template(product: Product, kind: str, results: list[Result], **texts) -> str:
    """A template of BLOCK_TEMPLATES filled for each block of results, or another template filled with
    texts. results has one entry for each block the radar runs, see used_blocks."""
    template = _template(product, kind)
    if kind not in BLOCK_TEMPLATES:
        return template.substitute(texts)
    return BLOCK_TEMPLATES[kind].join(template.substitute(chip_template_values(block, result.chip))
                                      for block, result in zip(product.blocks, results))


def user_config_dict(module: str, product: Product, results: list[Result]) -> dict:
    """The UserConfig section of a saved preset: the values as asked, so Open fills them in again. In
    single mode it only has the first block."""
    user_config = {"Module": module, "Product": product.key}
    for block, result in zip(product.blocks, results):
        values = dict(zip(USER_CONFIG_KEYS, result.asked.texts()))
        user_config[block.user_config_key] = {key: values[key] for key in product.user_config_keys()}
    return user_config


def _section_text(name: str, value: dict) -> str:
    """A top level section of a preset, indented by 4 spaces, without the outer braces."""
    return "\n".join(json.dumps({name: value}, indent=4).splitlines()[1:-1])


def output_text(kind: str, product: Product, results: list[Result]) -> str:
    """The text of an output view: "json" (RadarSource sections), "c" (structs) or "details"."""
    if kind == "c":
        return fill_template(product, "structs.c", results)
    if kind == "details":
        parts = []
        for block, result in zip(product.blocks, results):
            parts.append(f"---- {block.title} ----\n\n{result.details}")
        return "\n\n".join(parts)
    return fill_template(product, "radar_source.json", results)


def c_file_text(module: str, product: Product, results: list[Result]) -> str:
    """A .c file with the structs and the user settings as a comment."""
    comment = "\n".join(f"// {block.user_config_key}: "
                        + ", ".join(f"{k} {t}" for k, t in zip(USER_CONFIG_KEYS, result.asked.texts())
                                    if k in product.user_config_keys())
                        for block, result in zip(product.blocks, results))
    return fill_template(product, "export.c", results, module=module, user_config_comment=comment,
                         structs=fill_template(product, "structs.c", results)) + "\n"


def _set_section(text: str | None, data: dict, expected: dict, section: str, values: dict) -> str | None:
    """Set values in a section of a preset: in expected, its dict, and in text where that is simple."""
    if not isinstance(expected.get(section), dict):
        expected[section] = {}
    expected[section].update(values)
    if text is None:
        return None
    if isinstance(data.get(section), dict):
        return _set_section_values(text, section, values)
    return _insert_at_end(text, _section_text(section, values))


# a binary number such as 0b11, but not the hex number 0x0b
_BINARY_NUMBER = re.compile(r"(?<![0-9a-zA-Z])0b[01]")


def radar_source_values(chip: ChipSettings, product: Product, old_section: dict | None, suffix: str) -> dict:
    """The RadarSource values of a preset. The keys of an older preset keep their suffix, and Rx masks
    written in binary stay binary."""
    old_section = old_section if isinstance(old_section, dict) else {}
    values = {}
    for key, name in product.radar_source_keys():
        actual = key + suffix if key not in old_section and key + suffix in old_section else key
        value = getattr(chip, name)
        if name == "fps":
            text = float32_text(value)
        elif name in ("tx", "rx"):
            text = u16_array_text(value, binary=bool(_BINARY_NUMBER.search(str(old_section.get(actual, "")))))
        else:
            text = str(value)
        values[actual] = text
    # the values are for the radar source of the product
    if "Ilo5xMode" in old_section:
        values["Ilo5xMode"] = str(product.ilo5x_mode)
    return values


def preset_text(base_text: str | None, module: str, product: Product, results: list[Result]) -> str:
    """A preset with the chip settings of results and a UserConfig section. Without base_text it is the
    example preset of templates/, else base_text with its RadarSource sections and UserConfig section
    changed. The text of the base is changed in place where that is simple, so it keeps its layout.
    base_text has line feeds as line ends, as Path.read_text gives them."""
    user_config = user_config_dict(module, product, results)
    if base_text is None:
        return fill_template(product, "preset.json", results,
                             radar_source=fill_template(product, "radar_source.json", results),
                             user_config=_section_text("UserConfig", user_config)) + "\n"

    data = parse_preset_text(base_text)
    expected = json.loads(json.dumps(data))
    text = base_text
    for block, result in zip(product.blocks, results):
        values = radar_source_values(result.chip, product, data.get(block.section), block.suffix)
        text = _set_section(text, data, expected, block.section, values)
    expected.pop("UserConfig", None)
    expected["UserConfig"] = user_config
    if text is not None:
        text = _set_user_config(text, _section_text("UserConfig", user_config))
    try:
        if text is not None and json.loads(text, object_pairs_hook=_unique_keys) == expected:
            return text if text.endswith("\n") else text + "\n"
    except ValueError:
        pass
    return json.dumps(expected, indent=4, ensure_ascii=False) + "\n"


def _unique_keys(pairs: list) -> dict:
    """For json.loads: a key that is written twice in an object is an error. Without this the
    last one counts, and a key that was added next to the old one would not be noticed."""
    keys = [key for key, _value in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("a key is written twice")
    return dict(pairs)


def _object_end(text: str, start: int) -> tuple[int, bool]:
    """(index of the "}" that closes the JSON object whose body starts at start, whether the body has
    nested objects). Braces in strings, such as "{0u16, 1u16}", don't count. (-1, False) without one."""
    depth, nested, in_string, escaped = 0, False, False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
        elif c == "{":
            depth += 1
            nested = True
        elif c == "}":
            if depth == 0:
                return i, nested
            depth -= 1
    return -1, False


def _set_section_values(text: str, section: str, values: dict) -> str | None:
    """text with the values of a section without nested objects changed or added. None when that is
    not simple."""
    m = re.search(rf'"{re.escape(section)}"\s*:\s*\{{', text)
    if m is None:
        return None
    start = m.end()
    end, nested = _object_end(text, start)
    if end < 0 or nested:
        return None
    body = text[start:end]
    for key, value in values.items():
        new = json.dumps(value)
        km = re.search(rf'"{re.escape(key)}"\s*:\s*("(?:[^"\\]|\\.)*"|[-\w.+]+)', body)
        if km:
            body = body[:km.start(1)] + new + body[km.end(1):]
            continue
        # a new key after the last one, with the indentation and the colon of the first key
        first = re.search(r'\n([ \t]*)"[^"]*"(\s*:\s*)', body)
        if first is None:
            return None
        last = body.rstrip()
        body = f'{last},\n{first.group(1)}"{key}"{first.group(2)}{new}' + body[len(last):]
    return text[:start] + body + text[end:]


def _insert_at_end(text: str, section_text: str) -> str | None:
    """text with a top level section added before its last closing brace."""
    end = text.rstrip().rfind("}")
    if end < 0:
        return None
    before = text[:end].rstrip()
    comma = "" if before.endswith("{") else ","
    return f"{before}{comma}\n\n{section_text}\n{text[end:]}"


def _set_user_config(text: str, section_text: str) -> str | None:
    m = re.search(r'[ \t]*"UserConfig"\s*:\s*\{', text)
    if m is None:
        return _insert_at_end(text, section_text)
    end, _nested = _object_end(text, m.end())
    if end < 0:
        return None
    return text[:m.start()] + section_text + text[end + 1:]
