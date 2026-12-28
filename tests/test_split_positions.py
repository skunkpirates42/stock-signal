from datetime import date

import pandas as pd
import pytest

from data.sessions import utc
from data.splits import KNOWN_SPLITS, SplitHistoryError
from db.logger import _connect
from live.trader import LiveTrader
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker

SUBMITTED = "2026-06-09T19:45:00+00:00"
BEFORE = "2026-06-09T19:55:00+00:00"
AFTER = "2026-06-10T13:30:00+00:00"
BAR = {"timestamp": AFTER, "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1000}


@pytest.fixture
def split(monkeypatch):
    monkeypatch.setitem(KNOWN_SPLITS, "NVDA", {date(2026, 6, 10): "fixture"})


@pytest.fixture
def overnight(tmp_path, monkeypatch):
    client = BracketClient()
    client.next_state = "new"
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: SUBMITTED)
    broker = AlpacaBroker(client=client, db_path=tmp_path / "paper.db")
    broker.open_position(LONG, 0)
    parent = client.submitted[0]
    client.fill(parent, 100, 100)
    client.orders[parent].filled_at = BEFORE
    assert broker.reconcile()
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: AFTER)
    return client, AlpacaBroker(client=client, db_path=broker.db_path)


@pytest.mark.parametrize("quantity", [100, 1000, 10])
def test_split_blocks_flatten_and_preserves_resting_orders(split, overnight, quantity):
    client, broker = overnight
    client.positions["NVDA"] = quantity
    assert not broker.reconcile()
    assert "stock split" in broker.blocked
    assert not broker.safe_to_flatten
    broker.close_position("NVDA", 10, "session_close", 1)
    assert not client.cancels
    assert len(client.submitted) == 1
    assert broker.open_positions["NVDA"]["remaining_shares"] == 100


def test_overnight_surplus_without_a_registered_split_needs_reconciliation(overnight):
    client, broker = overnight
    client.positions["NVDA"] = 1000
    for leg in ("-limit", "-stop"):
        client.orders[client.submitted[0] + leg].status = "canceled"
    broker.reconcile()
    broker.close_position("NVDA", 10, "LOSS", 1, exit_reason="stop")
    assert "mismatch" in broker.blocked
    assert len(client.submitted) == 1


def test_post_split_broker_fill_does_not_book_raw_loss(split, overnight):
    client, broker = overnight
    parent = client.submitted[0]
    client.fill(parent + "-stop", 100, 10)
    client.orders[parent + "-stop"].filled_at = AFTER
    client.orders[parent + "-limit"].status = "canceled"
    assert not broker.reconcile()
    with _connect(broker.db_path) as conn:
        row = conn.execute("SELECT outcome,pnl FROM trades").fetchone()
        assert tuple(row) == ("OPEN", None)


def test_local_open_position_skips_recovered_and_streamed_split_bar(split, tmp_path):
    trader = LiveTrader(["NVDA"], tmp_path / "local.db")
    trader.broker.open_position({**LONG, "entry_at": BEFORE}, 0)
    assert not trader._exit_on_missed_bars("NVDA", [BAR])
    assert trader.process_batch({"NVDA": BAR}) == {}
    assert "stock split" in trader.broker.blocked
    assert trader.broker.has_open("NVDA")


def test_live_window_starts_fresh_on_split_day(split, tmp_path):
    trader = LiveTrader(["NVDA"], tmp_path / "local.db")
    trader.windows["NVDA"].append({**BAR, "timestamp": utc(BEFORE)})
    trader.process_batch({"NVDA": BAR})
    assert [bar["timestamp"] for bar in trader.windows["NVDA"]] == [utc(AFTER)]


def test_seed_rejects_stale_pre_split_only_data(split, tmp_path, monkeypatch):
    trader = LiveTrader(["NVDA"], tmp_path / "local.db")
    stale = pd.DataFrame([{**BAR, "timestamp": BEFORE}])
    monkeypatch.setattr("live.trader.get_bars", lambda *args: stale)
    with pytest.raises(SplitHistoryError):
        trader.seed()
    assert not trader.windows["NVDA"]


@pytest.mark.parametrize("fill_time", [AFTER, None])
def test_pre_split_bracket_first_filled_after_split_remains_unresolved(
    split, tmp_path, monkeypatch, fill_time
):
    client = BracketClient()
    client.next_state = "new"
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: SUBMITTED)
    broker = AlpacaBroker(client=client, db_path=tmp_path / "orders.db")
    broker.open_position(LONG, 0)
    parent = client.submitted[0]
    client.fill(parent, 100, 10)
    client.orders[parent].filled_at = fill_time
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: AFTER)
    assert not broker.reconcile()
    assert not broker.open_positions
    assert not client.cancels
    with _connect(broker.db_path) as conn:
        row = conn.execute("SELECT state, last_error FROM orders WHERE id=?", (parent,)).fetchone()
        assert row["state"] == "unresolved"
        assert "stock split" in row["last_error"]


def test_mapped_legacy_position_uses_creation_date_only_to_block_split(split, overnight):
    client, broker = overnight
    with _connect(broker.db_path) as conn:
        conn.execute("UPDATE trades SET entry_at=NULL, created_at=?", (BEFORE,))
    broker = AlpacaBroker(client=client, db_path=broker.db_path)
    assert not broker.reconcile()
    assert "stock split" in broker.blocked
    broker.close_position("NVDA", 10, "session_close", 1)
    assert not client.cancels
    assert broker.open_positions["NVDA"]["entry_at"] is None
