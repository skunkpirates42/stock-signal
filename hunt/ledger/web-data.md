# web-data

## Remaining gaps

- G1 `readSignal` in `web/src/lib/types.ts` drops `skip_reason`, which the signal search returns. Input: a WAIT signal with `skip_reason: "invalid_indicators"`, or a LONG with `execution_unresolved`. Expected: the page can say why nothing was traded; actual: `RationalePanel.tsx` says "indicator agreement fell short of the threshold" for the first and nothing for the second. Read in the code, not run. Next step: add it as an optional field (page fixtures of web-views lack it), then hand the text to web-views.

## Worth knowing

- `StatusSummary.refusedOrders` is `null` when the API did not report refused orders; that means unknown, not none.
- `describeStatus` leaves a silent engine out of the heartbeat only if another engine beats and the silent one stopped cleanly or has been silent for 24 hours. A second engine that died today still makes it "stale". `replaced` marks such a row. A crashed stream also writes "stopped", so the badge of a replaced row should stay visible.
- `/positions` opens on the first account whose last heartbeat is within 30 seconds of the newest one and whose worker did not stop. A choice by the user always wins.
- All readers accepted answers of the real Flask app for a journal with legacy rows without source, NaN indicators, a pending order, a refused order and a short holding.

## For other areas

- H1 -> web-views: Alpaca refused an entry today, or an order is unresolved. `describeStatus` now returns `refusedOrders` (with `last_error`, `times`) and `unresolvedOrders` (with `last_error`). Expected: the status line shows ticker, state and reason; actual: `StatusLine.tsx` shows neither. This is the open half of `api/H2`.
- H2 -> api: `priceIsStale` now accepts a trade time up to 5 seconds ahead of the computer clock, so the second half of your G1 can go in. Input: SPY traded 3 seconds ahead of a slow clock. Expected: the price is in `prices`; actual: `prices` is empty.
- H3 -> web-runs: the journal holds closed trades without a source, page `/?source=all`. Expected: the text does not call them replay; actual: `ProvenanceBand.tsx` says "live and backtest replay combined". The warning below it is already corrected.

## Decisions for the owner

## Settled

- api/H1: refused orders and the reason of a stuck order were dropped before they reached the page. 4b9a56b, `keeps refused orders and the reason an order is stuck`. Nothing shows them yet (H1).
- api/H3: after a change of `BROKER` the status line said "Heartbeat stale" for good although the engine ran. 4b9a56b, `ignores a replaced engine that ...`.
- After a change of paper account, `/positions` opened on the alphabetically first one, so it could show the abandoned account as stale and hide the open positions of the current one. cd343c0 and a18cc33, `opens on the account whose worker runs now, not on a replaced one`.
- With a date filter that matched no trade, the Overview said "No live trades have closed yet". 35809a9, `claims only that this view has no closed live trades, which a date filter can cause`.
- With all sources, the Overview called trades of unknown source backtest replay. 35809a9, `does not call trades of unknown source replay when none are live`.
- With all sources and only live trades, the Overview said "the other 0 are backtest replay" and that the figures are no live track record. 35809a9, `treats a blended view of live trades only like the live view`.

## Parked

## Rejected

- The heartbeat is judged at the last poll, not by the running clock: after a return to a hidden tab an old "fresh" stays only until the immediate poll answers or fails, at most 10 seconds.
- A price disappears when the provider fails, because Flask then answers 200 without prices: `docs/dashboard/position-prices.md` asks for "unavailable".
- Two running workers of two accounts can switch the default on `/positions` if one beat comes over 30 seconds late: needs two engines on one journal, and a choice by the user is kept.
- `formatCurrency` shows "-$0.00" for less than half a cent: P&L is stored in cents.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 3, dropped 4. Stopped at the limit of 6, with G1 left. Not checked: the pages in a browser, a real Alpaca answer, the engine running next to the web app.
