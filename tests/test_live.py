"""Tests for the live loop's deterministic logic: 5-min aggregation, regular-hours
filtering, and restart reconstruction from the DB. (Signal/exit/entry math is covered by
the engine/executor/tracker tests and the end-to-end backtest.)
"""

import os
import signal
import sqlite3
import subprocess
import sys
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

import config
from db.logger import close_trade, init_db, log_signal, log_trade_open
from live.trader import LiveTrader, floor_5min, in_regular_hours
from signals import llm_synthesis

# A weekday during US regular hours, expressed in UTC (14:30 UTC = 10:30 ET, EDT).
RTH = datetime(2026, 6, 10, 14, 30, tzinfo=timezone.utc)
PREMARKET = datetime(2026, 6, 10, 11, 0, tzinfo=timezone.utc)  # 07:00 ET


def _trader(tmp_path):
    db = str(tmp_path / "t.db")
    return LiveTrader(["AAA"], db_path=db, window_size=50), db


def test_floor_5min():
    assert floor_5min(datetime(2026, 6, 10, 14, 32, 41)) == datetime(2026, 6, 10, 14, 30)
    assert floor_5min(datetime(2026, 6, 10, 14, 35, 0)) == datetime(2026, 6, 10, 14, 35)


def test_regular_hours_filter():
    assert in_regular_hours(RTH) is True
    assert in_regular_hours(PREMARKET) is False
    # Saturday, even at midday ET.
    assert in_regular_hours(datetime(2026, 6, 13, 16, 0, tzinfo=timezone.utc)) is False


def test_aggregation_builds_correct_5min_bar(tmp_path):
    trader, _ = _trader(tmp_path)
    base = RTH
    # Five 1-min bars in the 14:30 bucket; the bucket closes when 14:35 arrives.
    for i, (o, h, low, c, v) in enumerate(
        [
            (10, 11, 9.5, 10.5, 100),
            (10.5, 12, 10.4, 11, 120),
            (11, 11.5, 10.0, 10.2, 90),
            (10.2, 10.8, 9.8, 10.6, 110),
            (10.6, 13, 10.5, 12.5, 130),
        ]
    ):
        assert trader.on_minute_bar("AAA", base.replace(minute=30 + i), o, h, low, c, v) is None
    # First bar of next bucket finalizes the previous one.
    bar5 = trader.on_minute_bar("AAA", base.replace(minute=35), 12.5, 12.6, 12.4, 12.5, 50)
    assert bar5["open"] == 10  # first bar's open
    assert bar5["high"] == 13  # max high
    assert bar5["low"] == 9.5  # min low
    assert bar5["close"] == 12.5  # last bar's close
    assert bar5["volume"] == 550  # summed volume
    assert bar5["timestamp"] == datetime(2026, 6, 10, 14, 30, tzinfo=timezone.utc)


def test_premarket_bar_not_added_to_window(tmp_path):
    trader, _ = _trader(tmp_path)
    # Close a bucket whose timestamp is pre-market; window must stay empty.
    trader.on_minute_bar("AAA", PREMARKET.replace(minute=0), 10, 10, 10, 10, 100)
    trader.on_minute_bar("AAA", PREMARKET.replace(minute=5), 10, 10, 10, 10, 100)
    assert len(trader.windows["AAA"]) == 0


def test_reconstructs_capital_and_open_positions(tmp_path):
    db = str(tmp_path / "r.db")
    init_db(db)
    # One closed winner (+250) and one still-open position.
    sid = log_signal(
        {
            "ticker": "AAA",
            "direction": "LONG",
            "confidence": 0.7,
            "entry": 100,
            "stop": 98,
            "target": 104,
            "rr": 2.0,
            "indicators_json": "{}",
            "reasoning": "x",
        },
        db_path=db,
    )
    win = {
        "signal_id": sid,
        "ticker": "AAA",
        "direction": "LONG",
        "entry": 100,
        "stop": 98,
        "target": 104,
        "shares": 10,
        "entry_bar": 1,
    }
    tid = log_trade_open(win, db_path=db)
    close_trade(
        tid,
        {**win, "exit_price": 104, "outcome": "WIN", "pnl": 250.0, "exit_bar": 6, "bars_held": 5},
        db_path=db,
    )

    open_pos = {
        "signal_id": sid,
        "ticker": "BBB",
        "direction": "SHORT",
        "entry": 50,
        "stop": 51,
        "target": 48,
        "shares": 20,
        "entry_bar": 2,
    }
    log_trade_open(open_pos, db_path=db)

    trader = LiveTrader(["AAA", "BBB"], db_path=db)
    assert trader.broker.capital == config.STARTING_CAPITAL + 250.0
    assert trader.broker.has_open("BBB")
    assert not trader.broker.has_open("AAA")
    assert trader.broker.open_positions["BBB"]["shares"] == 20


