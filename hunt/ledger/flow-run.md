# flow-run

## Remaining gaps

## Worth knowing

- The API computes a run's settings from the values it loaded at startup, but the source digest from the files on disk. After an edit of `config.py`, runs queued by a dashboard that was not restarted fail with `validation_failed`. After an edit of `.env` they replay with the old settings, as the run page shows. After an edit of any other Python file they use the new code, because each replay is a new process.
- `docs/engine-demo/README.md` does not yet say that the replay gets `SESSION_POLICY`, `BAR_LATENESS_SECONDS` and `ACCOUNT_NAMESPACE` from the queued run instead of the worker. The hunt may not edit `docs/`.
- A form control that React owns can differ from its state on the first render: Chromium restores forms on Back before React starts, and a user can be faster than the scripts. `RunForm.tsx` takes over what the lists show.
- The Network address that `next start` prints is not a secure context, so browser APIs such as `crypto.randomUUID` are missing there. A Chromium test at a localhost address cannot show that.
- `README.md` starts the worker with `DB_PATH=fixture.db`, and the `start-live.sh` paragraph refers to that same command. With the default journal, `DB_PATH` has to be left out. No area owns `README.md`; S5 only makes the mistake visible.

## For other areas

- H1 -> web-views: open `/?source=all` on a journal with one fixture replay, set "Closed from" to 2026-06-11, press Apply (0 trades), go Back in the browser. Expected: the date field is empty, as the page shows all 28 trades; actual: it still says 2026-06-11 above "Showing 28 trades". Seen in Chromium. `autoComplete="off"` on the form in `DateRangeFilter.tsx` stops the browser from restoring it.
- H2 -> web-shell: run `pnpm dev`, open `/run` at the Network address that it prints, click "Queue historical replay". Expected: the message that runs need a localhost address, as with `pnpm start`; actual: the page reloads as `/run?` without a message, because Next answers 403 for its development scripts, so no page becomes interactive. Seen in Chromium by the reviewer. Setting `allowedDevOrigins` in `web/next.config.ts` would allow the address; starting `pnpm dev` with `--hostname localhost` would stop offering it.

## Decisions for the owner

- D1 A finished run labels gross P&L "net of recorded costs", because the page repeats the basis text that Python saved for all metrics; saved results do the same. The contract asks for the exact saved text. Options: keep; or give `gross_pnl` and `recorded_costs` a basis of their own in `demo/worker.py` and `docs/engine-demo/validate.py`. Recommendation: give them their own.

## Settled

- S1 When the worker's terminal had another `SESSION_POLICY`, lateness or account name than the dashboard, every run failed with "The run request no longer passes validation". The replay now uses the settings recorded with the run. ba28833, `test_replay_uses_the_settings_recorded_with_the_run_not_those_of_the_worker`.
- S2 With an outdated dashboard the same message blamed the request, and trying again never helped. It now says to restart the dashboard and the worker. ba28833, `test_run_queued_by_an_outdated_dashboard_says_how_to_recover`.
- S3 `/run` showed "Adverse modeled costs" but queued the base scenario after Back restored the page, or when the list was changed before the page became interactive. Seen in Chromium. 9531ad5, `submits the choices on screen when %s changed before the page became interactive`.
- S4 On the Network address, "Queue historical replay" stayed on "Submitting…" for good, without a message: the form called `crypto.randomUUID`, which is missing there. The message that web-runs added in ab4d23a was never reached. Seen in Chromium with `pnpm start`, before and after; for `pnpm dev` see H2. c2c067b, `explains the localhost rule on a plain network address, where browsers have no randomUUID`.
- S5 A worker started with another `DB_PATH` than the dashboard waited in silence on an empty queue, while the run page waited for a worker. The worker and the dashboard now print their job database when they start, and the page of a queued run says to compare them. 98d6338, corrected after the review; `test_worker_names_the_queue_it_reads`, `test_waitress_serves_configured_loopback_port`.
- S6 Deleting `demo-jobs.db`, the only way to clear the run history, while the dashboard and the worker ran: the worker ended with "no such table: demo_jobs", and every run page and submission failed until the dashboard was restarted. Both now go on with an empty queue; a replay that was running is dropped. Sibling of run-queue/S3. Seen in Chromium after the fix. e54a58d, `test_deleted_job_database_starts_an_empty_queue_for_the_running_worker`, `test_job_database_deleted_during_a_replay_ends_only_that_replay`.
- S7 A user who opened another page while the form said "Submitting…" was moved to the run page when the answer came, and would lose anything typed there. Checking the large dataset takes about 4 seconds. Seen in Chromium, before and after. 444fbc1, `leaves the user on the page they opened while the run was still being submitted`.

