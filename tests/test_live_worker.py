"""Worker failures remain visible until a subsequent batch succeeds."""

import logging
import time
from types import SimpleNamespace

import pandas as pd
import pytest

import config
from data.sessions import utc
from db.logger import _connect
from live.trader import LiveTrader
from live.worker import TradingWorker
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker


def bar(ts):
    return dict(timestamp=ts, open=100, high=101, low=99, close=100, volume=10)


def status(trader):
    with _connect(trader.db_path) as conn:
        return dict(
            conn.execute("SELECT * FROM runtime_status WHERE scope=?", (trader.scope,)).fetchone()
        )


def fail_batch(trader, monkeypatch, ts="2026-06-10T14:00Z"):
    def fail(_):
        raise ValueError("forced batch failure")

    monkeypatch.setattr(trader, "_regime", fail)
    trader.ready[ts] = {"AAA": bar(ts)}
    worker = TradingWorker(trader)
    worker.on_minute_bar("UNKNOWN", "2026-06-10T14:00Z", 100, 101, 99, 100, 1)
    # Drain one event synchronously; tick consumes the ready batch and throws.
    worker.stopping = True
    worker._run()
    return worker


def test_worker_logs_original_exception_with_traceback(tmp_path, monkeypatch, caplog):
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))
    with caplog.at_level(logging.ERROR):
        fail_batch(trader, monkeypatch)
    errors = [record for record in caplog.records if record.exc_info]
    assert errors
    assert errors[0].exc_info[0] is ValueError
    assert "forced batch failure" in caplog.text
    assert "Traceback" in caplog.text


def test_failure_survives_recovery_and_tick_until_new_batch(tmp_path, monkeypatch):
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))
    fail_batch(trader, monkeypatch)
    trader.recover_worker_error()
    trader.tick("2026-06-10T14:06Z")
    row = status(trader)
    assert row["status"] == "blocked"
    assert "ValueError: forced batch failure" in row["detail"]
    assert "1" in row["detail"] and "not retried" in row["detail"]
    assert trader.worker_failure_count == 1
    assert not trader.ready
    monkeypatch.setattr(trader, "_regime", lambda _: None)
    trader.process_batch({"AAA": bar("2026-06-10T14:00Z")})
    assert trader.worker_failure_count == 1  # already-consumed batch is not success
    trader.process_batch({"AAA": bar("2026-06-10T14:05Z")})
    assert trader.worker_failure_count == 0
    assert trader.worker_error is None
    trader.tick("2026-06-10T14:11Z")
    assert status(trader)["status"] == "running"


def test_every_failure_is_logged_and_counted(tmp_path, monkeypatch, caplog):
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))
    with caplog.at_level(logging.ERROR):
        fail_batch(trader, monkeypatch)
        fail_batch(trader, monkeypatch, "2026-06-10T14:05Z")
    assert len([record for record in caplog.records if record.exc_info]) == 2
    assert trader.worker_failure_count == 2
    assert "consecutive worker failures: 2" in status(trader)["detail"]


def test_original_exception_logged_even_if_failure_status_cannot_persist(
    tmp_path, monkeypatch, caplog
):
    import live.worker as worker_module

    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))

    def unavailable(*args, **kwargs):
        raise RuntimeError("status storage unavailable")

    monkeypatch.setattr(worker_module, "set_status", unavailable)
    with caplog.at_level(logging.ERROR):
        fail_batch(trader, monkeypatch)
    assert [record.exc_info[0] for record in caplog.records if record.exc_info] == [
        ValueError,
        RuntimeError,
    ]
    assert trader.worker_failure_count == 1


def test_incomplete_bucket_preserves_failure_until_successful_batch(tmp_path, monkeypatch):
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))
    fail_batch(trader, monkeypatch)
    trader.recover_worker_error()
    trader.on_minute_bar("AAA", "2026-06-10T14:05Z", 100, 101, 99, 100, 1)
    trader.on_minute_bar("AAA", "2026-06-10T14:10Z", 100, 101, 99, 100, 1)
    # Inspect before any heartbeat can restore the worker failure status.
    row = status(trader)
    assert row["status"] == "blocked"
    assert "ValueError: forced batch failure" in row["detail"]
    assert "consecutive worker failures: 1" in row["detail"]
    assert "not retried" in row["detail"]
    assert trader.worker_failure_count == 1
    monkeypatch.setattr(trader, "_regime", lambda _: None)
    trader.process_batch({"AAA": bar("2026-06-10T14:10Z")})
    assert trader.worker_failure_count == 0
    assert status(trader)["status"] == "running"


