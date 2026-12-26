# web-runs

## Remaining gaps

## Worth knowing

- A real stack for these pages: run `research.py --allow-synthetic --min-sessions 1` on the fixture with `SPREAD_BPS=2 SLIPPAGE_BPS=1`, add `synthetic: true` to `protocol.json`, import it with `ArtifactIndex(...).import_directory(..., synthetic=True)`, then start the API, `next start` and `python -m demo.worker --once`.
- Only a worker that looks for work moves an abandoned run out of `running` or `cancel_requested`; a restarted worker can first finish another queued run. The page counts a worker as silent after 30 seconds, the default lease in `demo/worker.py`; if that default changes, change `WORKER_LEASE_MS` in `web/src/lib/jobs/presentation.ts` too.
- Tests of the Overview mock `next/navigation` without `useSearchParams`, so a component on that page cannot read the address itself; the page has to pass it.
- The artifact limit in the web app is `MAX_ARTIFACT_BYTES` in `web/src/lib/demo/contracts.ts`; the backend has its own in `demo/read_service.py`.
- For varied input: the approved windows cover one fixture day only. For a long replay, copy the repository (`git archive`), point the Jan-Aug entry of the copied `demo/replay_catalog.py` at invented bars with their own digest, queue and run it there, and start the normal dashboard with `DEMO_JOB_DB_PATH` on that job database. 42 sessions of 5 symbols took about 2.5 minutes.
- To see a locked job store, hold `BEGIN IMMEDIATE` on the job database from another process: the pages keep loading, because it uses WAL, but a submission or cancel waits 30 seconds in SQLite. Three limits must stay in this order: that wait plus the check of the dataset, `MUTATION_TIMEOUT_MS` in `job-proxy.ts`, `RUN_REQUEST_TIMEOUT_MS` in `runRequests.ts`. For a full disk, put `DEMO_JOB_DB_PATH` on a 3 MB tmpfs and fill it.

## For other areas

- H1 -> web-data: `sampleWarning("all", 12, 12)` in `web/src/lib/provenance.ts`, reached by "Include backtest rows" on the Overview when the journal has no backtest trades. Expected: no claim about backtest rows, or the live warning; actual: "Only 12 of these 12 closed trades are live; the other 0 are backtest replay of a different period. These blended figures are not a live track record". Seen by calling the function, not in a browser.
- H2 -> web-data: `sh hunt/test.sh` on a 4-core machine. Expected: green; actual: twice red, because the first case of `web/src/lib/responseValidation.test.ts` took 6.4 seconds to load ESLint and its limit is 5. Unchanged `bug-hunt` fails the same way under that load (7.8 seconds); `pnpm test` alone passes. Loading ESLint once before the cases, with its own time limit, would fix it.
- H3 -> web-views: open `/?account=live:local:local&from=2026-03-01` and click "Include backtest rows". Expected: `/?source=all&from=2026-03-01`; actual: `/?source=all`, the dates are lost. `ProvenanceBand` now takes an optional `range`; `web/src/app/page.tsx` has to pass `range={range}`. This is the second half of flow-pnl/H1.

## Decisions for the owner

## Settled

- saved-results/H2: an artifact over 1 MiB was a link to an empty 413 page, on saved results and on runs. It is now plain text that says it is too large. 092533e, `links an artifact at the size limit but not one the proxy refuses`.
- The Markdown report of a saved result showed garbled characters, "Î”/session" for "Δ/session", because the proxy dropped the UTF-8 charset. Seen in Chromium. e5df53c, `keeps the UTF-8 charset of text so a browser does not garble it`.
- After the worker was stopped during a run, the run page showed "running" for good, and after a cancel "The worker is stopping the current attempt". The run page and the history now say that the worker stopped reporting. Seen in Chromium. cc5b611, `says that a %s run waits for a worker once its heartbeat outlives the lease`, `marks a running run whose worker stopped reporting`.
- flow-pnl/H1, first half: switching between live trades and all trades on the Overview dropped the closed dates. `ProvenanceBand` keeps them once the page passes them (H3). The account is dropped on purpose: `/?source=all&account=live:local:local` still shows live trades only, so "Include backtest rows" would do nothing. a01b298, `keeps the closed dates when it leaves the %s view`.
- web-data/H3 and flow-pnl/H1: the Overview said "live and backtest replay combined" for replays only, for live trades only and for trades of unknown source. It now says how many are live. Seen in Chromium. a01b298, `counts live trades instead of claiming a blend`.
- run-queue/H1 and run-queue/H2 were fixed in round 1 (cc5b611, 092533e).
- A cancel sent within 30 seconds after the worker died stayed at "cancel requested" until some worker was started, and the page offered nothing to click, although the job store settles a repeated cancel at once. The button comes back when the worker is silent. Seen in Chromium. 415d777, `lets the user settle a pending cancel once its worker is silent, but not before`.
- Two comparisons of one window, with `13:30Z` in one windows file and `13:30:00+00:00` in the other, gave two columns with the same name and dates, each saying "No saved result" for what the other had. 0bab279 and dbc5965, `puts one window in one column when two comparisons write its times differently`.
- On the "Network" address that `pnpm dev` and `pnpm start` print, every replay was refused with "Check the approved choices and retry", and every cancel with "Try again". The message now names the localhost address. The refusal itself stays. Seen in Chromium. ab4d23a, `names the address as the problem when the proxy refuses a non-local one`.
- An "Older runs" address that was still open or bookmarked when `demo-jobs.db` was replaced showed "Something went wrong" with a "Try again" that could never work, because the API answers 400 and not 404 for an unknown cursor. It is now the unknown page, as on Research. Seen in Chromium, on the next refresh and after a reload. 1397689, `reports a cursor of a replaced job database as unknown, but no other refused read`, `treats a cursor of a replaced job database as an unknown page, other failures as errors`.
- H1, H2 and H3 are done, by web-data (35809a9), flow-order and flow-pnl (f043b65).
- When another program held the job database for over 30 seconds, submitting said "The local demo service is unavailable. Check the dashboard process and retry" and cancelling "The cancel request failed", because the proxy gave up just before the API answered that the store is busy. Seen in Chromium, before and after. ae9a24f, `waits long enough to hear that the job store is locked`.
- The same two messages appeared on a full disk, although the dashboard was running and had logged the reason, and after a time limit, where the run may have been queued. They now differ. The full disk was seen in Chromium. ae9a24f, `tells a dashboard that answers with %s from one that is gone`, `says that a service with stalled %s timed out, since it may have acted`.
- "The cancel request failed. Try again." stayed on a run that had ended meanwhile, with nothing left to click. Rejected in round 1 because the page then lost its content too, but with a locked job store it goes on refreshing. Seen in Chromium, before and after. 61d9339, `drops the message of a failed cancel once the run is %s`.

