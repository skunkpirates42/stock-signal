# market-data

## Remaining gaps

## Worth knowing

- REST bars are raw (no split or dividend adjustment) on purpose: `docs/experiments/accounting-contract.md` records the basis as raw IEX.
- `StockDataStream._run_forever` never waits between reconnects and never closes a refused socket. `BarStream` paces it by overriding the private `_start_ws`; recheck that when alpaca-py is upgraded. `BarStream.stop()` during a wait still makes one last connection; nothing in the app calls it today.
- Every Alpaca REST client needs a time limit of its own, because alpaca-py sets none. Wrap new ones in `data/` with `bounded_client` from `data/__init__.py`. The limit covers connecting and each gap between bytes, not the whole answer, and not name resolution.
- During a network outage the paced stream writes about 2.3 KB to `live.log` per attempt, so it takes about 54 hours without network to replace the 30 MB history.
- alpaca-py logs through the root logger, so its messages land in `.live-logs/live.log` too.
- The coordinator runs the tests on macOS. `shutdown()` on a listening socket works only on Linux, and closing it is not a portable way to wake a blocked `accept()`. A server that must stay silent needs no `accept()`: the kernel completes the handshake.

## For other areas


## Decisions for the owner

- D1 Should alerts skip signals the engine did not act on? Desktop alerts and `/api/alerts` fire for every LONG/SHORT, also when `skip_reason` is set, and do not say so. In a 1,000-bar synthetic replay 4,496 of 5,031 LONG/SHORT signals were skipped, 4,109 because a position was already open. Options: keep; drop skipped signals; show them with the reason. Recommendation: drop them from desktop alerts and add `skip_reason` to the feed.
- D2 Should replays and live seeding handle stock splits? Raw bars across a split look like a price crash, so stops, P&L and indicators would be wrong. No split is known in the saved data. Options: keep raw and refuse a range with a split; request split-adjusted bars. Recommendation: refuse, because it keeps the recorded raw basis.

## Settled

- live/H1: after a restart, a REST connection that died after the handshake blocked the trading thread for good: no signals, no stop checks, a stale heartbeat. The same hang could stop the engine at its start and `backtest.py`. Same assumption as the reconnect bug: that alpaca-py copes with a dead network. Every request in `data/` now gives up after 3 seconds to connect or 10 seconds of silence, like the broker's. 2ffa90d, `tests/test_hunt_market_data__rest_timeout.py`. Checked with a silent local server and a LONG whose stop was touched: it stayed open before, and now closes at the stop.
- During a network outage or a refused login the live stream retried about 4,500 times a second, used a full CPU core and overwrote the 30 MB event log within seconds; refused sockets stayed open. It now waits 1 to 15 seconds between attempts and closes them. Commit 0b8a0c0, `tests/test_hunt_market_data__stream_reconnect.py`.
- H1 (was handed to live): stopping `./start-live.sh` killed the engine without a shutdown record. Fixed by live in f0ebfdb and 22f8cdb. Checked on the merged tree with a simulated outage: SIGTERM and SIGINT during the reconnect wait both end the process within 1 second with status `stopped`.
- H2, D3: `pnpm build` failed when the font host was unreachable. web-shell committed the font files (94e20c5, by its ledger; `next/font/local` is in the code), so the decision is no longer needed.
- H3 (was handed to live): a dead REST server held up the stop checks of every batch. Fixed by live in 20bcffd and 3fefb58, by its ledger.
- H4 (was handed to run-queue): Ctrl-C just after a replay started left it running beside the requeued run. Fixed by run-queue, by its ledger.
- `backtest.py` and `poc.py` with Alpaca keys could use an unfinished last bar, with part of its prices and volume, when the request spanned the end of a five-minute bar. The SDK's retries after a 429 or 504 (3 seconds each) make that likely. `fetch_bars` now takes the time before it asks. Live was not affected, it has its own earlier cutoff. aebaa84, `tests/test_hunt_market_data__unfinished_bar.py`.

## Parked

- `alerts.desktop.notify` waits for `osascript` (up to 5 s) on the trading thread, before the order for that signal is sent. A hang would delay orders. Not reproduced: needs macOS. Next step: time `notify` on the owner's Mac with 8 signals in one batch.
- `fetch_bars` accepts a bar the moment its five minutes are over, but live waits 35 seconds more (`BAR_LATENESS_SECONDS`). If Alpaca completes a REST bar only some seconds later, `backtest.py` and `poc.py` can still read an unfinished last bar in that time. Not reproduced: needs real Alpaca data. Next step: during market hours, request the same bar 1, 5 and 40 seconds after its end and compare volume and close.

## Rejected

- `fetch_bars` can return fewer than `n` bars around holidays (276 of 300 in the worst week, by calendar count): the replay is only shorter, nothing is wrong.
- `notify` returns True when `osascript` fails: no caller uses the result.
- A close alert shows P&L +0.00 when `pnl` is None: both brokers always set `pnl` on a close.
- The SDK raises AttributeError when Alpaca returns `"bars": null`: no evidence that Alpaca sends that.

