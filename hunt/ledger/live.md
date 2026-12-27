# live

## Remaining gaps

## Worth knowing

- `TradingWorker` sets `trader.wall_clock`; a `LiveTrader` used without a worker (replay, direct tests) has none and never expires a decision.
- `tick(ts)` closes buckets and batches only after `BAR_LATENESS_SECONDS`; the worker calls it only when its queue is empty.
- `runtime_status.status` can stay `incomplete` after the close when a symbol's last bucket was dropped. It clears with that symbol's next complete bar. A start in the middle of a bucket also shows it for about five minutes.
- An exception in `process_batch` still loses that batch's signals, as `docs/execution/issue-98-worker-errors.md` says. Since r2 the next batch repairs the window and checks local stops and targets on the lost bar.
- Since r2 every hole in a window (silence, lost minute, failed batch) costs one REST request per symbol with that symbol's next complete bar. After a failed request the symbol stays in `unfilled_gaps`, the status says `incomplete`, and each later bar asks again. Only a trader that called `seed()` does this; replay never does.
- Since r3 a batch asks REST for no further symbol once its failed requests took 10 seconds (`FAILED_FILL_SECONDS`); slow answers do not count. Order: the longest-ago failure first, then open positions. A dead server delays a batch by about 10 seconds, at worst about 20. Symbols not asked stay `incomplete` until a later bar.
- Behind an unfilled hole a local position keeps its old `observed_at` and `observed_bars` in the journal, on purpose: the missed bars are checked once REST answers. If the position closes on a normal bar first, the missed bars are never checked or counted.
- Several incomplete buckets in a row delay the check of a stop until the next complete bar. The recorded price and time are still those of the first touch.
- `start-live.sh` waits 30 seconds: the SDK takes up to 10 to close its stream, then `worker.stop()` may join for 15. No automated test covers that number.
- Since r4 `seed()` survives a failed request: that symbol starts with an empty window, shows as `incomplete`, and is filled, with its missed stops checked, on its first live bar. After 10 seconds of failed requests it asks for no further symbol; open positions go first. If no request succeeded, the start still ends with the error.
- `on_event` only reports. Its errors are logged as `event_not_shown` and never reach the batch.
- `hunt/test.sh` runs the tests with SIGINT ignored, and bash cannot trap a signal that was ignored at its start. A test that sends Ctrl-C to a script must reset SIGINT in the child first.
- The branches of `live/` that no test reaches (r5, measured) are guards: duplicate positions, late minutes, batches with mixed times. `run_live.main` is tested only with a stubbed stream and seed. To run it for real without Alpaca, r5 used a `sitecustomize.py` that sends the SDK's REST and stream addresses to a local server, and a small `LD_PRELOAD` library for a faster clock.
- The SDK catches Ctrl-C itself and prints "keyboard interrupt, bye", so the line "Stopping. Open positions remain OPEN" of `run_live.py` does not appear with the real stream.

## For other areas

## Decisions for the owner

- D3 When REST cannot fill a hole, the engine still decides on a window with missing bars and may enter; the status says `incomplete`. Options: keep; or journal the signal but send no entry until the hole is filled. Recommendation: no entry, because an hour without data changed the direction in 60 of 288 decisions (measured by flow-signal).

## Settled

