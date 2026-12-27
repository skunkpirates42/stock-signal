"""What the status line is told while the engine beats but its market data does not arrive."""

import pandas as pd
import pytest

import config
from dashboard.app import create_app
from data.sessions import utc
from db.logger import log_trade_open
from live.trader import LiveTrader
from live.worker import TradingWorker
from tests.test_alpaca_brackets import setup as broker_with_position


@pytest.fixture
def trader(tmp_path):
    return LiveTrader(["AAA", "BBB"], str(tmp_path / "journal.db"))


def reported(trader):
    """The engine's row as the web app reads it."""
    (row,) = create_app(trader.db_path).test_client().get("/api/status").json["runtime"]
    return row


def minutes(trader, start, count, symbols=("AAA", "BBB")):
    for i in range(count):
        for symbol in symbols:
            ts = utc(start) + pd.Timedelta(minutes=i)
            trader.on_minute_bar(symbol, ts, 100, 101, 99, 100, 10)


def test_silent_stream_is_reported_until_bars_return(trader):
    trader.tick("2026-06-10T13:00Z")
    minutes(trader, "2026-06-10T13:30Z", 5)
    trader.tick("2026-06-10T13:35:36Z")
    assert reported(trader)["status"] == "running"
    trader.tick("2026-06-10T14:35Z")
    row = reported(trader)
    assert row["status"] == "no data"
    assert "2026-06-10 13:35 UTC" in row["detail"]
    minutes(trader, "2026-06-10T14:35Z", 5)
    trader.tick("2026-06-10T14:40:36Z")
    assert reported(trader)["status"] == "running"


def test_stream_that_never_delivers_is_reported(trader):
    trader.tick("2026-06-10T14:00Z")
    assert reported(trader)["status"] == "running"
    trader.tick("2026-06-10T14:10Z")
    assert reported(trader)["status"] == "no data"


def test_silence_counts_only_during_the_session(trader):
    minutes(trader, "2026-06-10T19:55Z", 5)
    for quiet in (
        "2026-06-10T20:00:36Z",
        "2026-06-10T23:00Z",  # evening
        "2026-06-11T13:29Z",  # before the open
        "2026-06-11T13:32Z",  # the first bars are still on their way
        "2026-06-13T15:00Z",  # Saturday
    ):
        trader.tick(quiet)
        assert reported(trader)["status"] == "running", quiet


def test_stream_lost_before_the_close_is_still_reported_in_the_evening(trader):
    minutes(trader, "2026-06-10T18:00Z", 5)
    trader.tick("2026-06-10T18:05:36Z")
    trader.tick("2026-06-10T23:00Z")
    assert reported(trader)["status"] == "no data"


def test_missing_minutes_do_not_hide_a_blocked_engine(trader):
    trader.broker.blocked = "Legacy open positions have unknown execution scope"
    minutes(trader, "2026-06-10T14:00Z", 4)
    minutes(trader, "2026-06-10T14:05Z", 1)  # closes the incomplete bucket before a heartbeat
    row = reported(trader)
    assert row["status"] == "blocked"
    assert row["detail"].startswith("Legacy")
    assert row["detail"].endswith("AAA, BBB: missing five-minute bars")


def test_silence_does_not_replace_a_more_urgent_state(trader, monkeypatch):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    minutes(trader, "2026-06-10T14:00Z", 5)
    trader.broker.blocked = "Legacy open positions have unknown execution scope"
    trader.tick("2026-06-10T15:00Z")
    row = reported(trader)
    assert row["status"] == "blocked"
    assert row["detail"] == (
        "Legacy open positions have unknown execution scope. "
        "No market data since 2026-06-10 14:05 UTC"
    )

    trader.broker.blocked = None
    trader.broker.open_position(
        {"ticker": "AAA", "direction": "LONG", "entry": 100, "stop": 98, "target": 104}, 0
    )
    position = trader.broker.open_positions["AAA"]
    position["db_id"] = log_trade_open(position, trader.db_path, "live")
    trader.tick("2026-06-10T19:56Z")
    row = reported(trader)
    assert row["status"] == "unresolved"
    assert "No market data since 2026-06-10 14:05 UTC" in row["detail"]


