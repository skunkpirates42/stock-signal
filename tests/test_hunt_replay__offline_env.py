"""The suite gives the same answer whatever the owner's .env or shell sets."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PERSONAL = {
    "ACCOUNT_NAMESPACE": "mine",
    "BACKTEST_BARS": "1000",
    "BAR_LATENESS_SECONDS": "5",
    "FEE_PER_SHARE": "0.01",
    "SESSION_POLICY": "flatten",
    "SLIPPAGE_BPS": "1",
    "SPREAD_BPS": "2",
}


def test_personal_settings_do_not_reach_the_tests():
    # The values that the engine sees after conftest, with and without personal settings.
    code = (
        "import json, tests.conftest, config; "
        f"print(json.dumps({{k: getattr(config, k) for k in {sorted(PERSONAL)!r}}}))"
    )
    clean = {k: v for k, v in os.environ.items() if k not in PERSONAL}
    clean["PYTHON_DOTENV_DISABLED"] = "1"

    def settings(env):
        return json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, env=env))

    assert settings({**clean, **PERSONAL}) == settings(clean)
