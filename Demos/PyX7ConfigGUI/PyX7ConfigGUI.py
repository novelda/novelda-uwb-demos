# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Starts the X7 Configurator, which calculates the X7 chip settings of a RadarDirect or ULPP
preset with pyx7configuration. The demo launcher opens the same window with its X7 Configurator
button.

    python Demos/PyX7ConfigGUI/PyX7ConfigGUI.py [preset.json]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from x7config_window import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
