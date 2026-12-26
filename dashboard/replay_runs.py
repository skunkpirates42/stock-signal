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
        # Oldest first, as in report.py.
        self._journaled = {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, backend, account, json_extract(manifest_json, '$.feed') AS feed, "
                "json_extract(manifest_json, '$.replay_status') IS 'unfinished' AS unfinished "
                "FROM runs WHERE source='backtest' ORDER BY rowid"
            )
        }
        rows = conn.execute(
            "SELECT backend, account, run_id FROM trades WHERE source='backtest' "
            "GROUP BY backend, account, run_id ORDER BY MAX(id) DESC"
        ).fetchall()
        self._with_trades: dict[tuple, list[str | None]] = {}
        for row in rows:
            self._with_trades.setdefault((row["backend"], row["account"]), []).append(row["run_id"])
        self._shown = {
            scope: next((run for run in ids if not self._is_unfinished(run)), ids[0])
            for scope, ids in self._with_trades.items()
        }

    def _is_unfinished(self, run_id: str | None) -> bool:
        return bool(run_id in self._journaled and self._journaled[run_id]["unfinished"])

    def _newer(self, scope: tuple) -> str | None:
        """Why the newest run of an account is not the one shown, if it is not."""
        ids = [r for r, run in self._journaled.items() if (run["backend"], run["account"]) == scope]
        if not ids or ids[-1] == self._shown[scope]:
            return None
        if self._is_unfinished(ids[-1]):
            return "unfinished"
        return None if ids[-1] in self._with_trades[scope] else "no_trades"

    def behind(self, trades: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """What a reader must know about the replay runs that these trades come from."""
        scopes = {(t["backend"], t["account"]) for t in trades if t["source"] == "backtest"}
        return [
            {
                "backend": scope[0],
                "account": scope[1],
                "run_id": run_id,
                "feed": self._journaled.get(run_id, {}).get("feed"),
                "unfinished": self._is_unfinished(run_id),
                "other_runs": len(self._with_trades[scope]) - 1,
                "newer": self._newer(scope),
            }
            for scope, run_id in self._shown.items()
            if scope in scopes
        ]

    def only_shown(self, trades: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            t
            for t in trades
            if t["source"] != "backtest"
            or t["run_id"] == self._shown.get((t["backend"], t["account"]), t["run_id"])
        ]
