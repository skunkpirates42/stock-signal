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

## For other areas

## Decisions for the owner

- D1 private finding in web/package.json, ask owner

## Settled

- signals/H3, market-data/H2: `pnpm build` failed without fonts.gstatic.com. 94e20c5; lint rejects `next/font/google`, and a build with a dead proxy went from exit 1 to exit 0. `every weight of the dashboard fonts loads` checks the files.
- The Live/All switch on the Overview dropped the chosen dates, so the user saw all-time figures. c624251, `keeps the closed-trade dates on the Overview when the scope changes`.
- After a failed load, Back or a scope switch changed the address but left "Something went wrong" over data that had loaded. 030ea8e, `gives way to the page of a new query, but not to a repeated render of the failed one`.
- An unknown address or a bad cursor showed Next's own 404: white page and unreadable rail in light mode, no link. b444498, `keeps the dashboard colors and offers a way on`.
- The documented offline check of `/positions` always failed with "Position state unavailable" because its data was outdated. f72a0e8, the script itself is the test.

## Parked

## Rejected

- After `/runs?cursor=bad!`, the rail link "Run history" leaves "Page not found" in place until a reload or another page: needs a hand-edited cursor, the app only links valid ones.
- A click on the link of the page that already shows an error does nothing: "Try again" is on that page.
- The rail in a low window: the scope switch stays reachable down to a height of 400 px.
- An Overview range with from after to shows no trades instead of a message: the dates stay visible in the form and no wrong figure appears.

## Rounds

- r1 2026-12-25: fixed 5, parked 0, handed over 0, dropped 4. Not checked: Firefox and WebKit, `global-error.tsx` in a browser, the large performance fixture, `pnpm dev`, a populated live account.
