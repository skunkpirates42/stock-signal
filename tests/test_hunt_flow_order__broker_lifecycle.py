"""Broker answers in the order a real account can give them: signal, order, fills, restart."""

import pytest

from db.logger import _connect
from tests.test_alpaca_brackets import BracketClient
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
