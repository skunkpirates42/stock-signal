# accounting

## Remaining gaps

## Worth knowing

- `trades/cashflows.py` is called only from tests; no command, page or worker passes accounting events to a replay.
- `trades.exit_at` has two text forms: `...T14:00:00+00:00` (local) and `... 14:00:00+00:00` (Alpaca). Compare it as time, never as text. A partial Alpaca exit sets it on a trade that is still OPEN.
- `docs/research-notes.md` says `DB_PATH` also overrides the replay database; `config.py` uses `BACKTEST_DB_PATH` for that.

## For other areas

- H1 -> web-views: `FillsTable` sorts exits with `localeCompare`. Input: local exits at `2026-03-10T14:00` and `2026-03-10T16:00`, Alpaca exit at `2026-03-10 15:00`. Expected newest first 16, 15, 14; actual 16, 14, 15 (the same comparison run in Node, not the rendered page).
- H2 -> replay: an interrupted `backtest.py` leaves its committed days in the replay database with nothing marking the run unfinished. Input: finish one run of `tests/fixtures/bars.json` (+732.78), interrupt a second. Expected: readers can tell the second is incomplete; actual: `report.py` can only show it (8 trades, +118.41) as the latest run, with a "may be unfinished" note.

## Decisions for the owner

- D1 With a "Closed from" date, should equity start at $100,000 or at $100,000 plus the P&L closed before that date? Today it is always $100,000, so the curve and the drawdown percentage ignore earlier results. Recommendation: include the earlier P&L; needs a change in `dashboard/app.py` too (flow-pnl). ANSWER: start equity at $100,000 plus the P&L closed before the date.
- D2 The drawdown tile shows the largest dollar fall and the largest percentage fall, which can be two different falls, while its definition says the percentage is measured from that same high point. Options: change the wording, or the number. Recommendation: keep the numbers, change the wording in `web/src/lib/metricDefinitions.ts`. ANSWER: keep the numbers, change the wording in web/src/lib/metricDefinitions.ts.
- D3 Overview adds local and Alpaca accounts into one curve on one $100,000 base; `report.py` now separates them. Options: keep, or separate by account. Recommendation: separate, or let the user pick the account. ANSWER: separate by account, or let the user pick the account.

## Settled

- S1 Same-day exits from Alpaca and the local simulator were put in the wrong order, so Overview could show a wrong equity curve and max drawdown. 9f89814, `tests/test_metrics.py::test_same_day_exits_order_by_time_across_timestamp_formats`.
- S2 A partly closed Alpaca position disappeared from the open count when a date filter excluded the day of its partial exit. 9f89814, `tests/test_metrics.py::test_date_window_keeps_open_position_with_partial_exit`.
- S3 `report.py` added live, replay and different accounts into one P&L, counted repeated replay runs again, and said "No closed trades yet" after a replay because it never read the replay database. 752a823, `tests/test_hunt_accounting__report.py`.

## Parked

## Rejected

- R1 `cashflows.py`: a cancelled action, or a continuation window, with a qualified holding raises "rounded allocation cannot be reconciled"; reproduced, but no shipped feature reaches it. Fix before anything calls the module.
- R2 `cashflows.py`: `calculate_borrow` with zero quantity drops an opening borrow payable (15 becomes 0); reproduced, not reachable, same condition as R1.
- R3 Console report prints profit factor "inf" when every closed trade is BREAKEVEN: not a realistic history.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 2, dropped 3. Not checked: a real journal, a live Alpaca fill, browser tests.
