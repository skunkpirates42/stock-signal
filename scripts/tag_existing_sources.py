"""Apply an explicit, evidence-backed legacy provenance mapping; never infer by row ID.

Mapping JSON: [{"table":"trades","id":1,"source":"live","backend":"local",
               "account":"local","evidence":"original run log ..."}]
For backend alpaca, account is the account ID in the engine's status after "live:alpaca:".
Unknown values remain unknown. The signal that a trade names as its origin gets the same
scope where its own is unknown. Dry-run is available before applying the mapping.
"""

import argparse
import json
import re
import sqlite3
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
from db.logger import init_db

SCOPE = ("source", "backend", "account")


def _check_open_position(conn, trade, scope):
    """Refuse a scope that would lift the engine's block although no engine restores it."""
    if trade["outcome"] != "OPEN" or scope["source"] != "live" or not scope["account"]:
        return
    if scope["backend"] == "local" and scope["account"] != config.ACCOUNT_NAMESPACE:
        raise ValueError(
            f"The local engine runs as account {config.ACCOUNT_NAMESPACE!r}; "
            "use that name, or set ACCOUNT_NAMESPACE first"
        )
    if scope["backend"] == "alpaca" and not _may_be_alpaca_account(conn, scope["account"]):
        raise ValueError(
            "Invalid Alpaca account: use only the account ID, which the engine's status shows "
            "after 'live:alpaca:', not the account number"
        )


def _may_be_alpaca_account(conn, account):
    try:
        if str(uuid.UUID(account)) == account:
            return True
    except ValueError:
        pass
    # An engine that has already run on Alpaca recorded the exact account it restores.
    known = [r["account"] for r in conn.execute("SELECT account FROM broker_observations")]
    if known:
        return account in known
    return account not in ("local", config.ACCOUNT_NAMESPACE) and not re.fullmatch(
        r"PA\w+", account, re.IGNORECASE
    )


def _scope_of_linked_signal(conn, trade, scope):
    """The trade's evidence also covers the signal that it names as its origin.

    Readers match both by exact scope, so mapping only the trade would unlink them. Return
    what is unknown on that signal, or nothing when it records another scope.
    """
    signal = conn.execute(
        "SELECT * FROM signals WHERE id=? AND ticker=? AND direction=?",
        (trade["signal_id"], trade["ticker"], trade["direction"]),
    ).fetchone()
    if signal is None or any(signal[k] and signal[k] != scope[k] for k in SCOPE):
        return {}
    return {k: scope[k] for k in SCOPE if scope[k] and not signal[k]}


def _apply(conn, table, row_id, changes, mapping):
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (row_id,)).fetchone()
    before = {key: row[key] for key in SCOPE}
    after = {**before, **changes}
    if before == after:
        return
    conn.execute(
        """INSERT INTO provenance_changes
           (table_name, row_id, before_scope, after_scope, evidence, mapped_table, mapped_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            table,
            row_id,
            json.dumps(before),
            json.dumps(after),
            mapping["evidence"],
            mapping["table"],
            mapping["id"],
        ),
    )
    conn.execute(
        f"UPDATE {table} SET {','.join(k + '=?' for k in changes)} WHERE id=?",
        [*changes.values(), row_id],
    )


def tag(db_path, mapping, dry_run=True):
    if not Path(db_path).is_file():
        raise ValueError(f"No journal at {db_path}")
    init_db(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS provenance_changes (
               id INTEGER PRIMARY KEY, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
               table_name TEXT NOT NULL, row_id INTEGER NOT NULL,
               before_scope TEXT NOT NULL, after_scope TEXT NOT NULL, evidence TEXT NOT NULL,
               mapped_table TEXT NOT NULL, mapped_id INTEGER NOT NULL)"""
        )
        for item in mapping:
            table = item["table"]
            if (
                table not in ("signals", "trades")
                or not isinstance(item.get("evidence"), str)
                or not item["evidence"].strip()
            ):
                raise ValueError("Each mapping needs a valid table and evidence")
            if item.get("source") not in ("live", "backtest", "poc"):
                raise ValueError("Invalid source")
            # Any other value would lift the engine's block on unknown positions while no
            # engine restores the row. Omit what is unknown.
            if item.get("backend") not in (None, "local", "alpaca"):
                raise ValueError("Invalid backend: use local or alpaca, or omit it")
            if item.get("account") is not None and (
                not isinstance(item["account"], str)
                or item["account"] != item["account"].strip()
                or item["account"].lower() in ("", "all", "unknown")
            ):
                raise ValueError("Invalid account: use the exact account, or omit it")
            row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (item["id"],)).fetchone()
            if row is None:
                raise ValueError("Mapped row does not exist")
            changes = {k: item[k] for k in SCOPE if item.get(k) is not None}
            # The engine reads a blank value, saved under a blank ACCOUNT_NAMESPACE, as unknown.
            if any(row[k] and row[k] != v for k, v in changes.items()):
                raise ValueError("Mapping conflicts with existing provenance")
            linked = {}
            if table == "trades":
                scope = {k: changes.get(k) or row[k] for k in SCOPE}
                _check_open_position(conn, row, scope)
                linked = _scope_of_linked_signal(conn, row, scope)
            print(table, item["id"], changes, item["evidence"])
            _apply(conn, table, item["id"], changes, item)
            if linked:
                print("signals", row["signal_id"], linked, f"signal of trade {item['id']}")
                _apply(conn, "signals", row["signal_id"], linked, item)
        if dry_run:
            conn.rollback()  # applied first, so that conflicts between items show up here too


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=config.DB_PATH)
    p.add_argument("--mapping", required=True)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    tag(args.db, json.loads(Path(args.mapping).read_text()), args.dry_run)


if __name__ == "__main__":
    main()
