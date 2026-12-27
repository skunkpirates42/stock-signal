"""Backfill reasoning onto live signals that have none.

Idempotent: only touches rows where reasoning is null/empty and source='live'. Safe to
re-run, including to pick up new WAIT signals, which the live loop deliberately does not
synthesize in the bar hot path.

Provider defaults to config.LLM_PROVIDER. The anthropic path uses the Batch API (50%
cheaper, no latency requirement); the groq path issues rate-limited sequential requests,
because Groq's batch endpoint is a paid-plan feature.

    python3 scripts/backfill_reasoning.py --dry-run
    python3 scripts/backfill_reasoning.py --limit 5
    python3 scripts/backfill_reasoning.py
    python3 scripts/backfill_reasoning.py --provider anthropic
    python3 scripts/backfill_reasoning.py --batch msgbatch_...   # save an interrupted batch
"""

import argparse
import os
import shlex
import sqlite3
import sys
import time
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from signals.llm_synthesis import (
    ANTHROPIC_MAX_TOKENS,
    _prompt_for,
    _template_reasoning,
    finished_text,
    signal_from_row,
)

_COLUMNS = "id, ticker, direction, confidence, entry, stop, target, rr, indicators_json"

SELECT_BLANK = (
    """
    SELECT %s
      FROM signals
     WHERE source = 'live'
       AND (reasoning IS NULL OR reasoning = '')
     ORDER BY id
"""
    % _COLUMNS
)

# Rows that already carry template text written before synthesis_source existed. Selecting
# these overwrites real history, so it is behind an explicit flag rather than the default.
SELECT_TEMPLATE = (
    """
    SELECT %s
      FROM signals
     WHERE source = 'live'
       AND synthesis_source = 'template'
     ORDER BY id
"""
    % _COLUMNS
)


def load_blank(db_path, limit=None, sql=SELECT_BLANK):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(sql).fetchall()
    conn.close()
    rows = list(rows)
    return rows[:limit] if limit else rows


def save(db_path, updates):
    """Save the texts and return how many rows took one. A provider's explanation is final, so
    a row that got one while these were on their way keeps it."""
    # The texts may be paid for, and a replay into the same journal can hold the write lock
    # for longer than any one timeout, so wait for it.
    while True:
        try:
            with closing(sqlite3.connect(db_path, timeout=30)) as conn, conn:
                return conn.executemany(
                    "UPDATE signals SET reasoning = ?, synthesis_source = ? WHERE id = ? "
                    "AND (reasoning IS NULL OR reasoning = '' OR synthesis_source = 'template')",
                    updates,
                ).rowcount
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            print("  the journal is locked by another program, still waiting to save...")


def run_anthropic_batch(rows, db_path):
    from anthropic import Anthropic
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    client = Anthropic()
    requests = [
        Request(
            custom_id="sig-%d" % r["id"],
            params=MessageCreateParamsNonStreaming(
                model=config.LLM_MODEL,
                max_tokens=ANTHROPIC_MAX_TOKENS,
                messages=[{"role": "user", "content": _prompt_for(signal_from_row(r))}],
            ),
        )
        for r in rows
    ]

    batch = client.messages.batches.create(requests=requests)
    print("batch %s submitted with %d requests" % (batch.id, len(requests)))
    # Flushed, because a killed process would take the only record of the paid batch with it.
    print(
        "if this stops early, save the paid answers with:\n"
        "  python3 scripts/backfill_reasoning.py --db %s --batch %s"
        % (shlex.quote(os.path.abspath(db_path)), batch.id),
        flush=True,
    )
    return collect_anthropic_batch(batch.id, "anthropic:%s" % config.LLM_MODEL)


def collect_anthropic_batch(batch_id, source=None):
    """Wait for a submitted batch. Without `source`, each answer names its own model."""
    from anthropic import Anthropic

    client = Anthropic()
    while True:
        batch = client.messages.batches.retrieve(batch_id)
        if batch.processing_status == "ended":
            break
        print("  status=%s, waiting..." % batch.processing_status)
        time.sleep(15)

    updates = []
    for result in client.messages.batches.results(batch.id):
        signal_id = int(result.custom_id.split("-")[1])
        if result.result.type != "succeeded":
            print("  id=%d failed: %s" % (signal_id, result.result.type))
            continue
        try:
            message = result.result.message
            model = source or "anthropic:%s" % message.model
            updates.append((finished_text(message), model, signal_id))
        except ValueError as exc:
            print("  id=%d failed: %s" % (signal_id, exc))
    return updates


