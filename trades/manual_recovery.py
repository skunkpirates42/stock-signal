"""Record a verified manual paper exit while the live worker is stopped."""

import argparse
import json
import math
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

from alpaca.trading.enums import QueryOrderStatus
from alpaca.trading.requests import GetOrdersRequest

import config
from data.splits import SplitHistoryError, reject_split_window
from db.logger import DbPath, _connect, _insert, now
from trades.alpaca_broker import TERMINAL_ORDER_STATES, AlpacaBroker, _status

HISTORY_LIMIT = 500


class RecoveryRefused(ValueError):
    """Only messages safe to display to the operator."""


def _open_trade(conn: sqlite3.Connection, account: str, trade_id: int) -> dict[str, Any]:
    row = conn.execute(
        """SELECT t.*, o.broker_id AS entry_broker_id, o.payload_json AS entry_payload
           FROM trades t
           JOIN orders o ON o.id=t.entry_order_id AND o.trade_id=t.id
           AND o.source=t.source AND o.backend=t.backend AND o.account=t.account
           AND o.ticker=t.ticker AND o.purpose='entry' AND o.state='filled'
           AND o.requested_qty=t.shares AND o.applied_qty=t.shares
           AND o.filled_qty=t.shares AND o.fill_price=t.entry
           WHERE t.id=? AND t.account=? AND t.source='live' AND t.backend='alpaca'
           AND t.outcome='OPEN' AND t.shares=t.remaining_shares AND t.shares>0
           AND t.entry_at IS NOT NULL AND t.exit_at IS NULL AND t.pnl IS NULL
           AND t.gross_pnl IS NULL AND typeof(t.shares)='integer'""",
        (trade_id, account),
    ).fetchone()
    if not row or row["direction"] not in {"LONG", "SHORT"} or not row["entry_broker_id"]:
        raise RecoveryRefused("Expected an intact open trade with a settled paper entry")
    scope = (account, row["ticker"])
    if conn.execute(
        """SELECT 1 FROM trades WHERE source='live' AND backend='alpaca'
           AND account=? AND ticker=? AND outcome='OPEN' AND id<>?""",
        (*scope, trade_id),
    ).fetchone():
        raise RecoveryRefused("Multiple open trades for this paper symbol")
    orders = conn.execute(
        "SELECT * FROM orders WHERE backend='alpaca' AND account=? AND ticker=?", scope
    )
    protection = set()
    for order in orders:
        if order["state"] not in TERMINAL_ORDER_STATES or (
            order["trade_id"] == trade_id and order["purpose"] != "entry" and order["filled_qty"]
        ):
            raise RecoveryRefused("Reconcile automated orders before recording a manual exit")
        if order["trade_id"] == trade_id and order["purpose"] == "exit":
            if json.loads(order["payload_json"]).get("parent_id") == row["entry_order_id"]:
                protection.add(order["broker_id"])
    if (
        json.loads(row["entry_payload"]).get("execution_policy") == "bracket_v1"
        and len(protection) != 2
    ):
        raise RecoveryRefused("Both protective orders must be reconciled")
    return {**row, "protection": protection}


