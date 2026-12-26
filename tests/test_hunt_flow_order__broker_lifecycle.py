"""Broker answers in the order a real account can give them: signal, order, fills, restart."""

from datetime import datetime, timezone

import pytest

from dashboard.position_state import position_state
from db.logger import _connect, init_db
from scripts.tag_existing_sources import tag
from tests.test_alpaca_brackets import BracketClient, setup
from tests.test_alpaca_broker import LONG
from trades.alpaca_broker import AlpacaBroker


@pytest.mark.parametrize("first_exit", [40, 60])
def test_exit_seen_before_the_rest_of_its_entry_leaves_no_phantom_shares(tmp_path, first_exit):
    c = BracketClient()
    c.next_state, c.partial_qty = "partially_filled", 60
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "orders.db"))
    b.open_position(LONG, 0)
    parent = c.submitted[0]
    # Between two ticks the entry completes and the target starts to fill, and the lookup of
    # the entry times out while the lookup of the target succeeds.
    c.fill(parent, 100, 101)
    c.fill(parent + "-limit", first_exit, 104, "partially_filled")
    lookup = c.get_order_by_id

    def entry_times_out(key, filter=None):
        if key == parent:
            raise TimeoutError("read timed out")
        return lookup(key)

    c.get_order_by_id = entry_times_out
    assert not b.reconcile()

    c.get_order_by_id = lookup
    c.fill(parent + "-limit", 100, 104)
    c.orders[parent + "-stop"].status = "canceled"
    for _ in range(2):
        b = AlpacaBroker(client=c, db_path=b.db_path)
        b.reconcile()

    assert b.blocked is None and not b.open_positions
    with _connect(b.db_path) as conn:
        trade = dict(conn.execute("SELECT * FROM trades").fetchone())
    assert (trade["remaining_shares"], trade["outcome"], trade["pnl"]) == (0, "WIN", 300)


@pytest.mark.parametrize("held, blocked", [(10, False), (4, True)])
def test_mapped_legacy_position_closes_through_the_broker(tmp_path, held, blocked):
    """Rows older than execution scopes have neither a remaining quantity nor an entry time."""
    path = str(tmp_path / "legacy.db")
    init_db(path)
    with _connect(path) as conn:
        trade_id = conn.execute(
            "INSERT INTO trades (ticker,direction,entry,stop,target,shares,outcome,created_at) "
            "VALUES ('AAA','LONG',100,98,104,10,'OPEN','2026-01-05T15:00:00+00:00')"
        ).lastrowid
    scope = {"source": "live", "backend": "alpaca", "account": "test-account"}
    mapping = {"table": "trades", "id": trade_id, **scope, "evidence": "account statement"}
    tag(path, [mapping], dry_run=False)
    c = BracketClient()
    c.positions["AAA"] = held
    c.next_state = "partially_filled"
    c.partial_qty, c.next_price = 4, 98
    b = AlpacaBroker(client=c, db_path=path)

    assert b.reconcile() is not blocked, b.blocked
    if blocked:
        assert "exposure mismatch" in b.blocked
        return
    b.close_position("AAA", 98, "LOSS", 3, exit_reason="stop")
    assert b.open_positions["AAA"]["remaining_shares"] == 6
    c.fill(c.submitted[0], 10, 98)
    assert b.reconcile(), b.blocked

    with _connect(path) as conn:
        trade = dict(conn.execute("SELECT * FROM trades").fetchone())
    assert (trade["outcome"], trade["pnl"], trade["remaining_shares"]) == ("LOSS", -20, 0)
    assert trade["elapsed_seconds"] is None


def test_exit_fill_keeps_its_time_while_the_rest_of_the_order_works(tmp_path, monkeypatch):
    clock = iter(f"2026-03-10T{15 + n // 60}:{n % 60:02d}:00+00:00" for n in range(300))
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: next(clock))
    c, b = setup(tmp_path)
    target = c.submitted[0] + "-limit"
    c.fill(target, 40, 104, "partially_filled")
    c.orders[c.submitted[0] + "-stop"].qty = 60
    b.reconcile()
    first = position_state(b.db_path)["exit_fills"][0]
    assert first["filled_at"] >= "2026-03-10T15"

    AlpacaBroker(client=c, db_path=b.db_path).reconcile()
    later = position_state(b.db_path)["exit_fills"][0]
    assert later["filled_at"] == first["filled_at"] < later["updated_at"]

    c.fill(target, 100, 104)
    c.orders[target].filled_at = datetime(2026, 3, 10, 14, 30, tzinfo=timezone.utc)
    b.reconcile()  # The stream was down when the rest filled; the broker knows the time.
    done = position_state(b.db_path)["exit_fills"][0]
    assert done["filled_at"] == "2026-03-10T14:30:00+00:00"


def test_exit_fills_are_listed_by_fill_time_and_an_unrecorded_time_stays_unknown(tmp_path):
    c, b = setup(tmp_path)
    b.open_position({**LONG, "ticker": "MSFT"}, 0)
    times = {"NVDA": 15, "MSFT": 14}  # NVDA fills last, but MSFT is looked up last.
    for parent, hour in zip(c.submitted, times.values(), strict=True):
        c.fill(parent + "-stop", 100, 98)
        c.orders[parent + "-stop"].filled_at = datetime(2026, 3, 10, hour, tzinfo=timezone.utc)
        c.orders[parent + "-limit"].status = "canceled"
    b.reconcile()
    fills = position_state(b.db_path)["exit_fills"]
    assert [f["ticker"] for f in fills] == ["NVDA", "MSFT"]
    assert fills[0]["updated_at"] < fills[1]["updated_at"]

    with _connect(b.db_path) as conn:  # as written by an engine from before filled_at
        conn.execute("UPDATE orders SET payload_json=json_remove(payload_json,'$.filled_at')")
    assert [f["filled_at"] for f in position_state(b.db_path)["exit_fills"]] == [None, None]


def test_account_with_only_closed_trades_can_be_selected(tmp_path):
    """/positions shows Alpaca trades of the selected account only, so it must be listed."""
    path = str(tmp_path / "legacy.db")
    init_db(path)
    with _connect(path) as conn:
        trade_id = conn.execute(
            "INSERT INTO trades (ticker,direction,entry,stop,target,shares,outcome,pnl,created_at) "
            "VALUES ('AAA','LONG',100,98,104,10,'WIN',40,'2026-01-05T15:00:00+00:00')"
        ).lastrowid
    account = "3f0c1f9e-5a7b-4a50-9d1e-0c2a8a1b2c3d"
    scope = {"source": "live", "backend": "alpaca", "account": account}
    mapping = {"table": "trades", "id": trade_id, **scope, "evidence": "account statement"}
    tag(path, [mapping], dry_run=False)
    listed = position_state(path)["accounts"]
    # Nothing was ever observed for it, which must not read as an empty account.
    assert [(a["account"], a["status"]) for a in listed] == [(account, "unavailable")]
