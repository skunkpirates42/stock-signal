"""From a closed trade in the journal to the figures the Overview reads."""

import pytest

import config
from dashboard.app import create_app
from db.logger import close_trade, init_db, log_trade_open, start_run


@pytest.fixture
def journal(tmp_path):
    db = str(tmp_path / "j.db")
    init_db(db)

    def add(exit_at, pnl, source="live", **scope):
        trade = {
            "ticker": "AAA",
            "direction": "LONG",
            "entry": 100,
            "stop": 98,
            "target": 104,
            "shares": 10,
            "entry_bar": 1,
            **scope,
        }
        trade_id = log_trade_open(trade, db_path=db, source=source)
        if exit_at:
            outcome = "WIN" if pnl > 0 else "LOSS"
            closed = {"exit_price": 100, "outcome": outcome, "pnl": pnl, "exit_at": exit_at}
            close_trade(trade_id, {**closed, "exit_bar": 2, "bars_held": 1}, db_path=db)

    return db, add


def test_equity_of_a_date_window_starts_from_the_pnl_closed_before_it(journal):
    db, add = journal
    add("2026-02-10T15:00:00+00:00", 20_000.0, account="A")
    add("2026-02-11T15:00:00+00:00", 5_000.0, account="B")
    add("2026-02-12T15:00:00+00:00", 7_000.0, account="A", source="backtest")
    add("2026-03-02 15:00:00+00:00", -12_000.0, account="A")
    add("2026-04-01T15:00:00+00:00", 999.0, account="A")
    add(None, None, account="A")
    client = create_app(db_path=db).test_client()

    march = client.get(
        "/api/metrics?source=live&account=A&from=2026-03-02&to=2026-03-31"
    ).get_json()

    base = config.STARTING_CAPITAL + 20_000
    assert [p["equity"] for p in march["equity"]] == [base, base - 12_000]
    assert march["starting_capital"] == base
    assert march["ending_capital"] == base - 12_000
    assert march["max_drawdown_pct"] == pytest.approx(12_000 / base)
    assert march["total_pnl"] == -12_000

    until_march = client.get("/api/metrics?source=live&account=A&to=2026-03-31").get_json()
    assert until_march["starting_capital"] == config.STARTING_CAPITAL


def test_every_listed_portfolio_leads_to_its_own_figures(journal):
    db, add = journal
    add("2026-03-02T15:00:00+00:00", 100.0, backend="local", account="local")
    add("2026-03-03 15:00:00+00:00", -30.0, backend="alpaca", account="PA1")
    add("2026-03-04 15:00:00+00:00", -40.0, backend="alpaca", account="PA1")
    add(None, None, backend="alpaca", account="PA1")
    add("2026-03-05T15:00:00+00:00", 5.0, backend=None, account=None)
    add(None, None, backend="alpaca", account="NEW")
    add("2026-01-05T15:00:00+00:00", 700.0, "backtest", backend="local", account="local")
    client = create_app(db_path=db).test_client()

    live = client.get("/api/portfolios?source=live").get_json()

    # The page opens on the first one: the latest journaled that has a result to show.
    assert live == [
        {"source": "live", "backend": None, "account": None, "n_closed": 1},
        {"source": "live", "backend": "alpaca", "account": "PA1", "n_closed": 2},
        {"source": "live", "backend": "local", "account": "local", "n_closed": 1},
        {"source": "live", "backend": "alpaca", "account": "NEW", "n_closed": 0},
    ]
    totals = [
        client.get(
            "/api/metrics",
            query_string={
                "source": "live",
                "backend": p["backend"] or "unknown",
                "account": p["account"] or "unknown",
            },
        ).get_json()["total_pnl"]
        for p in live
    ]
    assert totals == [5.0, -70.0, 100.0, 0]
    replay = {"source": "backtest", "backend": "local", "account": "local", "n_closed": 1}
    assert client.get("/api/portfolios").get_json() == [replay, *live]


def _replay(db, add, *pnls, **manifest):
    scope = {"source": "backtest", "backend": "local", "account": "local"}
    run_id = start_run({**scope, **manifest}, db)
    for pnl in pnls:
        add("2026-01-05T15:00:00+00:00", pnl, "backtest", account="local", run_id=run_id)
    return run_id


def test_replay_figures_name_the_run_they_cover(journal):
    db, add = journal
    client = create_app(db_path=db).test_client()

    def replays(query="source=backtest"):
        return client.get(f"/api/metrics?{query}").get_json()["replay_runs"]

    unfinished = _replay(db, add, 5.0, feed="iex", replay_status="unfinished")
    shown = {"backend": "local", "account": "local", "run_id": unfinished, "feed": "iex"}
    assert replays() == [{**shown, "unfinished": True, "other_runs": 0, "newer": None}]

    finished = _replay(db, add, 7.0, feed="synthetic:seeded-fixture")
    shown = {**shown, "run_id": finished, "feed": "synthetic:seeded-fixture", "unfinished": False}
    assert replays() == [{**shown, "other_runs": 1, "newer": None}]

    _replay(db, add, 9.0, feed="iex", replay_status="unfinished")
    assert replays() == [{**shown, "other_runs": 2, "newer": "unfinished"}]

    _replay(db, add, feed="iex")
    # A blended view holds replays too; a view of live trades or of another account does not.
    assert replays("") == [{**shown, "other_runs": 2, "newer": "no_trades"}]
    assert replays("source=live") == []
    assert replays("source=backtest&account=other") == []


def test_replay_without_a_recorded_run_is_not_given_one(journal):
    db, add = journal
    add("2026-01-05T15:00:00+00:00", 1.0, "backtest", backend=None, account=None)
    client = create_app(db_path=db).test_client()
    [run] = client.get("/api/metrics?source=backtest&account=unknown").get_json()["replay_runs"]
    assert (run["run_id"], run["feed"], run["unfinished"]) == (None, None, False)


def test_assumed_start_is_declared_only_where_the_real_one_is_unknown(journal):
    db, add = journal
    add("2026-03-02T15:00:00+00:00", 100.0, backend="local", account="local")
    add("2026-03-03T15:00:00+00:00", -500.0, backend="alpaca", account="PA1")
    add("2026-03-04T15:00:00+00:00", -500.0, backend="alpaca", account="PA1")
    add("2026-03-04T15:00:00+00:00", 5.0, backend=None, account=None)
    client = create_app(db_path=db).test_client()

    def assumed(query):
        return client.get(f"/api/metrics?{query}").get_json()["assumed_start"]

    assert assumed("backend=local") is None
    # Not the equity at the start of the window, which holds the earlier loss.
    assert assumed("backend=alpaca&from=2026-03-04") == config.STARTING_CAPITAL
    assert assumed("backend=unknown") == config.STARTING_CAPITAL
    assert assumed("") == config.STARTING_CAPITAL
