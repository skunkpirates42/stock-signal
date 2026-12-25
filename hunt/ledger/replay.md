# replay

## Remaining gaps

## Worth knowing

- `runs.manifest_json` carries `"replay_status": "unfinished"` from the start of a replay until its last commit; a finished run's row equals the exported `manifest.json` (`analytics/research_review.py` matches on that). Runs from before r1 never have the marker, so for them its absence proves nothing.
- A replay commits once per day of bars on purpose: one transaction for the whole run would hold the write lock for minutes on long datasets.
- Replay has no clock. Anything live does only in `LiveTrader.tick` must be called by `run_portfolio`; today that is the session flatten.
- `docs/research-notes.md` and `docs/correctness-implementation.md` say exits precede entry allocation and fills use the next close. The code, its tests and the manifest say open entries first, at the next bar's open.
- The accounting events and `replay_historical_corrections` in `backtest.py` are reached only from tests.
- 22c234c holds four separate fixes under one title, because a lint stop skipped the commits between; S2 to S5 list them.

## For other areas

- H1 -> accounting: accounting/H2 is fixed on this side. Input: finish one replay of `tests/fixtures/bars.json`, interrupt a second in the same database, run `report.py`. Expected: the latest finished run, or the unfinished one labelled as such; actual: still the partial run with "may be unfinished", because `report.py` does not read the new marker.
- H2 -> api: run `backtest.py` on `tests/fixtures/bars.json` twice with one `--db`, then `GET /api/metrics?source=backtest`. Expected: 28 closed trades, +732.78, as after one run; actual: 56 trades, +1465.56, drawdown 628.58 instead of 314.29, because replay runs are added together. Unfinished runs are added too.

## Decisions for the owner

- D1 `--dataset` timestamps without an offset are read as UTC. A file in New York time (09:30 to 15:55) loses 48 of 78 bars silently and replays the rest at the wrong hour. Options: keep; or refuse timestamps without an offset, which also refuses UTC files written that way. Recommendation: refuse; everything this project writes has an offset.

## Settled

- S1 With `SESSION_POLICY=flatten`, a symbol without its 15:50 bar kept its position overnight and through the next day in a replay, while live exits it at the first chance; replay P&L differed from live and from the documented policy. 8b14e14, `tests/test_correctness.py::test_replay_flatten_with_missing_closing_bars_matches_live`.
- S2 A second `backtest.py` run with the same output, the default included, replayed everything, added its trades to the database and then ended in a traceback without showing results; an output folder holding only the user's own `bars.json` was overwritten. 22c234c, `tests/test_hunt_replay__command.py::test_occupied_output_is_refused_before_the_replay`.
- S3 A `--dataset` with one-minute or 15-minute bars, only premarket bars, or epoch timestamps from `DataFrame.to_json` ended normally with "No closed trades yet"; without API keys, results from synthetic bars were printed without saying so. 22c234c, `test_dataset_without_five_minute_session_bars_is_refused`, `test_command_accepts_gaps_and_names_the_feed`.
- S4 A replay started from another folder saved revision "unknown" or the commit of another repository, and staged edits counted as a clean tree. 22c234c, `test_manifest_revision_belongs_to_this_code_from_any_directory`.
- S5 An interrupted replay left partial trades with nothing marking them (accounting/H2). 22c234c, `test_interrupted_replay_stays_marked_unfinished`.

## Parked

## Rejected

- Data that ends before the 15:55 close-time mark leaves an open position without the pending `session_close` note that live would store: the trade is open and censored either way, no result changes.

## Rounds

- r1 2026-12-25: fixed 5, parked 0, handed over 2, dropped 1. One owner decision. Not checked: a dataset fetched from Alpaca, a run of several months, the browser pages.
