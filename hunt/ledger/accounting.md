# accounting

## Remaining gaps

## Worth knowing

- `report.py` decides between replay runs with the `replay_status` marker in `runs.manifest_json`; runs from before the marker count as not marked unfinished, and the title says only that.
- `trades/cashflows.py` is called only from tests; no command, page or worker passes accounting events to a replay.
- `trades.exit_at` has two text forms: `...T14:00:00+00:00` (local) and `... 14:00:00+00:00` (Alpaca). Compare it as time, never as text. A partial Alpaca exit sets it on a trade that is still OPEN.
- `docs/research-notes.md` says `DB_PATH` also overrides the replay database; `config.py` uses `BACKTEST_DB_PATH` for that.
- `starting_equity` in `analytics/metrics.py` has no caller since the API leaves out replay runs that are not shown (`dashboard/app.py`). It adds up every replay run, so do not use it for replays.
- Total P&L, ending capital and the curve count closed trades only. The realized part of a partly filled Alpaca exit appears once the rest of the position is closed.
- Old journals: the first version (b58a55e) wrote live trades and backtests to one journal without a source; cc221e1 added the source, 526642c (September 2026) the run ID and the separate replay database. Their code still runs from `git archive <commit>`, after fetching the full history; without a dataset it uses synthetic bars.

## For other areas

- H1 -> web-views: `FillsTable` sorts exits with `localeCompare`. Input: local exits at `2026-03-10T14:00` and `2026-03-10T16:00`, Alpaca exit at `2026-03-10 15:00`. Expected newest first 16, 15, 14; actual 16, 14, 15 (the same comparison run in Node, not the rendered page).
- H2 -> replay: an interrupted `backtest.py` leaves its committed days in the replay database with nothing marking the run unfinished. Input: finish one run of `tests/fixtures/bars.json` (+732.78), interrupt a second. Expected: readers can tell the second is incomplete; actual: `report.py` can only show it (8 trades, +118.41) as the latest run, with a "may be unfinished" note.
- H3 -> web-views: `FiguresBasis` does not say that trades without a recorded source may add up live trades and several replays. Input: run `backtest.py` of b58a55e twice (+1,961.01 each), open the Overview on that journal. Expected: a note like the one for replays without a run; actual: `/api/portfolios` answers source null and `/api/metrics` +3,922.02, and the component has a note only for the assumed capital (API run, component read, page not opened).

## Decisions for the owner

- D4 Every account starts at $100,000 in the metrics, but an Alpaca paper account can hold any balance, and the broker sizes orders from the real one. Input: account equity 25,000, one closed trade of -500. `/api/metrics` returns ending capital 99,500 and drawdown 0.5%; true 24,500 and 2%. The journal does not store the balance. Options: keep and say so (`report.py` now does, the Overview does not); or journal the account's equity when the engine first sees it and use that as the start. Recommendation: the second, as one flow-pnl change (broker, journal, metrics, API, Overview); existing accounts stay "not recorded".

## Settled

