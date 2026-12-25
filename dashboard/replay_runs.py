"""Which journaled replay run a figure stands for.

Every replay starts with its own capital, but all of them share one source, backend and account.
Adding two runs up counts the same trades twice, so a figure covers one run per account.
"""

import sqlite3
from collections.abc import Iterable
from typing import Any


class ReplayRuns:
    """The newest run with trades that is not marked unfinished, for each replay account.

    report.py applies the same rule. An unfinished run counts only if an account has no other.
    """

    def __init__(self, conn: sqlite3.Connection):
        unfinished = {
            row["id"]
            for row in conn.execute(
                "SELECT id FROM runs WHERE source='backtest' "
                "AND json_extract(manifest_json, '$.replay_status')='unfinished'"
            )
        }
        rows = conn.execute(
            "SELECT backend, account, run_id FROM trades WHERE source='backtest' "
            "GROUP BY backend, account, run_id ORDER BY MAX(id) DESC"
        ).fetchall()
        runs: dict[tuple, list[str | None]] = {}
        for row in rows:
            runs.setdefault((row["backend"], row["account"]), []).append(row["run_id"])
        self._shown = {
            scope: next((run for run in ids if run not in unfinished), ids[0])
            for scope, ids in runs.items()
        }

    def only_shown(self, trades: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            t
            for t in trades
            if t["source"] != "backtest"
            or t["run_id"] == self._shown.get((t["backend"], t["account"]), t["run_id"])
        ]
