"""Performance report entry point.

Prints the metrics once per portfolio: live trades by source, backend and account from the
journal, then the latest replay run that has trades and is not marked unfinished. Trades from
different portfolios never share one equity curve.

Run:  python3 report.py
"""

import json
import os

import config
from analytics.metrics import compute_metrics, format_report, load_closed_trades
from db.logger import _connect, init_db


def _replay_runs(db_path: str) -> dict[str, dict]:
    """Manifests of the journaled replay runs by ID, oldest first."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, manifest_json FROM runs WHERE source='backtest' ORDER BY rowid"
        ).fetchall()
    return {row["id"]: json.loads(row["manifest_json"]) for row in rows}


def _unfinished(manifest: dict) -> bool:
    return manifest.get("replay_status") == "unfinished"


def _select_replay(runs: dict[str, dict], replays: list[dict]) -> tuple[str | None, str]:
    """The newest run with trades that is not marked unfinished, and what to say about it.

    Runs saved before the marker existed never carry it, so its absence is not proof that
    a run finished. An unfinished run is shown only if there is nothing else.
    """
    newest_first = sorted(replays, key=lambda t: t["id"], reverse=True)
    with_trades = list(dict.fromkeys(t["run_id"] for t in newest_first))
    chosen = next((r for r in with_trades if not _unfinished(runs.get(r, {}))), with_trades[0])

    manifest = runs.get(chosen, {})
    kind = "UNFINISHED run" if _unfinished(manifest) else "latest run not marked unfinished"
    note = f"{kind}: {chosen or 'unknown'} / feed: {manifest.get('feed') or 'unknown'}"
    order = list(runs)
    newer = order[order.index(chosen) + 1 :] if chosen in runs else order
    if newer:
        reason = "is unfinished" if _unfinished(runs[newer[-1]]) else "has no trades"
        note += f"\nNot shown: the newest run {newer[-1]} {reason}."
    return chosen, note


def _portfolios(db_path: str) -> list[tuple[str, list[dict]]]:
    """Group a database's trades into (title, trades), keeping only one replay run."""
    init_db(db_path)
    trades = load_closed_trades(db_path)
    replays = [t for t in trades if t["source"] == "backtest"]
    shown_run, note = _select_replay(_replay_runs(db_path), replays) if replays else (None, "")

    groups: dict[tuple, list[dict]] = {}
    for t in trades:
        if t["source"] == "backtest" and t["run_id"] != shown_run:
            continue
        groups.setdefault((t["source"], t["backend"], t["account"]), []).append(t)

    portfolios = []
    for scope, rows in groups.items():
        title = " / ".join(value or "unknown" for value in scope)
        if scope[0] == "backtest":
            title += f" / {note}"
        elif scope[1] == "alpaca":
            # The broker sizes orders from the account's own balance, which is not journaled.
            title += (
                f"\nEnding capital and drawdown % assume a start of {config.STARTING_CAPITAL:,.0f}; "
                "the balance of this account is not recorded."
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
    if any_closed:
        print(
            "\nNOTE: backtest/paper results over a limited sample — not a basis for "
            "conclusions about signal quality. Need 50+ closed trades accumulated forward "
            "across mixed market regimes (see CLAUDE.md)."
        )


if __name__ == "__main__":
    main()
