# web-shell

## Remaining gaps

## Worth knowing

- Fonts are local files in `web/src/styles/fonts/`, byte for byte the Latin files the Google build used, each family with its OFL text. Characters outside Latin fall back to a system font.
- Next clears an error or not-found page only when the path changes, not when only the query does. `error.tsx` handles this itself through `retry()`.
- The rail's scope links keep every query parameter except `page` and `snapshot_id`.
- `PollingOwnership.test.tsx` (web-views) renders `error.tsx` with only `error` and `retry`; a new required prop breaks the type check.
- Playwright of this project wants a newer browser than a cloud session has. A config that spreads the project's one and sets `launchOptions.executablePath` to `/opt/pw-browsers/chromium` works.
- `web/scripts/check-position-state.mjs` is in no test command. It ran here with `puppeteer-core` and a production server; run it after a change to the `/positions` readers.
- `hunt/test.sh` failed once because `responseValidation.test.ts` needed 6.6 s to load ESLint under load; the unit test timeout is now 20 s. A date test in `signals.spec.ts` failed once because it typed before hydration; it now waits.
- The small performance budget for blocking time (200 ms) does not hold in a cloud session: `/?source=all` took 425 and 503 ms on this branch, 753 ms on the build before it. All other budgets passed.

- `html` clips `overflow-x`, so `document.documentElement.scrollWidth` never exceeds the window. Measure `document.body.scrollWidth`.
- Back and Forward show a page from Next's cache, whatever its age, also a failed one with the same error object. A link always fetches.
- Large performance fixture: it loads, and every budget passes except blocking time on the Overview (2004 and 3490 ms, budget 700). This is the cloud machine: `/` took 2195 to 2837 ms on this branch and 2397 to 2947 ms on 417b794, before the hunt, in five alternating runs.
- docs/frontend/polling-and-recovery.md names only the button as a way out of a route error. Since r1 and r2 the page also loads again by itself, once, on a new query and on Back or Forward. A hunt may not edit `docs/`.

## For other areas

- H1 -> web-data: open `/signals`, go to Research, let a new signal arrive, press Back. Expected: the current list at once, or soon. Actual: the cached list, however old, stays for 15 s as if it were current ("552 matching signals", then 553 after 15.0 s), also on the Overview, whose figures use the same refresh. `useRouteRefresh` waits one interval after mounting because "navigation already fetched the page" (docs/frontend/polling-and-recovery.md); that does not hold for Back and Forward. A refresh at every mount would bring back the request that issue #148 removed; refresh at once only when the page came from the cache.

## Decisions for the owner

- D1 private finding in web/package.json, ask owner

## Settled

- signals/H3, market-data/H2: `pnpm build` failed without fonts.gstatic.com. 94e20c5; lint rejects `next/font/google`, and a build with a dead proxy went from exit 1 to exit 0. `every weight of the dashboard fonts loads` checks the files.
- The Live/All switch on the Overview dropped the chosen dates, so the user saw all-time figures. c624251, `keeps the closed-trade dates on the Overview when the scope changes`.
- After a failed load, Back or a scope switch changed the address but left "Something went wrong" over data that had loaded. 030ea8e, `gives way to the page of a new query, but not to a repeated render of the failed one`.
- An unknown address or a bad cursor showed Next's own 404: white page and unreadable rail in light mode, no link. b444498, `keeps the dashboard colors and offers a way on`.
- The documented offline check of `/positions` always failed with "Position state unavailable" because its data was outdated. f72a0e8, the script itself is the test.

- Back or Forward to a page that had failed showed "Something went wrong" again although the data loads by now. 32f7f3d, `loads the page again when Back returns to an old failure, but not after a new one`.
- The 320 px width checks of the browser tests and of `check-position-state.mjs` could not fail: a 900 px wide child left the measured width at 320. f6ccc85; no page was too wide.

## Parked

## Rejected

- After `/runs?cursor=bad!`, the rail link "Run history" leaves "Page not found" in place until a reload or another page: needs a hand-edited cursor, the app only links valid ones.
- A click on the link of the page that already shows an error does nothing: "Try again" is on that page.
- The rail in a low window: the scope switch stays reachable down to a height of 400 px.
- An Overview range with from after to shows no trades instead of a message: the dates stay visible in the form and no wrong figure appears.
- With a slow API a scope switch or the next page shows no progress until the data is there: address, switch and figures change together, so nothing wrong is shown.
- The scope returns to Live after a visit to Research, Run history or the design system: the switch shows Live on those pages and no figure is mislabeled.
- The error page does not recover by itself after a failed refresh: docs/frontend/polling-and-recovery.md decides this.

## Rounds

- r1 2026-12-25: fixed 5, parked 0, handed over 0, dropped 4. Not checked: Firefox and WebKit, `global-error.tsx` in a browser, the large performance fixture, `pnpm dev`, a populated live account.
- r2 2026-12-25: fixed 2, parked 0, handed over 1, dropped 3. The reviewer found no bug in the fixes. Not checked: Firefox (the new width check also runs there in CI) and WebKit, `pnpm dev`, a populated live account.
