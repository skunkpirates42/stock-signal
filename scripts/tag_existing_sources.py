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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
from db.logger import init_db

SCOPE = ("source", "backend", "account")


def _check_open_position(trade, scope):
    """Refuse a scope that would lift the engine's block although no engine restores it."""
    if trade["outcome"] != "OPEN" or scope["source"] != "live" or not scope["account"]:
        return
    if scope["backend"] == "local" and scope["account"] != config.ACCOUNT_NAMESPACE:
        raise ValueError(
            f"The local engine runs as account {config.ACCOUNT_NAMESPACE!r}; "
            "use that name, or set ACCOUNT_NAMESPACE first"
        )
    if scope["backend"] == "alpaca" and (
        scope["account"] in ("local", config.ACCOUNT_NAMESPACE)
        or re.fullmatch(r"PA\w+", scope["account"], re.IGNORECASE)
    ):
        raise ValueError(
            "Invalid Alpaca account: use the account ID that the engine's status shows after "
            "'live:alpaca:', not the account number"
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


def _apply(conn, table, row_id, changes):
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
        for item in mapping:
            table = item["table"]
            if table not in ("signals", "trades") or not item.get("evidence"):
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
                _check_open_position(row, scope)
                linked = _scope_of_linked_signal(conn, row, scope)
            print(table, item["id"], changes, item["evidence"])
            if linked:
                print("signals", row["signal_id"], linked, f"signal of trade {item['id']}")
            if not dry_run:
                _apply(conn, table, item["id"], changes)
                if linked:
                    _apply(conn, "signals", row["signal_id"], linked)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=config.DB_PATH)
    p.add_argument("--mapping", required=True)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    tag(args.db, json.loads(Path(args.mapping).read_text()), args.dry_run)


if __name__ == "__main__":
    main()
