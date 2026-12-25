# flow-pnl

## Remaining gaps

## Worth knowing

- The Overview shows one account at a time. `/api/portfolios` lists source, backend and account of every group of trades: accounts with a closed trade first, then the latest journaled. The page opens on the first; `?account=<source>:<backend>:<account>` selects one, with `unknown` for a missing value. Only the view with replays offers all accounts combined, and it starts there.
- Replays and the live simulator share backend `local` and the same account name, so only the source tells them apart.
- The Overview counts closed trades only. The profit of a partial Alpaca exit appears there when the trade closes, while `realized_pnl` in `db/logger.py` counts it at once.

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

## Parked

## Rejected

- "Avg bars held" could show 0.00 for trades without a recorded length: every close path records one.
- A restored local position without entry cost could crash its close: the migration sets 0, not NULL.

## Rounds

- r1 2026-12-25: fixed 5, parked 0, handed over 1, dropped 2. Checked in Chromium with the real API on an invented journal. Not checked: a real Alpaca account, the browser test suite, Firefox, phone sizes. Net P&L, gross P&L and costs of the fixture replay with costs agree with its journal. The chart fix and d1a402a came after the review.
