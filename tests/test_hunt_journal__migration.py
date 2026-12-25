"""The documented mapping of open positions that are older than execution scopes."""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from live.trader import LiveTrader
from scripts.tag_existing_sources import tag
from trades.alpaca_broker import AlpacaBroker


def legacy_open_trade(path, ticker="AAA", shares=10):
    """The trades table exactly as it was before scopes and remaining quantities."""
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "signal_id INTEGER, ticker TEXT NOT NULL, direction TEXT NOT NULL, entry REAL, "
            "stop REAL, target REAL, shares INTEGER, exit_price REAL, outcome TEXT, pnl REAL, "
            "entry_bar INTEGER, exit_bar INTEGER, bars_held INTEGER, created_at TEXT NOT NULL, "
            "closed_at TEXT, source TEXT)"
        )
        return conn.execute(
            "INSERT INTO trades (ticker,direction,entry,stop,target,shares,outcome,entry_bar,"
            "created_at,source) VALUES (?,'LONG',100,98,104,?,'OPEN',1,"
            "'2026-01-05T15:00:00+00:00','live')",
            (ticker, shares),
        ).lastrowid


def mapping(trade_id, **scope):
    return [{"table": "trades", "id": trade_id, "source": "live", "evidence": "run log", **scope}]


@pytest.mark.parametrize(
    "scope",
    [
        {"backend": "paper", "account": "local"},
        {"backend": "unknown", "account": "unknown"},
        {"backend": "local", "account": "unknown"},
        {"backend": "local", "account": ""},
    ],
)
def test_mapping_to_a_scope_no_engine_restores_keeps_execution_blocked(tmp_path, scope):
    path = str(tmp_path / "journal.db")
    trade_id = legacy_open_trade(path)

    with pytest.raises(ValueError):
        tag(path, mapping(trade_id, **scope), dry_run=False)

    assert "Legacy" in LiveTrader(["AAA"], db_path=path).broker.blocked


class HoldingClient:
    """A paper account that holds the legacy position."""

    def __init__(self, qty):
        self.qty = qty

    def get_account(self):
        return SimpleNamespace(id="paper-1", equity="100000")

    def get_all_positions(self):
        return [SimpleNamespace(symbol="AAA", qty=str(self.qty), side="long")]


@pytest.mark.parametrize("held, reconciled", [(10, True), (4, False)])
def test_mapped_alpaca_position_reconciles_against_the_broker(tmp_path, held, reconciled):
    path = str(tmp_path / "journal.db")
    trade_id = legacy_open_trade(path, shares=10)
    tag(path, mapping(trade_id, backend="alpaca", account="paper-1"), dry_run=False)

    broker = AlpacaBroker(client=HoldingClient(held), db_path=path)

    assert broker.reconcile() is reconciled, broker.blocked
    assert reconciled or "exposure mismatch" in broker.blocked
    assert json.loads(position_observation(path)) == {"AAA": held}


def position_observation(path):
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT positions_json FROM broker_observations").fetchone()[0]
