# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Runs an X7 demo with a preset or a recording from the command line, without naming the run
script of the demo:

    x7-run path/to/preset.json
    x7-run path/to/recording_folder

On Windows, use python -m x7_run instead of x7-run, because Smart App Control blocks the
x7-run.exe that pip makes. The demo is found like in the launcher: by the "Demo" key of the
preset, or by the demo folder the preset is in. --demo gives the demo of a preset that has
neither. Without the installed package, run this file with Python instead of x7-run.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOVELDA_PY_DIR = HERE.parents[1] / "Nodes" / "Python" / "Novelda"
# NoveldaUtils comes from Nodes/Python/Novelda, as long as the repo is not installed as a package
if str(NOVELDA_PY_DIR) not in sys.path:
    sys.path.insert(1, str(NOVELDA_PY_DIR))

from NoveldaUtils import local_settings

import launcher_catalog as cat


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="x7-run", description="Run an X7 demo with a preset or a recording.")
    parser.add_argument("preset", type=Path, help="preset (.json) or recording folder")
    parser.add_argument("--demo", choices=[d.key for d in cat.DEMOS], metavar="DEMO",
                        help="the demo, for a preset that doesn't say which demo it is for: "
                             + ", ".join(d.key for d in cat.DEMOS))
    # only listed in a development copy, the demos repo has no _dev scripts
    has_dev = any(d.has_dev_script() for d in cat.DEMOS)
    parser.add_argument("--dev", action="store_true",
                        help="run the _dev script, which builds the flow from MainFlows and Augment"
                        if has_dev else argparse.SUPPRESS)
    args = parser.parse_args(argv)

    preset = args.preset.resolve()
    if preset.is_dir():
        folder, preset = preset, cat.folder_preset(preset)
        if preset is None:
            parser.error(f"{folder} has no preset (.json) file")
    if not preset.is_file():
        parser.error(f"{preset} not found")
    data, err = cat.read_preset(preset)
    if data is None:
        parser.error(f"can't read {preset}: {err}")

    demo = cat.demo_by_key(args.demo) if args.demo else cat.demo_for_preset(preset, data)
    if demo is None:
        parser.error(f"{preset.name} doesn't say which demo it is for, give the demo with --demo")
    if args.dev and not demo.has_dev_script():
        parser.error(f"{demo.title} has no _dev script")

    script = demo.script_path(args.dev)
    print(f"{demo.title}: {script.name} {preset}", flush=True)
    # with the SDK of local_settings.json and Nodes/Python/Novelda on the Python path, so it
    # also runs without the installed package
    env = cat.demo_environment(local_settings.load_local_settings())
    proc = subprocess.Popen([sys.executable, str(script), str(preset)], cwd=demo.folder, env=env)
    while True:
        try:
            code = proc.wait()
            break
        except KeyboardInterrupt:
            # Ctrl+C reaches the demo too, which stops its flow and ends
            continue
    result, explanation = cat.describe_exit(code)
    if explanation:
        print(f"{result}: {explanation}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