def _seed_window(trader, symbol, n=60):
    """Fill a symbol's rolling window with enough varied bars for indicators to compute."""
    base = datetime(2026, 6, 10, 13, 0, tzinfo=timezone.utc)
    for i in range(n):
        close = 100 + (i % 7) - 3
        trader.windows[symbol].append(
            {
                "timestamp": base + timedelta(minutes=5 * i),
                "open": close - 0.5,
                "high": close + 1.0,
                "low": close - 1.0,
                "close": close,
                "volume": 1000 + 10 * (i % 5),
            }
        )


def test_bar_close_never_calls_a_paid_llm_provider(tmp_path, monkeypatch):
    """A bar close must cost nothing: synthesis is pinned to the offline template.

    The distinction that matters is `synthesis_source == "template"` exactly — a fallback
    would read "template (fell back from groq: ...)" and would mean a request was attempted.
    """

    def boom(signal):
        raise AssertionError("live loop must not call a paid provider on bar close")

    monkeypatch.setattr(config, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(llm_synthesis, "_groq_reasoning", boom)
    monkeypatch.setattr(llm_synthesis, "_anthropic_reasoning", boom)

    trader, db = _trader(tmp_path)
    trader.windows["AAA"] = deque(trader.windows["AAA"], maxlen=120)
    _seed_window(trader, "AAA")

    bar = {
        "timestamp": RTH,
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.5,
        "volume": 1500,
    }
    signal = trader._on_bar_close("AAA", bar)

    assert signal is not None, "expected a signal once the window is warm"
    assert signal["synthesis_source"] == "template"
    assert signal["reasoning"]

    conn = sqlite3.connect(db)
    stored = conn.execute(
        "SELECT reasoning, synthesis_source FROM signals ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    assert stored[1] == "template"
    assert stored[0], "every signal is logged with reasoning, WAIT included"


def test_live_bar_after_rest_seed_produces_a_signal(tmp_path, monkeypatch):
    """REST bars carry alpaca-py's TzInfo(0); live bars carry datetime.timezone.utc.

    Mixing the two in one window made the timestamp column object dtype and
    _session_vwap raised, so the live loop never logged a signal (issue #94).
    """
    import pandas as pd
    from pydantic_core import TzInfo

    import live.trader as trader_module

    rest_utc = TzInfo(0)
    base = datetime(2026, 6, 10, 13, 30, tzinfo=rest_utc)
    rows = []
    for i in range(60):
        close = 100 + (i % 7) - 3
        rows.append(
            {
                "timestamp": base + timedelta(minutes=5 * i),
                "open": close - 0.5,
                "high": close + 1.0,
                "low": close - 1.0,
                "close": close,
                "volume": 1000 + 10 * (i % 5),
            }
        )
    monkeypatch.setattr(trader_module, "get_bars", lambda symbol, limit: pd.DataFrame(rows))

    db = str(tmp_path / "seeded.db")
    trader = LiveTrader(["AAA"], db_path=db, window_size=120)
    trader.seed()
    assert len(trader.windows["AAA"]) == 60

    live_ts = trader.last_closed["AAA"] + timedelta(minutes=5)
    live_bar = {
        "timestamp": live_ts,
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.5,
        "volume": 1500,
    }
    signals = trader.process_batch({"AAA": live_bar})

    assert "AAA" in signals
    conn = sqlite3.connect(db)
    logged = conn.execute("SELECT COUNT(*) FROM signals WHERE ticker = 'AAA'").fetchone()[0]
    conn.close()
    assert logged == 1


@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGHUP])
def test_terminate_signal_records_an_orderly_shutdown(tmp_path, sent):
    # start-live.sh stops the engine with SIGTERM; closing its terminal window sends SIGHUP.
    db = str(tmp_path / "engine.db")
    engine = """
import asyncio, os, signal, types
import run_live
run_live.configure_logging = lambda name: None
run_live.using_alpaca = lambda: True
run_live.market_clock = lambda: types.SimpleNamespace(
    is_open=True, timestamp=__import__("datetime").datetime.now())
run_live.LiveTrader.seed = lambda self: None
class Stream:
    def __init__(self, *args): pass
    def run(self):
        async def idle():
            print("streaming", flush=True)
            await asyncio.sleep(60)
        try:
            asyncio.run(idle())
        except KeyboardInterrupt:
            thread = run_live.worker_under_test.thread
            thread.join(5)  # the SDK is slow to close; the worker must stop meanwhile
            print("worker alive:", thread.is_alive(), flush=True)
Worker = run_live.TradingWorker
def make_worker(trader):
    worker = run_live.worker_under_test = Worker(trader)
    stop = worker.stop
    def interrupted_stop():  # a second Ctrl-C, or the window closes after it
        for again in (signal.SIGINT, signal.SIGHUP):
            os.kill(os.getpid(), again)
        stop()
    worker.stop = interrupted_stop
    return worker
run_live.TradingWorker = make_worker
run_live.BarStream = Stream
run_live.main()
"""
    env = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        "DB_PATH": db,
        "BROKER": "local",
    }
    process = subprocess.Popen(
        [sys.executable, "-c", engine],
        env=env,
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        text=True,
        preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL),
    )
    try:
        assert any("streaming" in line for line in process.stdout)
        process.send_signal(sent)
        output, _ = process.communicate(timeout=20)
        assert "worker alive: False" in output
    finally:
        process.kill()
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT status FROM runtime_status").fetchall() == [("stopped",)]


