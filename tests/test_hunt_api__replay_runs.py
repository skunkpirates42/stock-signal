"""Repeated replays of one database are alternatives, not one larger result."""

import pytest

from dashboard.app import create_app
from db.logger import close_trade, init_db, log_trade_open, start_run


def _run(db, *pnls, unfinished=False, account="local"):
    manifest = {"source": "backtest", "backend": "local", "account": account}
    run_id = start_run({**manifest, **({"replay_status": "unfinished"} if unfinished else {})}, db)
    trade = dict(
        ticker="AAA",
        direction="LONG",
        entry=100,
        stop=98,
        target=104,
        shares=10,
        bars_held=3,
        account=account,
        run_id=run_id,
    )
    for index, pnl in enumerate(pnls):
        closed = {
            "pnl": pnl,
            "outcome": "WIN" if pnl > 0 else "LOSS",
            "exit_at": f"2026-03-{10 + index % 20}T15:00:00+00:00",
        }
        close_trade(log_trade_open(trade, db, "backtest"), closed, db)
    log_trade_open({**trade, "ticker": "OPEN"}, db, "backtest")
    return run_id


@pytest.fixture
def journal(tmp_path):
    db = str(tmp_path / "replays.db")
    init_db(db)
    return db


def test_a_second_replay_does_not_double_the_figures(journal):
    _run(journal, 100.0, -40.0)
    latest = _run(journal, 100.0, -40.0)
    _run(journal, 7.0, account="other")
    client = create_app(journal).test_client()

    metrics = client.get("/api/metrics?source=backtest&account=local").json
    assert (metrics["n_closed"], metrics["total_pnl"], metrics["n_open"]) == (2, 60.0, 1)
    window = client.get("/api/metrics?source=backtest&account=local&from=2026-03-11").json
    assert (window["starting_capital"], window["ending_capital"]) == (100_100.0, 100_060.0)
    assert client.get("/api/metrics").json["total_pnl"] == 67.0
    assert {p["account"]: p["n_closed"] for p in client.get("/api/portfolios").json} == {
        "local": 2,
        "other": 1,
    }

    state = client.get("/api/position-state").json
    for rows in (
        state["positions"],
        state["closed_trades"],
        client.get("/api/open?source=backtest").json,
    ):
        assert {r["run_id"] for r in rows if r["account"] == "local"} == {latest}


def test_an_interrupted_replay_does_not_replace_a_finished_one(journal):
    finished = _run(journal, 100.0)
    _run(journal, *[-1.0] * 51, unfinished=True)
    client = create_app(journal).test_client()

    assert client.get("/api/metrics?source=backtest").json["total_pnl"] == 100.0
    [closed] = client.get("/api/position-state").json["closed_trades"]
    assert closed["run_id"] == finished


def test_an_interrupted_replay_is_shown_when_there_is_nothing_else(journal):
    _run(journal, 5.0, unfinished=True)
    client = create_app(journal).test_client()
    assert client.get("/api/metrics?source=backtest").json["total_pnl"] == 5.0
