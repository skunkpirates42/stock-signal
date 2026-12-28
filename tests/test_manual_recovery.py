import json
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alpaca.trading.enums import OrderClass, OrderSide, OrderStatus, QueryOrderStatus

from db.logger import _connect, _insert, init_db, log_trade_open
from trades import manual_recovery as recovery
from trades.alpaca_broker import AlpacaBroker


@pytest.fixture
def sale(tmp_path):
    path = tmp_path / "journal.db"
    init_db(path)
    entered = datetime(2025, 2, 3, 14, 33, tzinfo=timezone.utc)
    entry = SimpleNamespace(
        id=uuid4(),
        client_order_id="ss-paper",
        submitted_at=entered - timedelta(seconds=1),
        filled_at=entered,
        side=OrderSide.BUY,
        position_intent=None,
        symbol="ABC",
        status=OrderStatus.FILLED,
        qty="10",
        filled_qty="10",
        filled_avg_price="100",
    )
    exit_order = SimpleNamespace(
        **{
            **vars(entry),
            "id": uuid4(),
            "client_order_id": "dashboard",
            "side": OrderSide.SELL,
            "submitted_at": entered + timedelta(minutes=8),
            "filled_at": entered + timedelta(minutes=9),
            "filled_avg_price": "101.25",
            "order_class": OrderClass.SIMPLE,
            "position_intent": "sell_to_close",
            "replaces": None,
            "replaced_by": None,
        }
    )
    trade_id = log_trade_open(
        dict(
            ticker="ABC",
            backend="alpaca",
            account="paper",
            direction="LONG",
            entry_order_id=entry.client_order_id,
            entry_at=entered.isoformat(),
            shares=10,
            entry=100,
        ),
        path,
    )
    with _connect(path) as conn:
        _insert(
            conn,
            "orders",
            dict(
                id=entry.client_order_id,
                broker_id=str(entry.id),
                source="live",
                backend="alpaca",
                account="paper",
                ticker="ABC",
                purpose="entry",
                state="filled",
                requested_qty=10,
                filled_qty=10,
                applied_qty=10,
                fill_price=100,
                trade_id=trade_id,
                payload_json="{}",
            ),
        )
    client = Mock(spec=["get_account", "get_orders", "get_all_positions"])
    client.get_account.return_value = SimpleNamespace(id="paper", equity=100000)
    client.get_orders.return_value = [exit_order, entry]
    client.get_all_positions.return_value = []
    return SimpleNamespace(
        client=client,
        entry=entry,
        exit=exit_order,
        path=path,
        args=(client, path, trade_id, str(exit_order.id)),
    )


def journal(path):
    with _connect(path) as conn:
        return (
            dict(conn.execute("SELECT * FROM trades").fetchone()),
            [dict(row) for row in conn.execute("SELECT * FROM orders ORDER BY purpose")],
        )


@pytest.mark.parametrize("short", [False, True])
def test_preview_apply_restart_and_repeat(sale, short):
    if short:
        sale.entry.side = OrderSide.SELL
        sale.entry.position_intent = "sell_to_open"
        sale.exit.side = OrderSide.BUY
        sale.exit.position_intent = "buy_to_close"
        with _connect(sale.path) as conn:
            conn.execute("UPDATE trades SET direction='SHORT'")
    before = journal(sale.path)
    assert "Preview only" in recovery.recover_exit(*sale.args)
    assert journal(sale.path) == before
    request = sale.client.get_orders.call_args.args[0]
    assert request.status == QueryOrderStatus.ALL and request.symbols == ["ABC"]
    assert request.nested is False and request.limit == 500
    assert "Recorded" in recovery.recover_exit(*sale.args, apply=True)
    trade, (entry, exit_order) = journal(sale.path)
    assert trade["outcome"] == ("LOSS" if short else "WIN")
    assert trade["pnl"] == trade["gross_pnl"] == (-12.5 if short else 12.5)
    assert trade["exit_price"] == 101.25
    assert trade["remaining_shares"] == 0
    assert trade["exit_at"] == sale.exit.filled_at.isoformat()
    assert trade["elapsed_seconds"] == 540 and trade["bars_held"] == 3
    assert trade["exit_reason"] == "manual"
    assert exit_order["broker_id"] == str(sale.exit.id)
    assert exit_order["trade_id"] == trade["id"]
    assert exit_order["applied_qty"] == exit_order["filled_qty"] == 10
    assert exit_order["state"] == "filled" and exit_order["fill_price"] == 101.25
    payload = json.loads(exit_order["payload_json"])
    assert payload["entry_broker_id"] == entry["broker_id"]
    assert payload["filled_at"] == trade["exit_at"]
    assert payload["side"] == ("buy" if short else "sell")
    with pytest.raises(recovery.RecoveryRefused):
        recovery.recover_exit(*sale.args, apply=True)
    broker = AlpacaBroker(client=sale.client, db_path=sale.path)
    assert not broker.has_open("ABC") and broker.reconcile()
    assert journal(sale.path) == (trade, [entry, exit_order])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("symbol", "XYZ"),
        ("side", "buy"),
        ("position_intent", "sell_to_open"),
        ("status", "partially_filled"),
        ("filled_qty", "9"),
        ("filled_qty", "11"),
        ("qty", "11"),
        ("filled_qty", "10.0000000000000001"),
        ("filled_avg_price", None),
        ("filled_qty", None),
        ("filled_avg_price", "nan"),
        ("filled_avg_price", "0"),
        ("filled_at", None),
        ("filled_at", datetime(2025, 2, 3, 14, 42)),
        ("filled_at", datetime(2025, 2, 3, 14, 32, tzinfo=timezone.utc)),
        ("filled_at", datetime(2099, 2, 3, 14, 42, tzinfo=timezone.utc)),
        ("order_class", "bracket"),
        ("client_order_id", "ss-other"),
        ("replaces", "other"),
        ("id", uuid4()),
    ],
)
def test_unverified_exit_never_books(sale, field, value):
    setattr(sale.exit, field, value)
    before = journal(sale.path)
    with pytest.raises(recovery.RecoveryRefused):
        recovery.recover_exit(*sale.args, apply=True)
    assert journal(sale.path) == before


