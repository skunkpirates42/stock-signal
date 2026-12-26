# flow-freshness

## Remaining gaps

## Worth knowing

- `runtime_status.status` has a new value, `no data`: no symbol delivered a minute bar for five minutes plus `BAR_LATENESS_SECONDS` of session time. `blocked` and `unresolved` go first, `incomplete` after it. It clears with the first heartbeat after a bar. A silence that lasts until the close stays until midnight New York time. The web app shows every status other than `running` in the closed status line, so it needed no change.
- A silence that starts less than about six minutes before the close is not reported.
- The heartbeat alone never says anything about market data; `latest data` in the details is the time of the last batch.
- `unresolved` also covers a position that the flatten policy should have closed in an earlier session (engine off, or policy changed later). It lasts until the exit in the next session.
- `dashboard/prices.py` lets one request at a time ask the provider. Others wait 3.5 seconds (longer than the provider's timeout, shorter than the web app's limit), then get the last answer with its old times, or "unavailable". A hanging name lookup therefore holds at most one server thread each for prices and for the clock; waitress has four. During such a hang `/positions` may show the last price without "Price service unavailable" until its trade is 60 seconds old, as after any provider error that Flask answers with 200.
- While a worker error is outstanding, `runtime_status.detail` names it first and then the broker's own block, if that is another one ("Also blocked: ..."). For Alpaca the error stays until the broker reconciles, as `docs/execution/issue-98-worker-errors.md` asks.
- A new batch or incomplete bucket writes "running" or "incomplete" over "unresolved" until the next heartbeat, at most about five seconds. Read in the code, not run.
- While a worker error is outstanding, `live.log` gets no new `execution_blocked` line when the broker's own reason changes, because equal lines are recognized by the text before the first colon. The status line shows the new reason.
- Since r4 `runtime_status.detail` of a blocked or unresolved engine ends with what is missing: "No market data since ..." or the symbols without bars. The status word stays "blocked" or "unresolved", so the closed status line looks the same; the text is in the details. `live.log` still gets the block alone. For at most about five seconds after a worker error the row names only the error, or longer if every heartbeat fails.

## For other areas

## Decisions for the owner

- D1 After a change of `ACCOUNT_NAMESPACE` or `BROKER`, a local position of the old account stays open in the journal and no engine checks its stop or target. The new engine says "running"; only the old engine's row and the account name on the position card hint at it. Options: keep; or say on the position card and in the status line that no running engine watches this position. Recommendation: say it, without adopting the position.

## Settled

- While execution stayed blocked, for example by legacy positions of unknown scope or shares bought by hand, the status details never said that the stream was silent or that a symbol had no bars, although the stops of open local positions need them: after four silent hours only the old `latest data` time differed. A flatten waiting for a price did not name the symbol without bars either. ac7388c, `test_block_does_not_hide_a_symbol_without_bars`, `test_missed_flatten_names_the_symbol_without_bars`, `test_silence_does_not_replace_a_more_urgent_state`.
- After one worker error the status line of a paper account kept that error and "awaiting a successful new batch" for as long as the broker could not reconcile, although batches succeeded. The real reason, such as shares sold by hand, was missing from it. 3aa4dd2, `test_worker_error_does_not_hide_why_the_broker_stays_blocked`.
- With `SESSION_POLICY=flatten`, an engine started after the close said "running" all night, or all weekend, although a position of that session was still open. 28fcc03, `test_position_that_missed_its_flatten_is_reported_after_the_close`.
- After a change of `BROKER` or `ACCOUNT_NAMESPACE`, the state in which the old engine died ("blocked", "no data") stood in the closed status line like a current one. It now carries the time of its last heartbeat. 1cb4daf, `dates the state of an engine that no longer beats`.
- With two open tabs and a name lookup that hangs for 20 seconds, `/positions` said "Position service unavailable" for 15 seconds although the journal was readable: queued price and clock requests held every server thread. bc2f608 and bcde5d3, `tests/test_hunt_flow_freshness__hanging_provider.py`.
- During a session without any market data (network outage, refused stream login, computer sleep) the status line said "Heartbeat fresh" with no warning, for hours. d5795cc and e7cd258, `test_silent_stream_is_reported_until_bars_return`, `test_stream_that_never_delivers_is_reported`, `test_stream_lost_before_the_close_is_still_reported_in_the_evening`, all in `tests/test_hunt_flow_freshness__status.py`.
- For up to five seconds after an incomplete bucket, a blocked engine showed as "incomplete", without the reason of the block. d5795cc, `test_missing_minutes_do_not_hide_a_blocked_engine`.
- api/G1 and web-data/H2: with a computer clock slightly behind, /positions showed "Price unavailable" for the most traded symbols. 9449390, `test_price_from_a_slightly_faster_clock_is_shown`.

