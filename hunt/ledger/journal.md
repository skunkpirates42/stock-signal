# journal

## Remaining gaps

## Worth knowing

- `start-live.sh` starts the API and the engine at the same moment; both call `init_db`. It now holds the write lock from the first read to the commit, and an interrupted migration rolls back.
- The remote Turso probe was not run (no network, no credentials). The local probe passes.
- Accounting postings and coverage are reachable only through `run_portfolio` arguments; no command or page supplies them.

## For other areas

- H1 -> broker: a legacy open trade (`entry_at` NULL, no entry order) mapped to live/alpaca/<account> with `scripts/tag_existing_sources.py` reconciles; then `close_position('AAA',98,'LOSS',3,exit_reason='stop')` fills in full at the broker. Expected: the trade closes with `elapsed_seconds` unknown. Actual: `_apply_exit_fill` calls `datetime.fromisoformat(None)`, the fill rolls back, the order stays unresolved, the journal keeps 10 shares the broker no longer holds, and execution stays blocked.

## Decisions for the owner

- D1 `tag_existing_sources.py` requires evidence for each mapping but only prints it; the journal keeps no record of why a row changed scope. Options: keep printing, or store mapping, evidence and time in a new table. Recommendation: store it.

## Settled

- First start, or first start after an upgrade, could end with "duplicate column name" and all services stopped, because the API and engine migrated the same journal at once. dc835ea, `test_two_services_can_initialize_the_same_journal_at_once`.
- A legacy mapping with backend "paper" or the literal "unknown" was accepted: the engine's block on unknown positions disappeared and no engine managed the open position. 3d239d7, `test_mapping_to_a_scope_no_engine_restores_keeps_execution_blocked`.
- After the documented mapping of a legacy Alpaca position, execution stayed blocked with a TypeError text, because the row had no remaining quantity. Mapping it again repairs rows mapped earlier. 3d3f6fc, `test_mapped_alpaca_position_reconciles_against_the_broker`.

## Parked

## Rejected

- Mapping two open positions of one ticker to the same scope stops the engine at start: it says that they need reconciliation, and an engine blocked by unknown positions cannot open the second one itself.
- Equal cash amounts written "5" and "5.00" for one payment count as a conflict: no shipped feature supplies such postings.
- PoC signals have no backend or account: the /signals search filters by source only, which is set.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 1, dropped 3. Lens: user flows and error paths. Not checked: remote Turso, a real old journal file, disk-full behavior.
