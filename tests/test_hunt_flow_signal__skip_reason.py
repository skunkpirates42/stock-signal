"""A trade signal that never became a trade must say why, from the engine to the search answer."""

import pandas as pd
import pytest

import config
from dashboard.app import create_app
from data.sessions import utc
from live.trader import LiveTrader
from tests.test_alpaca_brackets import BracketClient
from trades.alpaca_broker import AlpacaBroker


def candidate(ticker, ind):
    return {
        "ticker": ticker,
        "direction": "LONG",
        "confidence": 0.6667,
        "entry": 100.0,
        "stop": 98.0,
        "target": 104.0,
        "rr": 2.0,
        "votes": {},
        "vote_tally": {"bull": 4, "bear": 2, "neutral": 0},
        "indicators_json": "{}",
    }


@pytest.fixture(autouse=True)
def always_long(monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr("live.trader.compute_indicators", lambda df: {"close": 100.0})
    monkeypatch.setattr("live.trader.generate_signal", candidate)


def complete_bar(trader, start, price=100, ticker="AAA"):
    start = utc(start)
    for minute in range(5):
        trader.on_minute_bar(
            ticker, start + pd.Timedelta(minutes=minute), price, price + 1, price - 1, price, 10
        )
    trader.tick(start + pd.Timedelta(minutes=5, seconds=40))


def oldest_signal(db):
    items = create_app(db_path=db).test_client().get("/api/signals/search").get_json()["items"]
    return items[-1]


def test_entry_that_fills_on_the_next_bar_has_an_outcome_and_no_reason(tmp_path):
    db = str(tmp_path / "live.db")
    trader = LiveTrader(["AAA"], db)
    complete_bar(trader, "2026-06-10T14:00Z")
    complete_bar(trader, "2026-06-10T14:05Z")
    signal = oldest_signal(db)
    assert (signal["outcome"], signal["skip_reason"]) == ("OPEN", None)


@pytest.mark.parametrize(
    "decided,next_bar,price,reason",
    [
        # Two buckets in a row missed a minute, so the next complete bar is too late.
        ("2026-06-10T14:00Z", "2026-06-10T14:15Z", 100, "stale_decision"),
        # Every signal of the 15:50 bar: the only bar left ends with the session.
        ("2026-06-10T19:50Z", "2026-06-10T19:55Z", 100, "session_closed"),
        # The market opened the next bar above the target.
        ("2026-06-10T14:00Z", "2026-06-10T14:05Z", 105, "entry_not_accepted"),
    ],
)
def test_dropped_local_entry_leaves_its_reason_on_the_signal(
    tmp_path, decided, next_bar, price, reason
):
    db = str(tmp_path / "live.db")
    complete_bar(LiveTrader(["AAA"], db), decided)
    # A restart in between must not lose the link between the entry and its signal.
    complete_bar(LiveTrader(["AAA"], db), next_bar, price)
    signal = oldest_signal(db)
    assert (signal["outcome"], signal["skip_reason"]) == (None, reason)


def test_flatten_policy_names_the_closing_session(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    db = str(tmp_path / "live.db")
    trader = LiveTrader(["AAA"], db)
    complete_bar(trader, "2026-06-10T19:40Z")
    complete_bar(trader, "2026-06-10T19:50Z")
    assert oldest_signal(db)["skip_reason"] == "session_closing"


def test_replay_journal_keeps_a_dropped_entry_as_decided(tmp_path):
    # Saved research comparisons count signals without a reason as eligible.
    db = str(tmp_path / "replay.db")
    trader = LiveTrader(["AAA"], db, source="backtest")
    complete_bar(trader, "2026-06-10T19:50Z")
    complete_bar(trader, "2026-06-10T19:55Z")
    items = create_app(db_path=db).test_client().get("/api/signals/search?source=all").get_json()
    assert items["items"][-1]["skip_reason"] is None


def test_local_entry_dropped_by_a_block_says_so(tmp_path):
    db = str(tmp_path / "live.db")
    trader = LiveTrader(["AAA"], db)
    complete_bar(trader, "2026-06-10T14:00Z")
    trader.broker.blocked = "operator hold"
    complete_bar(trader, "2026-06-10T14:05Z")
    assert oldest_signal(db)["skip_reason"] == "execution_unresolved"


@pytest.mark.parametrize(
    "capital,submitted_at,reason",
    [
        (100_000, "14:05:40", None),
        (500, "14:05:40", "entry_not_accepted"),
        (100_000, "14:36:00", "stale_decision"),
    ],
)
def test_paper_entry_that_places_no_order_leaves_its_reason(
    tmp_path, monkeypatch, capital, submitted_at, reason
):
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: f"2026-06-10T{submitted_at}+00:00")
    db = str(tmp_path / "live.db")
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=db)
    trader = LiveTrader(["AAA"], db, broker=broker)
    broker.capital = capital
    broker.reconcile = lambda: True
    complete_bar(trader, "2026-06-10T14:00Z")
    assert len(client.submitted) == (0 if reason else 1)
    assert oldest_signal(db)["skip_reason"] == reason
