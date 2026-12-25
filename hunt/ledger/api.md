# api

## Remaining gaps

- G3 The alert feed limits each kind to 80 events before the page applies "Min conf". Input: one signal at 0.95, then 80 at 0.57, minimum 60%. Expected: the 0.95 signal is listed; actual: it is missing (run by the reviewer; the same before r2). Next step: send the minimum to `/api/alerts`, without notifying old signals when the reader lowers it.
- G4 `/api/metrics` shows one replay run per account but does not say which one, whether it is unfinished, or that older runs were left out; `report.py` says all three. Next step: return them from `dashboard/replay_runs.py`, then hand the display to web-views.

## Worth knowing

- For replays, metrics, portfolios, open positions and closed trades cover one run per backend and account: the newest with trades that is not marked unfinished, as in `report.py`. An unfinished run counts only if there is no other. `/api/trades`, `/api/signals` and the signal search still list the rows of every run.
- `/api/alerts` returns up to 80 events of each kind, not 80 in total.
- `/api/status` now also returns `refused_orders`: the newest refused order of the current New York day per account, ticker, purpose and exit reason, with `last_error` and `times`. The web app shows it since web-data/H1 and web-views d0507f0.
- "Finished" order states come from `TERMINAL_ORDER_STATES` in `trades/alpaca_broker.py`, so the API and the engine agree on what still blocks entries.
- `closed_trades` and `exit_fills` hold up to 50 rows per account, not 50 in total. Live trades go by exit time, replays by ID, because all replays share one scope and exit at historical times.
- Right after an entry fill, a position can show `mismatch` until the next reconciliation (about 5 seconds): the journal is newer than the last broker observation. This follows the documented contract.

## For other areas

- H4 -> journal: a replay is writing to a journal, then the API starts on the same file (`DB_PATH=x.db`). Expected: it starts, because the journal needs no migration; actual: `init_db` always takes the write lock, waits 30 seconds and ends with "database is locked" (run with a held lock; a real replay of 5 seconds delayed the start by 3.4). `_prepare` in `report.py` already avoids this for the report; the check belongs in `init_db`.

## Decisions for the owner

- D1 private finding in dashboard/app.py, ask owner
- D2 The Flask page at `/` loads metrics, trades and signals of all sources without a label, but open positions and alerts of live only, so its P&L mixes replays when a journal holds them. Options: keep; live only, which empties the page for the README demo on a replay file; remove the page, since the web app replaced it. Recommendation: remove it.

## Settled

- broker/H2: a paper account that refused every entry looked healthy, because refused orders were in no answer. b57d06e and a7ee5d7, `test_status_reports_orders_refused_today`. The pages show it since web-views d0507f0.
- Orders in state suspended or done_for_day kept new entries blocked but were listed nowhere. b57d06e, `test_order_that_still_blocks_the_engine_stays_visible`.
- Holdings and protection flashed as stale when the worker wrote its observation while the page was reading. 03d33dd, `test_observation_written_while_the_read_waits_is_fresh`.
- A mapped legacy position showed 0 journal shares and a false broker mismatch. d80955a, `test_mapped_legacy_position_counts_its_original_shares`.
- Closed trades and exit fills of the selected account disappeared behind 50 newer rows of a replay or another account, and a long-held position that closed today was missing. c26a6a2 and a7ee5d7, `test_other_scopes_do_not_push_out_an_accounts_closed_trades_and_fills`, `test_closed_trades_keep_the_latest_exits_not_the_latest_entries`, `test_a_new_replay_of_older_dates_stays_in_closed_trades`.
- The Flask page showed the original quantity after a partial exit. 8e59505, `web/src/lib/flask-page.hunt-api.test.ts`.
- replay/H2: a second replay into the same database doubled closed trades, P&L and drawdown on the Overview (56 trades, +1465.56 instead of 28, +732.78), unfinished runs were added too, and /positions listed the open positions of every run. 68a6d51, `tests/test_hunt_api__replay_runs.py`; also checked with two real runs of the fixture.
- Sibling of the 50-row limit: WAIT signals and newer rows pushed alerts out of the Flask page's feed, so a signal from two hours ago or a close from today was missing and never notified. ea8acee, `tests/test_hunt_api__alerts.py`.
- When the journal was locked for 5 seconds, "explain" ended in a server error and the text of the paid LLM call was lost, so that asking again paid again. ea8acee, `test_explanation_is_shown_although_a_replay_holds_the_write_lock`. The text waits in memory until it can be saved.
- G2: the Flask page never notified the first alert of a new journal. 0675f3b and d14ec6d, `notifies the first alert of a new journal`, `does not notify a backlog, also after a visit without alerts`.
- The Flask page showed "Profit factor ∞", win rate 0.0% and averages of 0.00 without any closed trade. 0675f3b, `does not present figures of a journal without closed trades`.
- G1 and web-data/H2: fixed by flow-freshness, 9449390. H1, H2 and H3: settled in web-data (4b9a56b) and web-views (d0507f0).

## Parked

## Rejected

- `latest_bar` compares timestamps as text: only rows of one day in two text forms could swap, and one engine writes one form.
- A signal search with a `snapshot_id` above the newest signal shifts pages as signals arrive: only a hand-made or very old link.
- A signal ID beyond 64 bits in the explain address gives a server error: hand-made input.
- `refused_orders` leaves out `expired` orders: only the engine's own exits are day orders, and after one expires the next tick sends a new exit, which is listed. Read in the code, not run.
- An earlier closed trade without P&L would break the start of a date window: the reviewer forced it by hand, no shipped path writes one.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 3, dropped 3. Stopped at the limit of 6, with two reproduced gaps left (G1, G2). Not checked: a real Alpaca answer, a real LLM provider, the pages in a browser, speed of the signal search on a journal of several years.
- r2 2026-12-25: fixed 5, parked 0, handed over 1, dropped 2. Two gaps left (G3, G4). Lens: siblings of the r1 fixes. The review found two regressions in the alert notifications, both fixed. Not checked: a real browser, a real LLM provider, a real Alpaca answer, speed on a large journal, one invalid symbol in the batched price request.
