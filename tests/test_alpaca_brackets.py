"""Broker-confirmed bracket lifecycle; all requests stay inside the fake client."""

from types import SimpleNamespace as NS

import pytest

from db.logger import _connect
from tests.test_alpaca_broker import LONG, FakeClient, LegacyBroker, api_error
from trades.alpaca_broker import AlpacaBroker


class BracketClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.requests = []
        self.cancels = []
        self.cancel_mode = "confirm"

    def submit_order(self, order_data):
        self.requests.append(order_data)
        lost = self.fail == "after"
        if lost:
            self.fail = None
        order = super().submit_order(order_data)
        if getattr(order_data.order_class, "value", None) == "bracket":
            order.legs = []
            for kind in ("limit", "stop"):
                key = order.id + "-" + kind
                leg = NS(
                    id=key,
                    type=kind,
                    status="new",
                    qty=order_data.qty,
                    filled_qty="0",
                    filled_avg_price=None,
                    filled_at=None,
                    symbol=order.symbol,
                    sign=-order.sign,
                )
                order.legs.append(leg)
                self.orders[key] = leg
        if lost:
            self.fail = "after"
            raise TimeoutError("accepted but response lost")
        return order

    def get_order_by_id(self, key, filter=None):
        return self.orders[key]

    def cancel_order_by_id(self, key):
        self.cancels.append(key)
        if self.cancel_mode == "timeout":
            raise TimeoutError("cancel uncertain")
        if self.cancel_mode == "confirm":
            self.orders[key].status = "canceled"


def setup(tmp_path, direction="LONG"):
    c = BracketClient()
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "brackets.db"))
    signal = (
        LONG
        if direction == "LONG"
        else {**LONG, "direction": "SHORT", "stop": 102.0, "target": 96.0}
    )
    b.open_position(signal, 0)
    return c, b


@pytest.mark.parametrize("direction", ["LONG", "SHORT"])
@pytest.mark.parametrize("kind,price", [("stop", 97.0), ("limit", 105.0)])
def test_confirmed_leg_fill_between_bars_restart_once(tmp_path, direction, kind, price):
    c, b = setup(tmp_path, direction)
    req = c.requests[0]
    assert req.order_class.value == "bracket" and req.time_in_force.value == "gtc"
    assert req.stop_loss.limit_price is None
    assert req.stop_loss.stop_price == (98 if direction == "LONG" else 102)
    assert req.take_profit.limit_price == (104 if direction == "LONG" else 96)
    assert b.reconcile()  # Resting legs do not globally block new entries.
    parent = c.submitted[0]
    c.fill(parent + "-" + kind, 100, price)
    c.orders[parent + ("-limit" if kind == "stop" else "-stop")].status = "canceled"
    b = AlpacaBroker(client=c, db_path=b.db_path)
    assert b.reconcile()
    assert not b.has_open("NVDA")
    assert len(b.events) == 1 and b.events[0][0] == "close"
    assert b.events[0][1]["exit_price"] == price
    assert b.events[0][1]["exit_reason"] == ("stop" if kind == "stop" else "target")
    b.reconcile()
    assert len(b.events) == 1 and len(c.submitted) == 1


def test_no_bar_triggered_duplicate_and_cancel_confirmation_before_flatten(tmp_path):
    c, b = setup(tmp_path)
    assert b.close_position("NVDA", 98, "LOSS", 1, exit_reason="stop") is None
    assert len(c.submitted) == 1 and not c.cancels
    c.cancel_mode = "pending"
    b.close_position("NVDA", 100, "session_close", 1)
    assert len(c.submitted) == 1
    c.cancel_mode = "confirm"
    b.close_position("NVDA", 100, "session_close", 1)
    assert len(c.submitted) == 1
    b = AlpacaBroker(client=c, db_path=b.db_path)
    b.close_position("NVDA", 100, "session_close", 1)
    assert len(c.submitted) == 2 and not b.has_open("NVDA")


def test_leg_fills_during_cancel_never_sends_market_exit(tmp_path):
    c, b = setup(tmp_path)
    c.cancel_mode = "timeout"
    b.close_position("NVDA", 100, "session_close", 1)
    parent = c.submitted[0]
    c.fill(parent + "-stop", 100, 97)
    c.orders[parent + "-limit"].status = "canceled"
    b.close_position("NVDA", 100, "session_close", 1)
    assert len(c.submitted) == 1 and not b.has_open("NVDA")


