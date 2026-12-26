"""The documented mapping of open positions that are older than execution scopes."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

import config
from dashboard.signal_search import SignalSearch, search_signals
from db.logger import (
    _connect,
    init_db,
    load_open_positions,
    log_signal,
    log_trade_open,
    replay_connection,
)
from live.trader import LiveTrader
from scripts.tag_existing_sources import tag

ALPACA_ID = "904837e3-3b76-47ec-b432-046db621571b"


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
        {"backend": "local", "account": "local "},
        {"backend": "local", "account": "Unknown"},
        {"backend": "local", "account": ""},
        # The documented example, in a journal whose engine runs under another name.
        {"backend": "local", "account": "local", "namespace": "mine"},
        # The account number on Alpaca's page; the engine uses the account ID.
        {"backend": "alpaca", "account": "PA3ABCDEFGH1"},
        {"backend": "alpaca", "account": "local"},
        # The whole scope copied from the status line, and an ID with other letters.
        {"backend": "alpaca", "account": f"live:alpaca:{ALPACA_ID}", "observed": ALPACA_ID},
        {"backend": "alpaca", "account": ALPACA_ID.upper(), "observed": ALPACA_ID},
    ],
)
def test_mapping_to_a_scope_no_engine_restores_keeps_execution_blocked(
    tmp_path, monkeypatch, scope
):
    scope = dict(scope)
    monkeypatch.setattr(config, "ACCOUNT_NAMESPACE", scope.pop("namespace", "local"))
    path = str(tmp_path / "journal.db")
    trade_id = legacy_open_trade(path)
    if observed := scope.pop("observed", None):
        init_db(path)
        with _connect(path) as conn:
            conn.execute("INSERT INTO broker_observations (account) VALUES (?)", (observed,))

    with pytest.raises(ValueError):
        tag(path, mapping(trade_id, **scope), dry_run=False)

    assert "Legacy" in LiveTrader(["AAA"], db_path=path).broker.blocked


def test_position_saved_under_a_blank_account_can_be_mapped(tmp_path):
    path = str(tmp_path / "journal.db")
    init_db(path)
    position = dict(ticker="AAA", direction="LONG", entry=100, stop=98, target=104, shares=10)
    trade_id = log_trade_open({**position, "account": ""}, path)
    assert "Legacy" in LiveTrader(["AAA"], db_path=path).broker.blocked

    tag(path, mapping(trade_id, backend="local", account="local"), dry_run=False)

    broker = LiveTrader(["AAA"], db_path=path).broker
    assert broker.blocked is None
    assert broker.has_open("AAA")


@pytest.mark.parametrize(
    "signal_values, outcome",
    [
        ({}, "OPEN"),
        ({"backend": "alpaca", "account": "other"}, None),
        ({"ticker": "BBB"}, None),
    ],
)
def test_mapped_trade_stays_linked_to_the_signal_that_opened_it(tmp_path, signal_values, outcome):
    """/signals shows a trade only within the exact scope of its signal."""
    path = str(tmp_path / "journal.db")
    trade_id = legacy_open_trade(path)
    init_db(path)
    signal = {"ticker": "AAA", "direction": "LONG", "confidence": 0.8, **signal_values}
    signal_id = log_signal(signal, "2026-01-05 15:00:00+00:00", path)
    with _connect(path) as conn:
        conn.execute("UPDATE trades SET signal_id=? WHERE id=?", (signal_id, trade_id))

    items = mapping(trade_id, backend="local", account="local")
    tag(path, items, dry_run=True)
    with pytest.raises(ValueError):
        tag(path, [*items, *mapping(999)], dry_run=False)
    with _connect(path) as conn:
        rows = [*conn.execute("SELECT backend FROM trades UNION ALL SELECT backend FROM signals")]
    assert [row["backend"] for row in rows] == [None, signal_values.get("backend")]

    tag(path, items, dry_run=False)

    [found] = search_signals(path, SignalSearch.from_params({}))["items"]
    assert found["outcome"] == outcome
    expected = "local" if outcome else signal_values.get("backend")
    assert found["backend"] == expected


def test_mapping_a_mistyped_database_creates_nothing(tmp_path):
    path = tmp_path / "papertradr.db"

    with pytest.raises(ValueError, match="No journal"):
        tag(str(path), mapping(1, backend="local", account="local"), dry_run=False)

    assert not path.exists()


def test_dry_run_reports_items_that_contradict_each_other(tmp_path):
    path = str(tmp_path / "journal.db")
    trade_id = legacy_open_trade(path)
    items = mapping(trade_id, backend="local", account="local")
    items += mapping(trade_id, backend="alpaca", account=ALPACA_ID)

    with pytest.raises(ValueError, match="conflicts"):
        tag(path, items, dry_run=True)


def test_a_service_starts_while_a_replay_writes_to_the_same_journal(tmp_path, monkeypatch):
    path = str(tmp_path / "journal.db")
    init_db(path)
    real_connect = sqlite3.connect
    with replay_connection(path) as replay:
        replay.execute("INSERT INTO runtime_status(scope) VALUES ('replay')")

        def service():
            # A thread has no replay connection of its own, like a separate process.
            init_db(path)
            return load_open_positions(path)

        monkeypatch.setattr(
            sqlite3, "connect", lambda *a, **kw: real_connect(*a, **{**kw, "timeout": 0.1})
        )
        with ThreadPoolExecutor() as pool:
            assert pool.submit(service).result() == []
