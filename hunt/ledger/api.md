# api

## Remaining gaps

## Worth knowing

- For replays, metrics, portfolios, open positions and closed trades cover one run per backend and account: the newest with trades that is not marked unfinished, as in `report.py`. An unfinished run counts only if there is no other. `/api/trades`, `/api/signals` and the signal search still list the rows of every run.
- `/api/alerts` returns up to 80 opens, 80 closes and 80 signals for each confidence value (at most 19 values), so it can hold about 1,700 events. The Flask page stores 4,000 seen keys; that number must stay above the feed. The query reads every signal: about 0.2 s at 300,000.
- `/api/status` now also returns `refused_orders`: the newest refused order of the current New York day per account, ticker, purpose and exit reason, with `last_error` and `times`. The web app shows it since web-data/H1 and web-views d0507f0.
- "Finished" order states come from `TERMINAL_ORDER_STATES` in `trades/alpaca_broker.py`, so the API and the engine agree on what still blocks entries.
- `closed_trades` and `exit_fills` hold up to 50 rows per account, not 50 in total. Live trades go by exit time, replays by ID, because all replays share one scope and exit at historical times.
- Right after an entry fill, a position can show `mismatch` until the next reconciliation (about 5 seconds): the journal is newer than the last broker observation. This follows the documented contract.
- Requests that wait for a provider or a lock keep one of the 16 server threads (`SERVER_THREADS`), also after the browser gave up. The review measured: 14 hanging explanations leave the status answering at once, 16 block it. Repeated clicks on one signal count too.

## For other areas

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
- G3: 80 weaker signals pushed a strong one out of the alert feed although "Min conf" hid them. f6acdae and 855cdbe, `test_weaker_signals_do_not_push_out_the_ones_above_the_readers_minimum`, `limits what a long absence announces, without losing strong signals or closes`, `does not repeat the alerts of a long feed on the next visit`. The page starts a new list of seen alerts, so the first visit after the update announces nothing.
- G4: done by flow-pnl, f043b65 and 5471ce0. web-data/H4: done by flow-order, 3483b81.

- H4: done by journal, 1707cd1.
- Asking twice for the explanation of one signal, from a second tab or after closing and reopening the row, paid twice and kept the later text. The second request now waits for the first and shares its answer, also a failed one. 61856f4 and the review commit after it, `test_asking_twice_at_once_calls_the_provider_once`.
- On a full disk the dashboard ended at start with "disk I/O error", because SQLite could not open the job database of the replays; open positions were out of reach and `start-live.sh` stopped the engine too. It now starts, logs the cause, and only the run pages fail until there is space. Reproduced on a full tmpfs. 4b198ad, `test_dashboard_starts_while_the_job_store_cannot_be_opened`.
- While name lookups hung, one open positions page and two explanations kept all four server threads, so the status and the positions showed as unavailable although the journal was readable: `/api/status` took 14.5 s in a real Waitress server with 15-second hangs. It now has 16 threads. 0e2fec5, `test_status_answers_while_every_provider_hangs`. Sibling of flow-freshness bc2f608.
- The alert feed of the Flask page showed a bare UTC time without a day, so an alert of last week looked like one of today. Alerts and "Recent signals" now show date and local time. fa6f9a1, `dates alerts and signals in the reader's time, so that an old one does not look like today's`.

## Parked

## Rejected

- `latest_bar` compares timestamps as text: only rows of one day in two text forms could swap, and one engine writes one form.
- A signal search with a `snapshot_id` above the newest signal shifts pages as signals arrive: only a hand-made or very old link.
- A signal ID beyond 64 bits in the explain address gives a server error: hand-made input.
- `refused_orders` leaves out `expired` orders: only the engine's own exits are day orders, and after one expires the next tick sends a new exit, which is listed. Read in the code, not run.
- An earlier closed trade without P&L would break the start of a date window: the reviewer forced it by hand, no shipped path writes one.
- One invalid symbol could empty the batched price request: the engine only opens positions in the watchlist, a source constant; what Alpaca answers was not checked.
- Realistic journals could give wrong API figures: 20 inputs (9 replays of generated bars, repeated replays, 9 random Alpaca bracket histories, one mix of legacy, tagged, replay and paper rows) had no difference from independent sums of P&L, costs, drawdown, day windows, open and closed positions, search results and outcomes; every answer was valid JSON.
- Unusual price and clock answers (11 trade forms, 6 error codes, no JSON) all gave the right price or "unavailable".
- "explain" answers 404 "no signal" while the journal is locked: the page shows the same "failed, try again" for every error, and only a reader of the raw API sees the text.
- While another process locks out all readers, `/api/status` and others wait 30 seconds and can occupy every server thread: the pages give up after 10 seconds and show the failure, and it ends with the lock.
- Two open tabs of the Flask page both notify the same alert: each tab was asked to.
- A paid explanation that could not be saved is lost if the API restarts before the next request: it needs a full or locked journal and a restart, and costs one more call.
- On a full disk the dashboard still ends at start when `demo-artifacts.db` was never created: any earlier start creates it (forced by the reviewer).

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 3, dropped 3. Stopped at the limit of 6, with two reproduced gaps left (G1, G2). Not checked: a real Alpaca answer, a real LLM provider, the pages in a browser, speed of the signal search on a journal of several years.
- r2 2026-12-25: fixed 5, parked 0, handed over 1, dropped 2. Two gaps left (G3, G4). Lens: siblings of the r1 fixes. The review found two regressions in the alert notifications, both fixed. Not checked: a real browser, a real LLM provider, a real Alpaca answer, speed on a large journal, one invalid symbol in the batched price request.
- r3 2026-12-26: fixed 1, parked 0, handed over 0, dropped 3. Lens: 20 varied inputs through the real replay, broker and API code. Settled G3, G4 and web-data/H4. The review found two regressions in the fix (closes not announced, old signals announced after the update) and a weakened test, all fixed. The Flask page was opened in Chromium on four of the journals, two of them again after the review fixes. Not checked: a real Alpaca answer, a real LLM provider, notifications in a real browser, the local live engine as a source of journals.
- r4 2026-12-26: fixed 2, parked 0, handed over 0, dropped 5. Lens: failures. The review found that requests waiting for a failing provider called it one after another; fixed. 14,000 answers of `/api/position-state` after random orders, fills, cancels, lost replies, failed writes and kills between commits hid no pending entry and never claimed protection or a match that the fake broker did not have; P&L stayed equal to the journal. Every read answers on a full disk, except the runs. The signal search takes 0.4 s on 300,000 signals, 1.7 s with dates. Not checked: a real Alpaca answer, a real LLM provider, a browser, macOS.
- r5 2026-12-26: fixed 2, parked 0, handed over 0, dropped 0. Lens: untested branches. Measured the branch coverage of the API tests and read each branch they miss, with the code that writes its input; those without a test only refuse malformed input or serve the demo pages, which have tests in other areas. Not checked: a real Alpaca answer, a real LLM provider, a real hanging name lookup (simulated), macOS. The review found that the new server test could write into files of later tests, and that the page mixed local time and UTC; both fixed, 240 repeats of the test passed.