def test_partial_target_then_resized_stop_cumulative_accounting(tmp_path):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    c.fill(parent + "-limit", 40, 104, "partially_filled")
    c.orders[parent + "-stop"].qty = 60
    assert b.reconcile()
    assert b.reconcile()
    assert b.open_positions["NVDA"]["remaining_shares"] == 60
    c.orders[parent + "-limit"].status = "canceled"
    c.fill(parent + "-stop", 60, 98)
    assert b.reconcile()
    with _connect(b.db_path) as conn:
        trade = conn.execute("SELECT * FROM trades").fetchone()
        assert trade["pnl"] == -10 and trade["remaining_shares"] == 0


def test_lost_entry_response_discovers_children_after_restart(tmp_path):
    c = BracketClient()
    c.fail = "after"
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "brackets.db"))
    b.open_position(LONG, 0)
    c.fail = None
    b = AlpacaBroker(client=c, db_path=b.db_path)
    assert b.reconcile()
    b.reconcile()
    assert len(b._orders()) == 3 and len(c.submitted) == 1


def test_missing_legs_and_double_fill_block_new_entries(tmp_path):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    c.fill(parent + "-limit", 100, 104)
    c.fill(parent + "-stop", 100, 98)
    assert not b.reconcile()
    assert len(c.submitted) == 1
    assert b.open_position({**LONG, "ticker": "MSFT"}, 1) is None


@pytest.mark.parametrize("target_qty, pnl", [(100, 350.0), (60, 110.0)])
def test_both_legs_filling_blocks_only_until_the_extra_shares_are_bought_back(
    tmp_path, target_qty, pnl
):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    c.fill(parent + "-limit", target_qty, 104, "filled" if target_qty == 100 else "canceled")
    c.fill(parent + "-stop", 100, 98)
    c.orders[parent + "-limit"].filled_at = "2026-06-10T14:20:00Z"
    c.orders[parent + "-stop"].filled_at = "2026-06-10T14:20:30Z"
    for _ in range(2):
        assert not b.reconcile() and "exposure mismatch" in b.blocked
    # Only the shares it had, bought at 100.5: 60 x 3.5 - 40 x 2.5 after a partial target.
    with _connect(b.db_path) as conn:
        trade = conn.execute("SELECT * FROM trades").fetchone()
        assert (trade["outcome"], trade["pnl"], trade["remaining_shares"]) == ("WIN", pnl, 0)
        extra = conn.execute("SELECT * FROM orders WHERE id LIKE '%-stop'").fetchone()
        assert extra["filled_qty"] == 100 and f"{target_qty} of 100" in extra["last_error"]
    assert [kind for kind, _ in b.events] == ["open", "close"]

    c.positions["NVDA"] = 0  # bought back by hand
    b = AlpacaBroker(client=c, db_path=b.db_path)
    assert b.reconcile(), b.blocked
    assert b.open_position({**LONG, "ticker": "MSFT"}, 1)


def test_stop_filling_in_steps_past_a_partial_target_ends_the_trade_as_a_stop(tmp_path):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    c.fill(parent + "-limit", 60, 104, "canceled")
    c.fill(parent + "-stop", 20, 98, "partially_filled")
    b.reconcile()
    assert b.open_positions["NVDA"]["remaining_shares"] == 20
    c.fill(parent + "-stop", 50, 98, "partially_filled")
    # The account can report the extra sale a moment after the order does.
    c.positions["NVDA"] = 0
    assert not b.reconcile()
    c.fill(parent + "-stop", 100, 98)
    b.reconcile()
    with _connect(b.db_path) as conn:
        trade = conn.execute("SELECT * FROM trades").fetchone()
    assert (trade["pnl"], trade["remaining_shares"], trade["exit_reason"]) == (110, 0, "stop")


def test_rounding_and_invalid_levels_never_submit(tmp_path):
    c = BracketClient()
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "brackets.db"))
    b.open_position({**LONG, "stop": 99.9999}, 0)
    assert not c.submitted
    b.open_position({**LONG, "stop": 98.1234, "target": 104.5678}, 0)
    assert c.requests[0].stop_loss.stop_price == 98.12
    assert c.requests[0].take_profit.limit_price == 104.57