def _time(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise RecoveryRefused("Missing or ambiguous execution time")
    return value.astimezone(timezone.utc)


def _quantity(raw: object) -> Decimal:
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise RecoveryRefused("Missing broker quantity") from None
    if not value.is_finite() or value < 0:
        raise RecoveryRefused("Invalid broker quantity")
    return value


def _matched_orders(client: Any, trade: dict[str, Any], order_id: str) -> tuple[Any, Any]:
    history = client.get_orders(
        GetOrdersRequest(
            symbols=[trade["ticker"]],
            status=QueryOrderStatus.ALL,
            nested=False,
            limit=HISTORY_LIMIT,
        )
    )
    by_id = {str(order.id): order for order in history}
    if len(history) >= HISTORY_LIMIT or len(history) != len(by_id):
        raise RecoveryRefused("Truncated or duplicate paper order history")
    entry = by_id.get(trade["entry_broker_id"])
    exit_order = by_id.get(order_id)
    if not entry or not exit_order:
        raise RecoveryRefused("Both broker orders must be present in this account's symbol history")
    for leg_id in trade["protection"]:
        leg = by_id.get(leg_id)
        if not leg or _quantity(leg.filled_qty) or _status(leg) == "filled":
            raise RecoveryRefused("Unable to verify canceled protection")
    for order in history:
        if order.symbol != trade["ticker"] or _status(order) not in TERMINAL_ORDER_STATES:
            raise RecoveryRefused("Unexpected symbol or active paper order")
        if order is entry or order is exit_order:
            continue
        # A resting order submitted before the entry can fill during the position.
        if _quantity(order.filled_qty) and _time(order.updated_at) >= _time(entry.submitted_at):
            raise RecoveryRefused("Other fills overlap this trade")
    return entry, exit_order


def _verify_fills(trade: dict[str, Any], entry: Any, exit_order: Any) -> None:
    entry_side, exit_side = ("buy", "sell") if trade["direction"] == "LONG" else ("sell", "buy")
    for order, side in ((entry, entry_side), (exit_order, exit_side)):
        if (
            order.side != side
            or _status(order) != "filled"
            or _quantity(order.qty) != trade["shares"]
            or _quantity(order.filled_qty) != trade["shares"]
            or not order.filled_avg_price
            or not math.isfinite(float(order.filled_avg_price) * trade["shares"])
            or float(order.filled_avg_price) <= 0
        ):
            raise RecoveryRefused("Expected complete matching fills with confirmed prices")
    if (
        entry.client_order_id != trade["entry_order_id"]
        or entry.position_intent not in (None, f"{entry_side}_to_open")
        or float(entry.filled_avg_price) != trade["entry"]
        or not exit_order.client_order_id
        or exit_order.client_order_id.startswith("ss-")
        or exit_order.order_class != "simple"
        or exit_order.position_intent not in (None, f"{exit_side}_to_close")
        or exit_order.replaces
        or exit_order.replaced_by
    ):
        raise RecoveryRefused("Expected the journaled entry and a separate manual closing order")
    entered = _time(datetime.fromisoformat(trade["entry_at"]))
    if not (
        _time(entry.submitted_at)
        <= entered
        <= _time(entry.filled_at)
        < _time(exit_order.submitted_at)
        <= _time(exit_order.filled_at)
        <= datetime.now(timezone.utc)
    ):
        raise RecoveryRefused("Inconsistent order chronology")
    reject_split_window(trade["ticker"], entered, _time(exit_order.filled_at))


def _require_flat_symbol(client: Any, ticker: str) -> None:
    positions = client.get_all_positions()
    if not isinstance(positions, list) or any(
        not position.symbol or position.symbol == ticker for position in positions
    ):
        raise RecoveryRefused("Unable to verify zero paper exposure for this symbol")


def _record_exit(conn: sqlite3.Connection, trade: dict[str, Any], order: Any) -> None:
    if conn.execute(
        "SELECT 1 FROM orders WHERE broker_id=? OR id=?", (str(order.id), order.client_order_id)
    ).fetchone():
        raise RecoveryRefused("Order already known to the journal")
    at = _time(order.filled_at).isoformat()
    payload = {
        "direction": trade["direction"],
        "exit_reason": "manual",
        "filled_at": at,
        "submitted_at": _time(order.submitted_at).isoformat(),
        "side": "sell" if trade["direction"] == "LONG" else "buy",
        "client_order_id": order.client_order_id,
        "entry_broker_id": trade["entry_broker_id"],
    }
    qty, price = trade["shares"], float(order.filled_avg_price)
    row = dict(
        id="manual-" + str(order.id),
        broker_id=str(order.id),
        source="live",
        backend="alpaca",
        account=trade["account"],
        ticker=trade["ticker"],
        purpose="exit",
        state="filled",
        requested_qty=qty,
        applied_qty=qty,
        filled_qty=qty,
        fill_price=price,
        trade_id=trade["id"],
        payload_json=json.dumps(payload),
        created_at=now(),
        updated_at=now(),
    )
    _insert(conn, "orders", row)
    closed = AlpacaBroker._apply_exit_fill(
        conn,
        {**row, "applied_qty": 0, "filled_qty": 0},
        payload,
        qty,
        qty,
        price,
        at,
        "filled",
        confirmed_time=True,
    )
    if not closed:
        raise RecoveryRefused("Exit did not close this trade")


def recover_exit(
    client: Any, db_path: DbPath, trade_id: int, order_id: str, *, apply: bool = False
) -> str:
    identity = client.get_account().id
    if not identity or not Path(db_path).is_file():
        raise RecoveryRefused("An identified paper account and existing journal are required")
    account = str(identity)
    with _connect(db_path) as conn:
        trade = _open_trade(conn, account, trade_id)
        entry, order = _matched_orders(client, trade, order_id)
        _verify_fills(trade, entry, order)
        _require_flat_symbol(client, trade["ticker"])
        conn.execute("BEGIN IMMEDIATE")
        if _open_trade(conn, account, trade_id) != trade:
            raise RecoveryRefused("Trade changed during verification")
        _record_exit(conn, trade, order)
        if not apply:
            conn.rollback()
    return (
        f"{'Recorded' if apply else 'Preview only'}: account {account}, trade {trade_id}, "
        f"{trade['ticker']} {trade['direction']}, order {order_id}, "
        f"{trade['shares']} shares at {order.filled_avg_price} on {_time(order.filled_at).isoformat()}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trade-id", required=True, type=int)
    parser.add_argument("--order-id", required=True, type=UUID, help="Alpaca closing order UUID")
    parser.add_argument("--apply", action="store_true", help="Commit the verified exit")
    args = parser.parse_args()
    try:
        print(
            recover_exit(
                AlpacaBroker._build_client(),
                config.DB_PATH,
                args.trade_id,
                str(args.order_id),
                apply=args.apply,
            )
        )
    except (RecoveryRefused, SplitHistoryError) as error:
        parser.error(str(error))
    except Exception:
        parser.error("Unable to verify paper account, orders or journal")


if __name__ == "__main__":
    main()
