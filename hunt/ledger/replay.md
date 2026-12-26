# replay

## Remaining gaps

## Worth knowing

- `runs.manifest_json` carries `"replay_status": "unfinished"` from the start of a replay until its last commit; a finished run's row equals the exported `manifest.json` (`analytics/research_review.py` matches on that). Runs from before r1 never have the marker, so for them its absence proves nothing.
- A replay commits once per day of bars on purpose: one transaction for the whole run would hold the write lock for minutes on long datasets.
- Replay has no clock. Anything live does only in `LiveTrader.tick` must be called by `run_portfolio`; today that is the session flatten.
- `docs/research-notes.md` and `docs/correctness-implementation.md` say exits precede entry allocation and fills use the next close. The code, its tests and the manifest say open entries first, at the next bar's open.
- The accounting events and `replay_historical_corrections` in `backtest.py` are reached only from tests.
- 22c234c holds four separate fixes under one title, because a lint stop skipped the commits between; S2 to S5 list them.
- An independent simulator written from the documented rules reproduced every trade, signal direction, regime and closing balance of 22 invented datasets in r3, two of them three months long. Replaying an exported `bars.json` gives the same trades and dataset hash, and cutting off later bars changes no earlier trade.
- `check_replayable` runs only for `--dataset`; bars from `get_bars` are trusted to be five-minute bars.

## For other areas

- H2 -> api: run `backtest.py` on `tests/fixtures/bars.json` twice with one `--db`, then `GET /api/metrics?source=backtest`. Expected: 28 closed trades, +732.78, as after one run; actual: 56 trades, +1465.56, drawdown 628.58 instead of 314.29, because replay runs are added together. Unfinished runs are added too.
- H3 -> research: run `research.py --allow-synthetic --allow-zero-costs` with `tests/fixtures/windows.json` on `tests/fixtures/bars.json` thinned to every third bar (15-minute bars). Expected: refused, as `backtest.py` does with "Dataset does not hold five-minute bars"; actual: exit 0 and a `comparison.md` with 0 trades and 0.00 in every row. `backtest.check_replayable(bars)` can be called on the raw frames before the output is created. Same assumption as S3.

## Decisions for the owner

- D1 `--dataset` timestamps without an offset are read as UTC. A file in New York time (09:30 to 15:55) loses 48 of 78 bars silently and replays the rest at the wrong hour. Options: keep; or refuse timestamps without an offset, which also refuses UTC files written that way. Recommendation: refuse; everything this project writes has an offset.

## Settled

