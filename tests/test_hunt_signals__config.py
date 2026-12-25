"""A setting left blank in `.env` means "not set", as it already does for DB_PATH."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RESTART_WITH_OPEN_POSITION = """
import sys
from db.logger import log_trade_open
from live.trader import LiveTrader

db = sys.argv[1]
broker = LiveTrader(["AAPL"], db_path=db).broker
signal = {"ticker": "AAPL", "direction": "LONG", "entry": 100.0, "stop": 98.0, "target": 104.0}
log_trade_open(broker.open_position({**signal, "entry_at": "2026-06-10T14:00Z"}, 1, None), db)

restarted = LiveTrader(["AAPL"], db_path=db).broker
print(list(restarted.open_positions), restarted.blocked)
"""


def test_blank_account_namespace_does_not_block_trading_after_a_restart(tmp_path):
    env = {**os.environ, "BROKER": "local", "ACCOUNT_NAMESPACE": ""}
    result = subprocess.run(
        [sys.executable, "-c", RESTART_WITH_OPEN_POSITION, str(tmp_path / "live.db")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "['AAPL'] None"
