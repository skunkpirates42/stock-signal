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

- H2 -> web-shell: `web/src/styles/fonts.ts` uses `next/font/google`, so every `pnpm build` downloads fonts. Input: `pnpm build` on unmodified `origin/bug-hunt` (462d986) while `fonts.gstatic.com` is unreachable. Expected: the build passes. Actual: exit 1, `Module not found: Can't resolve '@vercel/turbopack-next/internal/font/google/font'`, the same error that rejected this branch, which changes no web file. With the network open the same tree builds. Suggested fix: commit the font files and use `next/font/local`. A rerun is not enough: the coordinator's machine failed this way at both merges of this branch, while the same merge builds in a cloud session, also from a nested `.hunt/merge` worktree.

- H3 -> live: after a restart REST does not answer while the stream still delivers bars. Expected: one slow request, then stop checks go on. Actual: `process_batch` calls `_fill_restart_gap` for all 8 symbols in a row before any stop check, and again on every batch (counted 8, 16, 24 requests in three batches with a failing `get_bars`), so with the 10 second limit each batch starts about 80 seconds late (calculated). Suggestion: after the first timeout skip the other symbols of that batch.

## Decisions for the owner

- D1 Should alerts skip signals the engine did not act on? Desktop alerts and `/api/alerts` fire for every LONG/SHORT, also when `skip_reason` is set, and do not say so. In a 1,000-bar synthetic replay 4,496 of 5,031 LONG/SHORT signals were skipped, 4,109 because a position was already open. Options: keep; drop skipped signals; show them with the reason. Recommendation: drop them from desktop alerts and add `skip_reason` to the feed.
- D2 Should replays and live seeding handle stock splits? Raw bars across a split look like a price crash, so stops, P&L and indicators would be wrong. No split is known in the saved data. Options: keep raw and refuse a range with a split; request split-adjusted bars. Recommendation: refuse, because it keeps the recorded raw basis.
- D3 How should the merge build get past the font download (H2)? Only web-shell can fix it in code, so other merges may keep failing. That the host is unreachable there is inferred from the matching error, not checked. Options: make `fonts.gstatic.com` reachable from the coordinator's machine (test: `curl -I https://fonts.gstatic.com/`); let web-shell commit the fonts first. Recommendation: restore access now, then do the web-shell fix.

## Settled

- After a restart, a REST connection that died after the handshake blocked the trading thread for good: no signals, no stop checks, a stale heartbeat. The same hang could stop the engine at its start and `backtest.py`. Same assumption as the reconnect bug: that alpaca-py copes with a dead network. Every request in `data/` now gives up after 3 seconds to connect or 10 seconds of silence, like the broker's. 2ffa90d, `tests/test_hunt_market_data__rest_timeout.py`. Checked with a silent local server and a LONG whose stop was touched: it stayed open before, and now closes at the stop.
- During a network outage or a refused login the live stream retried about 4,500 times a second, used a full CPU core and overwrote the 30 MB event log within seconds; refused sockets stayed open. It now waits 1 to 15 seconds between attempts and closes them. Commit 0b8a0c0, `tests/test_hunt_market_data__stream_reconnect.py`.
- H1 (was handed to live): stopping `./start-live.sh` killed the engine without a shutdown record. Fixed by live in f0ebfdb and 22f8cdb. Checked on the merged tree with a simulated outage: SIGTERM and SIGINT during the reconnect wait both end the process within 1 second with status `stopped`.

## Parked

- `alerts.desktop.notify` waits for `osascript` (up to 5 s) on the trading thread, before the order for that signal is sent. A hang would delay orders. Not reproduced: needs macOS. Next step: time `notify` on the owner's Mac with 8 signals in one batch.

## Rejected

- `fetch_bars` can return fewer than `n` bars around holidays (276 of 300 in the worst week, by calendar count): the replay is only shorter, nothing is wrong.
- `notify` returns True when `osascript` fails: no caller uses the result.
- A close alert shows P&L +0.00 when `pnl` is None: both brokers always set `pnl` on a close.
- The SDK raises AttributeError when Alpaca returns `"bars": null`: no evidence that Alpaca sends that.

- A long outage could still wipe the event log at the paced retry rate: needs about 54 hours of failures in a row.
- The session calendar counts 2025-01-09 (exchange closed for a day of mourning) as a session: `docs/research-notes.md` already says extraordinary closures need calendar maintenance, dependencies are out of scope, and only a replay with a volume gate from early 2025 would notice.

## Rounds

- r1 2026-12-25: fixed 1, parked 1, handed over 2, dropped 4. Limits: no real Alpaca connection, no macOS notifications, no browser tests. Restarted twice after a failed merge build (H2); no product code changed, so the independent review was not repeated. Why the coordinator's machine could not reach the font host is unknown. A third restart, after the merge of live, broker and accounting r1, re-read the area and found no new bug; the independent review was again not repeated. Live has since fixed H1.
- r2 2026-12-25: fixed 1, parked 0, handed over 1, dropped 2. Lens applied to the reconnect bug, the shutdown (H1) and the font download (H2). Read again and found nothing new: alert feed, desktop alerts, logging; session bounds and synthetic bars were run around holidays, early closes and clock changes. The parked `osascript` item still needs a Mac. Limits: no real Alpaca connection, no macOS, no browser tests, a connect timeout was not provoked. Restarted once after the merge: the test's own socket cleanup failed on macOS, where `shutdown()` on a listening socket raises ENOTCONN. The test server no longer needs that call; no product code changed. Reviewed again: no defect in the fix; the test does not check how long the connect limit is. Not run on macOS.
