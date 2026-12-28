import pandas as pd
import pytest

import config
from data.sessions import utc
from db.logger import _connect, log_signal
from live.trader import LiveTrader
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from tests.test_hunt_flow_signal__skip_reason import candidate, complete_bar
from trades.alpaca_broker import AlpacaBroker


@pytest.mark.parametrize("close", ["2026-06-10T20:00Z", "2026-11-27T18:00Z"])
@pytest.mark.parametrize("policy,minutes", [("overnight", 5), ("flatten", 10)])
@pytest.mark.parametrize("offset,delay,allowed", [(5, 299, True), (5, 300, False), (0, 35, False)])
def test_paper_decision_respects_exchange_close(
    tmp_path, monkeypatch, close, policy, minutes, offset, delay, allowed
):
    monkeypatch.setattr(config, "SESSION_POLICY", policy)
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr("live.trader.compute_indicators", lambda df: {"close": 100.0})
    monkeypatch.setattr("live.trader.generate_signal", candidate)
    decision = utc(close) - pd.Timedelta(minutes=minutes + offset)
    checked_at = decision + pd.Timedelta(seconds=delay)
    monkeypatch.setattr("trades.alpaca_broker.now", checked_at.isoformat)
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "paper.db"))
    trader = LiveTrader(["AAA"], broker.db_path, broker=broker)
    trader.wall_clock = lambda: checked_at
    complete_bar(trader, decision - pd.Timedelta(minutes=5))
    assert len(client.requests) == int(allowed)
    with _connect(broker.db_path) as conn:
        reason = conn.execute("SELECT skip_reason FROM signals").fetchone()[0]
        assert reason == (None if allowed else "session_closing")
        if not allowed:
            assert not conn.execute("SELECT 1 FROM orders").fetchone()


@pytest.mark.parametrize("timestamped", [False, True])
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("policy,cutoff", [("overnight", "17:55"), ("flatten", "17:50")])
def test_unsent_paper_entry_rechecks_cutoff_after_journal_delay(
    tmp_path, monkeypatch, restart, policy, cutoff, timestamped
):
    monkeypatch.setattr(config, "SESSION_POLICY", policy)
    deadline = utc(f"2026-11-27T{cutoff}Z")
    decision = deadline - pd.Timedelta(minutes=5)
    monkeypatch.setattr("trades.alpaca_broker.now", decision.isoformat)
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "paper.db"))
    signal = LONG.copy()
    if timestamped:
        signal["decision_at"] = decision.isoformat()
    signal_id = log_signal(signal, decision - pd.Timedelta(minutes=5), broker.db_path)
    submit = broker._submit

    def delay_submission(order_id):
        monkeypatch.setattr("trades.alpaca_broker.now", deadline.isoformat)
        if not restart:
            submit(order_id)

    monkeypatch.setattr(broker, "_submit", delay_submission)
    broker.open_position(signal, 0, signal_id)
    resumed = AlpacaBroker(client=client, db_path=broker.db_path)
    assert resumed.reconcile()
    assert not client.requests
    with _connect(broker.db_path) as conn:
        assert conn.execute("SELECT state FROM orders").fetchone()[0] == "canceled"
        assert conn.execute("SELECT skip_reason FROM signals").fetchone()[0] == "session_closing"