- D1 (owner's answer) a date window starts from the P&L closed before it, a82e0c5.
- D2 (owner's answer) the drawdown definition is reworded, 5a837cb.
- D3 (owner's answer) the live Overview shows one account at a time, a82e0c5 and 5a837cb.
- S1 Same-day exits from Alpaca and the local simulator were put in the wrong order, so Overview could show a wrong equity curve and max drawdown. 9f89814, `tests/test_metrics.py::test_same_day_exits_order_by_time_across_timestamp_formats`.
- S2 A partly closed Alpaca position disappeared from the open count when a date filter excluded the day of its partial exit. 9f89814, `tests/test_metrics.py::test_date_window_keeps_open_position_with_partial_exit`.
- S4 `report.py` showed a replay that was interrupted (118.41) instead of the finished one before it (732.78), settles replay/H1. It now shows the newest run with trades that is not marked unfinished, and names a newer run that it leaves out. `tests/test_hunt_accounting__report.py::test_interrupted_replay_does_not_replace_the_last_finished_one`, `test_newer_replay_without_trades_is_not_hidden`, `test_only_replay_without_trades_is_mentioned`, `test_only_an_interrupted_replay_is_shown_as_unfinished`. Sibling of S3: the newest rows are not the newest result.
- S5 `report.py` printed the P&L of a replay on synthetic bars without saying so, the same mistake as replay/S3; it now names the feed. `test_replay_of_synthetic_bars_names_its_feed`.
- S6 `report.py` printed "Ending capital" and drawdown % of an Alpaca account as if it had started with $100,000; it now says that this is assumed. The figures wait for D4. `test_assumed_capital_is_named_unless_simulated`.
- S7 `report.py` waited 30 seconds and ended with "database is locked" while a long replay was writing, because it always asked for the write lock to migrate. It now migrates only a journal that needs it. `test_report_works_while_a_replay_is_writing`.
- S9 `report.py` called replays from before runs were recorded "latest run not marked unfinished: unknown" and added them up: two August backtests of +2,151.90 showed as one run of +4,303.80. They cannot be told apart, so the title now says that the figures may add up several replays, as the Overview does. 4f34027, `tests/test_hunt_accounting__report.py::test_replays_without_a_recorded_run_are_not_called_the_latest_run`.
- S10 Sibling of S9 for trades without a source: two July backtests of +1,961.01 showed as one portfolio of +3,922.02 without a word. ef18fe9, `test_trades_without_a_source_are_not_presented_as_one_portfolio`.
- S3 `report.py` added live, replay and different accounts into one P&L, counted repeated replay runs again, and said "No closed trades yet" after a replay because it never read the replay database. 752a823, `tests/test_hunt_accounting__report.py`.
- S8 `report.py` could show a replay without its last session as finished (118.41 instead of 732.78) when the replay ended while the report was reading: it read the trades first and the unfinished markers second. Rare: the final commit must fall into the read, 0.2 seconds with 20,000 trades. It now reads the markers first, as the API does. a740625, `tests/test_hunt_accounting__report.py::test_replay_that_finishes_during_the_report_is_not_shown_half`.

## Parked

## Rejected

- R1 `cashflows.py`: a cancelled action, or a continuation window, with a qualified holding raises "rounded allocation cannot be reconciled"; reproduced, but no shipped feature reaches it. Fix before anything calls the module.
- R2 `cashflows.py`: `calculate_borrow` with zero quantity drops an opening borrow payable (15 becomes 0); reproduced, not reachable, same condition as R1.
- R4 `cashflows.py` is still reached only from tests, so R1 and R2 stand.
- R5 Max drawdown takes trades that close at the same moment in ticker order, so it could count a fall that a gain of the same moment cancels. The definition takes closed trades one by one; on the fixture, overnight and flatten, any order and netting per moment gave the same 314.29 and 347.53.
- R6 A single trade can show 10R to 20R, up or down (earnings-like gaps of 9%): the exit really filled at the gap open, so the average is right.
- R7 The console win/loss count leaves out BREAKEVEN trades (146 closed, 42W / 96L): seen only with prices that barely move, and every figure shown is right.
- R8 `cashflows.py` is still reached only from tests in r3, so R1 and R2 stand.
- R3 Console report prints profit factor "inf" when every closed trade is BREAKEVEN: not a realistic history.
- R9 The opposite order of S8, a replay that starts and commits a day with a trade between the two reads, would show that day as a run with an unknown feed. Forced in a test only: the first trade came about 1 second after the start, and the gap is 0.3 to 8 milliseconds.
- R10 `report.py` beside a replay of many symbols: a session that outgrows SQLite's cache locks readers out until its commit. With 8 symbols no wait, with 40 up to 8.6 seconds, with 100 "database is locked" after 30 (three replays at once on 4 cores). The watchlist has 8, and a second start works. If large datasets become usual, `PRAGMA cache_spill=OFF` in `replay_connection` (journal) may help; not tried.
- R11 `cashflows.py` is still reached only from tests in r4, so R1 and R2 stand.
- R12 `cashflows.py` is still reached only from tests in r5, so R1 and R2 stand.
- R13 Trades from before September 2026 have no exit time, so the curve and the date filter use the time they were journaled, and an old replay is ordered ticker by ticker. The journal holds nothing better.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 2, dropped 3. Not checked: a real journal, a live Alpaca fill, browser tests.
- r2 2026-12-25: fixed 4, parked 0, handed over 0, dropped 2. One owner decision. Lens: siblings of S1 to S3 and of replay/S3. Checked and fine: time order, date windows, starting equity, partial exits, portfolio scopes in `analytics/metrics.py`. Not checked: a real journal, a real Alpaca account, the browser pages.
- r3 2026-12-26: fixed 0, parked 0, handed over 0, dropped 2. Lens: 20 varied inputs each for (a) replays of generated bars: calm, volatile, crash, gaps, 3 to 12,000 dollars, clock changes, half days, year end, missing bars, costs, both session policies; (b) Alpaca journals written by the real broker code with a fake client and partial fills; (c) mixed journals read through `/api/metrics` with date windows and `report.py`. P&L, costs, drawdown, ending capital, counts, and bars held for (a), equal a separate calculation. Also fine: the report beside a running replay, and a journal in an invented old schema. No independent review, because no code or test changed. Not checked: a real journal, real market data, a real Alpaca account, the browser pages, `cashflows.py` on new inputs.
- r4 2026-12-26: fixed 1, parked 0, handed over 0, dropped 3. Lens: failures. Checked and fine: 15 replays killed, interrupted or stopped by a file size limit (as a full disk) after a finished one, the report kept 732.78 each time; about 1,500 random fake Alpaca accounts with partial fills, cancels, retries, lost answers and restarts, P&L and counts equal to the account's cash in every one that ended flat, and with the fake client corrected the 13 of 731 that did not end flat were left with an order Alpaca does not know (flow-order/D5); `/api/metrics` and the report beside two writers; an empty replay file. Not checked: a real journal, a real Alpaca account, a disk that is really full, the browser pages, `cashflows.py` on new inputs.
- r5 2026-12-26: fixed 2, parked 0, handed over 1, dropped 2. Lens: untested. Journals written by the real code of b58a55e, cc221e1, 526642c, bca0fbd, 82c1515 and f883b49; replays of the last four report the figures that their own code printed. Of 17 deliberate errors put into `analytics/metrics.py`, the tests now miss 3 (entry equal to stop, equity below zero, an order that the API sorts again); new tests in c5fa817 for old and breakeven trades, no loss yet, the dates of the curve, and one database for live and replays. An independent review broke neither fix and found one duplicate test; removed. Not checked: a real journal, journals written by the old live engine, a real Alpaca account, the browser pages, `cashflows.py` on new inputs.
