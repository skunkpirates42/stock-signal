"""Figures of a trade that closes at the broker while the engine is off."""

from datetime import datetime

import pytest

from dashboard.app import create_app
from db.logger import _connect, _update
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker


@pytest.mark.parametrize(
    "entered, exited, bars",
    [
        ("2026-06-10T14:08:00+00:00", "2026-06-10T14:11:00+00:00", 2),
        ("2026-06-10T14:05:01+00:00", "2026-06-10T14:22:00+00:00", 4),
        # 71 bars of Wednesday, 78 of Thursday, 18 of Friday; nights do not count.
        ("2026-06-10T14:05:01+00:00", "2026-06-12T14:59:59+00:00", 167),
        # Thanksgiving is closed and the day after ends at 13:00 New York time.
        ("2026-11-25T20:55:01+00:00", "2026-11-30T14:30:01+00:00", 1 + 42 + 1),
    ],
)
def test_bars_held_include_those_the_engine_was_not_running_for(tmp_path, entered, exited, bars):
    assert average_bars_held(tmp_path, entered, exited) == bars


def test_legacy_trade_without_entry_time_keeps_its_observed_bars(tmp_path):
    exited = "2026-06-10T14:22:00+00:00"
    legacy = {"entry_at": None, "observed_bars": 3}
    assert average_bars_held(tmp_path, "2026-06-10T14:05:01+00:00", exited, legacy) == 3


def average_bars_held(tmp_path, entered, exited, journaled=None):
    """What the API says about a trade whose target fills while the engine is off."""
    client = BracketClient()
    client.next_state = "accepted"
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "journal.db"))
    broker.open_position(LONG, 0)
    entry = client.submitted[0]
    client.fill(entry, 100, 100)
    client.orders[entry].filled_at = datetime.fromisoformat(entered)
    broker.reconcile()

    if journaled:
        with _connect(broker.db_path) as conn:
            _update(conn, "trades", 1, journaled)

    # The engine is off when the target fills, and reads about it at the next start.
    client.fill(entry + "-limit", 100, 104)
    client.orders[entry + "-limit"].filled_at = datetime.fromisoformat(exited)
    client.orders[entry + "-stop"].status = "canceled"
    AlpacaBroker(client=client, db_path=broker.db_path).reconcile()

    metrics = create_app(db_path=broker.db_path).test_client().get("/api/metrics?source=live")
    return metrics.get_json()["avg_bars_held"]
