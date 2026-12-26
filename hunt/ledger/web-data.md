# web-data

## Remaining gaps

## Worth knowing

- `StatusSummary.refusedOrders` is `null` when the API did not report refused orders; that means unknown, not none.
- `describeStatus` leaves a silent engine out of the heartbeat only if another engine beats and the silent one stopped cleanly or has been silent for 24 hours. A second engine that died today still makes it "stale". `replaced` marks such a row. A crashed stream also writes "stopped", so the badge of a replaced row should stay visible.
- `/positions` opens on the first account whose last heartbeat is within 30 seconds of the newest one and whose worker did not stop. A choice by the user always wins.
- All readers accepted answers of the real Flask app for a journal with legacy rows without source, NaN indicators, a pending order, a refused order and a short holding.
- `useRouteRefresh` recognises a page that comes from the router's cache by `router.bfcacheId`, which stays the same for Back and Forward. Between two searches of one page nothing mounts, so it listens to `popstate` there.

## For other areas

- H5 -> web-views: on `/signals`, press "Explain with AI", then click another page, or apply a filter, while the provider is still answering. Expected: the page or list opens at once. Actual: the page does not change until the explanation is there: a link gives no sign, and the filter stays on "Searching…"; with a provider that took 20 seconds, Positions opened after 20.6 s and the filter answered after 20.6 s. The page allows 60 seconds. `SignalReasoning.tsx` awaits the request inside `startTransition`, and React holds every other transition, so also every navigation, until that one ends. With a plain `useState` flag instead of `useTransition` the same clicks took 0.2 and 0.3 s (built app in Chromium, invented journal, stubbed answer; the change was tried in a copy, not committed). The refresh every 15 seconds still waits with that change, because Next runs it after a pending server action.
- H6 -> web-views: a metric explanation 280 wide and 242 high, for a label at top 150, bottom 170, left 200, right 440 on a 640x320 screen (400% zoom is similar). Expected: all of the text can be read. Actual: `toggletipPosition` gives top -92, so the first 92 pixels are cut off. There is no room above, below or beside, and a panel over the label would swallow taps, so `MetricTerm.tsx` needs a panel that scrolls; then `toggletip.ts` can limit its height. This was G2.

## Decisions for the owner

- D1 A closed trade mapped as `alpaca` without an account never appears under "Recent fills" on `/positions`, whatever account is selected, but the Overview counts it. `keeps missing account observations unknown without adopting unscoped paper records` asks for this, while an open position without an account is shown as "Unknown provenance". Options: keep; or show such trades under every account, where the row already says "Unknown provenance · unknown account". Recommendation: show them, because hiding looks like lost data.

## Settled

- web-shell/H1: after Back or Forward, `/signals` and the Overview showed the cached list or figures, however old, for up to 15 seconds as if they were current; the same between two filters of `/signals`. In Chromium 15.0 and 14.0 seconds before, at once after. c06bf96, `refreshes at once when Back reopens a page from the router's cache` and `refreshes when Back restores an earlier search of the same page`; a jump back over several entries is covered by `refreshes when Back skips to an older visit of the same page without mounting it`.
- On a short screen (200% zoom on a laptop, a phone on its side) the explanation of a metric opened above the screen edge, with up to 189 of its 242 pixels cut off. 7822538, `stays on a zoomed screen, ...`.
- An account with a blank name (trades saved under a blank `ACCOUNT_NAMESPACE` before that was refused) showed the P&L of all accounts of its broker added up on the Overview, and no name in the account list. In a journal with -$500 there and +$10 under `local`, it showed -$490. e43da6f, `asks for the trades of a blank account only, not for those of every account`.
- H3: settled by web-runs. H4: settled by flow-order.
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
- While the web server is down, the refresh replaces the Overview, `/signals` and `/runs` with the browser's own error page until a reload, seen again in Chromium: rejected by flow-freshness in r3, because it says plainly that nothing is current. `/positions` stays and recovers.
- Back, a filter, or leaving and returning while a slow refresh is still running could stop the refresh for good or keep the old list: in Chromium with answers after 4 seconds, all four orders of clicks showed the newest signals and kept refreshing.
- A trade without a direction would make `/positions` unreadable: only a hand-made row in `test_correctness.py` has none.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 3, dropped 4. Stopped at the limit of 6, with G1 left. Not checked: the pages in a browser, a real Alpaca answer, the engine running next to the web app.
- r2 2026-12-25: fixed 1, parked 0, handed over 1, dropped 3. One owner decision. Went through each fix of r1 and of the flows for the same assumption: fields dropped by a reader, old accounts and engines in the journal, sources other than live and replay, texts under a date filter, clocks, and empty against missing values. The two findings ran against the real Flask app on an invented journal. Not checked: the pages in a browser, a real Alpaca answer.
- r3 2026-12-26: fixed 2, parked 0, handed over 0, dropped 1. 22 journals written by the real loggers and brokers (Alpaca behind the fake client of the tests) went through the real Flask app into the Overview, Signals, Positions and status components, and the shown text was compared with the journal; 20 addresses with odd filters and 6 failing or stale answers went through the built app in Chromium. Not checked: a real Alpaca answer, the engine running next to the web app, Firefox and Safari.
- r4 2026-12-26: fixed 0, parked 0, handed over 2, dropped 3. No bug confirmed inside this area; no code changed. Lens: failures. In Chromium with the built app and the real API on an invented journal: a slow explanation next to clicks and refreshes, a slow API next to Back and filters, the web server killed and restarted, and stopped for 27 seconds and continued (the status line and `/positions` said so, and both recovered). The broker, engine and journal tests ran with a hook that asked the real API after journal commits, as if the process had died there: 937 different answers, all accepted by the readers except the hand-made row above. `test_demo_worker.py` did not finish under that hook within 100 seconds, so its states are missing; most groups did not ask after commits made through `transaction()`. Not checked: a real provider or Alpaca answer, a disk that is really full, real computer sleep, Firefox and Safari.
