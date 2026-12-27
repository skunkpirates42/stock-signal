"""report.py must not add up trades that never shared one portfolio."""

import json
import sqlite3

import pytest

import config
import report
from db.logger import _connect, close_trade, init_db, log_trade_open, start_run


def _closed(db, pnl, source, **scope):
    trade = {
        "ticker": "AAA",
        "direction": "LONG",
        "entry": 100,
        "stop": 98,
        "target": 104,
        "shares": 10,
        "exit_at": "2026-03-10T15:00:00+00:00",
        "bars_held": 3,
        "pnl": pnl,
        "outcome": "WIN" if pnl > 0 else "LOSS",
        **scope,
    }
    close_trade(log_trade_open(trade, db_path=db, source=source), trade, db_path=db)


def _report(monkeypatch, capsys, journal, replays):
    monkeypatch.setattr(config, "DB_PATH", str(journal))
    monkeypatch.setattr(config, "BACKTEST_DB_PATH", str(replays))
    report.main()
    return capsys.readouterr().out


def _totals(out):
    return [line.split()[-1] for line in out.splitlines() if line.startswith("Total P&L")]


def test_live_and_replayed_trades_are_reported_apart(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "journal.db")
    init_db(db)
    _closed(db, -40.0, "live")
    _closed(db, 15.0, "live", backend="alpaca", account="paper-1")
    _closed(db, 900.0, "backtest", run_id="r1")

    totals = _totals(_report(monkeypatch, capsys, db, tmp_path / "none.db"))

    assert sorted(totals) == ["+15.00", "+900.00", "-40.00"]
    assert not (tmp_path / "none.db").exists()


def test_report_after_replays_shows_only_the_latest_run(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    for run_id in ("first", "second"):
        _closed(replays, 100.0, "backtest", run_id=run_id)
        _closed(replays, 25.0, "backtest", run_id=run_id)

    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)

    assert _totals(out) == ["+125.00"]
    assert "second" in out and "first" not in out


def test_report_without_any_trades_says_so(tmp_path, monkeypatch, capsys):
    out = _report(monkeypatch, capsys, tmp_path / "journal.db", tmp_path / "none.db")
    assert "No closed trades yet." in out


def _replay(db, pnl, status=None, **manifest):
    manifest = {"source": "backtest", "backend": "local", "account": "local", **manifest}
    run_id = start_run({**manifest, **({"replay_status": status} if status else {})}, db)
    if pnl is not None:
        _closed(db, pnl, "backtest", run_id=run_id)
    return run_id


def test_interrupted_replay_does_not_replace_the_last_finished_one(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    finished = _replay(replays, 700.0)
    assert "Not shown" not in _report(monkeypatch, capsys, tmp_path / "journal.db", replays)
    _replay(replays, None)
    interrupted = _replay(replays, 118.0, "unfinished")

    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)

    assert _totals(out) == ["+700.00"]
    # The user must learn that the run they started last is not the one shown.
    assert finished in out and f"{interrupted} is unfinished" in out


def test_only_an_interrupted_replay_is_shown_as_unfinished(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    _replay(replays, 118.0, "unfinished")

    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)

    assert _totals(out) == ["+118.00"]
    assert "UNFINISHED" in out


def test_newer_replay_without_trades_is_not_hidden(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    _replay(replays, 700.0)
    empty = _replay(replays, None)

    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)

    assert f"{empty} has no trades" in out


def test_only_replay_without_trades_is_mentioned(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    stopped = _replay(replays, None, "unfinished")

    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)

    assert f"{stopped} is unfinished" in out


