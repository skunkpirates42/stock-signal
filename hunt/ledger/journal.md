# journal

## Remaining gaps

- G1 Wait for broker to fix H1, then restore 3d3f6fc (reverted): a legacy open Alpaca trade mapped with the documented script has `remaining_shares` NULL, so every reconciliation fails with a TypeError text and execution stays blocked. The fix sets the remaining quantity from `shares`. Do not restore it earlier: the engine would sell at the broker and could not record the fill.

## Worth knowing

- `start-live.sh` starts the API and the engine at the same moment; both call `init_db`. It now holds the write lock from the first read to the commit, and an interrupted migration rolls back.
- The remote Turso probe was not run (no network, no credentials). The local probe passes.
- Accounting postings and coverage are reachable only through `run_portfolio` arguments; no command or page supplies them.

## For other areas

- H1 -> broker: a legacy open trade (`entry_at` NULL, no entry order) with source live, backend alpaca, `remaining_shares` 10, held at the broker: `close_position('AAA',98,'LOSS',3,exit_reason='stop')` fills in full. Expected: the trade closes with its P&L and `elapsed_seconds` unknown, as `trades/executor.py` does. Actual: `_apply_exit_fill` calls `datetime.fromisoformat(None)`, the fill rolls back, the order stays unresolved, the journal keeps 10 shares the broker no longer holds, and execution stays blocked. Hand back to journal/G1 when fixed.

## Decisions for the owner

- D1 `tag_existing_sources.py` requires evidence for each mapping but only prints it; the journal keeps no record of why a row changed scope. Options: keep printing, or store mapping, evidence and time in a new table. Recommendation: store it.

## Settled

- First start, or first start after an upgrade, could end with "duplicate column name" and all services stopped, because the API and engine migrated the same journal at once. dc835ea, `test_two_services_can_initialize_the_same_journal_at_once`.
- A legacy mapping with backend "paper" or the literal "unknown" was accepted: the engine's block on unknown positions disappeared and no engine managed the open position. 3d239d7 and a7195e0, `test_mapping_to_a_scope_no_engine_restores_keeps_execution_blocked`.

## Parked

## Rejected

- Mapping two open positions of one ticker to the same scope stops the engine at start: it says that they need reconciliation, and an engine blocked by unknown positions cannot open the second one itself.
- Equal cash amounts written "5" and "5.00" for one payment count as a conflict: no shipped feature supplies such postings.
- PoC signals have no backend or account: the /signals search filters by source only, which is set.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 1, dropped 3. One gap left (G1). Lens: user flows and error paths. Not checked: remote Turso, a real old journal file, disk-full behavior.
