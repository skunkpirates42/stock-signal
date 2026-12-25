"""Closing the terminal window must stop everything start-live.sh started."""

import os
import pty
import select
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

PYTHON = """#!/bin/bash
case "$*" in
  *run_live.py*)
    trap 'echo stopped > "$RECORD/stopped"; exit 0' TERM
    echo $$ > "$RECORD/engine"
    while true; do sleep 0.1; done ;;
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


@pytest.mark.parametrize("sent", [signal.SIGHUP, signal.SIGTERM])
def test_engine_stops_when_the_terminal_is_gone(tmp_path, sent):
    shutil.copy(ROOT / "start-live.sh", tmp_path)
    (tmp_path / "web/node_modules").mkdir(parents=True)
    executable(tmp_path / ".venv/bin/python", PYTHON)
    executable(tmp_path / "bin/pnpm", '#!/bin/bash\n[ "$1" = build ] || exec sleep 60\n')
    executable(tmp_path / "bin/curl", "#!/bin/bash\nexit 0\n")
    executable(tmp_path / "bin/lsof", "#!/bin/bash\nexit 1\n")
    env = {**os.environ, "RECORD": str(tmp_path), "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}
    terminal, side = pty.openpty()
    launcher = subprocess.Popen(
        ["bash", str(tmp_path / "start-live.sh")],
        env=env,
        stdin=side,
        stdout=side,
        stderr=side,
        start_new_session=True,
        preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL),  # also under nohup
    )
    os.close(side)
    engine = tmp_path / "engine"
    try:
        shown = b""
        while b"Ctrl-C stops all services" not in shown:
            assert select.select([terminal], [], [], 20)[0], shown
            shown += os.read(terminal, 4096)
        assert wait_until(lambda: engine.exists() and engine.read_text().strip())
        os.close(terminal)  # every later write to the terminal fails
        launcher.send_signal(sent)
        launcher.wait(timeout=40)
        assert wait_until((tmp_path / "stopped").exists, 3)
    finally:
        launcher.kill()
        if engine.exists() and engine.read_text().strip():
            try:
                os.killpg(int(engine.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
