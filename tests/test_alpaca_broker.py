"""Fault injection against durable orders; no external orders or credentials."""

import json
from datetime import datetime
from types import SimpleNamespace as NS

import pytest
from alpaca.common.exceptions import APIError
from requests import HTTPError, Response

from db.logger import _connect, _insert
from trades import alpaca_broker
from trades.alpaca_broker import AlpacaBroker

LONG = {"ticker": "NVDA", "direction": "LONG", "entry": 100.0, "stop": 98.0, "target": 104.0}


class FakeClient:
    def __init__(self):
        self.orders = {}
        self.positions = {}
        self.submitted = []
        self.fail = None
        self.next_state = "filled"
        self.next_price = 100.5
        self.partial_qty = None

    def get_account(self):
        return NS(id="test-account", equity="100000")

    def submit_order(self, order_data):
        if self.fail == "before":
            raise TimeoutError("request uncertain")
        if isinstance(self.fail, Exception):
            raise self.fail
        key = order_data.client_order_id
        self.submitted.append(key)
        assert key not in self.orders
        qty = (
            self.partial_qty
            if self.partial_qty is not None
            else (order_data.qty if self.next_state == "filled" else 0)
        )
        order = NS(
            id=key,
            status=self.next_state,
            filled_qty=str(qty),
            filled_avg_price=str(self.next_price) if qty else None,
            filled_at=datetime.fromisoformat(alpaca_broker.now()),
            symbol=order_data.symbol,
            sign=1 if order_data.side.value == "buy" else -1,
        )
        self.orders[key] = order
        self.positions[order.symbol] = self.positions.get(order.symbol, 0) + qty * order.sign
        if self.fail == "after":
            raise TimeoutError("accepted but response lost")
        return order

    def get_order_by_id(self, key):
        return self.orders[key]

    get_order_by_client_id = get_order_by_id

    def get_all_positions(self):
        if self.fail == "positions":
            raise ConnectionError("positions unavailable")
        return [NS(symbol=s, qty=str(q)) for s, q in self.positions.items() if q]

    def fill(self, key, qty, price, status="filled"):
        o = self.orders[key]
        self.positions[o.symbol] += (qty - float(o.filled_qty)) * o.sign
        o.filled_qty, o.filled_avg_price, o.status = str(qty), str(price), status


class LegacyBroker(AlpacaBroker):
    """Exercise recovery of pre-bracket durable orders."""

    def _intent(self, ticker, purpose, qty, payload, signal_id=None, trade_id=None):
        payload = {k: v for k, v in payload.items() if k != "execution_policy"}
        return super()._intent(ticker, purpose, qty, payload, signal_id, trade_id)


def api_error(status, message=""):
    """The SDK's own error for an HTTP response, as raised by its REST client."""
    response = Response()
    response.status_code = status
    return APIError(message, HTTPError(response=response))


def broker(tmp_path, client=None):
    return LegacyBroker(client=client or FakeClient(), db_path=str(tmp_path / "orders.db"))


def test_confirmed_entry_exit_and_outcome_from_fill(tmp_path):
    c = FakeClient()
    b = broker(tmp_path, c)
    p = b.open_position(LONG, 0, 1)
    assert p["entry"] == 100.5 and p["shares"] == 100
    c.next_price = 99
    t = b.close_position("NVDA", 104, "WIN", 3, exit_reason="target")
    assert t["outcome"] == "LOSS" and t["pnl"] == -150 and t["exit_reason"] == "target"
    assert not b.has_open("NVDA")


@pytest.mark.parametrize("failure", ["before", "after"])
def test_uncertain_close_preserves_exposure_and_reconciles_without_resubmit(tmp_path, failure):
    c = FakeClient()
    b = broker(tmp_path, c)
    b.open_position(LONG, 0)
    c.fail = failure
    assert b.close_position("NVDA", 104, "WIN", 2) is None
    assert b.has_open("NVDA")
    restarted = broker(tmp_path, c)
    c.fail = None
    restarted.reconcile()
    if failure == "after":
        assert not restarted.has_open("NVDA")
    else:
        assert restarted.has_open("NVDA") and restarted.blocked
    assert len(c.submitted) == (2 if failure == "after" else 1)


def test_entry_acceptance_response_lost_restart_adopts_once(tmp_path):
    c = FakeClient()
    c.fail = "after"
    b = broker(tmp_path, c)
    assert b.open_position(LONG, 0) is None
    c.fail = None
    b = broker(tmp_path, c)
    assert b.reconcile()
    b.reconcile()
    assert b.open_positions["NVDA"]["shares"] == 100
    assert len(c.submitted) == 1
    with _connect(b.db_path) as conn:
        assert conn.execute("SELECT count(*) FROM trades").fetchone()[0] == 1