## Parked

## Rejected

- After a dataset change the message in S2 also says to restart, which does not help; the next submission is refused with the real reason.
- Submitting while the worker deletes an attempt folder could make the search for source files fail: 13,781 searches at about 45 deletions per second gave no error.
- A cancel takes up to 5 seconds to show as cancelled: that is the heartbeat interval, and the page says what it waits for.
- `--timeout 0` or `nan`, and a job database in a missing folder, end the worker with a traceback. The last line names the problem, and no run is touched.
- When the dashboard and the worker recreate a deleted job database in the same instant, one can fail with "database is locked", as at a first start (run-queue, Rejected): 47 of 600 opens that were forced to coincide. In use they look every 2 and 3 seconds, and starts 0.5 ms apart never failed in 400 deletions. Deleting the file in the half millisecond in which an idle worker has it open can also end that worker, with "disk I/O error". The reviewer reproduced both with the real `main()` and forced timing. Catching `sqlite3.OperationalError` around the idle poll would cover both.
- An open run page keeps "Something went wrong" after the dashboard was restarted, until "Try again": seen again, already rejected by web-runs.
- A full disk or Ctrl-C while `backtest.py` writes its output leaves a partial folder, and the same command is then refused. The message says to choose another folder. Run with a simulated full disk.
- A cancel that is pending when the replay itself fails ends as failed, not cancelled. The run is over either way, and the contract says the same for a timeout.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 1, dropped 3. One owner decision. The whole flow ran in Chromium against the real API, worker and web server with the synthetic fixture. Not checked: the real Alpaca dataset (not in the repository), a full-length replay, Firefox and Safari, macOS, a computer that sleeps during a run.
- r2 2026-12-26: fixed 2, parked 0, handed over 1, dropped 1. D1 has no answer yet. Lens: rarely used settings. Checked and fine: a dashboard with `flatten`, zero lateness and an account name with spaces and accents while the worker had defaults; adverse costs; the holdout window on 8 invented symbols and 7 trading days; a relative job database, another owner, `--root` through a symlink, a short `--timeout`, `--once`; 31 runs over two history pages; Back and queue again; cancel; `backtest.py` with 50 bars, with `flatten` and with a share fee. An independent review found that the first hint of S5 was wrong with `DEMO_JOB_DB_PATH`; corrected. Not checked: the real Alpaca dataset, a full-length replay, Firefox and Safari, macOS, a sleeping computer.
- r3 2026-12-26: fixed 2, parked 0, handed over 0, dropped 4. D1 has no answer yet. No open work was waiting: web-views and web-shell settled H1 and H2. Lens: interruptions. Checked and fine: 14 fixture runs through the real API and worker under random SIGKILL, SIGINT, SIGTERM, SIGHUP, cancels and API restarts, with the lease shortened to 3 seconds: every run ended in a valid state, every repeated submission found its run, all results of one cost scenario were equal, every artifact was complete, and only killed workers left attempt folders (documented). In Chromium: API killed during a submission and retried (one run), page left during a submission, Back and queue again, API killed during a cancel and restarted. An independent review found that the test of S7 would have passed with a form that ignores every answer in development mode; corrected. Not checked: the real Alpaca dataset, a full-length replay, Firefox and Safari, macOS, a sleeping computer, a power loss.
