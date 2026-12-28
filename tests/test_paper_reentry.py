"""Reconciliation can record a paper close before the bar that contains it is processed."""

import pytest

import config
from db.logger import _connect, close_trade, log_trade_open
from live.trader import LiveTrader
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from tests.test_hunt_flow_signal__skip_reason import candidate
from trades.alpaca_broker import AlpacaBroker

BAR = {
    "timestamp": "2026-06-10T14:00:00Z",
    "open": 100,
    "high": 101,
    "low": 97,
    "close": 100,
    "volume": 100,
}


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr("live.trader.compute_indicators", lambda df: {"close": 100.0})
    monkeypatch.setattr("live.trader.generate_signal", candidate)
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: "2026-06-10T14:05:01+00:00")
    client = BracketClient()
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "paper.db"))
    return client, broker


@pytest.mark.parametrize("restart", [False, True])
def test_stop_reconciled_between_batches_prevents_reentry_only_on_its_bar(paper, restart):
    client, broker = paper
    client.next_state = "new"
    broker.open_position(LONG, 0)
    parent = client.submitted[0]
    client.fill(parent, 100, 100)
    client.orders[parent].filled_at = "2026-06-10T13:56:00Z"
    assert broker.reconcile()
    client.fill(parent + "-stop", 100, 97)
    client.orders[parent + "-stop"].filled_at = "2026-06-10T10:02:00-04:00"
    client.orders[parent + "-limit"].status = "canceled"
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    trader.tick("2026-06-10T14:03:00Z")
    assert not broker.has_open("NVDA")
    assert not broker.events
    if restart:
        broker = AlpacaBroker(client=client, db_path=broker.db_path)
        trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    assert trader.process_batch({"NVDA": BAR})["NVDA"]["skip_reason"] == "exited_this_bar"
    assert client.submitted == [parent]
    with _connect(broker.db_path) as conn:
        assert conn.execute("SELECT skip_reason FROM signals").fetchone()[0] == "exited_this_bar"
    next_bar = {**BAR, "timestamp": "2026-06-10T14:05:00Z"}
    assert trader.process_batch({"NVDA": next_bar})["NVDA"]["skip_reason"] is None
    assert len(client.submitted) == 2


@pytest.mark.parametrize(
    "exit_at,scope,blocked",
    [
        ("2026-06-10T13:59:59.999999Z", {}, False),
        ("2026-06-10T14:00:00Z", {}, True),
        ("2026-06-10T14:04:59.999999Z", {}, True),
        ("2026-06-10T14:05:00Z", {}, False),
        ("2026-06-10T14:02:00Z", {"ticker": "MSFT"}, False),
        ("2026-06-10T14:02:00Z", {"account": "other"}, False),
        ("2026-06-10T14:02:00Z", {"backend": "local"}, False),
        ("2026-06-10T14:02:00Z", {"source": "backtest"}, False),
    ],
)
def test_reentry_uses_fill_time_and_exact_execution_scope(paper, exit_at, scope, blocked):
    client, broker = paper
    position = {**LONG, "shares": 1, "backend": "alpaca", "account": broker.account, **scope}
    trade_id = log_trade_open(position, broker.db_path, scope.get("source", "live"))
    close_trade(trade_id, {"exit_at": exit_at, "outcome": "LOSS", "exit_price": 97}, broker.db_path)
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    signal = trader.process_batch({"NVDA": BAR})["NVDA"]
    assert signal["skip_reason"] == ("exited_this_bar" if blocked else None)
    assert len(client.submitted) == (0 if blocked else 1)
