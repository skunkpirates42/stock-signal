# flow-pnl

## Remaining gaps

## Worth knowing

- The Overview shows one account at a time. `/api/portfolios` lists source, backend and account of every group of trades: accounts with a closed trade first, then the latest journaled. The page opens on the first; `?account=<source>:<backend>:<account>` selects one, with `unknown` for a missing value. Only the view with replays offers all accounts combined, and it starts there.
- Replays and the live simulator share backend `local` and the same account name, so only the source tells them apart.
- The Overview counts closed trades only. The profit of a partial Alpaca exit appears there when the trade closes, while `realized_pnl` in `db/logger.py` counts it at once.
- `tests/test_correctness.py` (replay) compares the whole `/api/metrics` answer with a saved snapshot, so a new field there turns it red. What describes an account goes into `/api/portfolios`; its `replay` field names run, feed and what was left out.
- `FiguresBasis.tsx` holds the notes under the P&L: costs, replay run, assumed starting balance.
- `bars_held` of an Alpaca trade comes from the fill times and the session calendar since r3; a trade without an entry time keeps the count of observed bars. The local simulator counts observed bars, including missed ones that REST supplied. A session exit that fills seconds after 15:55 counts the 15:55 bar, so it can show one bar more than the simulator. Trades closed before r3 keep their old, too low number.

## For other areas

- H1 -> web-runs: `ProvenanceBand.tsx` has fixed links and text. Input: `/?account=live:local:local&from=2026-03-01`, click "Include backtest rows". Expected: account and dates stay; actual: `/?source=all`, both are dropped. Also `/?source=all&account=backtest:local:local` shows only replays, but the text says "live and backtest replay combined" (same sentence as web-data/H3).

## Decisions for the owner

- D1 `/?source=all` still starts with all accounts and replays on one $100,000 base, with its warning, because it exists to blend. Options: keep; or remove "All accounts combined", so that every curve belongs to one account. Recommendation: remove it later, once nobody uses the blended view.

## Settled

- accounting/D1: with "Closed from", the curve and the drawdown percentage started at $100,000 again and ignored earlier results. a82e0c5, `test_equity_of_a_date_window_starts_from_the_pnl_closed_before_it`.
- accounting/D2: the drawdown definition said that the percentage belongs to the dollar fall, but the two can be different falls. The numbers stay, the wording changed. 5a837cb, no test, because it is wording.
- accounting/D3: the live Overview added the local simulator and all Alpaca accounts into one curve. a82e0c5, 5a837cb and d1a402a, `test_every_listed_portfolio_leads_to_its_own_figures`, `overviewAccounts.hunt-flow-pnl.test.tsx`.
- The tooltip of the equity chart showed a wrong balance when trades closed at the same moment, as at every session close: each got the equity after the first one. 91b865f, `reads out the equity after each trade when several close at the same moment`.
- With a date filter that matched no trade, the cost card said "No closed trades yet". 5a837cb, `CostAdjustedExpectancy.test.ts`.
- web-runs/H3, second half of H1: "Include backtest rows" and "Show live trades only" on the Overview dropped the closed dates, so the user saw all-time figures. `keeps the closed dates when switching between live trades and all trades`, f043b65.
- api/G4: the Overview showed a replay on synthetic bars, or an interrupted one, like any other result, and did not say that other runs were left out. It now names run and feed, and says what is partial or left out. `test_replay_accounts_name_the_run_behind_their_figures`, `names the replay run and its feed`, `says when a replay is partial, and when other runs are left out`, `keeps several replays apart, and invents no run for trades without one`. f043b65, 5471ce0, 34b8873.
- Found by the review: when two replays ran at once and the older one wrote last, `report.py` said that the other one "has no trades". `test_finished_replay_is_not_called_empty_when_another_wrote_last`. 34b8873.
- Sibling of accounting/S6: for an Alpaca account the Overview showed equity and drawdown % from an assumed $100,000 without saying so. The figures wait for accounting/D4. `says that the balance behind equity and drawdown is assumed, unless it is simulated`. f043b65, 5471ce0.
- Sibling of replay/S8: with the default cost rates of zero, the Overview called P&L "net of recorded costs" although none was recorded, and with rates set it never showed the amount; `report.py` said nothing about costs. Both now do. `shows the recorded costs, and does not present missing ones as deducted`, `test_report_says_what_costs_the_pnl_contains`. f043b65, 5471ce0.
- An Alpaca trade that stayed open while the engine was off counted only the bars the engine saw: entry on June 10, engine stopped after one bar, target filled on June 12, shown as 1 bar held instead of 167, so "Avg bars held" was too low. A trade closed by its stop or target also lacked the bar in which it closed. 2e99c4e, `test_bars_held_include_those_the_engine_was_not_running_for`, `test_legacy_trade_without_entry_time_keeps_its_observed_bars`.
- The parked case of r3, found by the review: a target filled partly and the stop then sold the rest, both while the engine was off, and the first lookup of the target failed at the restart. The trade closed with the time and reason of the target, or the time of the restart, so "Closed from/to" put it on the wrong day; the P&L was right. eab9d4f, `test_partial_target_then_stop_while_off_closes_the_trade_when_the_stop_filled`. Without a failed lookup it was right before: legs are applied in the order Alpaca listed them at the entry, target first in `docs/execution/evidence/issue-97-*.json`. How Alpaca reports `filled_at` of a partly filled, canceled leg is still unknown; the fix covers both. Since then only a completely filled order replaces the recorded time and reason, so a leg still in `pending_cancel` at the restart does no harm either; the reviewer's 252 orders of events (either leg first, times known or not, lookups failing) all come out right.

