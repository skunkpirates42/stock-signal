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


class RandomLegIds(BracketClient):
    """Alpaca lists the target before the stop, but its order IDs do not sort that way."""

    def submit_order(self, order_data):
        order = super().submit_order(order_data)
        target, stop = order.legs
        for leg, key in ((target, "f-target"), (stop, "0-stop")):
            self.orders[key] = self.orders.pop(leg.id)
            leg.id = key
        return order


@pytest.mark.parametrize("lookup_fails", [False, True])
@pytest.mark.parametrize("target_state", ["canceled", "pending_cancel"])
@pytest.mark.parametrize("target_time", ["2026-06-10T14:05:00+00:00", None])
def test_partial_target_then_stop_while_off_closes_the_trade_when_the_stop_filled(
    tmp_path, target_time, target_state, lookup_fails
):
    client = RandomLegIds()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "journal.db"))
    broker.open_position(LONG, 0)

    client.fill("f-target", 40, 104, target_state)
    client.orders["f-target"].filled_at = target_time and datetime.fromisoformat(target_time)
    client.fill("0-stop", 60, 98)
    client.orders["0-stop"].filled_at = datetime.fromisoformat("2026-06-11T15:00:00+00:00")
    broker = AlpacaBroker(client=client, db_path=broker.db_path)
    if lookup_fails:  # The stop is then applied first and the target one tick later.
        target = client.orders.pop("f-target")
        broker.reconcile()
        client.orders["f-target"] = target
    broker.reconcile()

    api = create_app(db_path=broker.db_path).test_client()
    day_of_stop = api.get("/api/metrics?source=live&from=2026-06-11&to=2026-06-11").get_json()
    assert (day_of_stop["n_closed"], day_of_stop["total_pnl"]) == (1, -10)
    trade = api.get("/api/trades").get_json()[0]
    assert (trade["exit_reason"], trade["exit_at"]) == ("stop", "2026-06-11T15:00:00+00:00")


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
