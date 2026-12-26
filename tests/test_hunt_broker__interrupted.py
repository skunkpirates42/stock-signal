"""The journal fails between two steps of one order; a later heartbeat takes it up again."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import trades.alpaca_broker as module
from db.logger import _connect, init_db, log_signal
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker

DECIDED = datetime(2026, 10, 28, 15, 5, tzinfo=timezone.utc)


@pytest.mark.parametrize("minutes, sent", [(4, True), (8, False)])
def test_entry_kept_back_by_a_locked_journal_is_not_sent_long_after_its_decision(
    tmp_path, monkeypatch, minutes, sent
):
    path = str(tmp_path / "orders.db")
    init_db(path)
    signal = {**LONG, "decision_at": DECIDED.isoformat()}
    signal_id = log_signal(signal, DECIDED - timedelta(minutes=5), path)
    c = BracketClient()
    b = AlpacaBroker(client=c, db_path=path)

    def locked(order_id):
        raise sqlite3.OperationalError("database is locked")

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