## Parked

## Rejected

- Failed polls could use up the browser's connections, because the body of an error answer is never read, and so prevent recovery: 30 failed requests in a row in Chromium each answered within 60 ms.
- `latest data` could move backwards after an incomplete bucket: the start of a bucket is never later than the data time of the batch before it, and buckets of one time are closed in the same heartbeat. Read in the code, not run.
- Rare settings (lateness of 5 to 200 seconds, flatten, early close, start in the middle of a session, one or all symbols silent) could show "running" while bars are missing, or a warning without cause: none in 16 simulated sessions compared with an independent check. An engine that is off or asleep over the close was not part of it.
- An `ACCOUNT_NAMESPACE` with spaces, umlauts and a slash could break the status line: shown correctly in Chromium.
- (r3) A stop signal while `run_live.py` builds its `BarStream` skips `worker.stop()`, so the row could keep "running" and turn stale: that step took about 12 ms once the modules were loaded. SIGTERM sent inside `main` at the lines before the stream runs otherwise left no row, and "stopped" once it ran.
- (r3) Interruptions could leave a false status. Local engine: about ten simulated sessions of two days with stream outages, sleeps, restarts, failing REST and journal faults, compared with an independent view of holes, silence, failures and missed flattens. Paper engine: 42 runs of 110 bars with failing requests, lost answers, journal faults, fills and restarts on the fake client; the status was "blocked" whenever account and journal differed. The fake client answers an unknown order with a plain error, not with 404, so how long such blocks last was not checked.
- (r3) An open Overview shows the error page after the API was down, until Retry, and the browser's own error page after the web server was down, until a reload: the first is documented in `docs/frontend/polling-and-recovery.md`, the second says plainly that nothing is current. `/positions` and the status line recover by themselves.
- (r4) The Flask page at `/` shows no heartbeat or engine state, so a dead engine is not visible there: part of api/D2, which recommends removing that page.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 0, dropped 2. Checked in Chromium with the real worker, API and web app: no engine, silent stream, stopped, running, API down. The session hours were simulated, because the market was closed. Left with live: flow-signal/H1, the hole in the windows after a silence. Not checked: a real Alpaca stream, real computer sleep, /positions with real prices, Firefox.
- r2 2026-12-26: fixed 3, parked 0, handed over 0, dropped 2. One owner decision. Lens: rarely used settings. Checked in Chromium with the real worker, API and web app, also at 390 pixels width; the hanging lookup was simulated inside the API process. Not checked: a real Alpaca stream or account, real computer sleep, macOS, Firefox.
- r3 2026-12-26: fixed 1, parked 0, handed over 0, dropped 3. Lens: interruptions. In Chromium with the real worker, API and production web app, on an invented journal: engine killed and restarted, API frozen for 34 seconds, API and web server killed and restarted. Not checked: a real Alpaca stream or account, real computer sleep, a real power loss, macOS, Firefox.
- r4 2026-12-26: fixed 1, parked 0, handed over 0, dropped 1. Lens: fresh eyes. Read the whole path again, from worker, engine, journal, broker observations and API to polling, status line and `/positions`; ran only the blocked, silent and missing-bar states, through the real engine code and API with invented bars. The review ran the same states on the fake Alpaca client and found nothing to fix. Not checked: any browser, a long run of the real worker thread, a real Alpaca stream or account, real computer sleep, macOS.
