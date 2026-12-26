"""Exits follow what the account holds, and stay inside the account's request limit."""

from datetime import datetime, timedelta, timezone

import pytest

import config
from live.trader import LiveTrader
from tests.test_alpaca_brackets import BracketClient
from tests.test_alpaca_broker import LONG, FakeClient, LegacyBroker, api_error
from trades.alpaca_broker import TERMINAL_ORDER_STATES, AlpacaBroker

STOP_BAR = {"open": 100, "high": 101, "low": 97, "close": 98, "volume": 1000}


def position_without_bracket(tmp_path, held):
    c = FakeClient()
    b = LegacyBroker(client=c, db_path=str(tmp_path / "orders.db"))
    b.open_position(LONG, 0)
    c.positions["NVDA"] = held
    b.reconcile()
    return c, b, LiveTrader(["NVDA"], b.db_path, broker=b)


@pytest.mark.parametrize("held", [0, 60])
def test_stop_never_sells_shares_the_account_does_not_hold(tmp_path, held):
    c, b, trader = position_without_bracket(tmp_path, held)
    trader.process_batch({"NVDA": {**STOP_BAR, "timestamp": "2026-10-28T18:00Z"}})
    trader.tick("2026-10-28T18:05:05Z")
    assert c.positions["NVDA"] == held
    assert b.open_positions["NVDA"]["remaining_shares"] == 100


def test_stop_sells_only_its_own_shares_when_the_account_holds_more(tmp_path):
    c, b, trader = position_without_bracket(tmp_path, 150)  # 50 bought by hand
    trader.process_batch({"NVDA": {**STOP_BAR, "timestamp": "2026-10-28T18:00Z"}})
    assert c.positions["NVDA"] == 50 and not b.open_positions


@pytest.mark.parametrize("held,left", [(-60, -60), (-150, -50)])
def test_stop_of_a_short_buys_back_only_shares_the_account_owes(tmp_path, held, left):
    c = FakeClient()
    b = LegacyBroker(client=c, db_path=str(tmp_path / "orders.db"))
    b.open_position({**LONG, "direction": "SHORT", "stop": 102.0, "target": 96.0}, 0)
    c.positions["NVDA"] = held
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    bar = {"open": 100, "high": 103, "low": 99, "close": 102, "volume": 1000}
    trader.process_batch({"NVDA": {**bar, "timestamp": "2026-10-28T18:00Z"}})
    assert c.positions["NVDA"] == left


def test_stop_waits_out_an_outage_and_then_exits_without_another_bar(tmp_path):
    c, b, trader = position_without_bracket(tmp_path, 100)
    c.fail = "positions"
    trader.process_batch({"NVDA": {**STOP_BAR, "timestamp": "2026-10-28T18:00Z"}})
    assert len(c.submitted) == 1
    c.fail = None
    trader.tick("2026-10-28T18:05:05Z")
    assert not c.positions["NVDA"] and not b.open_positions


@pytest.mark.parametrize("outage", ["positions", "entry lookup"])
def test_entry_filled_during_flatten_keeps_its_legs_until_the_position_is_confirmed(
    tmp_path, monkeypatch, outage
):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    c = BracketClient()
    c.next_state, c.cancel_mode = "new", "pending"
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "orders.db"))
    b.open_position(LONG, 0)
    entry = c.submitted[0]
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    trader.tick("2026-10-28T19:56:00Z")
    c.fill(entry, 100, 100.5)
    c.next_state, c.cancel_mode, c.fail = "filled", "confirm", outage
    lookup = c.get_order_by_id

    def entry_times_out(key, filter=None):
        if key == entry and c.fail == "entry lookup":
            raise TimeoutError("read timed out")
        return lookup(key)

    c.get_order_by_id = entry_times_out
    trader.tick("2026-10-28T19:56:05Z")
    assert {c.orders[entry + leg].status for leg in ("-limit", "-stop")} == {"new"}
    c.fail = None
    trader.tick("2026-10-28T19:56:10Z")
    trader.tick("2026-10-28T19:56:15Z")
    assert not b.open_positions and not c.positions["NVDA"]


class LimitedClient(BracketClient):
    """200 requests a minute; the stop is held and absent from the list of open orders."""

    now = 0

    def __init__(self):
        super().__init__()
        self.used = []

    def _use(self):
        self.used = [at for at in self.used if self.now - at < 60]
        if len(self.used) >= 200:
            raise api_error(429, "rate limit exceeded")
        self.used.append(self.now)

    def submit_order(self, order_data):
        self._use()
        order = super().submit_order(order_data)
        for leg in getattr(order, "legs", []):
            if leg.type == "stop":
                leg.status = "held"
        return order

    def get_orders(self, filter=None):
        self._use()
        idle = {*TERMINAL_ORDER_STATES, "held"}
        return [o for o in self.orders.values() if o.status not in idle][: filter.limit or 50]

    def get_order_by_id(self, key, filter=None):
        self._use()
        return super().get_order_by_id(key)

    get_order_by_client_id = get_order_by_id

    def cancel_order_by_id(self, key):
        self._use()
        super().cancel_order_by_id(key)

    def get_all_positions(self):
        self._use()
        return super().get_all_positions()

    def get_account(self):
        self._use()
        return super().get_account()


def test_whole_watchlist_is_flat_before_the_close_within_the_request_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    c = LimitedClient()
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "orders.db"))
    for ticker in config.WATCHLIST:
        b.open_position({**LONG, "ticker": ticker}, 0)
    trader = LiveTrader(config.WATCHLIST, b.db_path, broker=b)
    start = datetime(2026, 10, 28, 19, 53, tzinfo=timezone.utc)
    for c.now in range(0, 7 * 60, 5):
        trader.tick(start + timedelta(seconds=c.now))
        if c.now < 120:
            assert b.blocked is None  # entries stay possible with every position protected
    assert not b.open_positions and not any(c.positions.values())


def test_a_leg_missing_from_the_open_list_is_looked_up_by_id(tmp_path):
    c = LimitedClient()
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "orders.db"))
    for ticker in ("MSFT", "NVDA"):
        b.open_position({**LONG, "ticker": ticker}, 0)
    assert b.reconcile()
    c.fill(c.submitted[0] + "-stop", 100, 97)
    c.orders[c.submitted[0] + "-limit"].status = "canceled"
    c.fill(c.submitted[1] + "-limit", 40, 104, "partially_filled")
    c.orders[c.submitted[1] + "-stop"].qty = 60
    assert b.reconcile(), b.blocked
    assert {t: p["remaining_shares"] for t, p in b.open_positions.items()} == {"NVDA": 60}