def test_missing_children_blocks_until_nested_discovery(tmp_path):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    legs = c.orders[parent].legs
    with _connect(b.db_path) as conn:
        conn.execute("DELETE FROM orders WHERE purpose='exit'")
    c.orders[parent].legs = []
    assert not b.reconcile()
    assert "protection incomplete" in b.blocked
    c.orders[parent].legs = legs
    assert b.reconcile()
    assert len(b._orders()) == 3


def test_partial_entry_remains_blocked_then_full_fill_links_children(tmp_path):
    c = BracketClient()
    c.next_state = "partially_filled"
    c.partial_qty = 25
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "brackets.db"))
    b.open_position(LONG, 0)
    assert not b.reconcile()
    assert b.open_positions["NVDA"]["remaining_shares"] == 25
    c.fill(c.submitted[0], 100, 100.5)
    assert b.reconcile()
    assert b.open_positions["NVDA"]["remaining_shares"] == 100
    assert all(o["trade_id"] == b.open_positions["NVDA"]["db_id"] for o in b._orders())


def test_heartbeat_reconciles_exit_without_any_market_bar(tmp_path):
    from live.trader import LiveTrader

    c, b = setup(tmp_path)
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    parent = c.submitted[0]
    c.fill(parent + "-stop", 100, 97)
    c.orders[parent + "-limit"].status = "canceled"
    trader.tick("2026-10-28T18:01Z")
    assert not b.open_positions and len(c.submitted) == 1


def test_pending_flatten_survives_restart_and_policy_change(tmp_path, monkeypatch):
    import config
    from live.trader import LiveTrader

    c, b = setup(tmp_path)
    b.close_position("NVDA", 100, "session_close", 1)
    b = AlpacaBroker(client=c, db_path=b.db_path)
    assert b.open_positions["NVDA"]["pending_exit"]["reason"] == "session_close"
    monkeypatch.setattr(config, "SESSION_POLICY", "overnight")
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    trader.tick("2026-10-29T14:01Z")
    assert len(c.submitted) == 2 and not b.open_positions


def test_flatten_does_not_race_undiscovered_children(tmp_path):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    with _connect(b.db_path) as conn:
        conn.execute("DELETE FROM orders WHERE purpose='exit'")
    c.orders[parent].legs = []
    b.close_position("NVDA", 100, "session_close", 1)
    assert len(c.submitted) == 1 and b.blocked


def test_canceled_partial_entry_is_not_considered_protected(tmp_path):
    c = BracketClient()
    c.next_state = "partially_filled"
    c.partial_qty = 25
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "brackets.db"))
    b.open_position(LONG, 0)
    c.orders[c.submitted[0]].status = "canceled"
    assert not b.reconcile()
    assert "protection incomplete" in b.blocked


@pytest.mark.parametrize("qty", [1, 99, 101, None, 1.5])
def test_inconsistent_protective_quantity_blocks_entries(tmp_path, qty):
    c, b = setup(tmp_path)
    c.orders[c.submitted[0] + "-stop"].qty = qty
    assert not b.reconcile()
    assert b.open_position({**LONG, "ticker": "MSFT"}, 1) is None
    assert len(c.submitted) == 1


@pytest.mark.parametrize("direction", ["LONG", "SHORT"])
@pytest.mark.parametrize("open_price,low,high", [(100, 95, 105), (95, 94, 96), (105, 104, 106)])
def test_touch_tie_and_gap_bars_never_duplicate_bracket_exit(
    tmp_path, direction, open_price, low, high
):
    from live.trader import LiveTrader

    c, b = setup(tmp_path, direction)
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    trader.process_batch(
        {
            "NVDA": dict(
                timestamp="2026-10-28T18:00Z",
                open=open_price,
                low=low,
                high=high,
                close=open_price,
                volume=100,
            )
        }
    )
    assert len(c.submitted) == 1 and not c.cancels
    assert b.open_positions["NVDA"]["remaining_shares"] == 100