def test_partial_exit_cumulative_prices_apply_once(tmp_path):
    c = FakeClient()
    b = broker(tmp_path, c)
    b.open_position(LONG, 0)
    c.next_state = "partially_filled"
    c.partial_qty = 40
    c.next_price = 102
    assert b.close_position("NVDA", 104, "WIN", 2) is None
    assert b.open_positions["NVDA"]["remaining_shares"] == 60
    assert b.open_positions["NVDA"]["pnl"] == 60
    key = c.submitted[-1]
    b.reconcile()
    b.reconcile()
    assert b.open_positions["NVDA"]["pnl"] == 60
    c.fill(key, 100, 103)
    b.reconcile()
    b.reconcile()
    assert not b.has_open("NVDA")
    with _connect(b.db_path) as conn:
        t = conn.execute("SELECT * FROM trades").fetchone()
        assert t["pnl"] == 250 and t["outcome"] == "WIN"


def test_partial_entry_and_cancellation_preserve_filled_exposure(tmp_path):
    c = FakeClient()
    c.next_state = "partially_filled"
    c.partial_qty = 25
    b = broker(tmp_path, c)
    b.open_position(LONG, 0)
    assert b.open_positions["NVDA"]["shares"] == 25
    assert b.open_position(LONG, 1) is None
    c.orders[c.submitted[-1]].status = "canceled"
    assert b.reconcile()
    assert b.open_positions["NVDA"]["remaining_shares"] == 25


def test_rejected_exit_does_not_close_trade(tmp_path):
    c = FakeClient()
    b = broker(tmp_path, c)
    b.open_position(LONG, 0)
    c.next_state = "rejected"
    assert b.close_position("NVDA", 104, "WIN", 2) is None
    assert b.open_positions["NVDA"]["remaining_shares"] == 100


def test_reconciliation_failure_is_not_empty_account(tmp_path):
    c = FakeClient()
    b = broker(tmp_path, c)
    c.fail = "positions"
    assert not b.reconcile()
    assert "unavailable" in b.blocked
    assert b.open_position(LONG, 0) is None


def test_quantity_and_direction_drift_blocks_entries(tmp_path):
    c = FakeClient()
    b = broker(tmp_path, c)
    b.open_position(LONG, 0)
    c.positions["NVDA"] = -100
    assert not b.reconcile()
    assert "mismatch" in b.blocked


def test_missing_confirmed_price_remains_unresolved(tmp_path):
    c = FakeClient()
    c.next_price = None
    b = broker(tmp_path, c)
    assert b.open_position(LONG, 0) is None
    assert b.has_open("NVDA")
    assert b.blocked


def test_persisted_intent_before_submission_recovers_once(tmp_path):
    c = FakeClient()
    b = broker(tmp_path, c)
    b._intent("NVDA", "entry", 100, {**LONG, "entry_bar": 0})
    b = broker(tmp_path, c)
    assert b.reconcile()
    b.reconcile()
    assert len(c.submitted) == 1 and b.open_positions["NVDA"]["shares"] == 100


def test_sdk_requests_are_bounded_and_never_automatically_retried(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY", "test-key")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test-secret")
    from alpaca.trading.client import TradingClient

    calls = []
    monkeypatch.setattr(
        TradingClient,
        "_one_request",
        lambda self, method, url, opts, retry: calls.append((opts, retry)),
    )
    client = AlpacaBroker._build_client()
    client._one_request("GET", "https://example.invalid", {}, 5)
    assert calls == [({"timeout": (3, 10)}, 0)]
    assert client._retry == 0


def test_worker_failure_clears_only_after_reconciliation_and_new_batch(tmp_path):
    from live.trader import LiveTrader

    c = FakeClient()
    b = broker(tmp_path, c)
    t = LiveTrader(["NVDA"], b.db_path, broker=b)
    t.record_worker_error(RuntimeError("worker failed"))
    t.tick("2026-06-10T14:00Z")
    assert b.blocked == "RuntimeError: worker failed"
    c.fail = "positions"
    t.recover_worker_error()
    assert t.worker_error and b.blocked
    t.process_batch(
        {
            "NVDA": dict(
                timestamp="2026-06-10T14:00Z", open=100, high=101, low=99, close=100, volume=10
            )
        }
    )
    assert t.worker_failure_count == 1 and b.blocked
    c.fail = None
    t.recover_worker_error()
    assert t.worker_error == "RuntimeError: worker failed" and b.blocked is None
    t.process_batch(
        {
            "NVDA": dict(
                timestamp="2026-06-10T14:05Z", open=100, high=101, low=99, close=100, volume=10
            )
        }
    )
    assert t.worker_error is None and t.worker_failure_count == 0


