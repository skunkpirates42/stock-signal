"""Certify a complete statement of external paper transfers. No broker connection."""

import argparse
import csv
import json
import re
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any

import config
from db.logger import DbPath, _connect, now
from db.paper_equity import latest_review, utc_timestamp


def _read_transfers(statement: Path) -> list[dict[str, Any]]:
    transfers: dict[str, dict[str, Any]] = {}
    with statement.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.reader(source, strict=True)
        if next(rows, None) != ["reference", "effective_at", "amount"]:
            raise ValueError("Expected CSV header reference,effective_at,amount")
        for reference, effective_at, amount in rows:
            reference = reference.strip()
            if not reference or reference in transfers:
                raise ValueError("Expected unique, non-empty transfer references")
            instant = utc_timestamp(effective_at)
            if not re.fullmatch(r"[+-]?[0-9]{1,16}(?:\.[0-9]{1,2})?", amount):
                raise ValueError("Expected a signed USD amount with at most two decimal places")
            cents = int(Decimal(amount) * 100)
            if not cents:
                raise ValueError("Transfer amount cannot be zero")
            transfers[reference] = {"reference": reference, "effective_at": instant, "cents": cents}
    return [transfers[key] for key in sorted(transfers)]


def review_paper_flows(
    db_path: DbPath,
    account: str,
    through: str,
    evidence: str,
    statement: Path,
    *,
    apply: bool = False,
    replace: bool = False,
) -> dict[str, Any]:
    if not Path(db_path).is_file() or not account.strip() or not evidence.strip():
        raise ValueError("Expected existing journal, account and statement reference")
    through = utc_timestamp(through)
    transfers = _read_transfers(statement)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        first = conn.execute(
            "SELECT MIN(observed_at) FROM paper_equity WHERE account=?", (account,)
        ).fetchone()[0]
        if (
            not first
            or through <= first
            or not conn.execute(
                "SELECT 1 FROM paper_equity WHERE account=? AND observed_at=?", (account, through)
            ).fetchone()
        ):
            raise ValueError("Choose a recorded observation after the first for this account")
        if any(not first < row["effective_at"] <= through for row in transfers):
            raise ValueError(
                "Transfer must be after the first observation and through the reviewed end"
            )
        previous = latest_review(conn, account)
        if previous:
            if previous["through_at"] > through:
                raise ValueError("Review must include the previous coverage period")
            overlap = [row for row in transfers if row["effective_at"] <= previous["through_at"]]
            if not replace and overlap != json.loads(previous["transfers_json"]):
                raise ValueError(
                    "Use --replace to explicitly correct previously reviewed transfers"
                )
        if apply:
            conn.execute(
                """INSERT INTO paper_flow_reviews
                   (account, first_observed_at, through_at, evidence, transfers_json, recorded_at)
                   VALUES (?,?,?,?,?,?)""",
                (account, first, through, evidence.strip(), json.dumps(transfers), now()),
            )
        return {
            "applied": apply,
            "account": account,
            "after": first,
            "through": through,
            "transfer_count": len(transfers),
            "deposits_usd": sum(row["cents"] for row in transfers if row["cents"] > 0) / 100,
            "withdrawals_usd": -sum(row["cents"] for row in transfers if row["cents"] < 0) / 100,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=config.DB_PATH)
    parser.add_argument("--account", required=True)
    parser.add_argument("--through", required=True, help="Exact observation time with UTC offset")
    parser.add_argument("--evidence", required=True, help="Statement reference, never a credential")
    parser.add_argument(
        "--csv", type=Path, required=True, help="Complete transfer history after first observation"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Record this review, including a zero-transfer statement",
    )
    parser.add_argument(
        "--replace", action="store_true", help="Permit corrections to previously reviewed transfers"
    )
    args = parser.parse_args()
    try:
        result = review_paper_flows(
            args.db,
            args.account,
            args.through,
            args.evidence,
            args.csv,
            apply=args.apply,
            replace=args.replace,
        )
    except (ValueError, csv.Error, OSError, sqlite3.Error, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
