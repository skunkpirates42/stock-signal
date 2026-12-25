# flow-order

## Remaining gaps

## Worth knowing

- `orders.updated_at` is the time of the last lookup, not of an event: unfinished orders are rewritten every tick. The time of the last fill is `filled_at` in `payload_json`; `exit_fills` in `/api/position-state` returns it, or null for a fill recorded before this round (the page then shows a dash).
- Fills of a bracket leg are booked only after the entry order is final. Until then the leg is "unresolved" and is looked up again on the next tick.
- A mapped legacy trade keeps `remaining_shares` NULL until its first exit fill; the broker and the API both read NULL as the original quantity.

## For other areas

## Decisions for the owner

- D1 `/positions` warns "current protection is not confirmed" for a healthy position whenever Alpaca reports the stop as `held` beside a resting target. That is what the market-hours check in `docs/execution/issue-99-step-4.md` observed, so probably every position shows the warning, and a real gap looks the same. `docs/execution/issue-105-position-status.md` asks for this on purpose. Options: keep; or count a `held` stop as protection when the entry is filled, the target is resting and both quantities match; or show a third state, "stop held by the broker while the target rests". Recommendation: the third. It claims no more than was observed and makes the real warning visible again.
- D2 The local simulator never decides an entry on the bar in which the position of that ticker closed. The Alpaca path does: a stop that fills at 10:02 lets the 10:00 bar open a new position at 10:05. Read in `live/trader.py` (`exited`), not run. Options: keep; or apply the local rule to broker exits too. Recommendation: apply it, so that paper results stay comparable with replay.

## Settled

- When the lookup of a partly filled entry failed while its target had already started to fill, the journal kept shares that the account no longer held, with a wrong P&L, and new entries stayed blocked for good. 6be95c5, `test_exit_seen_before_the_rest_of_its_entry_leaves_no_phantom_shares`.
- journal/H1, and the cause of journal/G1: a mapped legacy Alpaca position could neither reconcile nor close, so execution stayed blocked. 0d866c8, `test_mapped_legacy_position_closes_through_the_broker`. 3d3f6fc does not need to be restored, because the broker now reads the missing quantity itself, also for rows mapped earlier.
- /positions listed a partly filled exit with the current time all day, instead of the time it filled. b1982e9, `test_exit_fill_keeps_its_time_while_the_rest_of_the_order_works`, `test_exit_fills_are_listed_by_fill_time_and_an_unrecorded_time_stays_unknown`, `exitFills.hunt-flow-order.test.ts`.
- web-runs/H2: `hunt/test.sh` could fail on a 4-core machine because the first case of `responseValidation.test.ts` also loaded ESLint (5.3 of 5 seconds here). It now loads before the cases, with its own limit; every case keeps the limit of 5 seconds.

## Parked

## Rejected

- A restart could change local trades: 4 runs of 510 bars with 40 random restarts each gave the same signals, trades and capital as without a restart (windows complete; the hole after a real restart is live/D2).
- Lost answers, HTTP 429 and 5xx, killed processes and restarts could duplicate an order or lose a position: about 500 random runs against an asynchronous fake account ended with the journal equal to the account. Only the known states remain: an entry that Alpaca does not know (broker/D1) and an entry canceled after a partial fill (broker/D2).
- Session flatten could leave positions overnight: none left in the simulated sessions, also with failing requests and restarts.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 0, dropped 3. Two owner decisions. Settled journal/H1. Checked in Chromium with the real worker and API on a fake account, with a restart. Not checked: a real Alpaca account, live prices on /positions, Firefox, phone sizes.