def test_report_works_while_a_replay_is_writing(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    _replay(replays, 700.0)
    writer = sqlite3.connect(replays, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)
    finally:
        writer.close()

    assert _totals(out) == ["+700.00"]


def test_replay_of_synthetic_bars_names_its_feed(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    _replay(replays, 700.0, feed="synthetic (offline fallback)")

    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)

    assert "synthetic (offline fallback)" in out


@pytest.mark.parametrize("backend", ["alpaca", None])
def test_assumed_capital_is_named_unless_simulated(tmp_path, monkeypatch, capsys, backend):
    # An Alpaca account can start with any balance, and the journal does not record it.
    # Old rows without a backend may come from one.
    journal = tmp_path / "journal.db"
    init_db(str(journal))
    _closed(str(journal), -500.0, "live")
    assert "assume" not in _report(monkeypatch, capsys, journal, tmp_path / "none.db")

    _closed(str(journal), -500.0, "live", backend=backend, account="paper-1")
    assert "assume" in _report(monkeypatch, capsys, journal, tmp_path / "none.db")


def test_report_says_what_costs_the_pnl_contains(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "journal.db")
    init_db(db)
    _closed(db, 10.0, "live")
    assert "none are recorded" in _report(monkeypatch, capsys, db, tmp_path / "none.db")

    _closed(db, 10.0, "live", costs=1.25)
    out = _report(monkeypatch, capsys, db, tmp_path / "none.db")
    assert "1.25 recorded" in out


def test_finished_replay_is_not_called_empty_when_another_wrote_last(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    first = _replay(replays, 10.0)
    _replay(replays, 20.0)
    _closed(replays, 5.0, "backtest", run_id=first)
    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)
    assert _totals(out) == ["+15.00"]
    assert "Not shown" not in out


def test_replay_that_finishes_during_the_report_is_not_shown_half(tmp_path, monkeypatch, capsys):
    replays = str(tmp_path / "replays.db")
    init_db(replays)
    _replay(replays, 700.0)
    running = _replay(replays, 118.0, "unfinished")
    load = report.load_closed_trades

    def load_then_finish(db_path):
        trades = load(db_path)
        if db_path == replays:
            _closed(replays, 614.0, "backtest", run_id=running)
            with _connect(replays) as conn:
                manifest = json.dumps({"source": "backtest"})
                conn.execute("UPDATE runs SET manifest_json=? WHERE id=?", (manifest, running))
        return trades

    monkeypatch.setattr(report, "load_closed_trades", load_then_finish)
    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)
    assert _totals(out) == ["+700.00"]
    assert f"{running} is unfinished" in out

    monkeypatch.setattr(report, "load_closed_trades", load)
    out = _report(monkeypatch, capsys, tmp_path / "journal.db", replays)
    assert _totals(out) == ["+732.00"]


def test_replays_without_a_recorded_run_are_not_called_the_latest_run(
    tmp_path, monkeypatch, capsys
):
    # Until September 2026 backtest.py wrote replays to the live journal without a run ID, so two
    # of them cannot be told apart and are added together.
    journal = str(tmp_path / "journal.db")
    init_db(journal)
    for _ in range(2):
        _closed(journal, 100.0, "backtest", backend=None, account=None)

    out = _report(monkeypatch, capsys, journal, tmp_path / "none.db")

    assert _totals(out) == ["+200.00"]
    assert "several replays" in out and "latest run" not in out

    _replay(journal, 30.0)
    out = _report(monkeypatch, capsys, journal, tmp_path / "none.db")
    assert _totals(out) == ["+30.00"]
    assert "several replays" not in out


def test_trades_without_a_source_are_not_presented_as_one_portfolio(tmp_path, monkeypatch, capsys):
    # The first version journaled live trades and every backtest without a source.
    journal = str(tmp_path / "journal.db")
    init_db(journal)
    _closed(journal, 100.0, "live", backend=None, account=None)
    assert "may add up" not in _report(monkeypatch, capsys, journal, tmp_path / "none.db")

    _closed(journal, 40.0, None, backend=None, account=None)
    out = _report(monkeypatch, capsys, journal, tmp_path / "none.db")
    assert "may add up live trades and several replays" in out


def test_one_database_for_live_and_replays_is_reported_once(tmp_path, monkeypatch, capsys):
    journal = str(tmp_path / "journal.db")
    init_db(journal)
    _closed(journal, 100.0, "live")
    _replay(journal, 30.0)

    assert _totals(_report(monkeypatch, capsys, journal, journal)) == ["+100.00", "+30.00"]


def test_report_selects_latest_finished_replay_per_account(tmp_path):
    db = str(tmp_path / "replays.db")
    init_db(db)
    for account, pnl, status in [
        ("A", 99, "finished"),
        ("A", 12, "finished"),
        ("B", 25, "finished"),
        ("A", 50, "unfinished"),
    ]:
        run_id = start_run(
            dict(source="backtest", backend="local", account=account, replay_status=status), db
        )
        _closed(db, pnl, "backtest", account=account, run_id=run_id)
    portfolios = report._portfolios(db)
    assert [(rows[0]["account"], [row["pnl"] for row in rows]) for _, rows in portfolios] == [
        ("A", [12]),
        ("B", [25]),
    ]
    assert "is unfinished" in portfolios[0][0]
    assert "is unfinished" not in portfolios[1][0]