- S1 With `SESSION_POLICY=flatten`, a symbol without its 15:50 bar kept its position overnight and through the next day in a replay, while live exits it at the first chance; replay P&L differed from live and from the documented policy. 8b14e14, `tests/test_correctness.py::test_replay_flatten_with_missing_closing_bars_matches_live`.
- S2 A second `backtest.py` run with the same output, the default included, replayed everything, added its trades to the database and then ended in a traceback without showing results; an output folder holding only the user's own `bars.json` was overwritten. 22c234c, `tests/test_hunt_replay__command.py::test_occupied_output_is_refused_before_the_replay`.
- S3 A `--dataset` with one-minute or 15-minute bars, only premarket bars, or epoch timestamps from `DataFrame.to_json` ended normally with "No closed trades yet"; without API keys, results from synthetic bars were printed without saying so. 22c234c, `test_dataset_without_five_minute_session_bars_is_refused`, `test_command_accepts_gaps_and_names_the_feed`.
- S4 A replay started from another folder saved revision "unknown" or the commit of another repository, and staged edits counted as a clean tree. 22c234c, `test_manifest_revision_belongs_to_this_code_from_any_directory`.
- S5 An interrupted replay left partial trades with nothing marking them (accounting/H2). 22c234c, `test_interrupted_replay_stays_marked_unfinished`.
- S6 `backtest.py --output` below a file, or in a place without write access, ran the whole replay and then ended in a traceback without showing results. Sibling of S2: the check covered only occupied outputs. 2cd9eb8, `test_output_that_cannot_be_created_is_refused_before_the_replay`; the case of an existing read-only folder has no test, because root can always write.
- S7 Symbols that could never trade (under 51 bars, or never a next bar within ten minutes) were passed over in silence, and a dataset of only such symbols ended with a plain "No closed trades yet". The terminal and `report.txt` now name them. Sibling of S3: they are named, not refused, because thin symbols are valid regime or gate inputs. d0d2a70, corrected after the review; `test_symbols_that_can_never_trade_are_named`, `test_bars_before_the_evaluation_do_not_count_as_a_chance_to_trade`.
- S8 With all cost rates at zero, the default, `report.txt` said "Costs are modeled" and the terminal said nothing about costs. Both now say that P&L is before any cost. Sibling of S3: an assumption behind the numbers was not shown. d0d2a70, `test_result_without_costs_does_not_claim_modeled_costs`.
- S9 Costs, session policy, account name or bar count in the owner's `.env` made five backend tests fail, although nothing was broken. Sibling of S4: the caller's surroundings leaked into the outcome. `tests/conftest.py` now pins them. 528b052, `tests/test_hunt_replay__offline_env.py`.
- S10 A `--dataset` whose numbers are text, as `csv.DictReader` gives them, ended in a traceback (`TypeError`) instead of a replay or a message about the file. 3df4e42, `test_numbers_saved_as_text_replay_like_numbers`.
- S11 A symbol without bars was refused with "Missing OHLCV columns", and a missing or impossible value was refused without saying in which symbol. 7ffe5a0, `test_refused_dataset_names_the_symbol_at_fault`.
- S12 A symbol whose share price exceeds the position size (BRK.A) never traded, and nothing said so. The terminal and `report.txt` now name it. Gap in S7. 50c1651, `test_share_price_above_the_position_size_is_named`.
- replay/H2 was fixed by api (68a6d51) and replay/H3 by research (d5f5b3d).
- replay/H1 was fixed by accounting (accounting/S4).

## Parked

## Rejected

- Data that ends before the 15:55 close-time mark leaves an open position without the pending `session_close` note that live would store: the trade is open and censored either way, no result changes.
- Live and replay decide differently when bars are missing (the assumption behind S1): signals and trades were identical for four random gap patterns on the fixture, two with each session policy, with costs.
- The suite writes to the owner's journals: with `DB_PATH` and `BACKTEST_DB_PATH` set to new files, a full run created neither.
- A dataset across a 10-for-1 split replays as a price crash: already market-data/D2.
- A file that is not a symbol map in JSON (empty, a plain list, a byte-order mark, a missing path) ends in a traceback before anything is written: hand-made, and the last line says why.
- ISO timestamps in two formats in one symbol are refused: the message shows the value and nothing is replayed.
- A `.meta.json` without `feed` ends in a KeyError before the replay: everything this project writes has the field.

## Rounds

- r1 2026-12-25: fixed 5, parked 0, handed over 2, dropped 1. One owner decision. Not checked: a dataset fetched from Alpaca, a run of several months, the browser pages.
- r2 2026-12-25: fixed 4, parked 0, handed over 1, dropped 2. Lens: siblings of S1 to S5. No sibling of S5 found. An independent review found that the first form of S7 named symbols that do trade; corrected. Not checked: a dataset fetched from Alpaca, a run of several months, the browser pages.
- r3 2026-12-26: fixed 3, parked 0, handed over 0, dropped 4. D1 still has no answer. Lens: 20 invented but realistic datasets (early closes, clock changes, gaps, halts, a split, extended hours, no index, costs, flatten, a crash, 22 symbols), two of three months, and 17 file shapes. An independent review found that S10 changed the dataset hash and that S12 missed prices reached after the warmup; both corrected. Not checked: bars really fetched from Alpaca, the browser pages.