@pytest.mark.parametrize(
    "condition",
    [
        "other_account",
        "position",
        "active",
        "conflicting_fill",
        "truncated",
        "missing_entry",
        "wrong_entry",
        "split",
    ],
)
def test_ambiguous_history_blocks(sale, condition, monkeypatch):
    if condition == "other_account":
        sale.client.get_account.return_value.id = "other"
    elif condition == "position":
        sale.client.get_all_positions.return_value = [SimpleNamespace(symbol="ABC")]
    elif condition == "truncated":
        monkeypatch.setattr(recovery, "HISTORY_LIMIT", 2)
    elif condition == "missing_entry":
        sale.client.get_orders.return_value.pop()
    elif condition == "wrong_entry":
        sale.entry.filled_avg_price = "98"
    elif condition == "split":
        monkeypatch.setattr(
            recovery, "reject_split_window", Mock(side_effect=recovery.SplitHistoryError("split"))
        )
    else:
        sale.client.get_orders.return_value.append(
            SimpleNamespace(
                id=uuid4(),
                symbol="ABC",
                status="new" if condition == "active" else "canceled",
                filled_qty="1",
                updated_at=sale.exit.filled_at,
            )
        )
    before = journal(sale.path)
    with pytest.raises(ValueError):
        recovery.recover_exit(*sale.args, apply=True)
    assert journal(sale.path) == before


@pytest.mark.parametrize(
    "condition", ["duplicate", "unsettled", "race", "rollback", "partial", "replay"]
)
def test_refuse_stale_or_conflicting_journal(sale, condition, monkeypatch):
    with _connect(sale.path) as conn:
        if condition == "partial":
            conn.execute("UPDATE trades SET remaining_shares=4")
        elif condition == "replay":
            conn.execute("UPDATE trades SET source='backtest'")
        elif condition in ("duplicate", "unsettled"):
            _insert(
                conn,
                "orders",
                dict(
                    id="another",
                    broker_id=str(sale.exit.id) if condition == "duplicate" else "other",
                    account="paper",
                    backend="alpaca",
                    ticker="ABC",
                    state="filled" if condition == "duplicate" else "unresolved",
                ),
            )
    if condition == "race":

        def change_trade():
            with _connect(sale.path) as conn:
                conn.execute("UPDATE trades SET observed_bars=5")
            return []

        sale.client.get_all_positions.side_effect = change_trade
    if condition == "rollback":
        monkeypatch.setattr(AlpacaBroker, "_apply_exit_fill", Mock(return_value=False))
    before = journal(sale.path)
    with pytest.raises(recovery.RecoveryRefused):
        recovery.recover_exit(*sale.args, apply=True)
    if condition == "race":
        before[0]["observed_bars"] = 5
    assert journal(sale.path) == before


def test_cli_hides_request_errors(sale, monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["recover", "--trade-id", "1", "--order-id", str(sale.exit.id), "--apply"]
    )
    monkeypatch.setattr(recovery.config, "DB_PATH", sale.path)
    monkeypatch.setattr(AlpacaBroker, "_build_client", lambda: sale.client)
    sale.client.get_orders.side_effect = RuntimeError("sensitive response")
    with pytest.raises(SystemExit) as error:
        recovery.main()
    assert error.value.code == 2
    assert "sensitive" not in capsys.readouterr().err
    assert journal(sale.path)[0]["outcome"] == "OPEN"


@pytest.mark.parametrize("missing", [None, "broker", "journal"])
def test_verify_bracket_cancellations(sale, missing):
    with _connect(sale.path) as conn:
        conn.execute(
            "UPDATE orders SET payload_json=?", (json.dumps({"execution_policy": "bracket_v1"}),)
        )
        for index in range(2):
            leg_id = str(uuid4())
            if not index or missing != "journal":
                _insert(
                    conn,
                    "orders",
                    dict(
                        id="leg-" + leg_id,
                        broker_id=leg_id,
                        account="paper",
                        backend="alpaca",
                        ticker="ABC",
                        state="canceled",
                        purpose="exit",
                        trade_id=1,
                        payload_json=json.dumps({"parent_id": sale.entry.client_order_id}),
                    ),
                )
            if not index or missing != "broker":
                sale.client.get_orders.return_value.append(
                    SimpleNamespace(
                        id=leg_id,
                        symbol="ABC",
                        status="canceled",
                        filled_qty="0",
                    )
                )
    if missing:
        with pytest.raises(recovery.RecoveryRefused):
            recovery.recover_exit(*sale.args, apply=True)
        assert journal(sale.path)[0]["outcome"] == "OPEN"
    else:
        recovery.recover_exit(*sale.args, apply=True)
        assert journal(sale.path)[0]["outcome"] == "WIN"


@pytest.mark.parametrize("intent", ["buy_to_close", "sell_to_open", "sell_to_close"])
def test_conflicting_entry_intent_refused(sale, intent):
    sale.entry.position_intent = intent
    before = journal(sale.path)
    with pytest.raises(recovery.RecoveryRefused):
        recovery.recover_exit(*sale.args, apply=True)
    assert journal(sale.path) == before
