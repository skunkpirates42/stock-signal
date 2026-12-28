"""Offline tests must never inherit real account credentials or the owner's settings."""

import os
from datetime import datetime, timedelta, timezone
from itertools import count

import pytest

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


@pytest.fixture(autouse=True)
def paper_broker_clock(monkeypatch):
    opening = datetime(2026, 10, 28, 13, 30, tzinfo=timezone.utc)
    ticks = count()

    def observed_at():
        return (opening + timedelta(microseconds=next(ticks))).isoformat()

    monkeypatch.setattr("trades.alpaca_broker.now", observed_at)
