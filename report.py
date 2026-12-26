"""Performance report entry point.

Prints the metrics once per portfolio: live trades by source, backend and account from the
journal, then each account’s latest replay run that has trades and is not marked unfinished. Trades from
different portfolios never share one equity curve.

Run:  python3 report.py
"""

import os

import config
from analytics.metrics import compute_metrics, format_report, load_closed_trades
from dashboard.replay_runs import ReplayRuns
from db.logger import TRADES, _connect, init_db, transaction


def _prepare(db_path: str) -> None:
    """Create or migrate the journal only when needed.

    Migration takes the write lock, which a running replay holds almost without pause.
    Reading works beside it.
    """
    if os.path.exists(db_path):
        with _connect(db_path) as conn:
            trades = {row["name"] for row in conn.execute("PRAGMA table_info(trades)")}
            runs = conn.execute("PRAGMA table_info(runs)").fetchall()
        if runs and trades >= TRADES.keys():
            return
    init_db(db_path)


def _replay_note(description: dict) -> str:
    run_id = description["run_id"]
    if run_id:
        kind = "UNFINISHED run" if description["unfinished"] else "latest run not marked unfinished"
        note = f"{kind}: {run_id}"
    else:
        note = "no recorded run, the figures may add up several replays"
    return f"{note} / feed: {description['feed'] or 'unknown'}"


def _portfolios(db_path: str) -> list[tuple[str, list[dict]]]:
    """Select one replay per account from the same journal snapshot as its trades."""
    _prepare(db_path)
    with transaction(db_path) as conn:
        conn.execute("BEGIN")
        runs = ReplayRuns(conn)
        trades = runs.only_shown(load_closed_trades(db_path))

    groups: dict[tuple, list[dict]] = {}
    has_recorded_replay = any(t["source"] == "backtest" and t["run_id"] for t in trades)
    for trade in trades:
        scope = (trade["source"], trade["backend"], trade["account"])
        if scope == ("backtest", None, None) and not trade["run_id"] and has_recorded_replay:
            continue
        groups.setdefault(scope, []).append(trade)

    omitted = {}
    for account_scope, run_id, reason in runs.omitted_runs():
        detail = "is unfinished" if reason == "unfinished" else "has no trades"
        scope = ("backtest", *account_scope)
        omitted[scope] = f"Not shown: the newest run {run_id} {detail}."
        groups.setdefault(scope, [])

    portfolios = []
    for scope, rows in groups.items():
        title = " / ".join(value or "unknown" for value in scope)
        if scope[0] == "backtest":
            if rows:
                title += " / " + _replay_note(runs.describe(*scope[1:]))
            if scope in omitted:
                title += "\n" + omitted[scope]
        elif scope[1] != "local":
            # The Alpaca broker sizes orders from the account's own balance, which is not
            # journaled. Old rows without a backend may come from it.
            title += (
                f"\nEnding capital and drawdown % assume a start of {config.STARTING_CAPITAL:,.0f}; "
                "the balance of this account is not recorded."
            )
        if scope[0] is None:
            title += (
                "\nNo source is recorded: the figures may add up live trades and several replays."
            )
        portfolios.append((title, rows))
    return portfolios


def main() -> None:
    portfolios = _portfolios(config.DB_PATH)
    replay_db = config.BACKTEST_DB_PATH
    if os.path.exists(replay_db) and os.path.abspath(replay_db) != os.path.abspath(config.DB_PATH):
        portfolios += _portfolios(replay_db)
    if not portfolios:
        print(format_report(compute_metrics([])))
        return

    any_closed = False
    for title, trades in portfolios:
        metrics = compute_metrics(trades)
        any_closed = any_closed or metrics["n_closed"] > 0
        print(f"\nPortfolio: {title}")
        print(format_report(metrics))
        if metrics["n_closed"]:
            costs = metrics["costs"]
            print(
                f"Costs: {costs:.2f} recorded and deducted."
                if costs
                else "Costs: none are recorded for these trades."
            )
    if any_closed:
        print(
            "\nNOTE: backtest/paper results over a limited sample — not a basis for "
            "conclusions about signal quality. Need 50+ closed trades accumulated forward "
            "across mixed market regimes (see CLAUDE.md)."
        )


if __name__ == "__main__":
    main()
