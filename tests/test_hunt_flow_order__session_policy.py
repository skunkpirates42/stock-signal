"""Rarely used session settings, across a stop and a start of the engine."""

import json

import pandas as pd
import pytest

import config
from data.sessions import utc
from db.logger import _connect, init_db, log_trade_open
from live.trader import LiveTrader
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker


def bar(ts):
    return dict(timestamp=utc(ts), open=100, high=101, low=99, close=100.5, volume=10)


def enter(db_path, entered):
    init_db(db_path)
    log_trade_open({**LONG, "ticker": "AAA", "shares": 10, "entry_at": entered}, db_path)


@pytest.mark.parametrize(
    "policy, entered, closes",
    [
        ("flatten", "2026-06-10T15:00:00+00:00", True),
        ("flatten", "2026-06-11T13:35:00+00:00", False),  # entered today: due at today's close
        ("overnight", "2026-06-10T15:00:00+00:00", False),
    ],
)
def test_position_whose_session_close_was_missed_exits_on_the_next_bar(
    tmp_path, monkeypatch, policy, entered, closes
):
    monkeypatch.setattr(config, "SESSION_POLICY", policy)
    db = str(tmp_path / "journal.db")
    enter(db, entered)  # then the engine is stopped until the next morning
    trader = LiveTrader(["AAA"], db)
    trader.tick(utc("2026-06-11T13:40:05Z"))
    trader.process_batch({"AAA": bar("2026-06-11T13:40Z")})
    with _connect(db) as conn:
        trade = conn.execute("SELECT exit_reason, exit_at FROM trades").fetchone()
    expected = ("session_close", "2026-06-11T13:45:00+00:00") if closes else (None, None)
    assert tuple(trade) == expected


@pytest.mark.parametrize("missed_low, expected", [(97, "recovered_stop"), (99, "session_close")])
def test_missed_session_close_does_not_hide_a_stop_touched_in_the_missed_bars(
    tmp_path, monkeypatch, missed_low, expected
):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    db = str(tmp_path / "journal.db")
    enter(db, "2026-06-10T19:45:00+00:00")
    history = [bar("2026-06-10T19:45Z"), bar("2026-06-10T19:50Z") | {"low": missed_low}]
    history += [bar("2026-06-10T19:55Z"), bar("2026-06-11T13:30Z")]
    known = 1
    monkeypatch.setattr("live.trader.get_bars", lambda *_: pd.DataFrame(history[:known]))
    trader = LiveTrader(["AAA"], db)
    trader.seed()

    def down(*_):
        raise ConnectionError("REST unavailable")

    with monkeypatch.context() as outage:
        outage.setattr("live.trader.get_bars", down)
        trader.tick(utc("2026-06-11T13:35:05Z"))
        trader.process_batch({"AAA": bar("2026-06-11T13:30Z")})
    assert trader.broker.has_open("AAA")  # the missed bars are still unknown

    known = 4
    trader.process_batch({"AAA": bar("2026-06-11T13:35Z")})
    with _connect(db) as conn:
        assert conn.execute("SELECT exit_reason FROM trades").fetchone()[0] == expected


def test_paper_position_whose_session_close_was_missed_exits_when_the_market_opens(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "journal.db"))
    broker.open_position(LONG, 0)
    with _connect(broker.db_path) as conn:
        conn.execute("UPDATE trades SET entry_at='2026-06-10T15:00:00+00:00'")
    broker = AlpacaBroker(client=client, db_path=broker.db_path)
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)

    for minute in range(3):  # before the open the stop and target must keep resting
        trader.tick(utc("2026-06-11T12:00Z") + pd.Timedelta(minutes=minute))
    assert not client.cancels and broker.has_open("NVDA")

    for second in range(0, 20, 5):
        trader.tick(utc("2026-06-11T13:30Z") + pd.Timedelta(seconds=second))
    assert client.positions["NVDA"] == 0 and len(client.submitted) == 2
    with _connect(broker.db_path) as conn:
        order = conn.execute("SELECT payload_json FROM orders WHERE purpose='exit'").fetchall()
    assert "session_close" in {json.loads(row[0])["exit_reason"] for row in order}
