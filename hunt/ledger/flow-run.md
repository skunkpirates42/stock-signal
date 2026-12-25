# flow-run

## Remaining gaps

## Worth knowing

- The API computes a run's settings from the values it loaded at startup, but the source digest from the files on disk. After an edit of `config.py`, runs queued by a dashboard that was not restarted fail with `validation_failed`. After an edit of `.env` they replay with the old settings, as the run page shows. After an edit of any other Python file they use the new code, because each replay is a new process.
- `docs/engine-demo/README.md` does not yet say that the replay gets `SESSION_POLICY`, `BAR_LATENESS_SECONDS` and `ACCOUNT_NAMESPACE` from the queued run instead of the worker. The hunt may not edit `docs/`.
- A form control that React owns can differ from its state on the first render: Chromium restores forms on Back before React starts, and a user can be faster than the scripts. `RunForm.tsx` takes over what the lists show.

## For other areas

- H1 -> web-views: open `/?source=all` on a journal with one fixture replay, set "Closed from" to 2026-06-11, press Apply (0 trades), go Back in the browser. Expected: the date field is empty, as the page shows all 28 trades; actual: it still says 2026-06-11 above "Showing 28 trades". Seen in Chromium. `autoComplete="off"` on the form in `DateRangeFilter.tsx` stops the browser from restoring it.

## Decisions for the owner

- D1 A finished run labels gross P&L "net of recorded costs", because the page repeats the basis text that Python saved for all metrics; saved results do the same. The contract asks for the exact saved text. Options: keep; or give `gross_pnl` and `recorded_costs` a basis of their own in `demo/worker.py` and `docs/engine-demo/validate.py`. Recommendation: give them their own.

## Settled

- S1 When the worker's terminal had another `SESSION_POLICY`, lateness or account name than the dashboard, every run failed with "The run request no longer passes validation". The replay now uses the settings recorded with the run. ba28833, `test_replay_uses_the_settings_recorded_with_the_run_not_those_of_the_worker`.
- S2 With an outdated dashboard the same message blamed the request, and trying again never helped. It now says to restart the dashboard and the worker. ba28833, `test_run_queued_by_an_outdated_dashboard_says_how_to_recover`.
- S3 `/run` showed "Adverse modeled costs" but queued the base scenario after Back restored the page, or when the list was changed before the page became interactive. Seen in Chromium. 9531ad5, `submits the choices on screen when %s changed before the page became interactive`.

## Parked

## Rejected

- After a dataset change the message in S2 also says to restart, which does not help; the next submission is refused with the real reason.
- Submitting while the worker deletes an attempt folder could make the search for source files fail: 13,781 searches at about 45 deletions per second gave no error.
- A cancel takes up to 5 seconds to show as cancelled: that is the heartbeat interval, and the page says what it waits for.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 1, dropped 3. One owner decision. The whole flow ran in Chromium against the real API, worker and web server with the synthetic fixture. Not checked: the real Alpaca dataset (not in the repository), a full-length replay, Firefox and Safari, macOS, a computer that sleeps during a run.
