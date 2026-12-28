"""Offline tests must never inherit real account credentials or the owner's settings."""

import os

pytest_plugins = ["tests.paper_clock"]

for name in ("ALPACA_API_KEY", "ALPACA_SECRET_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY"):
    os.environ[name] = ""
os.environ["BROKER"] = "local"
os.environ["LLM_PROVIDER"] = "template"
# config reads .env without overriding the environment, so pin what changes a result.
os.environ.update(
    ACCOUNT_NAMESPACE="local",
    BACKTEST_BARS="300",
    BAR_LATENESS_SECONDS="35",
    FEE_PER_SHARE="0",
    SESSION_POLICY="overnight",
    SLIPPAGE_BPS="0",
    SPREAD_BPS="0",
)
