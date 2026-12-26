# run-queue

## Remaining gaps

## Worth knowing

- A replay of the full development window takes long: invented bars for 8 symbols ran at about 7.4 seconds per trading day on the hunt machine, so roughly 10 of the 15 minutes that `--timeout` allows (measured to day 30, then extrapolated). `run_portfolio(indicator_cache={})` in `demo/replay_child.py` would skip the repeated SPY and QQQ indicators; it was not needed and not tried.
- `docs/engine-demo/README.md` does not yet say that stopping the worker (Ctrl-C, SIGTERM, closed terminal) returns its run to the queue without using up an attempt, or that a cancel after the lease lapsed settles the run at once. The hunt may not edit `docs/`.
- When an attempt breaks inside the worker (full disk, job store error), it counts like a lost worker: one retry, then `execution_failed`, or `cancelled` if a cancel was pending. The worker goes on; the traceback is in `.live-logs/demo-worker.log`. If the job store cannot record even that, the worker still ends and the next worker recovers the run. If it cannot even prepare an attempt, it ends and leaves every run queued.
- On an almost full disk a run whose result was already written, but could not be recorded, can leave one unreferenced folder in `demo-worker/results`. `docs/engine-demo/README.md` lists such folders as a known limit.
- web-runs records H1 and H2 as fixed (cc5b611, 092533e).
- After such a stop `attempt` counts back, so the next attempt overwrites `attempt-N.log`.

## For other areas

- H1 -> web-runs: kill the worker (SIGKILL, power loss) during a replay and open `/runs/{id}`. Expected: the page says that the worker stopped reporting, since `heartbeat_at` is older than the 30-second lease; actual: "Running" with the old timestamp for as long as no worker starts. Read in `JobDetail.tsx`, not seen in a browser.
- H2 -> web-runs: open the trades artifact of a long replay from `/runs/{id}`. 520 trades made a 473 KB file, so a window with over about 1,150 trades passes the 1 MiB limit and the API answers 413 `content_too_large`. Expected: the page says that the file is too large before the click, it has `byte_size`; actual: a plain link. Same as saved-results/H2; the limit itself is saved-results/D2.
- H3 -> replay: unpack this project without its own `.git` inside a folder that belongs to another git repository, then call `backtest.manifest_for`. Expected: revision unknown; actual: the commit of the outer repository, with the digest of an empty diff, as for a clean checkout. `git rev-parse --show-toplevel` would tell the two apart. Found and reproduced by the reviewer of run-queue r3. `demo/replay_catalog.py` follows as soon as the revision is `unknown`.

## Decisions for the owner

- D1 When the computer sleeps for over 30 seconds during a replay, the lease lapses although the worker is alive. The worker drops the attempt and starts over; after a second sleep the run fails with "The worker stopped reporting". The documented contract, with a test, wants a late heartbeat refused. Options: keep; or let a heartbeat renew a lapsed lease while its token still matches, as `complete` already does, because a matching token proves that no recovery ran. Recommendation: renew, since a full replay takes minutes and only one worker is meant to run. Read in the code, not tried with a real sleep.
- D2 The replay process gets no `HOME` (documented: its environment is built from scratch), so its `git` ignores `~/.gitconfig`. Two runs in a clone with an edited README showed the effect. With `safe.directory` in that file (a checkout owned by another user, such as a mounted drive or WSL), the run page names the commit, but the published `manifest.json` says revision `unknown` with the digest of an empty diff. With `diff.noprefix=true`, page and manifest show different digests for the same edits. Options: keep; or pass `GIT_CONFIG_GLOBAL` with the path of the user's git settings, and add it to the documented list. Recommendation: pass it; it is a path, not a credential. The results themselves are not affected.

## Settled