def minute_bars(trader_or_worker, start, minutes, symbol="AAA"):
    for i in range(minutes):
        ts = utc(start) + pd.Timedelta(minutes=i)
        trader_or_worker.on_minute_bar(symbol, ts, 100, 101, 99, 100, 10)


def drain(worker):
    """Run the worker loop synchronously until its queue is empty."""
    worker.stopping = True
    worker._run()


def test_heartbeat_does_not_close_a_bucket_whose_minutes_are_still_queued(tmp_path):
    # A slow broker call let one complete bucket pile up behind the worker.
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))
    worker = TradingWorker(trader)
    minute_bars(worker, "2026-06-10T14:00Z", 5)
    drain(worker)
    assert [b["volume"] for b in trader.windows["AAA"]] == [50]


def test_heartbeat_waits_for_lateness_before_dropping_symbols_from_a_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BAR_LATENESS_SECONDS", 90)
    trader = LiveTrader(["AAA", "BBB"], str(tmp_path / "worker.db"))
    for symbol in trader.symbols:
        minute_bars(trader, "2026-06-10T14:00Z", 5, symbol)
    minute_bars(trader, "2026-06-10T14:05Z", 1, "AAA")
    trader.tick("2026-06-10T14:06:01Z")  # BBB's next minute is a moment behind AAA's
    minute_bars(trader, "2026-06-10T14:05Z", 1, "BBB")
    trader.tick("2026-06-10T14:06:31Z")
    assert {s: len(w) for s, w in trader.windows.items()} == {"AAA": 1, "BBB": 1}


@pytest.mark.parametrize("delay_minutes,orders", [(1, 1), (90, 0)])
def test_alpaca_entry_is_not_sent_long_after_its_decision(
    tmp_path, monkeypatch, delay_minutes, orders
):
    # A laptop that slept finishes the last bucket on wake.
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr("live.trader.compute_indicators", lambda df: {"close": 100.0})
    monkeypatch.setattr(
        "live.trader.generate_signal", lambda s, ind: {**LONG, "indicators_json": "{}"}
    )
    monkeypatch.setattr("live.trader.synthesize", lambda *args, **kwargs: None)
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "worker.db"))
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    woke = utc("2026-06-10T14:05Z") + pd.Timedelta(minutes=delay_minutes)
    monkeypatch.setattr("live.worker.datetime", SimpleNamespace(now=lambda tz: woke))
    monkeypatch.setattr("trades.alpaca_broker.now", woke.isoformat)
    TradingWorker(trader)
    minute_bars(trader, "2026-06-10T14:00Z", 5, "NVDA")
    trader.tick(woke)
    assert len(client.submitted) == orders
    with _connect(trader.db_path) as conn:
        reason = conn.execute("SELECT skip_reason FROM signals").fetchone()[0]
    assert reason == (None if orders else "stale_decision")


def run_briefly(worker, seconds):
    worker.start()
    time.sleep(seconds)
    worker.stop()


def test_unfinished_broker_recovery_is_not_retried_on_every_loop(tmp_path):
    # Alpaca allows 200 requests a minute; the loop turns five times a second.
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "worker.db"))
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    trader.tick = lambda: None
    calls = []
    broker.reconcile = lambda: calls.append(1) and False
    trader.record_worker_error(RuntimeError("database is locked"))
    run_briefly(TradingWorker(trader), 1.5)
    assert len(calls) == 1


def test_failing_heartbeat_keeps_its_interval(tmp_path):
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))
    calls = []

    def fail():
        calls.append(1)
        raise RuntimeError("disk is full")

    trader.tick = fail
    run_briefly(TradingWorker(trader), 1.5)
    assert len(calls) == 1


def test_missing_minutes_stay_visible_until_the_symbol_completes_a_bar(tmp_path):
    trader = LiveTrader(["AAA", "BBB", "CCC"], str(tmp_path / "worker.db"))
    minute_bars(trader, "2026-06-10T14:00Z", 5, "AAA")
    minute_bars(trader, "2026-06-10T14:00Z", 4, "BBB")  # CCC sent nothing at all
    trader.tick("2026-06-10T14:05:36Z")
    trader.tick("2026-06-10T14:05:41Z")
    row = status(trader)
    assert row["status"] == "incomplete"
    assert "BBB" in row["detail"] and "CCC" in row["detail"] and "AAA" not in row["detail"]
    for symbol in trader.symbols:
        minute_bars(trader, "2026-06-10T14:05Z", 5, symbol)
    trader.tick("2026-06-10T14:10:36Z")
    assert status(trader)["status"] == "running"


