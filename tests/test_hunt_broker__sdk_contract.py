"""The broker against the installed SDK: Alpaca's JSON and HTTP errors, no network.

The other broker tests replace the SDK client, so they never see its parsed types.
"""

import json
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from requests import Response

import config
from live.trader import LiveTrader
from trades.alpaca_broker import AlpacaBroker

TIME = "2026-10-28T18:00:00.123456789Z"
SHORT = {"ticker": "NVDA", "direction": "SHORT", "entry": 188.61, "stop": 189.24, "target": 187.35}


class PaperAccount:
    """Stands in for the SDK's HTTP session. Canceling one leg cancels both, as Alpaca does."""

    def __init__(self):
        self.orders = {}
        self.held = 0
        self.lose_answer = False
        self.seen = []

    def _order(self, client_id, kind, side, qty, status):
        order = {
            "id": str(uuid4()),
            "client_order_id": client_id,
            "created_at": TIME,
            "updated_at": TIME,
            "submitted_at": TIME,
            "symbol": "NVDA",
            "qty": str(qty),
            "filled_qty": "0",
            "filled_avg_price": None,
            "filled_at": None,
            "order_class": "",
            "type": kind,
            "side": side,
            "time_in_force": "gtc",
            "status": status,
            "extended_hours": False,
            "legs": None,
        }
        self.orders[order["id"]] = order
        return order

    def fill(self, order, qty, price):
        self.held += (qty - int(order["filled_qty"])) * (1 if order["side"] == "buy" else -1)
        done = qty == int(order["qty"])
        order.update(
            filled_qty=str(qty),
            filled_avg_price=str(price),
            filled_at=TIME,
            status="filled" if done else "partially_filled",
        )

    def _submit(self, request):
        qty = int(request["qty"])  # the SDK sends 53.0
        order = self._order(
            request["client_order_id"], "market", request["side"], qty, "pending_new"
        )
        if request.get("order_class") == "bracket":
            other = "sell" if request["side"] == "buy" else "buy"
            order["legs"] = [
                self._order(str(uuid4()), kind, other, qty, "held") for kind in ("limit", "stop")
            ]
        accepted = json.loads(json.dumps(order))
        self.fill(order, qty, 188.6)
        return accepted

    def _cancel(self, order):
        if order["status"] in ("filled", "canceled"):
            return 422, {"code": 42210000, "message": f'order is already in "{order["status"]}"'}
        for bracket in self.orders.values():
            if order in (bracket["legs"] or []):
                for leg in bracket["legs"]:
                    leg["status"] = "canceled"
        return 204, None

    def _answer(self, method, path, options):
        if path == "account":
            return 200, {
                "id": "904837e3-3b76-47ec-b432-046db621571b",
                "account_number": "PA1",
                "status": "ACTIVE",
                "equity": "100000",
            }
        if path == "positions":
            position = {
                "asset_id": str(uuid4()),
                "symbol": "NVDA",
                "exchange": "NASDAQ",
                "asset_class": "us_equity",
                "avg_entry_price": "188.6",
                "qty": str(self.held),
                "side": "long" if self.held > 0 else "short",
                "cost_basis": "1",
            }
            return 200, [position] if self.held else []
        if method == "POST":
            return 200, self._submit(options["json"])
        if path == "orders":
            assert options["params"]["status"] == "open"
            idle = ("filled", "canceled", "held")
            return 200, [o for o in self.orders.values() if o["status"] not in idle]
        if path == "orders:by_client_order_id":
            wanted = options["params"]["client_order_id"]
            order = next(o for o in self.orders.values() if o["client_order_id"] == wanted)
            return 200, {**order, "legs": None}
        order = self.orders[path.removeprefix("orders/")]
        if method == "DELETE":
            return self._cancel(order)
        nested = (options.get("params") or {}).get("nested")
        return 200, order if nested else {**order, "legs": None}

    def request(self, method, url, **options):
        self.seen.append(url.split("/v2/")[1])
        response = Response()
        response.status_code, body = self._answer(method, url.split("/v2/")[1], options)
        response._content = b"" if body is None else json.dumps(body).encode()
        if method == "POST" and self.lose_answer:
            raise TimeoutError("read timed out")
        return response


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY", "invented")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "invented")
    account = PaperAccount()

    def connect():
        client = AlpacaBroker._build_client()
        client._session = account
        return AlpacaBroker(client=client, db_path=str(tmp_path / "orders.db"))

    return NS(account=account, connect=connect)


@pytest.mark.parametrize("lose_answer", [False, True])
def test_short_bracket_is_followed_through_partial_target_and_session_close(
    paper, monkeypatch, lose_answer
):
    account = paper.account
    account.lose_answer = lose_answer
    paper.connect().open_position(SHORT, 0)
    account.lose_answer = False
    b = paper.connect()  # a restart
    b.reconcile()
    assert b.reconcile(), b.blocked
    assert b.open_positions["NVDA"]["remaining_shares"] == 53 and account.held == -53

    target, stop = next(o["legs"] for o in account.orders.values() if o["legs"])
    account.fill(target, 20, 187.35)
    stop["qty"] = "33"
    account.seen.clear()
    assert b.reconcile(), b.blocked
    # The list of open orders names it, so it costs no request of its own.
    assert f"orders/{target['id']}" not in account.seen
    assert b.open_positions["NVDA"]["remaining_shares"] == 33

    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    trader = LiveTrader(["NVDA"], b.db_path, broker=b)
    closed = []
    trader.on_event = lambda kind, trade: closed.append(trade) if kind == "close" else None
    for second in range(0, 30, 5):
        trader.tick(f"2026-10-28T19:56:{second:02d}Z")
    assert account.held == 0 and not b.has_open("NVDA") and b.blocked is None
    # 20 shares gained 188.60 - 187.35 each; the rest left at the entry price.
    assert [trade["pnl"] for trade in closed] == [25.0]
