"""The alert feed must not lose events to rows that never become alerts."""

from dashboard.app import create_app
from db.logger import close_trade, init_db, log_signal, log_trade_open


def _signal(db, direction, confidence=0.7):
    values = {"ticker": "AAA", "direction": direction, "confidence": confidence}
    return log_signal(values, db_path=db)


def _open(db):
    trade = dict(ticker="AAA", direction="LONG", entry=100, stop=98, target=104, shares=10)
    return log_trade_open(trade, db)


def _alerts(db):
    return [event["key"] for event in create_app(db).test_client().get("/api/alerts").json]


def test_signals_that_wait_do_not_push_out_the_ones_that_alert(tmp_path):
    db = str(tmp_path / "journal.db")
    init_db(db)
    alerted = _signal(db, "LONG")
    for _ in range(200):
        _signal(db, "WAIT")
    assert _alerts(db) == [f"sig:{alerted}"]


def test_a_close_stays_in_the_feed_behind_newer_signals_and_trades(tmp_path):
    db = str(tmp_path / "journal.db")
    init_db(db)
    held = _open(db)
    for _ in range(200):
        _open(db)
    close_trade(held, {"exit_price": 104, "outcome": "WIN", "pnl": 40.0}, db)
    newest = [_signal(db, "SHORT") for _ in range(80)][-1]
    keys = _alerts(db)
    assert keys[0] == f"sig:{newest}"
    assert f"close:{held}" in keys


def test_weaker_signals_do_not_push_out_the_ones_above_the_readers_minimum(tmp_path):
    """The page applies "Min conf" to this feed, so each confidence has a limit of its own."""
    db = str(tmp_path / "journal.db")
    init_db(db)
    strong = _signal(db, "LONG", 0.95)
    weak = [_signal(db, "SHORT", 0.6167) for _ in range(90)]
    assert _alerts(db) == [f"sig:{n}" for n in [*weak[:-81:-1], strong]]
