"""Settings that would harm the journal are refused before any service touches it."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_account_namespace_is_refused_before_a_position_is_saved_under_it(blank, tmp_path):
    db = tmp_path / "live.db"
    start = (
        "import sys; from live.trader import LiveTrader; LiveTrader(['AAPL'], db_path=sys.argv[1])"
    )
    result = subprocess.run(
        [sys.executable, "-c", start, str(db)],
        cwd=ROOT,
        env={**os.environ, "BROKER": "local", "ACCOUNT_NAMESPACE": blank},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert "ACCOUNT_NAMESPACE must not be blank" in result.stderr
    assert not db.exists()