- D1 (owner's answer) a restart now checks the missed bars and closes at the first level touched (exit reason recovered_stop or recovered_target), aa5e9d4.
- D2 (owner's answer) the first live bar after a restart now fills the hole in the windows, 04a0cab.
- Stopping `start-live.sh` killed the engine without a shutdown, so the status line kept "running" and queued bars were lost. f0ebfdb, 22f8cdb, `test_terminate_signal_records_an_orderly_shutdown`.
- After a slow broker call, or with a lateness above 60 seconds, complete bars were dropped, with their signals and local stop checks. 2e7c0f4, `test_heartbeat_does_not_close_a_bucket_whose_minutes_are_still_queued`, `test_heartbeat_waits_for_lateness_before_dropping_symbols_from_a_batch`.
- After computer sleep or a slow broker, a paper entry went out long after its decision, with old levels. abf219c, `test_alpaca_entry_is_not_sent_long_after_its_decision`.
- During a failure the worker retried five times a second, above the Alpaca request limit, flooded the log, and lost queued bars when recovery raised. 251ea3b, 22f8cdb, `test_unfinished_broker_recovery_is_not_retried_on_every_loop`, `test_failing_heartbeat_keeps_its_interval`, `test_raising_recovery_waits_and_keeps_queued_bars`.
- A symbol with missing minutes showed as "running". e072774, `test_missing_minutes_stay_visible_until_the_symbol_completes_a_bar`.
- A pending paper exit lifted the block for legacy positions of unknown scope, so new entries were allowed. 5c29079, `test_pending_broker_exit_does_not_lift_the_legacy_block`.
- flow-signal/H1: after a silence, a lost minute or a failed batch in a running engine, the bars stayed missing from the averages and the VWAP, and a stop or target touched in them was never checked, so the position stayed open. 8f7cbfe and c3bc157, `tests/test_hunt_live__holes.py`. Simulated sessions with random losses, failures and restarts: 569 and 698 wrong states in two runs before; 0 in four runs after, and 0 in three more in which 30% of the REST requests failed.
- When the bars missed during a restart could not be fetched, the status line said "running" while the averages had a hole. 8f7cbfe, `test_hole_that_could_not_be_filled_stays_visible`.
- Closing the terminal window of `start-live.sh` left the engine, API and web app running unseen, because the first failed `echo` ended the cleanup. 8bab0f4, `test_engine_stops_when_the_terminal_is_gone`.
- Closing the terminal window of `run_live.py` killed the engine without a shutdown record; under `nohup` it still survives. ad54481, `test_terminate_signal_records_an_orderly_shutdown`, `test_engine_started_with_nohup_survives_its_terminal`.
- A second Ctrl-C or stop signal cut off the shutdown, so the status line kept "running". d3ebadc, `test_terminate_signal_records_an_orderly_shutdown`.
- broker/H1: an old bar finished after computer sleep sends no paper order. The worker's wall clock has refused it since abf219c, `test_alpaca_entry_is_not_sent_long_after_its_decision`.

- market-data/H3: after a restart or a hole, a REST server that did not answer held up every batch for 10 seconds per symbol, 80 with the watchlist, before any stop was checked. 20bcffd, `test_dead_rest_server_delays_a_batch_only_briefly`; 3fefb58, `test_slow_or_single_failing_requests_do_not_starve_other_symbols`.
- H1 (was handed to market-data): `fetch_bars` had no time limit. Fixed there in 2ffa90d, `tests/test_hunt_market_data__rest_timeout.py`.
- Ctrl-C while `start-live.sh` was still waiting for the API or the dashboard left the engine, API and web app running unseen (every time, bash 5.2), so the next start could run beside the old engine. A second Ctrl-C during the shutdown killed the engine at once, before its last writes. 0c9b6a5, `test_ctrl_c_while_the_services_start_stops_them`, `test_second_ctrl_c_does_not_cut_off_the_engine_shutdown`.
- `run_live.py` in the background after its terminal was gone (`disown`, `exit`): every print failed inside the batch, so the first LONG or SHORT ended it. Later symbols got no signal, and that paper signal got no order. 0c0c2b1, `test_engine_without_its_terminal_trades_on`.
- One lost history request at the start ended the engine, and `start-live.sh` then stopped the API and dashboard too, also with open positions. c3cc1b1, `test_one_failed_request_does_not_end_the_start`, `test_dead_rest_server_delays_the_start_only_briefly`.

## Parked

## Rejected

- An incomplete five-minute bucket produces no bar: intended, `test_incomplete_bucket_does_not_fabricate_bar`.
- Duplicate open positions in one scope stop the start with an error: intended, they need reconciliation.
- Two engines at the same time: README says to run one.
- A position in a ticker that left the watchlist gets no bars: the watchlist is a source constant, not a shipped setting.
- A market exit sent from `process_batch` could lift the legacy block for the rest of that batch: while the position is open the broker stays blocked for its missing protection, so this needs an exit fill in the seconds since the last heartbeat.
- A paper position whose bracket legs both ended, with its stop touched only inside a hole: the next bar beyond the level sends the exit. Read in the code, not run.
- Realistic sessions could give wrong windows, entries, exits, P&L, bar counts, duplicate signals or wrong capital: 25 kinds of sessions (clock changes, early closes, holidays, halts, thin feed, late and repeated bars, bursts, restarts, days off, costs, prices from 2 to 9000 dollars) and 24 runs that combined them had no difference from an independent calculation. Differences appeared only while REST requests failed: the hole described under Worth knowing, and D3.
- (r4) A full disk or a locked journal could lose or misprice a trade: 31 simulated two-day sessions on a small file system that was really full four times each, and 40 with the journal locked four times each, all with random restarts. Trades, exits, bars held, windows and capital equal an independent calculation.
- (r4) A stop signal between the start of the worker and `stream.run()` leaves no shutdown record: the window is 3 milliseconds.
- (r5) The real process could behave differently from the tested parts: `run_live.py` with the real SDK, HTTP, websocket, worker and wall clock ran 10 invented part sessions, faster than real time, with `BROKER=local` and `alpaca`: across the open, an early close with `flatten`, restarts with open positions, a feed that dropped every 8 minutes, 8% failed broker requests, and 40 minutes and 19 hours of computer sleep. Local entries and exits equal an independent calculation from the minutes sent; paper trades equal the invented account, except one target filled in the last seconds before a stop, which the next start reads.
- (r5) `start-live.sh` could leave services running or hide the reason when the engine or the API ends, or when the settings are invalid: it stops the rest, names the service or shows the error, and exits with 1. Now covered by `test_engine_that_ends_takes_the_dashboard_down_with_it`.
- (r5) One lost account request at the start ends an engine with `BROKER=alpaca`: read in the code, not run. The scope depends on that account, the error is shown at once to the person who just started it, and resting stops stay at Alpaca.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 0, dropped 4. Not checked: a real Alpaca connection, macOS sleep on a real machine, `start-live.sh` end to end.
- r2 2026-12-25: fixed 5, parked 0, handed over 1, dropped 2. Settled flow-signal/H1 and broker/H1. Not checked: a real Alpaca connection, macOS and its bash 3.2, real computer sleep, any browser.
- r3 2026-12-26: fixed 1, parked 0, handed over 0, dropped 1. Settled market-data/H3. Lens: simulated minute streams through the real `LiveTrader` with the local broker; the real worker thread once, with a REST server that never answers. Not checked: recorded market data, a real Alpaca connection, the Alpaca broker path (flow-order ran it), macOS, any browser. The review found that the first form of the fix cut off slow answers and let one bad symbol starve the others; both fixed.
- r4 2026-12-26: fixed 3, parked 0, handed over 0, dropped 2. Lens: failures. Real Ctrl-C in a terminal at each phase of `start-live.sh` with invented services, a terminal that is gone, lost history requests, a full disk, a locked journal, random restarts. Not checked: macOS and its bash 3.2, a real Alpaca connection, the Alpaca broker with a full disk, `start-live.sh` with the real API and web app. The review found that the first form of the start fix waited out every dead request in turn, and two ways the launcher test could hang on macOS; fixed.
- r5 2026-12-26: fixed 0, parked 0, handed over 0, dropped 3. Lens: untested branches. No bug confirmed; no product code changed, one test added. `start-live.sh` ran once with the real engine, API and dashboard on Linux. Not checked: a real Alpaca connection, macOS and its bash 3.2, real computer sleep (a clock that jumps stood in), the pages in a browser.
