# web-runs

## Remaining gaps

## Worth knowing

- A real stack for these pages: run `research.py --allow-synthetic --min-sessions 1` on the fixture with `SPREAD_BPS=2 SLIPPAGE_BPS=1`, add `synthetic: true` to `protocol.json`, import it with `ArtifactIndex(...).import_directory(..., synthetic=True)`, then start the API, `next start` and `python -m demo.worker --once`.
- Only a worker that looks for work moves an abandoned run out of `running` or `cancel_requested`; a restarted worker can first finish another queued run. The page counts a worker as silent after 30 seconds, the default lease in `demo/worker.py`; if that default changes, change `WORKER_LEASE_MS` in `web/src/lib/jobs/presentation.ts` too.
- Tests of the Overview mock `next/navigation` without `useSearchParams`, so a component on that page cannot read the address itself; the page has to pass it.
- The artifact limit in the web app is `MAX_ARTIFACT_BYTES` in `web/src/lib/demo/contracts.ts`; the backend has its own in `demo/read_service.py`.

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

## Parked

## Rejected

- Submitting could pass the 30 second limit of the proxy and then be reported as "service unavailable" although the run was queued. Building the request for 107,000 invented bars, about the size of the January-August dataset, took 4 seconds.
- One failed refresh replaces a watched run with the error page and stops the polling. The error is visible and "Try again" recovers it (tried in Chromium).
- A failed cancel message stays after the run ends. It needs a failure so short that the next refresh, within 3 seconds, does not see it.
- When the API stops between loading a result and its diagnostics, the page blames the content of the diagnostics file. The gap is a few milliseconds.
- Dates in the comparison header show the exclusive end day. The exact range is in the footnotes.
- An artifact link opens an empty 404 page after its file was moved or changed: documented fail-closed behavior.
- JSON artifacts are served without a charset: Python escapes everything outside ASCII, so nothing can be garbled.
- The run form does not mention a dataset that is missing on this computer while another one is available. Nothing wrong is shown or queued.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 2, dropped 5. The pages ran against a real API and worker with the synthetic fixture only. `sh hunt/test.sh` was red for the reason in H2; its other checks, and each part of the red one on its own, passed. Not checked: the real January-August bundles, a real artifact over 1 MiB (its recorded size was raised by hand), browsers other than Chromium, the Playwright suite.
- r2 2026-12-25: fixed 4, one of them with a second half in web-views (H3), parked 0, handed over 1, dropped 3. The pages ran in Chromium against the real API, worker and web server with the synthetic fixture; the dead worker was a claimed job without heartbeats. An independent review found that hour-only window times merged different windows; corrected. Not checked: the real January-August bundles, browsers other than Chromium, the Playwright suite.
