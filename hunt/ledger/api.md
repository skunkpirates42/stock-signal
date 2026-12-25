# api

## Remaining gaps

- G1 `dashboard/prices.py` drops a price whose trade time is later than this computer's clock. Input: clock 1 second slow, SPY traded just now. Expected: the price is shown; actual: `prices` is empty, "unavailable", for the most active symbols. Next step: accept up to 5 seconds, as the web app does for the heartbeat and the market clock; `priceIsStale` in `web/src/lib/prices.ts` then also needs that tolerance.
- G2 The Flask page never notifies the first alert of a new journal: feed empty, then one signal; expected a notification, actual none; the second signal does notify (run in jsdom). Cause: `firstSeed` in `index.html` tests for an empty set instead of a first visit. The test file for the page is `web/src/lib/flask-page.hunt-api.test.ts`.

## Worth knowing

- `/api/status` now also returns `refused_orders`: the newest refused order of the current New York day per account, ticker, purpose and exit reason, with `last_error` and `times`. The web app does not read it yet (H1, H2).
- "Finished" order states come from `TERMINAL_ORDER_STATES` in `trades/alpaca_broker.py`, so the API and the engine agree on what still blocks entries.
- `closed_trades` and `exit_fills` hold up to 50 rows per account, not 50 in total. Live trades go by exit time, replays by ID, because all replays share one scope and exit at historical times.
- Right after an entry fill, a position can show `mismatch` until the next reconciliation (about 5 seconds): the journal is newer than the last broker observation. This follows the documented contract.

## For other areas

- H1 -> web-data: `GET /api/status` answers `refused_orders: [{id, ticker, purpose, state, requested_qty, filled_qty, last_error, account, exit_reason, updated_at, times}]`. Expected: `readOperationalStatus` keeps it, and `last_error` of `unresolved_orders`; actual: both are dropped in `web/src/lib/health.ts`.
- H2 -> web-views: an order is unresolved, or was refused today. Expected: the status line shows ticker, state and reason; actual: `StatusLine.tsx` renders neither, although `summary.unresolvedOrders` is there. Needs H1 for the refused ones.
- H3 -> web-data: the journal has a `runtime_status` row of the local engine from last week and a fresh one of the Alpaca engine, after a change of `BROKER`. Expected: heartbeat "fresh"; actual: `describeStatus` says "stale" for good, because one old row is enough. Read in the code and its test, not seen in a browser.

## Decisions for the owner

- D1 private finding in dashboard/app.py, ask owner
- D2 The Flask page at `/` loads metrics, trades and signals of all sources without a label, but open positions and alerts of live only, so its P&L mixes replays when a journal holds them. Options: keep; live only, which empties the page for the README demo on a replay file; remove the page, since the web app replaced it. Recommendation: remove it.

## Settled

- broker/H2: a paper account that refused every entry looked healthy, because refused orders were in no answer. b57d06e and a7ee5d7, `test_status_reports_orders_refused_today`. The page still has to show it (H1, H2).
- Orders in state suspended or done_for_day kept new entries blocked but were listed nowhere. b57d06e, `test_order_that_still_blocks_the_engine_stays_visible`.
- Holdings and protection flashed as stale when the worker wrote its observation while the page was reading. 03d33dd, `test_observation_written_while_the_read_waits_is_fresh`.
- A mapped legacy position showed 0 journal shares and a false broker mismatch. d80955a, `test_mapped_legacy_position_counts_its_original_shares`.
- Closed trades and exit fills of the selected account disappeared behind 50 newer rows of a replay or another account, and a long-held position that closed today was missing. c26a6a2 and a7ee5d7, `test_other_scopes_do_not_push_out_an_accounts_closed_trades_and_fills`, `test_closed_trades_keep_the_latest_exits_not_the_latest_entries`, `test_a_new_replay_of_older_dates_stays_in_closed_trades`.
- The Flask page showed the original quantity after a partial exit. 8e59505, `web/src/lib/flask-page.hunt-api.test.ts`.

## Parked

## Rejected

- `latest_bar` compares timestamps as text: only rows of one day in two text forms could swap, and one engine writes one form.
- A signal search with a `snapshot_id` above the newest signal shifts pages as signals arrive: only a hand-made or very old link.
- A signal ID beyond 64 bits in the explain address gives a server error: hand-made input.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 3, dropped 3. Stopped at the limit of 6, with two reproduced gaps left (G1, G2). Not checked: a real Alpaca answer, a real LLM provider, the pages in a browser, speed of the signal search on a journal of several years.