@pytest.mark.parametrize("direction", ["LONG", "SHORT"])
@pytest.mark.parametrize("cancel_mode", ["pending", "timeout"])
@pytest.mark.parametrize("fill_qty", [0, 25, 100])
def test_unfilled_session_flatten_survives_restart_and_fill_race(
    tmp_path, monkeypatch, direction, cancel_mode, fill_qty
):
    import config
    from live.trader import LiveTrader

    c = BracketClient()
    c.next_state = "new"
    c.cancel_mode = cancel_mode
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "flatten.db"))
    signal = (
        LONG
        if direction == "LONG"
        else {**LONG, "direction": "SHORT", "stop": 102.0, "target": 96.0}
    )
    b.open_position(signal, 0)
    parent = c.submitted[0]
    assert not b.open_positions
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    trader.tick("2026-10-28T19:56:00Z")
    assert parent in c.cancels
    assert len(c.submitted) == 1
    # Restart after an unconfirmed cancellation, possibly with a racing fill.
    if fill_qty:
        c.fill(parent, fill_qty, 100.5, "filled" if fill_qty == 100 else "partially_filled")
    c.cancel_mode = "confirm"
    c.next_state = "filled"
    monkeypatch.setattr(config, "SESSION_POLICY", "overnight")
    b = AlpacaBroker(client=c, db_path=b.db_path)
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    for _ in range(3):
        trader.tick("2026-10-29T13:31:00Z")
    assert not b.open_positions
    assert not b.has_open("NVDA")
    assert not c.get_all_positions()
    assert len(c.submitted) == (2 if fill_qty else 1)
    if fill_qty:
        assert c.requests[-1].qty == fill_qty
        with _connect(b.db_path) as conn:
            row = conn.execute("SELECT * FROM trades").fetchone()
            assert row["remaining_shares"] == 0 and row["exit_reason"] == "session_close"


def test_session_flatten_cancels_unsent_entry_without_submitting(tmp_path, monkeypatch):
    import config
    from live.trader import LiveTrader

    c = BracketClient()
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "unsent.db"))
    b._intent("NVDA", "entry", 100, {**LONG, "entry_bar": 0, "execution_policy": "bracket_v1"})
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    LiveTrader(["NVDA"], b.db_path, broker=b).tick("2026-10-28T19:56:00Z")
    assert not c.requests and not c.cancels
    assert b._orders()[0]["state"] == "canceled"


def test_session_flatten_resolves_lost_entry_response_without_resubmitting(tmp_path, monkeypatch):
    import config
    from live.trader import LiveTrader

    c = BracketClient()
    c.next_state = "new"
    c.fail = "after"
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "lost.db"))
    b.open_position(LONG, 0)
    c.fail = None
    b = AlpacaBroker(client=c, db_path=b.db_path)
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    trader.tick("2026-10-28T19:56:00Z")
    assert c.cancels == [c.submitted[0]]
    trader.tick("2026-10-28T19:56:01Z")
    trader.tick("2026-10-28T19:56:02Z")
    assert len(c.submitted) == 1 and c.submitted[0] in c.cancels
    assert not b.has_open("NVDA")


def _hold(c, b, *tickers):
    for ticker in tickers:
        b.open_position({**LONG, "ticker": ticker}, 0)
    assert b.reconcile()


def _flatten(c, b, monkeypatch, ticks=4):
    import config
    from live.trader import LiveTrader

    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    trader = LiveTrader(["AAPL", "MSFT", "NVDA"], b.db_path, broker=b)
    for second in range(ticks):
        trader.tick(f"2026-10-28T19:56:{second * 5:02d}Z")


def test_flatten_exits_a_position_while_another_order_is_unresolved(tmp_path, monkeypatch):
    c = BracketClient()
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "flatten.db"))
    _hold(c, b, "NVDA", "MSFT")
    c.fail = "before"
    b.open_position({**LONG, "ticker": "AAPL"}, 0)
    c.fail = None
    _flatten(c, b, monkeypatch)
    assert not b.open_positions and not c.get_all_positions()
    assert len(c.submitted) == 4  # two entries, one exit each
    assert b.blocked  # the unknown AAPL order still stops new entries


