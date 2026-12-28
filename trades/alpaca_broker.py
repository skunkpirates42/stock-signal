"""Durable, non-polling Alpaca paper orders.

A network timeout is unresolved exposure, never a synthetic fill. All broker mutations
are called by the live worker, not the websocket ingestion callback.
"""

import json
import logging
import math
import sqlite3
import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, overload

import config
from app_logging import log_event
from data.sessions import entry_cutoff, session_bounds, utc
from data.splits import position_split, reject_split_window
from db.logger import (
    DbPath,
    _connect,
    _insert,
    _update,
    init_db,
    load_open_positions,
    now,
    save_position,
    trade_values,
)
from db.paper_equity import record_paper_equity

logger = logging.getLogger(__name__)

TERMINAL_ORDER_STATES = {"filled", "canceled", "rejected", "expired"}
FAILED_ORDER_STATES = ("rejected", "expired", "suspended")
# HTTP answers to a submission that prove Alpaca created no order. Timeouts (408), 5xx and
# lost connections prove nothing: those orders may exist and stay unresolved.
REFUSED_SUBMISSION_CODES = {400, 401, 403, 404, 422, 429}
# Long enough for an accepted order to become visible to a lookup by client ID.
UNKNOWN_ORDER_GRACE = timedelta(minutes=5)
# Same limit as live.trader.MAX_ENTRY_DELAY, which only sees an entry before it is journaled.
UNSENT_ENTRY_LIMIT = timedelta(minutes=5)
OrderRow = Mapping[str, Any] | sqlite3.Row


def _status(order: Any) -> str:
    return str(getattr(order.status, "value", order.status)).lower()


def _payload(order_row: OrderRow) -> dict[str, Any]:
    return json.loads(order_row["payload_json"])


def _is_bracket(order_row: OrderRow) -> bool:
    return _payload(order_row).get("execution_policy") == "bracket_v1"


def _parent_order_id(order_row: OrderRow) -> str | None:
    return _payload(order_row).get("parent_id")


@overload
def _float_or_default(value: Any) -> float | None: ...
@overload
def _float_or_default(value: Any, default: float) -> float: ...
def _float_or_default(value: Any, default: float | None = None) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _error_text(exc: Exception) -> str:
    """Never empty: an empty reason would read as "not blocked"."""
    return str(exc) or type(exc).__name__


def _remaining_shares(trade: Mapping[str, Any]) -> int:
    """A mapped legacy trade is older than partial exits; it still holds its original shares."""
    remaining = trade["remaining_shares"]
    return trade["shares"] if remaining is None else remaining


def outcome(pnl: float) -> str:
    return "WIN" if pnl > 0 else "LOSS" if pnl < 0 else "BREAKEVEN"


def _confirmed_fill_time(order: Any) -> datetime | None:
    value = getattr(order, "filled_at", None)
    if value is None:
        return None
    timestamp = utc(value)
    if not math.isfinite(timestamp.timestamp()):
        raise ValueError("Invalid broker fill timestamp")
    return timestamp


def _bars_held(entry_at: str, exit_at: str) -> int:
    """Five-minute session bars in which a position was open, its first and last included.

    The broker holds positions while the engine is off, so observed bars can be too few.
    """
    bar = timedelta(minutes=5)
    entered, exited = utc(entry_at).floor("5min"), utc(exit_at)
    bars = 0
    day = entered.normalize() + timedelta(hours=17)  # noon or 13:00 in New York
    while day.date() <= exited.date():
        session = session_bounds(day)
        if session:
            bars += max(0, math.ceil((min(exited, session[1]) - max(entered, session[0])) / bar))
        day += timedelta(days=1)
    return bars