def _order_row(state, bracket, applied_qty):
    payload = {"execution_policy": "bracket_v1"} if bracket else {}
    return {"state": state, "applied_qty": applied_qty, "payload_json": json.dumps(payload)}


@pytest.mark.parametrize(
    "state,bracket,known_legs,applied_qty,expected",
    [
        ("new", False, 0, 0, True),
        ("unresolved", True, 2, 0, True),
        ("filled", False, 0, 100, False),
        ("filled", True, 2, 100, False),
        ("filled", True, 0, 100, True),
        ("filled", True, 1, 100, True),
        ("canceled", True, 0, 0, False),
    ],
)
def test_terminal_orders_resync_only_for_filled_brackets_missing_legs(
    state, bracket, known_legs, applied_qty, expected
):
    row = _order_row(state, bracket, applied_qty)
    assert AlpacaBroker._needs_broker_sync(row, known_legs) is expected


def test_exposure_mismatch_replaces_an_earlier_block_reason(tmp_path):
    b = broker(tmp_path)
    b.blocked = "earlier failure"
    b._block_on_exposure_mismatch({"NVDA": 5.0})
    assert b.blocked.startswith("Broker/DB exposure mismatch")


def test_unsettled_orders_keep_an_earlier_block_reason(tmp_path):
    b = broker(tmp_path)
    unsettled = [{"state": "unresolved", "payload_json": "{}"}]
    b.blocked = "earlier failure"
    b._block_on_unsettled_orders(unsettled)
    assert b.blocked == "earlier failure"
    b.blocked = None
    b._block_on_unsettled_orders(unsettled)
    assert b.blocked == "Order execution pending reconciliation"


@pytest.mark.parametrize(
    "filled_qty,price,state,message",
    [
        ("150", None, "filled", "Inconsistent broker cumulative quantity"),
        ("40.5", None, "partially_filled", "Inconsistent broker cumulative quantity"),
        ("40", None, "filled", "Filled quantity without confirmed price"),
        ("40", "100", "filled", "Filled status without complete quantity"),
    ],
)
def test_fill_validation_reports_the_first_failing_rule(
    tmp_path, filled_qty, price, state, message
):
    b = broker(tmp_path)
    row = {"applied_qty": 0, "requested_qty": 100, "payload_json": "{}"}
    order = NS(filled_qty=filled_qty, filled_avg_price=price)
    with pytest.raises(ValueError, match=message):
        b._validated_cumulative_fill(row, order, state)


def _insert_stop_leg(db_path, account):
    with _connect(db_path) as conn:
        _insert(
            conn,
            "orders",
            dict(
                id="leg-1",
                broker_id="leg-1",
                source="live",
                backend="alpaca",
                account=account,
                ticker="NVDA",
                purpose="exit",
                state="new",
                requested_qty=100,
                payload_json=json.dumps(
                    {"direction": "LONG", "parent_id": "ss-parent", "exit_reason": "stop"}
                ),
                created_at="2026-06-10T14:00Z",
                updated_at="2026-06-10T14:00Z",
            ),
        )


def test_bracket_leg_records_validated_broker_quantity(tmp_path):
    b = broker(tmp_path)
    _insert_stop_leg(b.db_path, b.account)
    b._apply_broker_order_state(
        "leg-1",
        NS(
            id="leg-1",
            status="new",
            filled_qty="0",
            filled_avg_price=None,
            filled_at=None,
            qty="100",
        ),
    )
    with _connect(b.db_path) as conn:
        stored = json.loads(
            conn.execute("SELECT payload_json FROM orders WHERE id='leg-1'").fetchone()[0]
        )
    assert stored["broker_qty"] == 100


def test_bracket_leg_without_valid_broker_quantity_is_rejected(tmp_path):
    b = broker(tmp_path)
    _insert_stop_leg(b.db_path, b.account)
    with pytest.raises(ValueError, match="Invalid broker protective quantity"):
        b._apply_broker_order_state(
            "leg-1",
            NS(
                id="leg-1",
                status="new",
                filled_qty="0",
                filled_avg_price=None,
                filled_at=None,
                qty=None,
            ),
        )