def test_flatten_keeps_protection_when_exposure_is_not_confirmed(tmp_path, monkeypatch):
    c = BracketClient()
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "flatten.db"))
    _hold(c, b, "NVDA", "MSFT")
    c.positions["NVDA"] = 60  # 40 shares sold by hand
    _flatten(c, b, monkeypatch)
    assert set(b.open_positions) == {"NVDA"}
    parent = c.submitted[0]
    assert {c.orders[parent + leg].status for leg in ("-limit", "-stop")} == {"new"}
    assert c.positions == {"NVDA": 60, "MSFT": 0}


def test_flatten_retries_an_exit_the_broker_refused(tmp_path, monkeypatch):
    c, b = setup(tmp_path)
    _flatten(c, b, monkeypatch, ticks=1)  # both legs canceled
    c.fail = api_error(403, "insufficient qty available for order")
    _flatten(c, b, monkeypatch, ticks=1)
    assert b.open_positions["NVDA"]["remaining_shares"] == 100
    c.fail = None
    _flatten(c, b, monkeypatch, ticks=2)
    assert not b.open_positions and not c.get_all_positions()
    assert len(c.submitted) == 2


@pytest.mark.parametrize("bracket", [True, False])
def test_flatten_leaves_a_working_exit_alone(tmp_path, monkeypatch, bracket):
    c = BracketClient()
    b = (AlpacaBroker if bracket else LegacyBroker)(client=c, db_path=str(tmp_path / "exit.db"))
    b.open_position(LONG, 0)
    c.next_state = "new"
    _flatten(c, b, monkeypatch, ticks=4)
    exit_order = c.submitted[-1]
    c.fill(exit_order, 40, 100, "partially_filled")
    _flatten(c, b, monkeypatch, ticks=2)
    assert len(c.submitted) == 2 and exit_order not in c.cancels
    c.fill(exit_order, 100, 100)
    _flatten(c, b, monkeypatch, ticks=1)
    assert not b.open_positions and not c.get_all_positions()


def test_accepted_entry_blocks_other_entries_until_it_fills(tmp_path):
    c = BracketClient()
    c.next_state = "accepted"
    b = AlpacaBroker(client=c, db_path=str(tmp_path / "entry.db"))
    b.open_position(LONG, 0)
    assert not b.reconcile()
    assert b.open_position({**LONG, "ticker": "MSFT"}, 0) is None
    c.fill(c.submitted[0], 100, 100.5)
    c.next_state = "filled"
    assert b.reconcile(), b.blocked
    assert b.open_position({**LONG, "ticker": "MSFT"}, 0)


def test_flatten_keeps_protection_when_positions_become_unreadable(tmp_path, monkeypatch):
    c, b = setup(tmp_path)
    assert b.reconcile()  # exposure was confirmed before the outage
    c.fail = "positions"
    _flatten(c, b, monkeypatch, ticks=2)
    assert not c.cancels
    c.fail = None
    _flatten(c, b, monkeypatch)
    assert not b.open_positions and len(c.submitted) == 2


def end_both_legs(c, b):
    parent = c.submitted[0]
    c.orders[parent + "-stop"].status = "canceled"
    c.orders[parent + "-limit"].status = "expired"
    b.reconcile()
    return parent


@pytest.mark.parametrize("reason,bar", [("stop", (99, 97)), ("target", (105, 101))])
def test_bar_exits_at_market_once_both_legs_ended_without_a_fill(tmp_path, reason, bar):
    from live.trader import LiveTrader

    c, b = setup(tmp_path)
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    end_both_legs(c, b)
    high, low = bar
    trader.process_batch(
        {
            "NVDA": {
                "timestamp": "2026-10-28T18:00Z",
                "open": 100,
                "high": high,
                "low": low,
                "close": 100,
                "volume": 1000,
            }
        }
    )
    assert len(c.submitted) == 2 and not b.has_open("NVDA")
    with _connect(b.db_path) as conn:
        assert conn.execute("SELECT exit_reason FROM trades").fetchone()[0] == reason


@pytest.mark.parametrize("live_leg", ["-stop", "-limit"])
def test_no_market_exit_while_one_leg_still_rests(tmp_path, live_leg):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    ended = "-limit" if live_leg == "-stop" else "-stop"
    c.orders[parent + ended].status = "canceled"
    b.reconcile()
    assert b.close_position("NVDA", 98, "LOSS", 1, exit_reason="stop") is None
    assert len(c.submitted) == 1