## Parked


## Rejected

- "Avg bars held" could show 0.00 for trades without a recorded length: every close path records one.
- A restored local position without entry cost could crash its close: the migration sets 0, not NULL.
- A negative "Additional cost per trade" raises the expectancy: a mistyped sign in a hypothetical field, and the field shows it.
- The Live/All switch in the side rail keeps the account, so "All" can still show one live account: the account field and the text say so.
- (r3) A kill or a failed batch could change the figures: the local engine with random faults, restarts and costs (1,211 trades, 295 faults, both session policies) matched a separate calculation of P&L, costs, bars held, first touched level and capital. With REST failing at random, one trade passed a touched level, which is the known unfilled hole in live.md.
- (r3) A kill after any one of 534 journal commits of eight Alpaca trades (target, partial target then stop, flatten, both directions) changed `/api/metrics` only where the exit was saved but never sent: that is flow-order/D5.
- (r4) The served Overview could show other figures than the fills give: 108 pages, see r4 below, had no difference in the figures compared.
- (r4) Many replays in one journal could make the Overview time out after 10 seconds: with 20 replays of 8,000 trades each, the slowest API answer took 4.3 seconds, with one replay 0.3.

## Rounds

- r1 2026-12-25: fixed 5, parked 0, handed over 1, dropped 2. Checked in Chromium with the real API on an invented journal. Not checked: a real Alpaca account, the browser test suite, Firefox, phone sizes. Net P&L, gross P&L and costs of the fixture replay with costs agree with its journal. The chart fix and d1a402a came after the review.
- r2 2026-12-26: fixed 5, parked 0, handed over 0, dropped 2. Lens: account, date, scope and cost options, cost rates, both session policies. Settled web-runs/H3 and api/G4. Checked in Chromium, also at 390 pixels width, with the real API on an invented journal and three replays of the fixture; in each, gross P&L minus costs agrees with net to a cent per trade. Not checked: a real Alpaca account, the browser test suite, Firefox, Safari, a journal from before runs were recorded (only invented rows).
- r3 2026-12-26: fixed 1, parked 1, handed over 0, dropped 2. Lens: interruptions. Offline only. The web code of the Overview was read, not run, because no web file changed. Not checked: a real Alpaca account, a journal of the owner, an interrupted replay (replay and api did that), the pages in a browser.
- r4 2026-12-26: fixed 1, parked 0, handed over 0, dropped 2. Lens: fresh eyes. The page comparison ran before the fix. The built page with the real API on two invented journals (a costed replay relabeled as local live trades, two costed replays, two fake Alpaca accounts with partial exits; February to March with the clock change), 9 choices of view and account times 6 date windows: P&L, counts, win rate, expectancy, profit factor, drawdown, average R, start and end of the curve, costs, by ticker and by regime agree with a separate calculation from entry, exit, shares and cost rates. The bars held of all 898 closed trades agree with a count of session bars. Not compared on the page: average win and loss, chart drawing. Not checked: a real Alpaca account, a journal of the owner, a browser (only the served HTML was read), half days.
