"""report.py must not add up trades that never shared one portfolio."""

import config
import report
from db.logger import close_trade, init_db, log_trade_open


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
