"""Observed Alpaca paper balances and owner-reviewed external cash transfers in USD."""

import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from db.logger import DbPath, _connect


def utc_timestamp(raw: str) -> str:
    instant = datetime.fromisoformat(raw)
    if instant.utcoffset() is None:
        raise ValueError("Timestamp requires a UTC offset")
    return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")


def record_paper_equity(db_path: DbPath, account: str, observed_at: str, equity: float) -> None:
    if not account.strip() or not math.isfinite(equity):
        raise ValueError("Expected account and finite equity")
    # Optional telemetry must never wait on a replay writer during order handling.
    with closing(sqlite3.connect(db_path, timeout=0)) as conn, conn:
        conn.execute(
            "INSERT INTO paper_equity(account, observed_at, equity_usd) VALUES (?,?,?)",
            (account, utc_timestamp(observed_at), str(equity)),
        )


def _has_observations(conn: sqlite3.Connection) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_equity'"
        ).fetchone()
        is not None
    )


def paper_equity_accounts(db_path: DbPath) -> list[str]:
    with _connect(db_path) as conn:
        if not _has_observations(conn):
            return []
        return [
            row[0]
            for row in conn.execute("SELECT DISTINCT account FROM paper_equity ORDER BY account")
        ]


def latest_review(conn: sqlite3.Connection, account: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM paper_flow_reviews WHERE account=? ORDER BY id DESC LIMIT 1", (account,)
    ).fetchone()


def paper_equity_summary(
    db_path: DbPath, account: str, *, closed_from: str | None = None, closed_to: str | None = None
) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        if not _has_observations(conn):
            return None
        window = (
            account,
            closed_from or "",
            (closed_to or "9999-12-31") + "T23:59:59.999999+00:00",
        )
        count, first, last = conn.execute(
            """SELECT COUNT(*), MIN(observed_at), MAX(observed_at) FROM paper_equity
               WHERE account=? AND observed_at BETWEEN ? AND ?""",
            window,
        ).fetchone()
        if not count:
            return None

        def balance(at: str) -> Decimal:
            return Decimal(
                conn.execute(
                    "SELECT equity_usd FROM paper_equity WHERE account=? AND observed_at=?",
                    (account, at),
                ).fetchone()[0]
            )

        opening = balance(first)
        result: dict[str, Any] = {
            "first_observed_at": first,
            "last_observed_at": last,
            "first_equity": float(opening),
            "last_equity": float(balance(last)),
            "observations": count,
            "flows_reviewed_through": None,
            "reviewed_end_at": None,
            "reviewed_end_equity": None,
            "deposits": None,
            "withdrawals": None,
            "reviewed_net_pnl": None,
            "net_pnl": None,
            "reviewed_return_pct": None,
        }
        review = latest_review(conn, account)
        if not review or review["first_observed_at"] > first:
            return result
        result["flows_reviewed_through"] = review["through_at"]
        end = min(review["through_at"], last)
        if end <= first:
            return result
        amounts = [
            transfer["cents"]
            for transfer in json.loads(review["transfers_json"])
            if first < transfer["effective_at"] <= end
        ]
        deposits = Decimal(sum(value for value in amounts if value > 0)) / 100
        withdrawals = -Decimal(sum(value for value in amounts if value < 0)) / 100
        closing_balance = balance(end)
        net = closing_balance - opening - deposits + withdrawals
        result.update(
            reviewed_end_at=end,
            reviewed_end_equity=float(closing_balance),
            deposits=float(deposits),
            withdrawals=float(withdrawals),
            reviewed_net_pnl=float(net),
            net_pnl=float(net) if end == last else None,
            reviewed_return_pct=float(100 * net / opening) if opening > 0 and not amounts else None,
        )
        return result