def test_block_does_not_hide_a_symbol_without_bars(trader):
    trader.broker.blocked = "Legacy open positions have unknown execution scope"
    minutes(trader, "2026-06-10T14:00Z", 5)
    trader.tick("2026-06-10T14:05:36Z")
    assert reported(trader)["detail"] == trader.broker.blocked
    missing = f"{trader.broker.blocked}. BBB: missing five-minute bars"

    minutes(trader, "2026-06-10T14:05Z", 5, ["AAA"])
    minutes(trader, "2026-06-10T14:10Z", 1, ["AAA"])  # closes the bucket before a heartbeat
    trader._drain_ready(at=utc("2026-06-10T14:10:36Z"))
    assert reported(trader)["detail"] == missing
    trader.tick("2026-06-10T14:10:40Z")
    assert (reported(trader)["status"], reported(trader)["detail"]) == ("blocked", missing)


def test_missed_flatten_names_the_symbol_without_bars(trader, monkeypatch):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    entry = {"ticker": "AAA", "direction": "LONG", "entry": 100, "stop": 98, "target": 104}
    trader.broker.open_position({**entry, "entry_at": "2026-06-10T15:00:00+00:00"}, 0)
    position = trader.broker.open_positions["AAA"]
    position["db_id"] = log_trade_open(position, trader.db_path, "live")
    minutes(trader, "2026-06-10T19:50Z", 5, ["BBB"])
    minutes(trader, "2026-06-10T19:55Z", 5, ["BBB"])
    trader.tick("2026-06-10T20:00:36Z")
    row = reported(trader)
    assert row["status"] == "unresolved"
    assert row["detail"].endswith("price. AAA: missing five-minute bars")


@pytest.mark.parametrize(
    "ticks", [["2026-06-10T21:00Z"], ["2026-06-11T03:00Z", "2026-06-13T15:00Z"]]
)
def test_position_that_missed_its_flatten_is_reported_after_the_close(tmp_path, monkeypatch, ticks):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    db = str(tmp_path / "journal.db")
    before = LiveTrader(["AAA", "BBB"], db)
    entry = {"ticker": "AAA", "direction": "LONG", "entry": 100, "stop": 98, "target": 104}
    before.broker.open_position({**entry, "entry_at": "2026-06-10T15:00:00+00:00"}, 0)
    log_trade_open(before.broker.open_positions["AAA"], db, "live")

    # The engine was off from before the close until these times.
    restarted = LiveTrader(["AAA", "BBB"], db)
    for at in ticks:
        restarted.tick(at)
        assert reported(restarted)["status"] == "unresolved", at

    monkeypatch.setattr(config, "SESSION_POLICY", "overnight")
    restarted.tick(ticks[-1])
    assert reported(restarted)["status"] == "running"


def test_worker_error_does_not_hide_why_the_broker_stays_blocked(tmp_path):
    client, broker = broker_with_position(tmp_path)
    client.positions.clear()  # sold by hand, so execution stays blocked until someone acts
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    reconcile, failures = broker.reconcile, [OSError("disk is full")]
    broker.reconcile = lambda: (_ for _ in ()).throw(failures.pop()) if failures else reconcile()
    worker = TradingWorker(trader)
    worker.on_minute_bar("IGNORED", "2026-06-10T14:00Z", 1, 1, 1, 1, 1)
    worker.stopping = True
    worker._run()  # one heartbeat fails
    assert reported(trader)["detail"].count("disk is full") == 1
    trader.recover_worker_error()
    minutes(trader, "2026-06-10T14:00Z", 5, ["NVDA"])
    trader.tick("2026-06-10T14:05:36Z")  # a batch without an error
    row = reported(trader)
    assert row["status"] == "blocked"
    assert "Broker/DB exposure mismatch" in row["detail"]