- S1 Cancelling a run whose worker had died stayed at "The worker is stopping the current attempt" until some worker was started. It is cancelled at once now. c123917, `test_cancel_settles_a_run_whose_worker_is_gone`.
- S2 Stopping the worker with Ctrl-C or SIGTERM left its run shown as running, and a second stop failed it with `worker_lost`; closing the terminal also left the replay process running with no time limit. The run goes back to the queue now, or ends as cancelled if a cancel was pending. cb498d1, `test_stopping_the_worker_returns_its_run_to_the_queue`, `test_stopping_the_worker_settles_a_pending_cancel`, `test_second_ctrl_c_does_not_interrupt_the_cleanup`, `test_worker_started_with_nohup_survives_the_closed_terminal`.
- S3 A full disk during a replay, with the job database on the same disk as by default, or a `demo-worker/attempts` or `demo-worker/logs` folder that the user had cleared, ended the worker with a traceback. The run stayed on "Running", or later runs waited for a worker that was gone. Sibling of S1 and S2: they assumed that a worker ends only when it is killed or stopped. ca89e8e, reworked after the review in 0761f89; `test_full_disk_retries_the_run_once_and_keeps_the_worker`, `test_result_that_could_not_be_recorded_is_replayed`, `test_worker_that_cannot_prepare_an_attempt_leaves_the_queue_alone`, `test_worker_survives_a_deleted_working_folder`.
- S4 (market-data/H4) Ctrl-C, SIGTERM or a closed terminal in the instant in which the worker started a replay left that replay running with no time limit, beside the requeued run. A stop is now held from the claim until the worker watches the process, and again while an attempt is wrapped up, so a finished replay is recorded before the worker exits. Commit "wip: run 20 varied realistic inputs through the real worker"; `test_stop_that_arrives_while_the_replay_starts_leaves_no_replay_behind`, `test_stop_during_a_replay_that_cannot_start_still_ends_the_worker`, `test_stop_right_after_the_claim_returns_the_run_without_starting_it`, `test_stop_while_an_attempt_is_wrapped_up_settles_its_run_first`.
- S5 (saved-results/H4) A run queued where git cannot be read showed the digest of an empty diff as "Working diff SHA-256", as a clean tree does. It is not recorded now, like the revision. Runs queued before keep the old value. Commit "Do not show an unread git state as a clean tree on a queued run"; `test_code_that_git_could_not_read_is_not_shown_as_a_clean_tree`.

## Parked

- D2 holds a reproduced report that needs a decision about the documented environment of the replay process.

## Rejected

- Gross P&L minus costs can differ from net P&L by a few cents on a result (4 cents over 40 trades): each trade is rounded to cents before the sums.
- Two processes that open a brand-new job database in the same instant can fail with "database is locked", because SQLite does not wait while it switches to WAL (59 of 300 opens in a loop). It needs two first starts within milliseconds; the README starts them by hand in two terminals, and later starts are not affected.
- A run queued before a code or `.env` change fails with `validation_failed`. Documented fail-closed behavior.
- Leftover attempt and `.staging-*` folders after a SIGKILL, and a second worker on one database: both documented limits.
- Artifact links of old runs answer 404 after the project folder is moved, because the results folder is stored as an absolute path. Moving the folder breaks `.venv` too, and the figures stay on the page.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 2, dropped 3. One owner decision. Checked and fine: submit, repeat and conflict, random lifecycle sequences against the status contract, results without trades, both cost profiles, the flatten policy, an 18 MB invented dataset through the request builder. Not checked: the real Alpaca dataset (not in the repository), a full-length replay to its end, macOS, the pages in a browser.
- r2 2026-12-25: fixed 1, parked 0, handed over 0, dropped 1. D1 has no answer yet, so late heartbeats are still refused. Full disks were reproduced with small tmpfs mounts. Speed was measured again on 5 invented days with 8 symbols: about 4 seconds per day, 3.2 with an indicator cache. Not checked: the real Alpaca dataset, a full-length replay, macOS, a real sleep, the pages in a browser.
- r3 2026-12-26: fixed 2, parked 1, handed over 1, dropped 1. Both fixes came from other areas; the lens found no new bug. 24 invented datasets went through queue, worker, replay process and API: both cost profiles, flatten, other accounts and lateness, a half day, the March clock change, thin, halted, delisted, very cheap and very expensive symbols, whole-number prices, extended hours, `Z` times, no SPY or QQQ, 8 symbols, windows that start mid-session. Every artifact, metric and time bound held, and the trades equalled a direct `run_portfolio`. The worker was stopped at 40 moments from 0.1 to 4.8 seconds after its start, again after the last change, 6 of them with a cancel pending: no process, attempt folder or stray result stayed behind. Not checked: the real Alpaca dataset, a full-length replay, macOS, a real sleep, the pages in a browser.
