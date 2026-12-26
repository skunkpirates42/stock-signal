"""A journal that fails halfway, or an engine that dies there, must not lose entries or bars."""

import sqlite3

import pandas as pd
import pytest

from dashboard.app import create_app
from data.sessions import utc
from live.trader import LiveTrader
from tests.test_hunt_flow_signal__skip_reason import always_long, complete_bar  # noqa: F401


def refuse_inserts(db, table):
    with sqlite3.connect(db) as conn:
        conn.execute(
            f"CREATE TRIGGER refuse BEFORE INSERT ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'disk I/O error'); END"
        )


def allow_inserts(db):
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TRIGGER refuse")


def continue_after(failure, trader, db):
    if failure == "restart":
        return LiveTrader(trader.symbols, db)
    trader.record_worker_error(RuntimeError("batch failed"))
    trader.recover_worker_error()
    return trader


def signals(db):
    items = create_app(db_path=db).test_client().get("/api/signals/search").get_json()["items"]
    return [
        (utc(s["bar_timestamp"]).strftime("%H:%M"), s["outcome"], s["skip_reason"]) for s in items
    ]


@pytest.mark.parametrize("failure", ["worker error", "restart"])
def test_entry_whose_trade_could_not_be_saved_opens_on_the_next_bar(tmp_path, failure):
    db = str(tmp_path / "live.db")
    trader = LiveTrader(["AAA"], db)
    complete_bar(trader, "2026-06-10T14:00Z")
    refuse_inserts(db, "trades")
    with pytest.raises(sqlite3.Error):
        complete_bar(trader, "2026-06-10T14:05Z")
    allow_inserts(db)
    trader = continue_after(failure, trader, db)
    complete_bar(trader, "2026-06-10T14:10Z")
    assert signals(db)[-1] == ("14:00", "OPEN", None)


@pytest.mark.parametrize("failure", ["worker error", "restart"])
def test_signal_is_not_journaled_without_the_entry_it_announces(tmp_path, failure):
    db = str(tmp_path / "live.db")
    trader = LiveTrader(["AAA"], db)
    refuse_inserts(db, "local_pending")
    with pytest.raises(sqlite3.Error):
        complete_bar(trader, "2026-06-10T14:00Z")
    allow_inserts(db)
    trader = continue_after(failure, trader, db)
    complete_bar(trader, "2026-06-10T14:05Z")
    complete_bar(trader, "2026-06-10T14:10Z")
    assert signals(db) == [("14:10", None, "position_or_order_open"), ("14:05", "OPEN", None)]


def test_failed_batch_does_not_cost_the_minute_that_completed_it(tmp_path):
    # Bars that queued up during a failure are worked off without a heartbeat in between, so
    # the first minute of the next bar is what completes the batch.
    db = str(tmp_path / "live.db")
    trader = LiveTrader(["AAA"], db)
    start = utc("2026-06-10T14:00Z")

    def minute(n):
        trader.on_minute_bar("AAA", start + pd.Timedelta(minutes=n), 100, 101, 99, 100, 10)

    for n in range(5):
        minute(n)
    refuse_inserts(db, "signals")
    with pytest.raises(sqlite3.Error):
        minute(5)
    allow_inserts(db)
    continue_after("worker error", trader, db)
    for n in range(6, 11):
        minute(n)
    assert [bar for bar, *_ in signals(db)] == ["14:05"]
