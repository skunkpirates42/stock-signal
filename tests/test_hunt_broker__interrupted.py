"""The journal fails between two steps of one order; a later heartbeat takes it up again."""

import contextlib
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import trades.alpaca_broker as module
from db.logger import _connect, init_db, log_signal
from live.trader import LiveTrader
from tests.test_alpaca_brackets import BracketClient, end_both_legs, setup
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker

DECIDED = datetime(2026, 10, 28, 15, 5, tzinfo=timezone.utc)


def locked(order_id):
    raise sqlite3.OperationalError("database is locked")


@pytest.mark.parametrize("minutes, sent", [(4, True), (6, False)])
def test_entry_kept_back_by_a_locked_journal_is_not_sent_long_after_its_decision(
    tmp_path, monkeypatch, minutes, sent
):
    path = str(tmp_path / "orders.db")
    init_db(path)
    signal = {**LONG, "decision_at": DECIDED.isoformat()}
    signal_id = log_signal(signal, DECIDED - timedelta(minutes=5), path)
    c = BracketClient()
    b = AlpacaBroker(client=c, db_path=path)

    with monkeypatch.context() as lock:
        # The intent is saved; the write that comes before the request fails.
        lock.setattr(b, "_submit", locked)
        with pytest.raises(sqlite3.OperationalError):
            b.open_position(signal, 0, signal_id)

    later = DECIDED + timedelta(minutes=minutes)
    monkeypatch.setattr(module, "now", lambda: later.isoformat())
    b.reconcile()
    assert b.reconcile(), b.blocked
    assert len(c.submitted) == sent and b.has_open("NVDA") == sent
    with _connect(path) as conn:
        reason = conn.execute("SELECT skip_reason FROM signals").fetchone()[0]
    assert reason == (None if sent else "stale_decision")


@pytest.mark.parametrize("sold_by_hand", [0, 40, 100])
def test_exit_kept_back_by_a_locked_journal_never_sells_shares_sold_by_hand_meanwhile(
    tmp_path, sold_by_hand
):
    c, b = setup(tmp_path)
    end_both_legs(c, b)
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    entry = c.submitted[0]
    with pytest.MonkeyPatch.context() as lock:
        lock.setattr(b, "_submit", locked)
        with pytest.raises(sqlite3.OperationalError):
            b.close_position("NVDA", 98, "LOSS", 1, exit_reason="stop")

    c.positions["NVDA"] -= sold_by_hand
    for second in range(0, 15, 5):
        trader.tick(f"2026-10-28T18:00:{second:02d}Z")
    if sold_by_hand:
        assert c.submitted == [entry] and c.positions["NVDA"] == 100 - sold_by_hand
        assert "mismatch" in b.blocked and b.open_positions["NVDA"]["remaining_shares"] == 100
    else:
        assert len(c.submitted) == 2 and c.positions["NVDA"] == 0
        assert b.blocked is None and not b.has_open("NVDA")


def test_exit_leaves_at_once_when_the_journal_works_after_a_second_failure(tmp_path):
    c, b = setup(tmp_path)
    end_both_legs(c, b)
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    with pytest.MonkeyPatch.context() as lock:
        lock.setattr(b, "_submit", locked)
        with pytest.raises(sqlite3.OperationalError):
            b.close_position("NVDA", 98, "LOSS", 1, exit_reason="stop")
    update, calls = module._update, []

    def locked_once(*args):
        calls.append(args)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        update(*args)

    with pytest.MonkeyPatch.context() as lock:
        lock.setattr(module, "_update", locked_once)
        with contextlib.suppress(sqlite3.OperationalError):  # the worker reports it and goes on
            trader.tick("2026-10-28T18:00:00Z")
    trader.tick("2026-10-28T18:00:05Z")
    assert c.positions["NVDA"] == 0 and len(c.submitted) == 2


@pytest.mark.parametrize("minutes, sent", [(5, True), (6, False)])
def test_entry_expires_during_the_initial_journal_write(tmp_path, monkeypatch, minutes, sent):
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "orders.db"))
    signal = {**LONG, "decision_at": DECIDED.isoformat()}
    signal_id = log_signal(signal, DECIDED - timedelta(minutes=5), broker.db_path)
    monkeypatch.setattr(module, "now", lambda: DECIDED.isoformat())
    save = broker._intent

    def pause_after_saving(*args, **kwargs):
        order = save(*args, **kwargs)
        later = DECIDED + timedelta(minutes=minutes)
        monkeypatch.setattr(module, "now", lambda: later.isoformat())
        return order

    monkeypatch.setattr(broker, "_intent", pause_after_saving)
    broker.open_position(signal, 0, signal_id)
    broker.reconcile()
    assert len(client.submitted) == sent
    with _connect(broker.db_path) as conn:
        reason = conn.execute("SELECT skip_reason FROM signals").fetchone()[0]
    assert reason == (None if sent else "stale_decision")