def test_pending_broker_exit_does_not_lift_the_legacy_block(tmp_path):
    client = BracketClient()
    client.cancel_mode = "pending"
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "worker.db"))
    broker.open_position(LONG, 0)
    broker.close_position("NVDA", 100, "session_close", 1)
    broker.blocked = "Legacy open positions have unknown execution scope; reconcile explicitly"
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    trader.tick("2026-06-10T14:01Z")
    assert broker.open_positions
    assert status(trader)["status"] == "blocked"
    assert "Legacy" in broker.blocked


def test_new_failure_reloads_durable_state_before_the_next_bar(tmp_path):
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "worker.db"))
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    trader.tick = lambda: None
    steps = []
    broker.reconcile = lambda: steps.append("recover") and False

    def fail(*args):
        steps.append("bar")
        raise RuntimeError("database is locked")

    trader.on_minute_bar = fail
    trader.record_worker_error(RuntimeError("database is locked"))
    worker = TradingWorker(trader)
    minute_bars(worker, "2026-06-10T14:00Z", 2, "NVDA")
    drain(worker)
    assert steps == ["recover", "bar", "recover", "bar"]


def test_raising_recovery_waits_and_keeps_queued_bars(tmp_path, monkeypatch):
    monkeypatch.setattr("live.worker.RETRY_SECONDS", 0.5)
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))
    recover = trader.recover_worker_error
    attempts = []

    def locked_twice():
        attempts.append(time.monotonic())
        if len(attempts) <= 2:
            raise RuntimeError("database is locked")
        recover()

    trader.recover_worker_error = locked_twice
    trader.record_worker_error(RuntimeError("database is locked"))
    worker = TradingWorker(trader)
    minute_bars(worker, "2026-06-10T14:00Z", 5)
    run_briefly(worker, 2)
    assert attempts[1] - attempts[0] >= 0.5
    assert [b["volume"] for b in trader.windows["AAA"]] == [50]


def test_shutdown_ends_while_recovery_keeps_raising(tmp_path):
    trader = LiveTrader(["AAA"], str(tmp_path / "worker.db"))

    def fail():
        raise RuntimeError("disk is full")

    trader.recover_worker_error = fail
    worker = TradingWorker(trader)
    minute_bars(worker, "2026-06-10T14:00Z", 1)
    run_briefly(worker, 0.3)
    assert not worker.thread.is_alive()


@pytest.mark.parametrize("backend", ["local", "alpaca"])
def test_engine_without_its_terminal_trades_on(tmp_path, monkeypatch, backend):
    # `run_live.py &`, then `disown` or `exit`: the engine lives on and every print fails.
    import run_live

    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr("live.trader.compute_indicators", lambda df: {"close": 100.0})
    monkeypatch.setattr(
        "live.trader.generate_signal",
        lambda s, ind: {**LONG, "ticker": s, "confidence": 0.9, "rr": 2, "indicators_json": "{}"},
    )
    monkeypatch.setattr("live.trader.synthesize", lambda *args, **kwargs: None)
    alerts = []
    monkeypatch.setattr("run_live.notify_event", lambda kind, p: alerts.append((kind, p["ticker"])))
    db = str(tmp_path / "worker.db")
    broker = AlpacaBroker(client=BracketClient(), db_path=db) if backend == "alpaca" else None
    trader = LiveTrader(["AAA", "BBB"], db, broker=broker)
    trader.on_event = run_live.on_event

    def gone(text):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr("sys.stdout", SimpleNamespace(write=gone, flush=lambda: None))
    for ts in ("2026-06-10T14:00Z", "2026-06-10T14:05Z"):
        now = utc(ts) + pd.Timedelta(minutes=5)
        monkeypatch.setattr("trades.alpaca_broker.now", now.isoformat)
        trader.process_batch({s: bar(ts) for s in trader.symbols})
    assert set(trader.broker.open_positions) == {"AAA", "BBB"}
    assert {("open", "AAA"), ("open", "BBB")} <= set(alerts)