def test_engine_started_with_nohup_survives_its_terminal():
    import run_live

    before = {s: signal.getsignal(s) for s in (signal.SIGHUP, signal.SIGTERM)}
    try:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        run_live._handle_termination(run_live._stop_on_terminate)
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _rest_bars(monkeypatch, *bars):
    """REST history of five-minute bars, given as (minutes after RTH, open, high, low)."""
    import live.trader as trader_module

    rows = [
        {
            "timestamp": RTH + timedelta(minutes=minute),
            "open": open_,
            "high": high,
            "low": low,
            "close": open_,
            "volume": 1000,
        }
        for minute, open_, high, low in bars
    ]
    monkeypatch.setattr(trader_module, "get_bars", lambda symbol, limit: pd.DataFrame(rows))
    return rows


def _engine_with_open_long(tmp_path):
    """A long at 100 (stop 98, target 104) whose entry bar, RTH, was the last one observed."""
    db = str(tmp_path / "recovery.db")
    trader = LiveTrader(["AAA"], db_path=db)
    trader.pending["AAA"] = {
        "ticker": "AAA",
        "direction": "LONG",
        "entry": 100.0,
        "stop": 98.0,
        "target": 104.0,
        "signal_id": 1,
        "decision_at": RTH.isoformat(),
    }
    trader.process_batch(
        {"AAA": {"timestamp": RTH, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1}}
    )
    return db


def _journaled_exit(db):
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT outcome, exit_reason, exit_price, exit_at FROM trades").fetchone()
    conn.close()
    return row


@pytest.mark.parametrize(
    "bar,outcome,reason,price",
    [
        ((10, 100, 101, 97), "LOSS", "recovered_stop", 98),
        ((10, 96, 97, 95), "LOSS", "recovered_stop", 96),
        ((10, 101, 105, 100), "WIN", "recovered_target", 104),
    ],
)
def test_restart_closes_at_the_first_level_touched_while_down(
    tmp_path, monkeypatch, bar, outcome, reason, price
):
    db = _engine_with_open_long(tmp_path)
    _rest_bars(monkeypatch, (0, 100, 101, 99), (5, 100, 101, 99), bar, (15, 100, 110, 90))

    trader = LiveTrader(["AAA"], db_path=db)
    trader.seed()

    assert not trader.broker.has_open("AAA")
    exit_at = (RTH + timedelta(minutes=15)).isoformat()
    assert _journaled_exit(db) == (outcome, reason, price, exit_at)


def test_restart_ignores_bars_that_were_already_observed(tmp_path, monkeypatch):
    db = _engine_with_open_long(tmp_path)
    _rest_bars(monkeypatch, (-5, 100, 110, 90), (0, 100, 110, 90), (5, 100, 101, 99))

    trader = LiveTrader(["AAA"], db_path=db)
    trader.seed()

    assert trader.broker.has_open("AAA")
    assert trader.broker.open_positions["AAA"]["observed_bars"] == 2


def test_first_live_bar_after_a_restart_fills_the_hole_behind_it(tmp_path, monkeypatch):
    db = _engine_with_open_long(tmp_path)
    rows = _rest_bars(monkeypatch, (0, 100, 101, 99))
    trader = LiveTrader(["AAA"], db_path=db)
    trader.seed()

    rows = _rest_bars(monkeypatch, (0, 100, 101, 99), (5, 100, 101, 97), (10, 100, 101, 99))
    trader.process_batch({"AAA": {**rows[-1], "timestamp": RTH + timedelta(minutes=15)}})

    held = [bar["timestamp"] for bar in trader.windows["AAA"]]
    assert held == [RTH + timedelta(minutes=m) for m in (0, 5, 10, 15)]
    assert _journaled_exit(db)[1:3] == ("recovered_stop", 98)


def test_failed_hole_fetch_is_retried_on_the_next_bar(tmp_path, monkeypatch):
    import live.trader as trader_module

    _rest_bars(monkeypatch, (0, 100, 101, 99))
    trader = LiveTrader(["AAA"], db_path=str(tmp_path / "retry.db"))
    trader.seed()

    def unavailable(symbol, limit):
        raise ConnectionError("REST unavailable")

    monkeypatch.setattr(trader_module, "get_bars", unavailable)
    bar = {"open": 100, "high": 101, "low": 99, "close": 100, "volume": 1}
    trader.process_batch({"AAA": {**bar, "timestamp": RTH + timedelta(minutes=10)}})
    assert len(trader.windows["AAA"]) == 2

    _rest_bars(monkeypatch, (0, 100, 101, 99), (5, 100, 101, 99))
    trader.process_batch({"AAA": {**bar, "timestamp": RTH + timedelta(minutes=15)}})
    held = [bar["timestamp"] for bar in trader.windows["AAA"]]
    assert held == [RTH + timedelta(minutes=m) for m in (0, 5, 10, 15)]