class AlpacaBroker:
    def __init__(
        self,
        client: Any = None,
        position_pct: float | None = None,
        fill_timeout: float | None = None,
        poll_interval: float | None = None,
        db_path: DbPath | None = None,
        account: str | None = None,
    ) -> None:
        self._client = client if client is not None else self._build_client()
        self.db_path = db_path or config.DB_PATH
        init_db(self.db_path)
        acct = self._client.get_account()
        # Broker-assigned account ID, never a credential.
        identity = account or getattr(acct, "id", None)
        if not identity:
            raise ValueError("A confirmed paper account identity is required")
        self.account = str(identity)
        equity = _float_or_default(acct.equity)
        if equity is None:
            raise ValueError("Missing account equity")
        self.capital = equity
        self._observe_equity(acct, equity)
        self.position_pct = position_pct if position_pct is not None else config.POSITION_PCT
        self.closed_trades: list[dict[str, Any]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.open_positions: dict[str, dict[str, Any]] = {}
        self.blocked: str | None = None
        # Account-wide status for logs. Flattening one ticker needs only its own shares.
        self.safe_to_flatten = False
        self._reload_open_positions()

    @staticmethod
    def _build_client() -> Any:
        import os

        from alpaca.trading.client import TradingClient

        config.validate_live()

        class BoundedTradingClient(TradingClient):
            # alpaca-py's REST hook has no public timeout setting. Keep this override
            # isolated and covered by the installed-SDK contract test.
            def _one_request(self, method: str, url: str, opts: dict[str, Any], retry: int) -> Any:
                return super()._one_request(method, url, {**opts, "timeout": (3, 10)}, 0)

        client = BoundedTradingClient(
            os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"], paper=True
        )
        client._retry = 0  # uncertain requests are reconciled explicitly, never blindly retried
        return client

    def _reload_open_positions(self) -> None:
        self.open_positions = {}
        for row in load_open_positions(self.db_path, "live", "alpaca", self.account):
            if row["ticker"] in self.open_positions:
                raise RuntimeError("Duplicate broker-scoped positions require reconciliation")
            row.update(
                db_id=row["id"],
                status="OPEN",
                remaining_shares=_remaining_shares(row),
                pending_exit=json.loads(row.get("state_json") or "null"),
            )
            if not row["pending_exit"] and row.get("entry_order_id"):
                with _connect(self.db_path) as conn:
                    parent = conn.execute(
                        "SELECT payload_json FROM orders WHERE id=? AND account=?",
                        (row["entry_order_id"], self.account),
                    ).fetchone()
                if parent:
                    row["pending_exit"] = _payload(parent).get("pending_exit")
            self.open_positions[row["ticker"]] = row

    def _orders(self, ticker: str | None = None) -> list[dict[str, Any]]:
        with _connect(self.db_path) as conn:
            sql = "SELECT * FROM orders WHERE backend='alpaca' AND account=?"
            params = [self.account]
            if ticker:
                sql += " AND ticker=?"
                params.append(ticker)
            return [dict(r) for r in conn.execute(sql + " ORDER BY created_at,id", params)]

    def has_open(self, ticker: str) -> bool:
        return ticker in self.open_positions or any(
            o["state"] not in TERMINAL_ORDER_STATES for o in self._orders(ticker)
        )

    def _intent(
        self,
        ticker: str,
        purpose: str,
        qty: int,
        payload: Mapping[str, Any],
        signal_id: int | None = None,
        trade_id: int | None = None,
    ) -> str:
        existing = [o for o in self._orders(ticker) if o["state"] not in TERMINAL_ORDER_STATES]
        if existing:
            return existing[0]["id"]
        order_id = "ss-" + uuid.uuid4().hex
        with _connect(self.db_path) as conn:
            _insert(
                conn,
                "orders",
                dict(
                    id=order_id,
                    source="live",
                    backend="alpaca",
                    account=self.account,
                    ticker=ticker,
                    purpose=purpose,
                    state="pending_submission",
                    requested_qty=qty,
                    signal_id=signal_id,
                    trade_id=trade_id,
                    payload_json=json.dumps(payload),
                    created_at=now(),
                    updated_at=now(),
                ),
            )
        log_event(
            logger,
            "order_intent",
            order_id=order_id,
            ticker=ticker,
            purpose=purpose,
            qty=qty,
            signal_id=signal_id,
            trade_id=trade_id,
            account=self.account,
        )
        return order_id

    def _submit(self, order_id: str) -> None:
        from alpaca.common.exceptions import APIError
        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest, StopLossRequest, TakeProfitRequest

        with _connect(self.db_path) as conn:
            row = dict(conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone())
            # Persist before leaving the process. A crash here requires lookup/reconciliation.
            _update(conn, "orders", order_id, {"state": "unresolved", "updated_at": now()})
        payload = _payload(row)
        buy = (payload["direction"] == "LONG") == (row["purpose"] == "entry")
        bracket = _is_bracket(row)
        legs = (
            dict(
                order_class=OrderClass.BRACKET,
                stop_loss=StopLossRequest(stop_price=payload["stop"]),
                take_profit=TakeProfitRequest(limit_price=payload["target"]),
            )
            if bracket
            else {}
        )
        if row["purpose"] == "entry":
            decided = utc(payload.get("decision_at") or row["created_at"])
            submitted_at = utc(now())
            if submitted_at - decided > UNSENT_ENTRY_LIMIT:
                self._drop_unsent(
                    row, "Not sent: the entry was decided too long ago", "stale_decision"
                )
                return
            session = session_bounds(decided)
            if session and max(decided, submitted_at) >= entry_cutoff(
                session[1], config.SESSION_POLICY
            ):
                self._drop_unsent(row, "Not sent: the session is closing", "session_closing")
                return
        try:
            order = self._client.submit_order(
                order_data=MarketOrderRequest(
                    symbol=row["ticker"],
                    qty=row["requested_qty"],
                    side=OrderSide.BUY if buy else OrderSide.SELL,
                    time_in_force=TimeInForce.GTC if bracket else TimeInForce.DAY,
                    client_order_id=order_id,
                    **legs,
                )
            )
            log_event(
                logger,
                "order_submitted",
                order_id=order_id,
                broker_id=getattr(order, "id", None),
                ticker=row["ticker"],
                purpose=row["purpose"],
                side="buy" if buy else "sell",
                qty=row["requested_qty"],
                bracket=bracket,
            )
            self._apply_broker_order_state(order_id, order)
            if bracket:
                self._discover_legs(order_id, order)
        except APIError as exc:
            # A duplicate client ID is also a 422, but it means the order does exist.
            duplicate = "client_order_id" in str(exc)
            if exc.status_code in REFUSED_SUBMISSION_CODES and not duplicate:
                self._mark_refused(order_id, exc)
            else:
                self._mark_unresolved(order_id, exc)
        except Exception as exc:
            self._mark_unresolved(order_id, exc)

    def _mark_refused(self, order_id: str, exc: Exception) -> None:
        """Alpaca answered that it created no order, so there is no exposure to reconcile."""
        reason = _error_text(exc)
        log_event(logger, "order_refused", logging.WARNING, order_id=order_id, error=reason[:200])
        with _connect(self.db_path) as conn:
            _update(
                conn,
                "orders",
                order_id,
                {"state": "rejected", "last_error": reason, "updated_at": now()},
            )

    def _mark_unresolved(self, order_id: str, exc: Exception) -> None:
        log_event(
            logger,
            "order_unresolved",
            logging.WARNING,
            order_id=order_id,
            error=f"{type(exc).__name__}: {exc}"[:200],
        )
        reason = _error_text(exc)
        self.blocked = reason
        with _connect(self.db_path) as conn:
            _update(
                conn,
                "orders",
                order_id,
                {"state": "unresolved", "last_error": reason, "updated_at": now()},
            )

    def _apply_broker_order_state(self, order_id: str, order: Any) -> None:
        state = _status(order)
        # Same text form as every other journal timestamp; they are ordered as text.
        filled_at = _confirmed_fill_time(order)
        fill_at = filled_at.isoformat() if filled_at is not None else now()
        event: tuple[str, int] | None = None
        error = state if state in FAILED_ORDER_STATES else None
        with _connect(self.db_path) as conn:
            row = dict(conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone())
            previous_state, previous_qty = row["state"], row["applied_qty"]
            qty, price = self._validated_cumulative_fill(row, order, state)
            applied = qty
            payload = _payload(row)
            if self._is_bracket_leg(row):
                payload["broker_qty"] = self._validated_leg_quantity(order, qty)
            if qty > row["applied_qty"]:
                if price is None:
                    raise ValueError("Filled quantity without confirmed price")
                # updated_at moves with every later lookup, so it cannot tell when this happened.
                payload["filled_at"] = fill_at
                if row["purpose"] == "entry":
                    row["trade_id"] = self._apply_entry_fill(
                        conn, row, payload, qty, price, fill_at
                    )
                    if row["applied_qty"] == 0:
                        event = ("open", row["trade_id"])
                else:
                    if self._is_bracket_leg(row):
                        self._require_settled_entry(conn, row)
                        applied = self._applicable_leg_quantity(conn, row, qty)
                        if applied < qty:
                            error = f"Both legs filled: {qty - applied} of {qty} shares were extra"
                            self.blocked = error  # the account may report them a moment later
                    trade_closed = applied > row["applied_qty"] and self._apply_exit_fill(
                        conn,
                        row,
                        payload,
                        applied,
                        qty,
                        price,
                        fill_at,
                        state if applied == qty else "filled",  # it had shares to spare
                        confirmed_time=filled_at is not None,
                    )
                    if trade_closed:
                        event = ("close", row["trade_id"])
            _update(
                conn,
                "orders",
                order_id,
                {
                    "broker_id": str(order.id),
                    "state": state,
                    "filled_qty": qty,
                    "applied_qty": applied,
                    "fill_price": price,
                    "trade_id": row["trade_id"],
                    "payload_json": json.dumps(payload),
                    "last_error": error,
                    "updated_at": now(),
                },
            )
        if state != previous_state or qty != previous_qty:
            log_event(
                logger,
                "order_state",
                logging.WARNING if state in FAILED_ORDER_STATES else logging.INFO,
                order_id=order_id,
                ticker=row["ticker"],
                state=state,
                filled_qty=qty,
                fill_price=price,
                trade_id=row["trade_id"],
            )
        self._reload_open_positions()
        if event:
            with _connect(self.db_path) as conn:
                payload = dict(
                    conn.execute("SELECT * FROM trades WHERE id=?", (event[1],)).fetchone()
                )
            self.events.append((event[0], payload))

    def _validated_cumulative_fill(
        self, row: Mapping[str, Any], order: Any, state: str
    ) -> tuple[int, float | None]:
        reported_qty = _float_or_default(getattr(order, "filled_qty", None), 0)
        price = _float_or_default(getattr(order, "filled_avg_price", None))
        if (
            reported_qty < row["applied_qty"]
            or reported_qty > row["requested_qty"]
            or int(reported_qty) != reported_qty
        ):
            raise ValueError("Inconsistent broker cumulative quantity")
        qty = int(reported_qty)
        if qty and (price is None or price <= 0):
            raise ValueError("Filled quantity without confirmed price")
        if state == "filled" and qty != row["requested_qty"] and not self._is_bracket_leg(row):
            raise ValueError("Filled status without complete quantity")
        return qty, price

    @staticmethod
    def _validated_leg_quantity(order: Any, filled_qty: int) -> int:
        broker_qty = _float_or_default(getattr(order, "qty", None))
        if broker_qty is None or broker_qty < filled_qty or int(broker_qty) != broker_qty:
            raise ValueError("Invalid broker protective quantity")
        return int(broker_qty)

    def _apply_entry_fill(
        self,
        conn: sqlite3.Connection,
        row: Mapping[str, Any],
        payload: Mapping[str, Any],
        qty: int,
        price: float,
        fill_at: str,
    ) -> int:
        intent_at = payload.get("decision_at") or row["created_at"]
        reject_split_window(row["ticker"], utc(intent_at), utc(fill_at))
        if row["trade_id"] is None:
            position = {
                **payload,
                "entry": price,
                "shares": qty,
                "remaining_shares": qty,
                "entry_at": fill_at,
                "backend": "alpaca",
                "account": self.account,
                "entry_order_id": row["id"],
            }
            return _insert(conn, "trades", trade_values(position))
        _update(
            conn,
            "trades",
            row["trade_id"],
            {"entry": price, "shares": qty, "remaining_shares": qty},
        )
        return row["trade_id"]

    @staticmethod
    def _require_settled_entry(conn: sqlite3.Connection, leg: Mapping[str, Any]) -> None:
        """Legs activate after the entry; until its last fill is known, quantity and price move."""
        entry = conn.execute(
            "SELECT state FROM orders WHERE id=?", (_parent_order_id(leg),)
        ).fetchone()
        if entry and entry["state"] not in TERMINAL_ORDER_STATES:
            raise ValueError("Exit fill awaits the final quantity of its entry")

    @staticmethod
    def _applicable_leg_quantity(conn: sqlite3.Connection, leg: Mapping[str, Any], qty: int) -> int:
        """In a fast market both legs can fill. The trade takes the shares it still has; the rest
        changed only the account, whose mismatch blocks entries until someone corrects it."""
        trade = conn.execute("SELECT * FROM trades WHERE id=?", (leg["trade_id"],)).fetchone()
        return min(qty, leg["applied_qty"] + _remaining_shares(trade))

    @staticmethod
    def _apply_exit_fill(
        conn: sqlite3.Connection,
        row: Mapping[str, Any],
        payload: Mapping[str, Any],
        applied_qty: int,
        filled_qty: int,
        price: float,
        fill_at: str,
        state: str,
        *,
        confirmed_time: bool,
    ) -> bool:
        trade = dict(conn.execute("SELECT * FROM trades WHERE id=?", (row["trade_id"],)).fetchone())
        if position_split(trade["ticker"], trade, fill_at):
            raise ValueError("Exit crosses a known stock split. Reconcile the fill explicitly")
        reason = payload.get("exit_reason")
        # A late lookup of a partial fill can predate the exit already on record.
        if (
            state != "filled"
            and trade["exit_at"]
            and (not confirmed_time or utc(fill_at) <= utc(trade["exit_at"]))
        ):
            fill_at, reason = utc(trade["exit_at"]).isoformat(), trade["exit_reason"]
        delta = applied_qty - row["applied_qty"]
        new_shares = filled_qty - row["filled_qty"]
        notional = filled_qty * price - row["filled_qty"] * (row["fill_price"] or 0)
        if delta < new_shares:
            # The broker reports a cumulative average. Prorate only the new fills on overfill.
            notional *= delta / new_shares
        signed = 1 if trade["direction"] == "LONG" else -1
        gross = (trade["gross_pnl"] or 0) + signed * (notional - delta * trade["entry"])
        remaining = _remaining_shares(trade) - delta
        if remaining < 0:
            raise ValueError("Exit quantity exceeds remaining exposure")
        values = {
            "remaining_shares": remaining,
            "gross_pnl": round(gross, 2),
            "pnl": round(gross, 2),
            "costs": 0,
            "exit_reason": reason,
            "exit_at": fill_at,
        }
        if remaining == 0:
            total_exit = trade["entry"] + signed * gross / trade["shares"]
            elapsed = None  # legacy trades have no entry time
            bars = trade["observed_bars"] or 0
            if trade["entry_at"]:
                held = datetime.fromisoformat(fill_at) - datetime.fromisoformat(trade["entry_at"])
                elapsed = max(0, held.total_seconds())
                bars = _bars_held(trade["entry_at"], fill_at) or bars
            values.update(
                outcome=outcome(round(gross, 2)),
                exit_price=total_exit,
                closed_at=now(),
                bars_held=bars,
                exit_bar=payload.get("exit_bar"),
                elapsed_seconds=elapsed,
            )
        _update(conn, "trades", row["trade_id"], values)
        return remaining == 0

    def _discover_legs(self, order_id: str, order: Any) -> None:
        """Persist broker-generated child identities before applying their fills."""
        with _connect(self.db_path) as conn:
            parent = dict(conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone())
            payload = _payload(parent)
            for leg in getattr(order, "legs", None) or []:
                kind = str(getattr(getattr(leg, "type", None), "value", getattr(leg, "type", "")))
                if kind not in ("limit", "stop"):
                    raise ValueError("Unexpected bracket leg type")
                leg_order_id = "leg-" + str(leg.id)
                child_payload = {
                    "direction": payload["direction"],
                    "parent_id": order_id,
                    "exit_reason": "target" if kind == "limit" else "stop",
                }
                existing = conn.execute(
                    "SELECT id FROM orders WHERE id=?", (leg_order_id,)
                ).fetchone()
                if not existing:
                    _insert(
                        conn,
                        "orders",
                        dict(
                            id=leg_order_id,
                            broker_id=str(leg.id),
                            source="live",
                            backend="alpaca",
                            account=self.account,
                            ticker=parent["ticker"],
                            purpose="exit",
                            state="new",
                            requested_qty=parent["requested_qty"],
                            trade_id=parent["trade_id"],
                            payload_json=json.dumps(child_payload),
                            created_at=now(),
                            updated_at=now(),
                        ),
                    )
                elif parent["trade_id"] is not None:
                    _update(conn, "orders", leg_order_id, {"trade_id": parent["trade_id"]})
        legs = {str(leg.id): leg for leg in getattr(order, "legs", None) or []}
        if legs:
            children = [
                row for row in self._orders(parent["ticker"]) if _parent_order_id(row) == order_id
            ]
            self._sync_bracket_legs(children, legs)

    @staticmethod
    def _is_bracket_leg(row: OrderRow) -> bool:
        return bool(_parent_order_id(row))

    def has_bracket(self, ticker: str) -> bool:
        pos = self.open_positions.get(ticker)
        return bool(
            pos
            and any(
                o["id"] == pos.get("entry_order_id") and _is_bracket(o)
                for o in self._orders(ticker)
            )
        )

    def can_exit_on_trigger(self, ticker: str) -> bool:
        """A resting bracket leg exits by itself; a market order beside it would sell twice."""
        return not self.has_bracket(ticker) or self._protection_ended(ticker)

    def _protection_ended(self, ticker: str) -> bool:
        entry_id = self.open_positions[ticker].get("entry_order_id")
        orders = self._orders(ticker)
        entry = [o for o in orders if o["id"] == entry_id]
        legs = [o for o in orders if self._is_bracket_leg(o) and _parent_order_id(o) == entry_id]
        return len(legs) == 2 and all(o["state"] in TERMINAL_ORDER_STATES for o in entry + legs)

    def request_session_flatten(self) -> None:
        """Persist cancellation intent even when an entry has no trade yet."""
        with _connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM orders WHERE backend='alpaca' AND account=? AND purpose='entry'",
                (self.account,),
            ).fetchall()
            for row in rows:
                payload = _payload(row)
                if (
                    _is_bracket(row)
                    and row["state"] not in TERMINAL_ORDER_STATES
                    and not payload.get("pending_exit")
                ):
                    payload["pending_exit"] = {"reason": "session_close"}
                    _update(
                        conn,
                        "orders",
                        row["id"],
                        {"payload_json": json.dumps(payload), "updated_at": now()},
                    )

    def _cancel_flatten_entries(self) -> None:
        orders = self._orders()
        flatten = {
            o["id"]: o
            for o in orders
            if o["purpose"] == "entry" and _payload(o).get("pending_exit")
        }
        for row in orders:
            entry = flatten.get(_parent_order_id(row) or row["id"])
            if row["state"] in TERMINAL_ORDER_STATES or entry is None:
                continue
            # The legs of a fill, also one not seen yet, protect a position: close_position
            # cancels them, once the account confirms the quantity to exit.
            if self._is_bracket_leg(row) and (
                entry["applied_qty"] > 0 or entry["state"] not in TERMINAL_ORDER_STATES
            ):
                continue
            if self._requires_split_review(row["ticker"]):
                continue
            if not row["broker_id"]:
                self.blocked = self.blocked or "Flatten entry identity awaiting reconciliation"
                continue
            log_event(
                logger,
                "cancel_requested",
                order_id=row["id"],
                broker_id=row["broker_id"],
                ticker=row["ticker"],
                reason="session_flatten",
            )
            try:
                self._client.cancel_order_by_id(row["broker_id"])
            except Exception as exc:
                self._mark_unresolved(row["id"], exc)
        # A DELETE is only an acknowledgement. Observe terminal states next tick.

    def reconcile(self) -> bool:
        self.blocked = None
        self.safe_to_flatten = False
        observed: dict[str, float] | None = None
        observation_at: str | None = None
        orders = self._orders()
        self._sync_orders(orders, self._fetch_open_orders(orders))
        self._cancel_flatten_entries()
        try:
            observed = self._fetch_broker_positions()
            observation_at = now()
            self._block_on_exposure_mismatch(observed)
            orders = self._orders()
            self._block_on_unsettled_orders(orders)
            for ticker in self.open_positions:
                if self._requires_split_review(ticker):
                    break
            self.safe_to_flatten = self.blocked is None
            self._block_on_incomplete_bracket_protection(orders)
            self.capital = self._fetch_account_equity()
        except Exception as exc:
            self.safe_to_flatten = False
            self.blocked = f"Reconciliation unavailable: {exc}"
        self._record_broker_observation(observed, observation_at)
        return self.blocked is None

    def _sync_orders(
        self, orders: list[dict[str, Any]], open_orders: Mapping[str, Any] | None = None
    ) -> None:
        known_leg_counts = self._count_known_legs_by_parent(orders)
        siblings: dict[str, list[dict[str, Any]]] = {}
        refreshed_brackets = set()
        for row in orders:
            parent_id = _parent_order_id(row)
            if parent_id:
                siblings.setdefault(parent_id, []).append(row)
                continue
            listed = (open_orders or {}).get(row["broker_id"])
            if self._sync_order_with_broker(row, known_leg_counts.get(row["id"], 0), listed):
                refreshed_brackets.add(row["id"])
        for parent_id, legs in siblings.items():
            if parent_id not in refreshed_brackets:
                self._sync_bracket_legs(legs, open_orders or {})

    def _sync_bracket_legs(self, legs: list[dict[str, Any]], listed: Mapping[str, Any]) -> None:
        active = [row for row in legs if row["state"] not in TERMINAL_ORDER_STATES]
        if not active:
            return
        try:
            updates = [
                (row, listed.get(row["broker_id"]) or self._fetch_broker_order(row))
                for row in active
            ]
            self._order_leg_fills(updates)
        except Exception as exc:
            for row in active:
                self._mark_unresolved(row["id"], exc)
            return
        for row, order in updates:
            try:
                self._apply_broker_order_state(row["id"], order)
            except Exception as exc:
                self._mark_unresolved(row["id"], exc)
                return

    def _order_leg_fills(self, updates: list[tuple[dict[str, Any], Any]]) -> None:
        if len(updates) < 2:
            return
        new_shares = []
        for row, order in updates:
            qty, _ = self._validated_cumulative_fill(row, order, _status(order))
            self._validated_leg_quantity(order, qty)
            new_shares.append(qty - row["filled_qty"])
        if not all(new_shares):
            return
        position = self.open_positions.get(updates[0][0]["ticker"])
        if position is None:
            return
        times = [_confirmed_fill_time(order) for _, order in updates]
        if None not in times and len(set(times)) == len(updates):
            updates.sort(key=lambda update: utc(update[1].filled_at))
        elif sum(new_shares) == position["remaining_shares"] and self._has_confirmed_closing_leg(
            updates
        ):
            updates.sort(key=lambda update: _status(update[1]) == "filled")
        elif sum(new_shares) >= position["remaining_shares"]:
            raise ValueError("Competing bracket fills need distinct confirmed execution times")

    @staticmethod
    def _has_confirmed_closing_leg(updates: list[tuple[dict[str, Any], Any]]) -> bool:
        # Alpaca can omit the partial leg's timestamp when the resized sibling closes the trade.
        if len(updates) != 2:
            return False
        partial, closing = sorted(updates, key=lambda update: _status(update[1]) == "filled")
        row, canceled = partial
        _, filled = closing
        return (
            _status(canceled) in {"canceled", "pending_cancel"}
            and getattr(canceled, "filled_at", None) is None
            and float(canceled.filled_qty) < row["requested_qty"]
            and _status(filled) == "filled"
            and getattr(filled, "filled_at", None) is not None
        )

    def _fetch_open_orders(self, orders: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
        """One request instead of one per resting order; a full watchlist would exceed the
        account's request limit. An order missing here proves nothing and is looked up by ID."""
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        resting = [o for o in orders if o["state"] not in TERMINAL_ORDER_STATES and o["broker_id"]]
        if len(resting) < 2:
            return {}
        try:
            listed = self._client.get_orders(
                GetOrdersRequest(status=QueryOrderStatus.OPEN, limit=500, nested=False)
            )
            return {str(order.id): order for order in listed}
        except Exception as exc:
            log_event(
                logger, "open_orders_unavailable", logging.WARNING, error=_error_text(exc)[:200]
            )
            return {}

    def _requires_split_review(self, ticker: str) -> bool:
        position = self.open_positions.get(ticker)
        split = position_split(ticker, position, now())
        if not split:
            return False
        self.blocked = (
            f"{ticker} stock split on {split}. Reconcile shares and protection explicitly"
        )
        return True

    def _confirm_exposure(self, ticker: str) -> bool:
        self._sync_orders(self._orders(ticker))
        try:
            held = self._fetch_broker_positions().get(ticker, 0)
        except Exception as exc:
            self.blocked = f"Reconciliation unavailable: {exc}"
            return False
        position = self.open_positions.get(ticker)
        if position is None:
            return False
        if self._requires_split_review(ticker):
            return False
        needed = self._signed_shares(position)
        entry_at = position.get("entry_at")
        if held != needed and (
            not entry_at
            or utc(entry_at).tz_convert("America/New_York").date()
            != utc(now()).tz_convert("America/New_York").date()
        ):
            self.blocked = f"{ticker} overnight exposure mismatch. Reconcile shares before exit"
            return False
        return held >= needed if needed > 0 else held <= needed

    @staticmethod
    def _signed_shares(position: Mapping[str, Any]) -> int:
        return position["remaining_shares"] * (1 if position["direction"] == "LONG" else -1)

    def _record_broker_observation(
        self, observed_positions: dict[str, float] | None, observed_at: str | None
    ) -> None:
        # Observational metadata only. Never expose broker exceptions in dashboard data.
        try:
            with _connect(self.db_path) as conn:
                conn.execute(
                    "INSERT INTO broker_observations VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(account) DO UPDATE SET attempted_at=excluded.attempted_at, "
                    "observed_at=COALESCE(excluded.observed_at,broker_observations.observed_at), "
                    "reconciled_at=COALESCE(excluded.reconciled_at,broker_observations.reconciled_at), "
                    "status=excluded.status, "
                    "positions_json=COALESCE(excluded.positions_json,broker_observations.positions_json)",
                    (
                        self.account,
                        now(),
                        observed_at,
                        now() if not self.blocked else None,
                        "ok" if not self.blocked else "unconfirmed",
                        json.dumps(observed_positions) if observed_positions is not None else None,
                    ),
                )
        except sqlite3.Error:
            # Telemetry failure must not interrupt execution or change its result.
            # Persisted evidence retains its original timestamp and expires normally.
            pass

    @staticmethod
    def _count_known_legs_by_parent(orders: Iterable[Mapping[str, Any]]) -> dict[str, int]:
        """Legs without a trade do not count: the engine died between the fill and the link."""
        counts: dict[str, int] = {}
        for row in orders:
            parent_id = _parent_order_id(row)
            if parent_id and row["trade_id"] is not None:
                counts[parent_id] = counts.get(parent_id, 0) + 1
        return counts

    def _sync_order_with_broker(
        self, row: Mapping[str, Any], known_leg_count: int, listed: Any = None
    ) -> bool:
        """Return true when a nested lookup superseded the earlier open-order snapshot."""
        if not self._needs_broker_sync(row, known_leg_count):
            return False
        if row["state"] == "pending_submission":
            # Outside the try: a journal error here must not mark an unsent order as uncertain,
            # or its exit waits out UNKNOWN_ORDER_GRACE. The worker tries again.
            self._resolve_pending_submission(row)
            return False
        try:
            # An entry needs its own lookup, because only that one names the legs.
            order = listed if listed and not _is_bracket(row) else self._fetch_broker_order(row)
            self._apply_broker_order_state(row["id"], order)
            if _is_bracket(row):
                self._discover_legs(row["id"], order)
                return bool(getattr(order, "legs", None))
        except Exception as exc:
            if row["state"] == "unresolved" and not row["broker_id"]:
                self._settle_unanswered_submission(row, exc)
            else:
                self._mark_unresolved(row["id"], exc)
        return False

    def _settle_unanswered_submission(self, row: Mapping[str, Any], exc: Exception) -> None:
        from alpaca.common.exceptions import APIError

        payload = _payload(row)
        unknown_since = payload.pop("unknown_since", None)
        if isinstance(exc, APIError) and exc.status_code == 404:
            unknown_since = unknown_since or now()
            age = datetime.fromisoformat(now()) - datetime.fromisoformat(unknown_since)
            if age >= UNKNOWN_ORDER_GRACE:
                minutes = UNKNOWN_ORDER_GRACE.seconds // 60
                self._mark_refused(
                    row["id"], RuntimeError(f"Alpaca did not know this order for {minutes} minutes")
                )
                return
            payload["unknown_since"] = unknown_since
        with _connect(self.db_path) as conn:
            _update(conn, "orders", row["id"], {"payload_json": json.dumps(payload)})
        self._mark_unresolved(row["id"], exc)

    @staticmethod
    def _needs_broker_sync(row: Mapping[str, Any], known_leg_count: int) -> bool:
        if row["state"] not in TERMINAL_ORDER_STATES:
            return True
        return _is_bracket(row) and known_leg_count != 2 and row["applied_qty"] > 0

    def _resolve_pending_submission(self, row: Mapping[str, Any]) -> None:
        """The request was never sent: a locked journal, a full disk or a stop came between."""
        payload = _payload(row)
        if row["purpose"] == "exit":
            # The position keeps its pending exit; close_position confirms the shares again.
            self._drop_unsent(row, "Not sent: the exit is decided again")
            return
        if _is_bracket(row) and payload.get("pending_exit"):
            self._drop_unsent(row)
            return
        self._submit(row["id"])

    def _drop_unsent(
        self, row: Mapping[str, Any], error: str | None = None, skip_reason: str | None = None
    ) -> None:
        log_event(
            logger,
            "order_not_sent",
            logging.WARNING,
            order_id=row["id"],
            ticker=row["ticker"],
            reason=error,
        )
        with _connect(self.db_path) as conn:
            values = {"state": "canceled", "last_error": error, "updated_at": now()}
            _update(conn, "orders", row["id"], values)
            if skip_reason and row["signal_id"] is not None:
                _update(conn, "signals", row["signal_id"], {"skip_reason": skip_reason})

    def _fetch_broker_order(self, row: Mapping[str, Any]) -> Any:
        from alpaca.trading.requests import GetOrderByIdRequest

        if not row["broker_id"]:
            return self._client.get_order_by_client_id(row["id"])
        if _is_bracket(row):
            return self._client.get_order_by_id(
                row["broker_id"], filter=GetOrderByIdRequest(nested=True)
            )
        return self._client.get_order_by_id(row["broker_id"])

    def _fetch_broker_positions(self) -> dict[str, float]:
        signed_qty_by_symbol: dict[str, float] = {}
        for position in self._client.get_all_positions():
            qty = _float_or_default(position.qty)
            if qty is None:
                raise ValueError("Missing broker position quantity")
            side = str(
                getattr(getattr(position, "side", None), "value", getattr(position, "side", ""))
            ).lower()
            if side in ("long", "short"):
                qty = abs(qty) * (1 if side == "long" else -1)
            signed_qty_by_symbol[position.symbol] = qty
        return signed_qty_by_symbol

    def _block_on_exposure_mismatch(self, broker_positions: dict[str, float]) -> None:
        expected = {s: self._signed_shares(pos) for s, pos in self.open_positions.items()}
        if broker_positions != expected:
            self.blocked = (
                f"Broker/DB exposure mismatch: expected={expected}, actual={broker_positions}"
            )

    def _block_on_unsettled_orders(self, orders: Iterable[Mapping[str, Any]]) -> None:
        if any(
            o["state"] not in TERMINAL_ORDER_STATES
            and not (
                self._is_bracket_leg(o)
                and o["state"] in ("new", "accepted", "held", "partially_filled")
            )
            for o in orders
        ):
            self.blocked = self.blocked or "Order execution pending reconciliation"

    def _block_on_incomplete_bracket_protection(self, orders: list[dict[str, Any]]) -> None:
        by_id = {o["id"]: o for o in orders}
        legs_by_trade: dict[int, list[dict[str, Any]]] = {}
        for row in orders:
            if self._is_bracket_leg(row):
                legs_by_trade.setdefault(row["trade_id"], []).append(row)
        for pos in self.open_positions.values():
            parent = by_id.get(pos["entry_order_id"])
            if parent and _is_bracket(parent):
                legs = [
                    o
                    for o in legs_by_trade.get(pos["db_id"], [])
                    if o["state"] not in TERMINAL_ORDER_STATES
                ]
                quantities_match = all(
                    _payload(o).get("broker_qty", -1) - o["applied_qty"] == pos["remaining_shares"]
                    for o in legs
                )
                if len(legs) != 2 or parent["state"] != "filled" or not quantities_match:
                    self.blocked = (
                        self.blocked or "Bracket protection incomplete; reconcile explicitly"
                    )

    def _fetch_account_equity(self) -> float:
        account = self._client.get_account()
        equity = _float_or_default(account.equity)
        if equity is None:
            return self.capital
        self._observe_equity(account, equity)
        return equity

    def _observe_equity(self, account: Any, equity: float) -> None:
        if not getattr(account, "id", None) or str(account.id) != self.account:
            raise ValueError("Paper account identity mismatch")
        try:
            record_paper_equity(self.db_path, self.account, now(), equity)
        except sqlite3.Error:
            logger.warning("Paper equity observation could not be saved")

    def alpaca_open_symbols(self) -> set[str]:
        return {p.symbol for p in self._client.get_all_positions()}

    def open_position(
        self, signal: Mapping[str, Any], entry_bar: int, signal_id: int | None = None
    ) -> dict[str, Any] | None:
        if signal["direction"] not in ("LONG", "SHORT"):
            self._skip_entry(signal, signal_id, "not_a_trade_direction")
            return None
        if self.has_open(signal["ticker"]):
            self._skip_entry(signal, signal_id, "position_or_order_open")
            return None
        if self.blocked:
            self._skip_entry(signal, signal_id, "blocked", blocked=self.blocked)
            return None
        shares = math.floor(self.capital * self.position_pct / signal["entry"])
        if shares < 1:
            self._skip_entry(
                signal, signal_id, "under_one_share", capital=self.capital, entry=signal["entry"]
            )
            return None
        levels: dict[str, float] = {}
        for name in ("stop", "target"):
            value = _float_or_default(signal.get(name))
            if value is None or value <= 0:
                self._skip_entry(signal, signal_id, f"invalid_{name}", value=value)
                return None
            tick = Decimal("0.01") if value >= 1 else Decimal("0.0001")
            levels[name] = float(Decimal(str(value)).quantize(tick, rounding=ROUND_HALF_UP))
        if not (
            levels["stop"] < signal["entry"] < levels["target"]
            if signal["direction"] == "LONG"
            else levels["target"] < signal["entry"] < levels["stop"]
        ):
            self._skip_entry(signal, signal_id, "levels_out_of_order", **levels)
            return None
        payload = {
            **signal,
            **levels,
            "entry_bar": entry_bar,
            "signal_id": signal_id,
            "execution_policy": "bracket_v1",
        }
        order_id = self._intent(signal["ticker"], "entry", shares, payload, signal_id)
        self._submit(order_id)
        return self.open_positions.get(signal["ticker"])

    def _skip_entry(
        self, signal: Mapping[str, Any], signal_id: int | None, reason: str, **fields: object
    ) -> None:
        log_event(
            logger,
            "order_skipped",
            logging.INFO,
            exc_info=False,
            ticker=signal.get("ticker"),
            signal_id=signal_id,
            reason=reason,
            **fields,
        )

    def _release_protection(self, ticker: str, position: Mapping[str, Any]) -> bool:
        """Cancel what still works for this position. True once nothing does."""
        orders = self._orders(ticker)
        entry_id = position["entry_order_id"]
        if sum(_parent_order_id(o) == entry_id for o in orders) != 2:
            self.blocked = "Bracket children unknown; flatten cannot safely proceed"
            return False
        active = [
            o
            for o in orders
            if o["state"] not in TERMINAL_ORDER_STATES
            and (o["trade_id"] == position["db_id"] or o["id"] == entry_id)
        ]
        # A partial entry can still fill for more than the exposure just confirmed.
        active_entry = [row for row in active if row["id"] == entry_id]
        for row in active_entry or active:
            if not self._is_bracket_leg(row) and row["purpose"] == "exit":
                return False
            log_event(
                logger,
                "cancel_requested",
                order_id=row["id"],
                broker_id=row["broker_id"],
                ticker=ticker,
                reason=position["pending_exit"]["reason"],
            )
            try:
                self._client.cancel_order_by_id(row["broker_id"])
            except Exception as exc:
                self._mark_unresolved(row["id"], exc)
                return False
        # A successful DELETE acknowledges a request, not cancellation.
        # Next heartbeat rechecks fills and confirmed terminal states.
        return not active

    def close_position(
        self,
        ticker: str,
        exit_price: float,
        outcome: str,
        exit_bar: int,
        bars_held: int | None = None,
        exit_reason: str | None = None,
    ) -> dict[str, Any] | None:
        if self._requires_split_review(ticker):
            return None
        bracket = self.has_bracket(ticker)
        # OHLC is never an instruction to duplicate a resting protective leg.
        triggered = (exit_reason or outcome.lower()) in ("stop", "target")
        if bracket and triggered and not self._protection_ended(ticker):
            return None
        position = self.open_positions.get(ticker)
        if position is None:
            return None
        position["pending_exit"] = {"reason": exit_reason or outcome.lower(), "exit_bar": exit_bar}
        save_position(position, self.db_path)
        confirmed = self._confirm_exposure(ticker)
        position = self.open_positions.get(ticker)
        # A market order for shares the account does not hold would open the opposite position,
        # and without an exit the protective legs must stay in place.
        if position is None or not confirmed:
            return None
        if bracket and not self._release_protection(ticker, position):
            return None
        if any(o["state"] not in TERMINAL_ORDER_STATES for o in self._orders(ticker)):
            return None
        payload = {
            "direction": position["direction"],
            "exit_reason": exit_reason or outcome.lower(),
            "exit_bar": exit_bar,
        }
        order_id = self._intent(
            ticker, "exit", position["remaining_shares"], payload, trade_id=position["db_id"]
        )
        self._submit(order_id)
        with _connect(self.db_path) as conn:
            row = dict(
                conn.execute("SELECT * FROM trades WHERE id=?", (position["db_id"],)).fetchone()
            )
        if row["outcome"] == "OPEN":
            return None
        row["status"] = "CLOSED"
        self.closed_trades.append(row)
        return row