## Parked

## Rejected

- Submitting could pass the 30 second limit of the proxy and then be reported as "service unavailable" although the run was queued. Building the request for 107,000 invented bars, about the size of the January-August dataset, took 4 seconds.
- One failed refresh replaces a watched run with the error page and stops the polling. The error is visible and "Try again" recovers it (tried in Chromium).
- When the API stops between loading a result and its diagnostics, the page blames the content of the diagnostics file. The gap is a few milliseconds.
- Dates in the comparison header show the exclusive end day. The exact range is in the footnotes.
- An artifact link opens an empty 404 page after its file was moved or changed: documented fail-closed behavior.
- JSON artifacts are served without a charset: Python escapes everything outside ASCII, so nothing can be garbled.
- The run form does not mention a dataset that is missing on this computer while another one is available. Nothing wrong is shown or queued.
- Several P&L values in one comparison cell without their cost scenario: seen again with nine bundles of one window; it is saved-results/D1 and waits for the owner.
- A comparison with three or more windows makes `/research` wider than a phone screen (574 instead of 390 pixels; 1312 with 13 windows), because the hidden text of the cell links is positioned outside the scrolling table. Layout only: nothing is wrong or out of reach, and two windows fit.
- "No runs queued yet." on an older page without runs: no link leads there, since runs are never deleted.
- The size of a full Research page: 50 results took 337 KB of the 512 KB that the API allows.
- An artifact link opens the browser's own error page while the API is down (502): nothing wrong is shown, and it works again after a restart.
- An open run page becomes the browser's own error page when the web server stops, until a reload: known from flow-freshness.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 2, dropped 5. The pages ran against a real API and worker with the synthetic fixture only. `sh hunt/test.sh` was red for the reason in H2; its other checks, and each part of the red one on its own, passed. Not checked: the real January-August bundles, a real artifact over 1 MiB (its recorded size was raised by hand), browsers other than Chromium, the Playwright suite.
- r2 2026-12-25: fixed 4, parked 0, handed over 1, dropped 3. One fix needs its second half in web-views (H3). The pages ran in Chromium against the real API, worker and web server with the synthetic fixture; the dead worker was a claimed job without heartbeats. An independent review found that hour-only window times merged different windows; corrected. Not checked: the real January-August bundles, browsers other than Chromium, the Playwright suite.
- r3 2026-12-26: fixed 1, parked 0, handed over 0, dropped 4. Lens: 20 varied inputs through the real code: 17 invented research bundles (7 forms of window times, a DST change, a year end, a short holiday week, names with accents and symbols, zero, adverse and per-share costs, regime, with and without review) and 3 completed replays, one of 42 sessions with 1,311 trades. Checked and fine: the 10 figures compared on each of 136 result pages equal their source files, 1,616 downloads match their hashes, a real trades file over 1 MiB is shown as too large, all 6 failure texts, cancel before and during a run, 62 runs over 3 pages, 14 raw submissions. Not checked: the real January-August bundles, browsers other than Chromium, the Playwright suite.
- r4 2026-12-26: fixed 3, parked 0, handed over 0, dropped 2. Lens: failures. In Chromium with the real API, worker and production web app on the synthetic fixture: job database locked for 33 seconds, full disk (3 MB tmpfs) and recovery, API and web server killed and restarted, 12 equal submissions and 12 cancels at once, a saved-results index deleted, an import killed halfway, a bundle moved away and back while it was open. An independent review found that the old cancel message could return when the worker went silent later; corrected. Not checked: the real January-August bundles, a real power loss, browsers other than Chromium, the Playwright suite.