- `fetch_bars` returns old bars without a warning when a symbol has stopped trading: they carry their true timestamps, and replay and live judge age by those.
- A bar stream that dies without a close (sleep, network change) is noticed only after up to 190 seconds, the SDK's ping limits (read in the code, not run): live then fills the hole from REST.
- A garbage frame from the stream logs a traceback: the connection stays up and the next bars arrive.
- A 429 or 504 answer makes `fetch_bars` wait 3 seconds and retry three times, 9 seconds in all, then raise: bounded for one call. The sum over 8 symbols in live is H3.

- A long outage could still wipe the event log at the paced retry rate: needs about 54 hours of failures in a row.
- The session calendar counts 2025-01-09 (exchange closed for a day of mourning) as a session: `docs/research-notes.md` already says extraordinary closures need calendar maintenance, dependencies are out of scope, and only a replay with a volume gate from early 2025 would notice.
- The event log stops for good after a full disk: on a 128 KB disk filled while rotation was due, the log took every event again once space was free.
- The event log loses events when `live.log.1` cannot be replaced: reproduced only with a directory in its place, which no feature creates.
- The session calendar breaks when many threads load it at once: 16 threads over all days of 2024 to 2028 gave the same answers as one.

## Rounds

- r1 2026-12-25: fixed 1, parked 1, handed over 2, dropped 4. Limits: no real Alpaca connection, no macOS notifications, no browser tests. Restarted twice after a failed merge build (H2); no product code changed, so the independent review was not repeated. Why the coordinator's machine could not reach the font host is unknown. A third restart, after the merge of live, broker and accounting r1, re-read the area and found no new bug; the independent review was again not repeated. Live has since fixed H1.
- r2 2026-12-25: fixed 1, parked 0, handed over 1, dropped 2. Lens applied to the reconnect bug, the shutdown (H1) and the font download (H2). Read again and found nothing new: alert feed, desktop alerts, logging; session bounds and synthetic bars were run around holidays, early closes and clock changes. The parked `osascript` item still needs a Mac. Limits: no real Alpaca connection, no macOS, no browser tests, a connect timeout was not provoked. Restarted once after the merge: the test's own socket cleanup failed on macOS, where `shutdown()` on a listening socket raises ENOTCONN. The test server no longer needs that call; no product code changed. Reviewed again: no defect in the fix; the test does not check how long the connect limit is. Not run on macOS.
- r3 2026-12-26: fixed 0, parked 0, handed over 1, dropped 4. No new bug in this area; a failed test run led to H4. Lens: the real code on more than 20 inputs. `fetch_bars` with the real SDK against a local HTTP server: 14 dates and sizes (clock changes, early closes, holidays, 5,000 bars in pages, 20,000 bars) gave exactly the expected bars; also a halted and a sparse symbol, 403, 429, 500, 504, a cut-off body and an empty answer; 150 calls leaked no sockets. `BarStream` against a local websocket server: reset, refused login, 1001 close, garbage frame. Alerts from a simulated live session of 500 bars and from a fake Alpaca account, session bounds on 16 special days, synthetic bars at 9 clock times, and the dashboard process under 400 requests. Limits: no real Alpaca connection, no macOS, no browser tests; the parked `osascript` item still needs a Mac. No product code or test changed. The independent reviewer found no bug either and corrected H3, which named an old function and only one of its causes.
- r4 2026-12-26: fixed 1, parked 1, handed over 0, dropped 3. H3 and H4 are fixed by their areas. Lens: failures. `BarStream` against a local websocket server that refused a login twice for the connection limit, cut the connection after login and in the middle of a frame, closed with 1011, and with a callback that raised: all later bars arrived, one socket open at a time. Limits: no real Alpaca connection, no macOS, no browser tests; the parked `osascript` item still needs a Mac. The independent reviewer found no defect in the fix or its test.
- r5 2026-12-26: fixed 0, parked 0, handed over 0, dropped 0. No bug found. Lens: branch coverage of `data/`, `alerts/` and `app_logging.py` in the test process was 93%; every uncovered branch was read. Two that users reach now have tests: with Alpaca keys, bars come from Alpaca or the call fails, never from the synthetic generator (`tests/test_hunt_market_data__source.py`), and the console still reports a trade when `osascript` hangs or is missing (`tests/test_alerts.py`). Four deliberate breaks of that code each made a test fail. Also ran: `BarStream` against a local websocket server (subscription error, empty and mixed frames, unknown symbols, 6 seconds of silence, 1012 restart), 1,495 banners from a simulated live session of 500 bars and 4 symbols, `flatten_due` on early closes and clock changes, synthetic bars from 1 to 100,000, and the arguments of all 30 `log_event` callers. Limits: no real Alpaca connection, no macOS, no browser tests; three test files hit the time limit of the coverage run, so coverage may be slightly understated; the two parked items still need a Mac and market hours. The independent reviewer found no defect; on its remark the banner test now also checks the time limit.
