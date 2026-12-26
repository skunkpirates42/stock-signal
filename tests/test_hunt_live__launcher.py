"""Closing the terminal window or Ctrl-C must stop everything start-live.sh started."""

import fcntl
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import termios
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

PYTHON = """#!/bin/bash
case "$*" in
  *run_live.py*)
    trap '$ENGINE_STOP; echo stopped > "$RECORD/stopped"; exit 0' TERM
    echo $$ > "$RECORD/engine"
    while [ ! -e "$RECORD/end" ]; do sleep 0.1; done ;;
  *run_dashboard.py*) exec sleep 60 ;;
  *) echo 5059 ;;
esac
"""


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def wait_until(condition, seconds=15):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.05)
    return condition()


class Launcher:
    """start-live.sh with invented services, in the foreground of its own terminal."""

    def __init__(self, tmp_path, curl="exit 0", engine_stop=":"):
        shutil.copy(ROOT / "start-live.sh", tmp_path)
        (tmp_path / "web/node_modules").mkdir(parents=True)
        executable(tmp_path / ".venv/bin/python", PYTHON)
        executable(tmp_path / "bin/pnpm", '#!/bin/bash\n[ "$1" = build ] || exec sleep 60\n')
        executable(tmp_path / "bin/curl", f"#!/bin/bash\n{curl}\n")
        executable(tmp_path / "bin/lsof", "#!/bin/bash\nexit 1\n")
        self.engine, self.stopped = tmp_path / "engine", tmp_path / "stopped"
        self.terminal, side = pty.openpty()

        def take_terminal():
            # nohup and `&` in a script start the tests with these ignored; bash keeps that.
            for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                signal.signal(number, signal.SIG_DFL)
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self.process = subprocess.Popen(
            ["bash", str(tmp_path / "start-live.sh")],
            env={
                **os.environ,
                "RECORD": str(tmp_path),
                "ENGINE_STOP": engine_stop,
                "PATH": f"{tmp_path}/bin:{os.environ['PATH']}",
            },
            stdin=side,
            stdout=side,
            stderr=side,
            start_new_session=True,
            preexec_fn=take_terminal,
        )
        os.close(side)
        self.shown = b""

    def read(self, seconds):
        """Append what the terminal shows; False after a silence or at its end."""
        if not select.select([self.terminal], [], [], seconds)[0]:
            return False
        try:
            chunk = os.read(self.terminal, 4096)
        except OSError:  # Linux: nobody has the terminal open any more
            return False
        self.shown += chunk
        return bool(chunk)

    def wait_for_output(self, text):
        while text not in self.shown:
            assert self.read(20), self.shown

    def wait_for_exit(self, seconds=45):
        """Keep reading: on macOS a process may not exit before its output is read."""

        def ended():
            self.read(0)
            return self.process.poll() is not None

        assert wait_until(ended, seconds), self.shown

    def close_terminal(self):
        if self.terminal is not None:
            os.close(self.terminal)
            self.terminal = None

    def wait_for_engine(self):
        assert wait_until(lambda: self.engine.exists() and self.engine.read_text().strip())

    def groups(self):
        """The process group of each service, from the lines that announce them."""
        return [int(n) for n in re.findall(rb"\(pid (\d+)\)", self.shown)]

    def alive(self):
        found = []
        for group in self.groups():
            try:
                os.killpg(group, 0)
                found.append(group)
            except (ProcessLookupError, PermissionError):  # macOS: only a zombie is left
                pass
        return found

    def cleanup(self):
        self.close_terminal()
        self.process.kill()
        self.process.wait(timeout=20)
        for group in self.alive():
            try:
                os.killpg(group, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


@pytest.fixture
def launch(tmp_path):
    launched = []

    def start(**options):
        launched.append(Launcher(tmp_path, **options))
        return launched[-1]

    yield start
    for launcher in launched:
        launcher.cleanup()


@pytest.mark.parametrize("sent", [signal.SIGHUP, signal.SIGTERM])
def test_engine_stops_when_the_terminal_is_gone(launch, sent):
    launcher = launch()
    launcher.wait_for_output(b"Ctrl-C stops all services")
    launcher.wait_for_engine()
    launcher.close_terminal()  # every later write to the terminal fails
    launcher.process.send_signal(sent)
    launcher.process.wait(timeout=40)
    assert wait_until(launcher.stopped.exists, 3)


@pytest.mark.parametrize("curl", ["exit 1", "sleep 2; exit 1"])  # interrupts sleep, or curl
def test_ctrl_c_while_the_services_start_stops_them(launch, curl):
    launcher = launch(curl=curl)
    launcher.wait_for_output(b"Started web")
    launcher.wait_for_output(b"web.log")
    launcher.wait_for_engine()
    time.sleep(0.5)  # into the wait for the API
    os.write(launcher.terminal, b"\x03")
    launcher.wait_for_exit()
    assert wait_until(launcher.stopped.exists, 3)
    assert wait_until(lambda: not launcher.alive(), 3)


def test_second_ctrl_c_does_not_cut_off_the_engine_shutdown(launch):
    launcher = launch(engine_stop="sleep 3")
    launcher.wait_for_output(b"Ctrl-C stops all services")
    launcher.wait_for_engine()
    os.write(launcher.terminal, b"\x03")
    launcher.wait_for_output(b"Stopping services")
    time.sleep(1.5)
    os.write(launcher.terminal, b"\x03")
    launcher.wait_for_exit()
    assert launcher.stopped.exists()
    assert launcher.alive() == []


@pytest.mark.parametrize(
    "curl,shown", [("exit 1", b"Started web"), ("exit 0", b"Ctrl-C stops all services")]
)  # while the launcher waits for the API, and after everything is ready
def test_engine_that_ends_takes_the_dashboard_down_with_it(launch, tmp_path, curl, shown):
    # A dashboard that stays up would show the last signals and positions of a dead engine.
    launcher = launch(curl=curl)
    launcher.wait_for_output(shown)
    launcher.wait_for_engine()
    (tmp_path / "end").touch()
    launcher.wait_for_output(b"engine exited. Check ")
    launcher.wait_for_exit()
    assert launcher.process.returncode == 1
    assert launcher.alive() == []