def test_no_market_exit_when_the_broker_does_not_hold_the_shares(tmp_path):
    c, b = setup(tmp_path)
    parent = c.submitted[0]
    c.positions["NVDA"] = 0
    end_both_legs(c, b)
    assert b.close_position("NVDA", 98, "LOSS", 1, exit_reason="stop") is None
    assert c.submitted == [parent]


@pytest.mark.parametrize("times_out", [False, True])
def test_parent_fill_during_cancel_keeps_protection_until_exposure_is_confirmed(
    tmp_path, monkeypatch, times_out
):
    import config
    from live.trader import LiveTrader

    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    client = BracketClient()
    client.next_state = "new"
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "orders.db"))
    broker.open_position(LONG, 0)
    parent = client.submitted[0]
    cancel = client.cancel_order_by_id

    def fill_during_cancel(key):
        if key != parent:
            return cancel(key)
        client.fill(key, 100, 100.5)
        client.fail = "positions"
        if times_out:
            raise TimeoutError("cancel timed out")

    monkeypatch.setattr(client, "cancel_order_by_id", fill_during_cancel)
    trader = LiveTrader(["NVDA"], broker.db_path, broker=broker)
    trader.tick("2026-10-28T19:56:00Z")
    trader.tick("2026-10-28T19:56:05Z")
    assert client.positions["NVDA"] == 100
    assert [client.orders[parent + leg].status for leg in ("-stop", "-limit")] == ["new", "new"]

    client.fail = None
    client.next_state = "filled"
    for second in (10, 15, 20):
        trader.tick(f"2026-10-28T19:56:{second}Z")
    assert client.positions["NVDA"] == 0
    assert len(client.submitted) == 2


def test_overfill_allocates_only_the_new_fills_to_the_remaining_shares(tmp_path):
    client, broker = setup(tmp_path)
    parent = client.submitted[0]
    client.fill(parent + "-limit", 60, 104, "canceled")
    client.fill(parent + "-stop", 20, 98, "partially_filled")
    broker.reconcile()
    client.fill(parent + "-stop", 100, (20 * 98 + 80 * 96) / 100)
    assert not broker.reconcile()
    client.positions["NVDA"] = 0
    assert broker.reconcile()
    with _connect(broker.db_path) as conn:
        trade = conn.execute("SELECT pnl, exit_price FROM trades").fetchone()
        stop = conn.execute(
            "SELECT filled_qty, applied_qty, fill_price FROM orders WHERE broker_id=?",
            (parent + "-stop",),
        ).fetchone()
    assert tuple(trade) == (70, 101.2)
    assert tuple(stop) == (100, 40, 96.4)


def test_pending_partial_entry_retains_legs_until_parent_cancellation_is_confirmed(
    tmp_path, monkeypatch
):
    client = BracketClient()
    client.next_state = "partially_filled"
    client.partial_qty = 25
    client.cancel_mode = "pending"
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "orders.db"))
    broker.open_position(LONG, 0)
    parent = client.submitted[0]
    _flatten(client, broker, monkeypatch, ticks=2)
    assert set(client.cancels) == {parent}
    client.fill(parent, 100, 100.5)
    client.partial_qty = None
    client.cancel_mode = "confirm"
    client.next_state = "filled"
    _flatten(client, broker, monkeypatch)
    assert client.positions["NVDA"] == 0
    assert client.requests[-1].qty == 100


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("stop_qty,expected_pnl,reason", [(100, -250, "stop"), (60, -10, "target")])
def test_bracket_exit_uses_fill_time_even_when_target_is_listed_first(
    tmp_path, nested, stop_qty, expected_pnl, reason
):
    client, broker = setup(tmp_path)
    parent = client.submitted[0]
    if nested:
        with _connect(broker.db_path) as conn:
            conn.execute("DELETE FROM orders WHERE purpose='exit'")
    client.fill(parent + "-stop", stop_qty, 98, "filled" if stop_qty == 100 else "canceled")
    client.fill(parent + "-limit", 100, 104)
    client.orders[parent + "-stop"].filled_at = "2026-06-10T14:20:00Z"
    client.orders[parent + "-limit"].filled_at = "2026-06-10T10:20:30-04:00"
    assert not broker.reconcile()
    assert [event for event, _ in broker.events] == ["open", "close"]
    closed = broker.events[-1][1]
    assert (closed["pnl"], closed["exit_reason"]) == (expected_pnl, reason)
    restarted = AlpacaBroker(client=client, db_path=broker.db_path)
    assert not restarted.reconcile() and not restarted.events
    assert "exposure mismatch" in restarted.blocked
    quantities = {row["broker_id"]: row["applied_qty"] for row in restarted._orders()}
    assert quantities[parent + "-stop"] == stop_qty
    assert quantities[parent + "-limit"] == 100 - stop_qty


