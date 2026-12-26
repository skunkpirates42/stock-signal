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
    first, *others = client.get("/api/portfolios").get_json()
    # Rows saved before runs were journaled name neither run nor feed; none is made up.
    unknown = {"run_id": None, "feed": None, "unfinished": False, "other_runs": 0, "newer": None}
    assert (first, others) == ({**replay, "replay": unknown}, live)


def _replay(db, add, *pnls, account="local", **manifest):
    scope = {"source": "backtest", "backend": "local", "account": account}
    run_id = start_run({**scope, **manifest}, db)
    for pnl in pnls:
        add("2026-01-05T15:00:00+00:00", pnl, "backtest", account=account, run_id=run_id)
    return run_id


def test_replay_accounts_name_the_run_behind_their_figures(journal):
    db, add = journal
    client = create_app(db_path=db).test_client()

    def replay(account="local"):
        rows = client.get("/api/portfolios").get_json()
        return next(p["replay"] for p in rows if p["account"] == account)

    unfinished = _replay(db, add, 5.0, feed="iex", replay_status="unfinished")
    shown = {"run_id": unfinished, "feed": "iex", "unfinished": True}
    assert replay() == {**shown, "other_runs": 0, "newer": None}

    finished = _replay(db, add, 7.0, feed="synthetic:seeded-fixture")
    shown = {"run_id": finished, "feed": "synthetic:seeded-fixture", "unfinished": False}
    assert replay() == {**shown, "other_runs": 1, "newer": None}

    _replay(db, add, 9.0, feed="iex", replay_status="unfinished")
    assert replay() == {**shown, "other_runs": 2, "newer": "unfinished"}

    _replay(db, add, feed="iex")
    assert replay() == {**shown, "other_runs": 2, "newer": "no_trades"}

    latest = _replay(db, add, 3.0, feed="iex")
    other = _replay(db, add, 1.0, feed="iex", account="other")
    shown = {"run_id": latest, "feed": "iex", "unfinished": False}
    assert replay("other")["run_id"] == other
    # The newest run belongs to the other account.
    assert replay() == {**shown, "other_runs": 3, "newer": None}

    # Two replays at once: the older one wrote last, and the newest one has results too.
    _replay(db, add, 4.0, feed="iex")
    add("2026-01-06T15:00:00+00:00", 2.0, "backtest", account="local", run_id=latest)
    assert replay() == {**shown, "other_runs": 4, "newer": None}


def test_metrics_name_their_own_replay_when_the_picker_is_stale(journal):
    db, add = journal
    client = create_app(db_path=db).test_client()
    _replay(db, add, 12, feed="iex")
    assert client.get("/api/portfolios").json[0]["replay"]["feed"] == "iex"
    new_run = _replay(db, add, 900, feed="synthetic")
    metrics = client.get("/api/metrics?source=backtest&include_portfolios=1").json
    assert metrics["total_pnl"] == 900
    replay = metrics["portfolios"][0]["replay"]
    assert (replay["feed"], replay["run_id"]) == ("synthetic", new_run)


def test_writer_cannot_change_the_portfolios_partway_through_metrics(journal, monkeypatch):
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor

    import dashboard.app as dashboard

    db, add = journal
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
    _replay(db, add, 12, feed="iex")
    client = create_app(db_path=db).test_client()
    load = dashboard.load_closed_trades

    def publish_new_account(*args, **kwargs):
        with ThreadPoolExecutor(1) as writer:
            writer.submit(_replay, db, add, 900, feed="synthetic", account="other").result()
        return load(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(dashboard, "load_closed_trades", publish_new_account)
        metrics = client.get("/api/metrics?include_portfolios=1").json
    assert metrics["total_pnl"] == 12
    assert [p["replay"]["feed"] for p in metrics["portfolios"]] == ["iex"]
    assert client.get("/api/metrics").json["total_pnl"] == 912


@pytest.mark.parametrize("name,expected", [("all", 100), ("unknown", 300)])
def test_literal_account_isolated_in_metrics_and_live_recovery(
    journal, monkeypatch, name, expected
):
    from live.trader import LiveTrader

    db, add = journal
    for account, pnl in [("all", 100), ("other", 200), ("unknown", 300), (None, 400)]:
        add("2026-03-02T15:00:00+00:00", pnl, backend="local", account=account)
    client = create_app(db_path=db).test_client()
    metrics = client.get(
        "/api/metrics", query_string={"exact_account": name, "include_portfolios": 1}
    ).json
    assert metrics["total_pnl"] == expected
    assert [p["account"] for p in metrics["portfolios"]] == [name]
    assert client.get("/api/metrics?account=all").json["total_pnl"] == 1000
    assert client.get("/api/metrics?account=unknown").json["total_pnl"] == 400
    assert client.get("/api/metrics?account=all&exact_account=all").status_code == 400
    monkeypatch.setattr(config, "ACCOUNT_NAMESPACE", name)
    add(None, None, backend="local", account="other")
    add(None, None, backend="local", account=name)
    broker = LiveTrader(["AAA"], db).broker
    assert broker.capital == config.STARTING_CAPITAL + expected
    assert broker.open_positions["AAA"]["account"] == name
