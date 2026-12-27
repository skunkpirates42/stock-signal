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

- `pnpm dev` now works at localhost, 127.0.0.1 and [::1]. Next refuses its development scripts to any other address of the computer (D2). Hydration warnings show only in `pnpm dev`: twelve pages gave none in three locales and time zones.
- `check-position-state.mjs` needs `CHROME_PATH` and the full address, `POSITION_TEST_URL=http://127.0.0.1:<port>/positions`. It passed in r3.

- `web/next.config.ts` is a function of the phase. `next start` writes its process number to `.next/serving/`, `next build` empties that folder. `next typegen` loads the config in the build phase too, so the check looks at the process title `next-build`. After an upgrade of Next, check that both titles are still `next-server` and `next-build`; the tests set them by hand. A server started before 367a400 has no record.
- In a browser probe, `text=Try again` matches the sentence above the button; use the button role.

## For other areas

- H1 -> web-data: open `/signals`, go to Research, let a new signal arrive, press Back. Expected: the current list at once, or soon. Actual: the cached list, however old, stays for 15 s as if it were current ("552 matching signals", then 553 after 15.0 s), also on the Overview, whose figures use the same refresh. `useRouteRefresh` waits one interval after mounting because "navigation already fetched the page" (docs/frontend/polling-and-recovery.md); that does not hold for Back and Forward. A refresh at every mount would bring back the request that issue #148 removed; refresh at once only when the page came from the cache.

## Decisions for the owner

- D1 private finding in web/package.json, ask owner
- D2 `pnpm dev` prints a Network address, but the page there is not interactive: Next refuses its scripts, so nothing refreshes and "Queue historical replay" reloads the page without a message. Options: (a) keep it, and use `pnpm build` and `pnpm start` from another device; (b) allow the computer's own network addresses in `allowedDevOrigins`; (c) start `pnpm dev` with `--hostname localhost`, so that the address is no longer offered. Recommendation: (c), because runs need a localhost address anyway and `pnpm start` serves the other devices.

## Settled

- flow-run/H2: `pnpm dev` at 127.0.0.1 had the same defect as at the Network address: first figures, no refresh, dead buttons. 0a3d0e2 allows the loopback addresses, `lets every loopback address run the scripts of ...`; the Network address is D2.
- In a checkout whose path has a space or a quote, the edit hook reported a lint failure after every web edit and neither formatted nor linted the file. ed399bc, `formats and lints the edited file in the checkout %s`.

- signals/H3, market-data/H2: `pnpm build` failed without fonts.gstatic.com. 94e20c5; lint rejects `next/font/google`, and a build with a dead proxy went from exit 1 to exit 0. `every weight of the dashboard fonts loads` checks the files.
- The Live/All switch on the Overview dropped the chosen dates, so the user saw all-time figures. c624251, `keeps the closed-trade dates on the Overview when the scope changes`.
- After a failed load, Back or a scope switch changed the address but left "Something went wrong" over data that had loaded. 030ea8e, `gives way to the page of a new query, but not to a repeated render of the failed one`.
- An unknown address or a bad cursor showed Next's own 404: white page and unreadable rail in light mode, no link. b444498, `keeps the dashboard colors and offers a way on`.
- The documented offline check of `/positions` always failed with "Position state unavailable" because its data was outdated. f72a0e8, the script itself is the test.

- Back or Forward to a page that had failed showed "Something went wrong" again although the data loads by now. 32f7f3d, `loads the page again when Back returns to an old failure, but not after a new one`.
- The 320 px width checks of the browser tests and of `check-position-state.mjs` could not fail: a 900 px wide child left the measured width at 320. f6ccc85; no page was too wide.

- `pnpm build`, which README.md names as a check, broke a dashboard that ran from the same folder: a page opened or reloaded after that got 404 or 500 for its scripts, so its first figures stayed for good, no button worked and `/positions` stayed on "Loading". The build now stops with a message and leaves the files alone. 367a400, `refuses a build that would replace the files of a running dashboard, until it stops`; also seen with the real `next build` and `next start`.

## Parked

## Rejected

- After `/runs?cursor=bad!`, the rail link "Run history" leaves "Page not found" in place until a reload or another page: needs a hand-edited cursor, the app only links valid ones.
- A click on the link of the page that already shows an error does nothing: "Try again" is on that page.
- The rail in a low window: the scope switch stays reachable down to a height of 400 px.
- An Overview range with from after to shows no trades instead of a message: the dates stay visible in the form and no wrong figure appears.
- With a slow API a scope switch or the next page shows no progress until the data is there: address, switch and figures change together, so nothing wrong is shown.
- The scope returns to Live after a visit to Research, Run history or the design system: the switch shows Live on those pages and no figure is mislabeled.
- The error page does not recover by itself after a failed refresh: docs/frontend/polling-and-recovery.md decides this.

- `/?source=all&source=live` shows live figures while the rail says All: only a hand-written address has the parameter twice.
- A figure of 13 characters (-$1,234,567.89) is cut at a window width of 1101 px, at none of 14 other widths: a loss of over a million on a paper account of $100,000.
- The edit hook skips files in a checkout whose path has `[`, `*` or a backslash: unusual names, and it did so before.
- Back, Forward and a scope switch during an API failure: each loads at most three times, no loop, and the page recovers.

- A filter on `/signals` followed at once by the All switch, while the API is slow, loses the filter: the form shows the empty filter too, so list and form agree.
- A build killed after 1.5, 4 or 8 s, or stale types of `pnpm dev` for a page that no longer exists: the next build and type check pass.
- A page that stays open across a new build and a server restart: links, refresh, "Try again", hover and "Queue historical replay" all reached the new version, in seven cases.

## Rounds

- r1 2026-12-25: fixed 5, parked 0, handed over 0, dropped 4. Not checked: Firefox and WebKit, `global-error.tsx` in a browser, the large performance fixture, `pnpm dev`, a populated live account.
- r2 2026-12-25: fixed 2, parked 0, handed over 1, dropped 3. The reviewer found no bug in the fixes. Not checked: Firefox (the new width check also runs there in CI) and WebKit, `pnpm dev`, a populated live account.
- r3 2026-12-26: fixed 2, parked 0, handed over 0, dropped 3. Ran 31 addresses at three widths, six kinds of API failure, a large journal with long values at 15 widths, 57 inputs for the lint rules and 11 for the edit hook. Not checked: Firefox and WebKit, the performance budgets, [::1] in a browser (the session has no IPv6), macOS. The reviewer broke neither fix; it found that the new hook test could change the real repository's git config when git runs it, now fixed.
- r4 2026-12-26: fixed 1, parked 0, handed over 0, dropped 3. Lens: failures. In Chromium with the built app and the sample API behind a proxy that delays, hangs, refuses or answers 500: retry, navigation, scope switch, Back and Forward during a slow retry, API lost during a cancel, double click on the queue button, hover while the server is away, browser tests stopped with SIGINT and SIGTERM (no server or folder left). The browser suite passed in Chromium (51 tests, desktop and Pixel 7). The reviewer could not break the fix and every new test failed under one of its mutations. Not checked: macOS (the check reads the title through `ps`; without `ps` the build goes on), Firefox and WebKit, the performance budgets, `start-live.sh` as a whole, a server started while a build runs.
