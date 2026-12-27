"""The engine starts whenever it can trade, also when a request it only prints has failed."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ENGINE = """
import run_live

import requests

def lost(self, method, url, **options):
    if {failure!r} == "reset":
        raise requests.ConnectionError("connection reset")
    answer = requests.Response()
    answer.status_code = 503  # the SDK raises its own error for this one
    return answer

requests.Session.request = lost
run_live.configure_logging = lambda name: None
run_live.LiveTrader.seed = lambda self: None

class Stream:
    def __init__(self, symbols, on_minute_bar): pass
    def run(self):
        print("streaming", flush=True)
        raise KeyboardInterrupt

run_live.BarStream = Stream
run_live.main()
"""


@pytest.mark.parametrize("failure", ["reset", "server error"])
def test_lost_market_clock_request_does_not_end_the_start(tmp_path, failure):
    db = str(tmp_path / "live.db")
    engine = subprocess.run(
        [sys.executable, "-c", ENGINE.format(failure=failure)],
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            "DB_PATH": db,
            "BROKER": "local",
            "ALPACA_API_KEY": "invented",
            "ALPACA_SECRET_KEY": "invented",
        },
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert engine.returncode == 0, engine.stderr
    assert "streaming" in engine.stdout
    assert "Market is" not in engine.stdout  # neither open nor closed is known
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT status FROM runtime_status").fetchall() == [("stopped",)]
