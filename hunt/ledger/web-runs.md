# web-runs

## Remaining gaps

## Worth knowing

- A real stack for these pages: run `research.py --allow-synthetic --min-sessions 1` on the fixture with `SPREAD_BPS=2 SLIPPAGE_BPS=1`, add `synthetic: true` to `protocol.json`, import it with `ArtifactIndex(...).import_directory(..., synthetic=True)`, then start the API, `next start` and `python -m demo.worker --once`.
- Only a worker that looks for work moves an abandoned run out of `running` or `cancel_requested`; a restarted worker can first finish another queued run. The page counts a worker as silent after 30 seconds, the default lease in `demo/worker.py`; if that default changes, change `WORKER_LEASE_MS` in `web/src/lib/jobs/presentation.ts` too.
- The artifact limit in the web app is `MAX_ARTIFACT_BYTES` in `web/src/lib/demo/contracts.ts`; the backend has its own in `demo/read_service.py`.

## For other areas

- H1 -> web-data: `sampleWarning("all", 12, 12)` in `web/src/lib/provenance.ts`, reached by "Include backtest rows" on the Overview when the journal has no backtest trades. Expected: no claim about backtest rows, or the live warning; actual: "Only 12 of these 12 closed trades are live; the other 0 are backtest replay of a different period. These blended figures are not a live track record". Seen by calling the function, not in a browser.
- H2 -> web-data: `sh hunt/test.sh` on a 4-core machine. Expected: green; actual: twice red, because the first case of `web/src/lib/responseValidation.test.ts` took 6.4 seconds to load ESLint and its limit is 5. Unchanged `bug-hunt` fails the same way under that load (7.8 seconds); `pnpm test` alone passes. Loading ESLint once before the cases, with its own time limit, would fix it.

## Decisions for the owner

## Settled

- saved-results/H2: an artifact over 1 MiB was a link to an empty 413 page, on saved results and on runs. It is now plain text that says it is too large. 092533e, `links an artifact at the size limit but not one the proxy refuses`.
- The Markdown report of a saved result showed garbled characters, "Î”/session" for "Δ/session", because the proxy dropped the UTF-8 charset. Seen in Chromium. e5df53c, `keeps the UTF-8 charset of text so a browser does not garble it`.
- After the worker was stopped during a run, the run page showed "running" for good, and after a cancel "The worker is stopping the current attempt". The run page and the history now say that the worker stopped reporting. Seen in Chromium. cc5b611, `says that a %s run waits for a worker once its heartbeat outlives the lease`, `marks a running run whose worker stopped reporting`.

## Parked

## Rejected

- Submitting could pass the 30 second limit of the proxy and then be reported as "service unavailable" although the run was queued. Building the request for 107,000 invented bars, about the size of the January-August dataset, took 4 seconds.
- One failed refresh replaces a watched run with the error page and stops the polling. The error is visible and "Try again" recovers it (tried in Chromium).
- A failed cancel message stays after the run ends. It needs a failure so short that the next refresh, within 3 seconds, does not see it.
- When the API stops between loading a result and its diagnostics, the page blames the content of the diagnostics file. The gap is a few milliseconds.
- Dates in the comparison header show the exclusive end day. The exact range is in the footnotes.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 2, dropped 5. The pages ran against a real API and worker with the synthetic fixture only. `sh hunt/test.sh` was red for the reason in H2; its other checks, and each part of the red one on its own, passed. Not checked: the real January-August bundles, a real artifact over 1 MiB (its recorded size was raised by hand), browsers other than Chromium, the Playwright suite.