def _retry_after_seconds(exc, default=20.0):
    response = getattr(exc, "response", None)
    header = getattr(response, "headers", {}) or {}
    try:
        return float(header.get("retry-after", default))
    except (TypeError, ValueError):
        return default


def run_groq_sequential(rows, db_path, max_retries=5):
    from openai import RateLimitError

    from signals.llm_synthesis import _groq_reasoning

    updates = []
    for i, row in enumerate(rows, 1):
        signal = signal_from_row(row)
        for attempt in range(max_retries):
            try:
                text, source = _groq_reasoning(signal)
                updates.append((text, source, row["id"]))
                break
            except RateLimitError as exc:
                wait = _retry_after_seconds(exc)
                print(
                    "  rate limited, sleeping %.1fs (attempt %d/%d)"
                    % (wait, attempt + 1, max_retries)
                )
                time.sleep(wait)
            except Exception as exc:
                print("  id=%d failed: %s" % (row["id"], exc))
                break
        else:
            print("  id=%d gave up after %d rate-limit retries" % (row["id"], max_retries))

        # Free-tier Groq has no batch endpoint, so this run is minutes of mostly rate-limit
        # sleeping; checkpoint every 25 rows so an interrupt loses at most 25, not the run.
        if i % 25 == 0:
            print("  %d/%d done, %d saved" % (i, len(rows), len(updates)))
            save(db_path, updates)
    return updates


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=config.DB_PATH)
    ap.add_argument("--provider", default=config.LLM_PROVIDER, choices=["anthropic", "groq"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument(
        "--resynthesize-template",
        action="store_true",
        help="regenerate rows whose synthesis_source is 'template', overwriting them",
    )
    ap.add_argument(
        "--batch",
        metavar="ID",
        help="save the answers of an Anthropic batch submitted earlier for the same journal",
    )
    args = ap.parse_args()
    if args.batch and (args.dry_run or args.limit or args.resynthesize_template):
        ap.error("--batch saves what was already asked; use it only with --db")

    # argparse's `choices` only validates a value the user actually typed, not the
    # default — so a --provider-less run with LLM_PROVIDER=template would otherwise
    # silently fall through to the groq branch below and fail on every row.
    if not args.batch and args.provider not in ("anthropic", "groq"):
        ap.error(
            "--provider defaulted to %r (from config.LLM_PROVIDER), which isn't "
            "'anthropic' or 'groq'; pass --provider explicitly" % args.provider
        )

    # sqlite3.connect would create the file and then fail on the missing table.
    if not os.path.isfile(args.db):
        ap.error("no journal at %s; check --db or DB_PATH" % args.db)

    if args.batch:
        updates = collect_anthropic_batch(args.batch)
        print("updated %d of %d rows" % (save(args.db, updates), len(updates)))
        return 0

    if args.resynthesize_template:
        rows = load_blank(args.db, args.limit, SELECT_TEMPLATE)
        print("%d live signals with template reasoning (will be OVERWRITTEN)" % len(rows))
    else:
        rows = load_blank(args.db, args.limit)
        print("%d live signals with blank reasoning" % len(rows))
    if not rows:
        return 0

    by_direction = {}
    for r in rows:
        by_direction[r["direction"]] = by_direction.get(r["direction"], 0) + 1
    print("by direction:", by_direction)

    if args.dry_run:
        print("\n--- sample prompt (id=%d) ---" % rows[0]["id"])
        print(_prompt_for(signal_from_row(rows[0])))
        print("\n--- template fallback for comparison ---")
        print(_template_reasoning(signal_from_row(rows[0])))
        return 0

    print("provider: %s" % args.provider)
    if args.provider == "anthropic":
        updates = run_anthropic_batch(rows, args.db)
    else:
        updates = run_groq_sequential(rows, args.db)

    save(args.db, updates)
    print("updated %d of %d rows" % (len(updates), len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
