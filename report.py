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
from db.logger import TRADES, _connect, init_db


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


def _replay_runs(db_path: str) -> dict[str, dict]:
    """Manifests of the journaled replay runs by ID, oldest first."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, manifest_json FROM runs WHERE source='backtest' ORDER BY rowid"
        ).fetchall()
    return {row["id"]: json.loads(row["manifest_json"]) for row in rows}


def _unfinished(manifest: dict) -> bool:
    return manifest.get("replay_status") == "unfinished"


def _omitted(runs: dict[str, dict], run_id: str) -> str:
    reason = "is unfinished" if _unfinished(runs[run_id]) else "has no trades"
    return f"Not shown: the newest run {run_id} {reason}."


def _select_replay(runs: dict[str, dict], replays: list[dict]) -> tuple[str | None, str]:
    """The newest run with trades that is not marked unfinished, and what to say about it.

    Runs saved before the marker existed never carry it, so its absence is not proof that
    a run finished. An unfinished run is shown only if there is nothing else.
    """
    newest_first = sorted(replays, key=lambda t: t["id"], reverse=True)
    with_trades = list(dict.fromkeys(t["run_id"] for t in newest_first))
    chosen = next((r for r in with_trades if not _unfinished(runs.get(r, {}))), with_trades[0])

    manifest = runs.get(chosen, {})
    if chosen:
        kind = "UNFINISHED run" if _unfinished(manifest) else "latest run not marked unfinished"
        note = f"{kind}: {chosen}"
    else:
        # Rows from before runs were recorded; nothing in them tells one replay from the next.
        note = "no recorded run, the figures may add up several replays"
    note += f" / feed: {manifest.get('feed') or 'unknown'}"
    order = list(runs)
    newer = order[order.index(chosen) + 1 :] if chosen in runs else order
    # Two replays at once can both finish; then the other one is neither empty nor unfinished.
    if newer and (_unfinished(runs[newer[-1]]) or newer[-1] not in with_trades):
        note += "\n" + _omitted(runs, newer[-1])
    return chosen, note


def _portfolios(db_path: str) -> list[tuple[str, list[dict]]]:
    """Group a database's trades into (title, trades), keeping only one replay run."""
    _prepare(db_path)
    # Runs first: a replay may commit its last trades and lose its marker between the two reads.
    # The other way round, its trades without that commit would pass for a finished run.
    runs = _replay_runs(db_path)
    trades = load_closed_trades(db_path)
    replays = [t for t in trades if t["source"] == "backtest"]
    shown_run, note = _select_replay(runs, replays) if replays else (None, "")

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
    if runs and not replays:
        portfolios.append(("backtest / " + _omitted(runs, list(runs)[-1]), []))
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
