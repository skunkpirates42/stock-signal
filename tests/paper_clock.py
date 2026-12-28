from datetime import datetime, timedelta, timezone
from itertools import count

import pytest


@pytest.fixture(autouse=True)
def paper_broker_clock(monkeypatch):
    opening = datetime(2026, 10, 28, 13, 30, tzinfo=timezone.utc)
    ticks = count()

    def observed_at():
        return (opening + timedelta(microseconds=next(ticks))).isoformat()

    monkeypatch.setattr("trades.alpaca_broker.now", observed_at)
