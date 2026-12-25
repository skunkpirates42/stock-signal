"""Performance report entry point.

Prints the metrics once per portfolio: live trades by source, backend and account from the
journal, then the latest replay run that has trades. Trades from different portfolios never
share one equity curve.

Run:  python3 report.py
"""

import os

import config
from analytics.metrics import compute_metrics, format_report, load_closed_trades
from db.logger import init_db


def _portfolios(db_path: str) -> list[tuple[str, list[dict]]]:
    """Group a database's trades into (title, trades), keeping only the latest replay run."""
    init_db(db_path)
    trades = load_closed_trades(db_path)
    replays = [t for t in trades if t["source"] == "backtest"]
    latest_run = max(replays, key=lambda t: t["id"])["run_id"] if replays else None

    groups: dict[tuple, list[dict]] = {}
    for t in trades:
        if t["source"] == "backtest" and t["run_id"] != latest_run:
            continue
        groups.setdefault((t["source"], t["backend"], t["account"]), []).append(t)

    portfolios = []
    for scope, rows in groups.items():
        title = " / ".join(value or "unknown" for value in scope)
        if scope[0] == "backtest":
            title += f" / latest run with trades (may be unfinished): {latest_run or 'unknown'}"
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
    if any_closed:
        print(
            "\nNOTE: backtest/paper results over a limited sample — not a basis for "
            "conclusions about signal quality. Need 50+ closed trades accumulated forward "
            "across mixed market regimes (see CLAUDE.md)."
        )


if __name__ == "__main__":
    main()