def test_open_event_fires_only_for_the_first_entry_fill(tmp_path):
    c = FakeClient()
    c.next_state = "partially_filled"
    c.partial_qty = 40
    b = broker(tmp_path, c)
    b.open_position(LONG, 0)
    c.fill(c.submitted[-1], 100, 100.5)
    b.reconcile()
    assert b.open_positions["NVDA"]["shares"] == 100
    assert [kind for kind, _ in b.events] == ["open"]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, 429])
def test_refused_entry_is_rejected_and_does_not_block_other_tickers(tmp_path, status):
    c = FakeClient()
    b = broker(tmp_path, c)
    c.fail = api_error(status, "take_profit.limit_price must be > base_price")
    assert b.open_position(LONG, 0) is None
    c.fail = None
    b = broker(tmp_path, c)
    assert b.reconcile()
    assert not b.has_open("NVDA")
    order = b._orders()[0]
    assert order["state"] == "rejected" and "limit_price" in order["last_error"]
    assert c.submitted == []  # a refused order is never sent again on its own
    assert b.open_position({**LONG, "ticker": "MSFT"}, 1)["shares"] == 100


@pytest.mark.parametrize(
    "status,message",
    [(408, ""), (500, ""), (504, ""), (422, "client_order_id must be unique")],
)
def test_submission_without_a_definite_answer_stays_unresolved(tmp_path, status, message):
    c = FakeClient()
    b = broker(tmp_path, c)
    c.fail = api_error(status, message)  # gateways often answer with an empty body
    b.open_position(LONG, 0)
    c.fail = None
    assert b._orders()[0]["state"] == "unresolved" and b.has_open("NVDA")
    # The rest of the same bar batch runs before the next reconciliation.
    assert b.open_position({**LONG, "ticker": "MSFT"}, 0) is None
    assert c.submitted == []


def test_fill_times_sort_with_local_and_replay_trades(tmp_path):
    c = FakeClient()
    b = broker(tmp_path, c)
    b.open_position(LONG, 0)
    b.close_position("NVDA", 104, "WIN", 2)
    with _connect(b.db_path) as conn:
        trade = conn.execute("SELECT entry_at, exit_at FROM trades").fetchone()
        # The journal orders these as text; other backends write ISO 8601 UTC.
        day = trade["exit_at"][:10]
        earlier, later = f"{day}T00:00:00+00:00", f"{day}T23:59:59.999999+00:00"
        assert earlier <= trade["entry_at"] <= trade["exit_at"] <= later


def lost_entry(tmp_path, monkeypatch):
    """A submission that got no answer, on a broker whose clock the test sets."""
    clock = {"minute": 0}
    monkeypatch.setattr(
        "trades.alpaca_broker.now", lambda: f"2026-03-10T15:{clock['minute']:02d}:00+00:00"
    )
    c = FakeClient()
    b = broker(tmp_path, c)
    c.fail = "before"
    b.open_position(LONG, 0)
    c.fail = None

    def answer_lookups_with(status):
        def lookup(key):
            raise api_error(status, "order not found")

        c.get_order_by_client_id = lookup

    def reconcile_at(minute):
        clock["minute"] = minute
        return broker(tmp_path, c).reconcile()

    return c, b, answer_lookups_with, reconcile_at


def test_order_alpaca_does_not_know_for_five_minutes_is_rejected_and_never_resent(
    tmp_path, monkeypatch
):
    c, b, answer_lookups_with, reconcile_at = lost_entry(tmp_path, monkeypatch)
    answer_lookups_with(404)
    assert not reconcile_at(1)
    assert not reconcile_at(5)
    assert b.has_open("NVDA")

    reconcile_at(6)
    assert reconcile_at(7)
    order = b._orders()[0]
    assert order["state"] == "rejected" and "did not know" in order["last_error"]
    assert not b.has_open("NVDA")
    assert c.submitted == []


def test_five_minutes_count_only_uninterrupted_not_found_answers(tmp_path, monkeypatch):
    _, b, answer_lookups_with, reconcile_at = lost_entry(tmp_path, monkeypatch)
    answer_lookups_with(404)
    reconcile_at(1)
    answer_lookups_with(500)
    reconcile_at(4)
    answer_lookups_with(404)
    reconcile_at(7)
    assert b._orders()[0]["state"] == "unresolved"
    reconcile_at(12)
    assert b._orders()[0]["state"] == "rejected"