@pytest.mark.parametrize("ambiguous", [None, "NaT", float("inf"), "2026-06-10T14:20:00Z"])
def test_competing_bracket_exits_wait_for_confirmed_chronology(tmp_path, ambiguous):
    client, broker = setup(tmp_path)
    parent = client.submitted[0]
    client.fill(parent + "-stop", 100, 98)
    client.fill(parent + "-limit", 100, 104)
    client.orders[parent + "-stop"].filled_at = "2026-06-10T14:20:00Z"
    client.orders[parent + "-limit"].filled_at = ambiguous
    assert not broker.reconcile()
    assert broker.open_positions["NVDA"]["remaining_shares"] == 100
    legs = [row for row in broker._orders() if row["purpose"] == "exit"]
    assert all(row["state"] == "unresolved" and row["applied_qty"] == 0 for row in legs)
    client.orders[parent + "-limit"].filled_at = "2026-06-10T14:20:30Z"
    assert not broker.reconcile()
    assert broker.events[-1][1]["pnl"] == -250


def test_nested_exit_fill_supersedes_earlier_open_order_snapshot(tmp_path, monkeypatch):
    client = BracketClient()
    client.next_state = "new"
    broker = AlpacaBroker(client=client, db_path=str(tmp_path / "brackets.db"))
    broker.open_position(LONG, 0)
    parent = client.submitted[0]
    listed = [NS(**vars(leg)) for leg in client.orders[parent].legs]
    monkeypatch.setattr(client, "get_orders", lambda request: listed, raising=False)
    client.fill(parent, 100, 100.5)
    client.fill(parent + "-stop", 100, 98)
    client.orders[parent + "-limit"].status = "canceled"
    assert broker.reconcile()
    assert not broker.has_open("NVDA")
    assert [event for event, _ in broker.events] == ["open", "close"]


@pytest.mark.parametrize("first_seen", [None, "stop", "limit"])
def test_partial_legs_closing_exactly_use_the_last_execution(tmp_path, first_seen):
    client, broker = setup(tmp_path)
    parent = client.submitted[0]

    def fill(kind):
        key = parent + "-" + kind
        if kind == "stop":
            client.fill(key, 60, 98, "canceled")
            client.orders[key].filled_at = "2026-06-10T14:20:00Z"
        else:
            client.fill(key, 40, 104, "canceled")
            client.orders[key].filled_at = "2026-06-10T14:20:30Z"

    if first_seen:
        fill(first_seen)
        broker.reconcile()
    for kind in ("stop", "limit"):
        if kind != first_seen:
            fill(kind)
    assert broker.reconcile()
    closed = broker.events[-1][1]
    assert (closed["exit_reason"], closed["pnl"]) == ("target", -10)
    assert closed["exit_at"] == "2026-06-10T14:20:30+00:00"


@pytest.mark.parametrize("state", ["canceled", "pending_cancel"])
def test_untimed_partial_cannot_be_allocated_against_a_full_stop_overfill(tmp_path, state):
    client, broker = setup(tmp_path)
    parent = client.submitted[0]
    client.fill(parent + "-limit", 40, 104, state)
    client.orders[parent + "-limit"].filled_at = None
    client.fill(parent + "-stop", 100, 98)
    client.orders[parent + "-stop"].filled_at = "2026-06-10T14:20:00Z"
    assert not broker.reconcile()
    assert broker.open_positions["NVDA"]["remaining_shares"] == 100
    assert [kind for kind, _ in broker.events] == ["open"]
    legs = [row for row in broker._orders() if row["purpose"] == "exit"]
    assert len(legs) == 2
    assert all(row["state"] == "unresolved" and row["applied_qty"] == 0 for row in legs)
