# web-views

## Remaining gaps

- G1 Waits for web-data/G1: a LONG or SHORT with `skip_reason` (for example `execution_unresolved` or `stale_decision`) shows no reason why nothing was traded, because `readSignal` drops the field. Next step: once `Signal` carries it, show the reason in `RationalePanel.tsx`. The WAIT half is fixed through `invalid` in `indicators_json`.

## Worth knowing

- `/api/status` lists every order that is not finished, so also the stop and target of each healthy bracket position. `StatusLine` hides them by their ID prefix `leg-` while they are new, accepted, held or partially_filled; orders the engine sent itself start with `ss-` and always show.
- The web app runs as a production build: the message of a failed server action reaches the page as internal React text. Never show it.
- The pinned Playwright finds the browser of a cloud container only with `executablePath: "/opt/pw-browsers/chromium"`, set in a config outside the repository.

## For other areas

## Decisions for the owner

- D1 Commit 28c391a removed the unresolved orders from the status line. They are back, together with refused orders and the reason, but without the routine stop and target orders. Options: keep; show them only inside the details. Recommendation: keep, because an account that refuses every entry otherwise looks healthy.

## Settled

- web-data/H1 and api/H2: a paper account that refused every entry, or had a stuck order, looked healthy on every page. d0507f0, `says without opening the details which order is stuck or was refused, and why`. The engine's own exits stay visible since 76ff674.
- accounting/H1: Recent fills put an Alpaca exit below older local exits of the same day. 310391b, `lists the newest exit first when local and Alpaca exits write their time differently`.
- signals/H1: a trade signal with 4 of 6 votes and thin volume looked as if it had missed the threshold. 3f31704, `shows the threshold as cleared when thin volume lowered the confidence of a trade signal`.
- signals/H2: a bar without VWAP was explained as weak agreement with "0 bull / 0 bear / 0 neutral"; a signal without recorded votes got the same invented reason. 3e4f801, `rationale.hunt-web-views.test.tsx`.
- "Explain with AI": the paid text was gone when the row was closed and reopened before the next refresh; with `LLM_PROVIDER=template` the button did nothing visible; a failure showed "Minified React error #441". 167d5fd, `explanation.hunt-web-views.test.tsx`.
- "Reset filters" on /signals did nothing when changes were not applied yet, and "Clear dates" on the Overview left a typed date above unfiltered figures. 88a9e4d, `unappliedFilters.hunt-web-views.test.tsx`.

## Parked

## Rejected

- /positions hides an unconfirmed protection inside the closed account details: the engine blocks itself on incomplete protection, and the status line shows "blocked" on every page.
- Typing a decimal extra cost on the Overview could snap back to 0: it works in Chromium.
- A WAIT caused by zero ATR is explained as weak agreement: only 60 completely flat bars produce it.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 0, dropped 3. Stopped at the limit of 6, with G1 left. Checked in Chromium against the sample API. Not checked: Firefox, phone sizes, a real Alpaca account, a real LLM provider.
