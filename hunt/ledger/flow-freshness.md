# flow-freshness

## Remaining gaps

## Worth knowing

- `runtime_status.status` has a new value, `no data`: no symbol delivered a minute bar for five minutes plus `BAR_LATENESS_SECONDS` of session time. `blocked` and `unresolved` go first, `incomplete` after it. It clears with the first heartbeat after a bar. A silence that lasts until the close stays until midnight New York time. The web app shows every status other than `running` in the closed status line, so it needed no change.
- A silence that starts less than about six minutes before the close is not reported.
- The heartbeat alone never says anything about market data; `latest data` in the details is the time of the last batch.

## For other areas

## Decisions for the owner

## Settled

- During a session without any market data (network outage, refused stream login, computer sleep) the status line said "Heartbeat fresh" with no warning, for hours. d5795cc and e7cd258, `test_silent_stream_is_reported_until_bars_return`, `test_stream_that_never_delivers_is_reported`, `test_stream_lost_before_the_close_is_still_reported_in_the_evening`, all in `tests/test_hunt_flow_freshness__status.py`.
- For up to five seconds after an incomplete bucket, a blocked engine showed as "incomplete", without the reason of the block. d5795cc, `test_missing_minutes_do_not_hide_a_blocked_engine`.
- api/G1 and web-data/H2: with a computer clock slightly behind, /positions showed "Price unavailable" for the most traded symbols. 9449390, `test_price_from_a_slightly_faster_clock_is_shown`.

## Parked

## Rejected

- Failed polls could use up the browser's connections, because the body of an error answer is never read, and so prevent recovery: 30 failed requests in a row in Chromium each answered within 60 ms.
- `latest data` could move backwards after an incomplete bucket: the start of a bucket is never later than the data time of the batch before it, and buckets of one time are closed in the same heartbeat. Read in the code, not run.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 0, dropped 2. Checked in Chromium with the real worker, API and web app: no engine, silent stream, stopped, running, API down. The session hours were simulated, because the market was closed. Left with live: flow-signal/H1, the hole in the windows after a silence. Not checked: a real Alpaca stream, real computer sleep, /positions with real prices, Firefox.
