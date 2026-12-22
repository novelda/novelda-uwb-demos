# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""
Runs one demo script in a child process and passes its output to the launcher.

stop() closes the stdin of the child. The demo runner checks its stdin when it was started
with NOVELDA_STOP_ON_STDIN_EOF=1 (NoveldaUtils/generic_preset_runner.py) and then cancels the flow,
so the nodes tear down and recordings are closed properly. kill() ends the demo and all its
child processes at once, for a demo that doesn't react to stop().
"""

from __future__ import annotations

import codecs
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from launcher_catalog import NO_WINDOW

# After the demo has ended, its last output is read for at most this long. A child process of the
# demo that is still alive, like a plotter window that stays open, keeps the pipes open.
LAST_OUTPUT_S = 0.5


def python_for_demos() -> str:
    """The Python of the launcher, but python.exe instead of pythonw.exe (the shortcuts and
    x7-demos run the launcher with pythonw.exe), so the demo has the normal console streams."""
    exe = Path(sys.executable)
    if exe.stem.lower() == "pythonw":
        console = exe.with_name("python" + exe.suffix)
        if console.is_file():
            return str(console)
    return str(exe)


class DemoProcess(QObject):
    output = Signal(str, str)         # text, "out" or "err"
    # object, not int: the exit code of a crash on Windows is an unsigned 32-bit number
    finished = Signal(object, float)  # exit code, run time in seconds
    # sent by the thread that waits for the demo, _on_exited then runs in the GUI thread
    _exited = Signal(object, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None
        self._start_time = 0.0
        self._exited.connect(self._on_exited)

    def is_running(self) -> bool:
        """True from start until finished is sent, so a new run can't start before the last one
        is reported."""
        return self._proc is not None

    def elapsed(self) -> float:
        return time.monotonic() - self._start_time

    def start(self, script: Path, preset: Path, cwd: Path, env: dict):
        # NOVELDA_REWRITE_LINE: LogView shows a "\r" like a terminal, so the demo can print a
        # countdown on one line (NoveldaUtils/misc.py, can_rewrite_line)
        env = dict(env, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8",
                   NOVELDA_STOP_ON_STDIN_EOF="1", NOVELDA_REWRITE_LINE="1")
        # no console window on Windows, and its own session on Linux and macOS, so a
        # Ctrl+C in the terminal of the launcher doesn't reach the demo
        self._proc = subprocess.Popen(
            [python_for_demos(), "-u", str(script), str(preset)], cwd=str(cwd), env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=NO_WINDOW, start_new_session=os.name != "nt")
        self._start_time = time.monotonic()

        readers = [threading.Thread(target=self._read, args=(self._proc.stdout, "out"), daemon=True),
                   threading.Thread(target=self._read, args=(self._proc.stderr, "err"), daemon=True)]
        for r in readers:
            r.start()
        threading.Thread(target=self._wait, args=(self._proc, readers, self._start_time), daemon=True).start()

    def stop(self):
        """Ask the demo to stop: it cancels its flow at the next frame."""
        if self._proc is not None and self._proc.stdin is not None:
            try:
                self._proc.stdin.close()
            except OSError:
                pass

    def kill(self):
        """End the demo and its child processes (plotter, camera recording) right away."""
        proc = self._proc
        if proc is None:
            return
        try:
            import psutil
            parent = psutil.Process(proc.pid)
            for p in parent.children(recursive=True) + [parent]:
                try:
                    p.kill()
                except psutil.NoSuchProcess:
                    pass
        except Exception:
            # no psutil, or the process just ended
            proc.kill()

    def _read(self, stream, kind: str):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            chunk = stream.read1(65536)
            if not chunk:
                break
            text = decoder.decode(chunk)
            if text:
                self.output.emit(text, kind)
        text = decoder.decode(b"", final=True)
        if text:
            self.output.emit(text, kind)

    def _wait(self, proc: subprocess.Popen, readers: list[threading.Thread], start_time: float):
        code = proc.wait()
        seconds = time.monotonic() - start_time
        end = time.monotonic() + LAST_OUTPUT_S
        for r in readers:
            r.join(timeout=max(0.0, end - time.monotonic()))
        self._exited.emit(code, seconds)

    @Slot(object, float)
    def _on_exited(self, code, seconds: float):
        self._proc = None
        self.finished.emit(code, seconds)
