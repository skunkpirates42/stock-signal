# web-data

## Remaining gaps

## Worth knowing

- `StatusSummary.refusedOrders` is `null` when the API did not report refused orders; that means unknown, not none.
- `describeStatus` leaves a silent engine out of the heartbeat only if another engine beats and the silent one stopped cleanly or has been silent for 24 hours. A second engine that died today still makes it "stale". `replaced` marks such a row. A crashed stream also writes "stopped", so the badge of a replaced row should stay visible.
- `/positions` opens on the first account whose last heartbeat is within 30 seconds of the newest one and whose worker did not stop. A choice by the user always wins.
- All readers accepted answers of the real Flask app for a journal with legacy rows without source, NaN indicators, a pending order, a refused order and a short holding.
- `useRouteRefresh` recognises a page that comes from the router's cache by `router.bfcacheId`, which stays the same for Back and Forward. Between two searches of one page nothing mounts, so it listens to `popstate` there.

## For other areas

- H3 -> web-runs: the journal holds closed trades without a source, page `/?source=all`. Expected: the text does not call them replay; actual: `ProvenanceBand.tsx` says "live and backtest replay combined". The warning below it is already corrected.
- H4 -> api: a closed Alpaca trade of an account without orders, observation or open position, which `scripts/tag_existing_sources.py` produces for a legacy trade: `{"source": "live", "backend": "alpaca", "account": "<uuid>"}`. Expected: `/api/position-state` lists that account in `accounts`, so that `/positions` can select it; actual: the trade is in `closed_trades`, but `accounts` is `[]`, so the page never shows the trade and says "No closed trades yet" while the Overview counts it. Cause: `accounts` in `dashboard/position_state.py` ignores the accounts of closed trades. The web side needs no change: with the account added by hand to a real answer, `deriveAccountPositionView` showed the trade.

## Decisions for the owner

- D1 A closed trade mapped as `alpaca` without an account never appears under "Recent fills" on `/positions`, whatever account is selected, but the Overview counts it. `keeps missing account observations unknown without adopting unscoped paper records` asks for this, while an open position without an account is shown as "Unknown provenance". Options: keep; or show such trades under every account, where the row already says "Unknown provenance · unknown account". Recommendation: show them, because hiding looks like lost data.

## Settled

- web-shell/H1: after Back or Forward, `/signals` and the Overview showed the cached list or figures, however old, for up to 15 seconds as if they were current; the same between two filters of `/signals`. In Chromium 15.0 and 14.0 seconds before, at once after. c06bf96, `refreshes at once when Back reopens a page from the router's cache` and `refreshes when Back restores an earlier search of the same page`.
- On a short screen (200% zoom on a laptop, a phone on its side) the explanation of a metric opened above the screen edge, with up to 189 of its 242 pixels cut off. 7822538, `stays on a zoomed screen, ...`.
- An account with a blank name (trades saved under a blank `ACCOUNT_NAMESPACE` before that was refused) showed the P&L of all accounts of its broker added up on the Overview, and no name in the account list. In a journal with -$500 there and +$10 under `local`, it showed -$490. e43da6f, `asks for the trades of a blank account only, not for those of every account`.
- G1: `skip_reason` reaches the page since e390d98 (flow-signal). H1: shown since d0507f0 (web-views). H2: accepted by the API since 9449390 (flow-freshness).
- web-runs/H1: a view of live trades only claimed blended replay; 35809a9, described below. web-runs/H2: ESLint loads before the cases of `responseValidation.test.ts`, done by flow-order.
- api/H1: refused orders and the reason of a stuck order were dropped before they reached the page. 4b9a56b, `keeps refused orders and the reason an order is stuck`. Nothing shows them yet (H1).
- api/H3: after a change of `BROKER` the status line said "Heartbeat stale" for good although the engine ran. 4b9a56b, `ignores a replaced engine that ...`.
- After a change of paper account, `/positions` opened on the alphabetically first one, so it could show the abandoned account as stale and hide the open positions of the current one. cd343c0 and a18cc33, `opens on the account whose worker runs now, not on a replaced one`.
- With a date filter that matched no trade, the Overview said "No live trades have closed yet". 35809a9, `claims only that this view has no closed live trades, which a date filter can cause`.
- With all sources, the Overview called trades of unknown source backtest replay. 35809a9, `does not call trades of unknown source replay when none are live`.
- With all sources and only live trades, the Overview said "the other 0 are backtest replay" and that the figures are no live track record. 35809a9, `treats a blended view of live trades only like the live view`.

## Parked

## Rejected

- An empty `FLASK_API_URL` breaks every page: it fails at once and visibly, and `start-live.sh` always sets it.
- `observationFresh` has no clock tolerance, unlike `priceIsStale`: it only compares times of one computer.
- An old open position without a time zone in `created_at` gets its "24h" badge some hours late: today's code always writes the zone, and a legacy position is far older than that.
- The heartbeat is judged at the last poll, not by the running clock: after a return to a hidden tab an old "fresh" stays only until the immediate poll answers or fails, at most 10 seconds.
- A price disappears when the provider fails, because Flask then answers 200 without prices: `docs/dashboard/position-prices.md` asks for "unavailable".
- Two running workers of two accounts can switch the default on `/positions` if one beat comes over 30 seconds late: needs two engines on one journal, and a choice by the user is kept.
- `formatCurrency` shows "-$0.00" for less than half a cent: P&L is stored in cents.
- `/?from=2026-07-01&to=2026-06-01` shows an empty period instead of an error: the figures say 0 closed and the dates stay visible in the form.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 3, dropped 4. Stopped at the limit of 6, with G1 left. Not checked: the pages in a browser, a real Alpaca answer, the engine running next to the web app.
- r2 2026-12-25: fixed 1, parked 0, handed over 1, dropped 3. One owner decision. Went through each fix of r1 and of the flows for the same assumption: fields dropped by a reader, old accounts and engines in the journal, sources other than live and replay, texts under a date filter, clocks, and empty against missing values. The two findings ran against the real Flask app on an invented journal. Not checked: the pages in a browser, a real Alpaca answer.
- r3 2026-12-26: fixed 2, parked 0, handed over 0, dropped 1. 22 journals written by the real loggers and brokers (Alpaca behind the fake client of the tests) went through the real Flask app into the Overview, Signals, Positions and status components, and the shown text was compared with the journal; 20 addresses with odd filters and 6 failing or stale answers went through the built app in Chromium. Not checked: a real Alpaca answer, the engine running next to the web app, Firefox and Safari.
