# web-views

## Remaining gaps

## Worth knowing

- `/api/status` lists every order that is not finished, so also the stop and target of each healthy bracket position. `StatusLine` hides them by their ID prefix `leg-` while they are new, accepted, held or partially_filled; orders the engine sent itself start with `ss-` and always show.
- The web app runs as a production build: the message of a failed server action reaches the page as internal React text. Never show it.
- The pinned Playwright finds the browser of a cloud container only with `executablePath: "/opt/pw-browsers/chromium"`, set in a config outside the repository.
- A field of a server-rendered form can differ from React's state on the first render: Back restores it, or the user is faster than the scripts. `SignalList` takes over what the fields show; the Overview form is uncontrolled. Both ask the browser not to restore them.
- `/positions` lists the positions of one paper account plus local, replay and unknown ones. `OpenPositions` names what is left out: broker shares without an open journal position, and other paper accounts with open positions.
- Real input for these pages without a broker: `backtest.py` on an invented dataset, and `AlpacaBroker` with `BracketClient` from `tests/test_alpaca_brackets.py`, give journals for every order stage. Serve one with `create_app(db_path=...)` and start the web server with `FLASK_API_URL`.

- `SignalReasoning` must not wait for the provider inside a transition: React holds back every navigation until the transition ends. `MetricTerm` limits the height of its panel itself; `toggletip.ts` needs no change.

## For other areas

## Decisions for the owner

- D1 Commit 28c391a removed the unresolved orders from the status line. They are back, together with refused orders and the reason, but without the routine stop and target orders. Options: keep; show them only inside the details. Recommendation: keep, because an account that refuses every entry otherwise looks healthy.
- D2 /signals does not say to which source or account a signal belongs. With "All" it mixes live, replay and unknown-source rows, and the live view mixes the local simulator with Alpaca; only a note above the list says so for the sources. Options: keep; or label each row as /positions does, which needs `backend` and `account` in `readSignal` (web-data). Recommendation: label them.

## Settled

- web-data/H1 and api/H2: a paper account that refused every entry, or had a stuck order, looked healthy on every page. d0507f0, `says without opening the details which order is stuck or was refused, and why`. The engine's own exits stay visible since 76ff674.
- accounting/H1: Recent fills put an Alpaca exit below older local exits of the same day. 310391b, `lists the newest exit first when local and Alpaca exits write their time differently`.
- signals/H1: a trade signal with 4 of 6 votes and thin volume looked as if it had missed the threshold. 3f31704, `shows the threshold as cleared when thin volume lowered the confidence of a trade signal`.
- signals/H2: a bar without VWAP was explained as weak agreement with "0 bull / 0 bear / 0 neutral"; a signal without recorded votes got the same invented reason. 3e4f801, `rationale.hunt-web-views.test.tsx`.
- "Explain with AI": the paid text was gone when the row was closed and reopened before the next refresh; with `LLM_PROVIDER=template` the button did nothing visible; a failure showed "Minified React error #441". 167d5fd, `explanation.hunt-web-views.test.tsx`.
- "Reset filters" on /signals did nothing when changes were not applied yet, and "Clear dates" on the Overview left a typed date above unfiltered figures. 88a9e4d, `unappliedFilters.hunt-web-views.test.tsx`.
- flow-run/H1: after Back the Overview showed another account and date than its figures belong to. 66b9d78, `are not brought back by the browser above the results of another address`; the behavior itself was checked in Chromium.
- Sibling: /signals showed restored filters, or filters changed before the page was interactive, and "Apply filters" ignored them. 66b9d78, `are applied when they were made before the page became interactive`, `reach the search even when the form is sent before the page is interactive`.
- /positions said "No open positions." while the broker reported shares that the journal does not know, after a failed update, and while another paper account had open positions. 1cef40b and c40652e, `does not report an empty account while the broker holds shares or cannot be asked`.
- G1 (a LONG or SHORT without a trade gave no reason): done by flow-signal, e390d98.
- web-runs/H3 (the scope links on the Overview dropped the closed dates): done by flow-pnl, f043b65; `page.tsx` passes `range`.
- web-data/H5: while "Explain with AI" was waiting for the provider, no link or filter of the app reacted, for up to a minute. 55bc0b9, `does not hold back a page or list opened while the provider is still answering`. In Chromium with an answer after 8 s: Positions opened after 0.2 s, a filter answered after 0.2 s.
- A row closed and reopened during that wait kept the old text and the button, although the paid text was saved. 55bc0b9, `shows a paid explanation in a row that was reopened before the answer came`.
- web-data/H6: at high zoom or on a very low screen the first lines of a metric explanation lay above the screen edge. The panel now scrolls, also with the arrow keys. 78c27f9, `metricTerm.hunt-web-views.test.tsx`. Seen in Chromium at 640x320 and 320x256; 844x390 needs no scrolling.

## Parked

## Rejected

- /positions hides an unconfirmed protection inside the closed account details: the engine blocks itself on incomplete protection, and the status line shows "blocked" on every page.
- Typing a decimal extra cost on the Overview could snap back to 0: it works in Chromium.
- A WAIT caused by zero ATR is explained as weak agreement: only 60 completely flat bars produce it.
- The cost card on the Overview could show a restored cost beside other figures: Chromium does not restore it.
- A WAIT whose confidence reaches the threshold: volume lifts at most 3 of 6 votes to 0.55.
- Dates typed on the Overview could be lost at the refresh every 15 seconds: they stay.
- "Closed from" after "Closed to" shows no trades instead of an error: the page shows both dates and no figures.
- Closed Alpaca trades without an account are missing in "Recent fills" on /positions, although the Overview counts them (seen with three trades mapped by `tag_existing_sources.py`): this is the open owner decision web-data/D1.
- "Avg bars held" would show 0.00 if no closed trade had a recorded number: the old journals have the column, and no such journal is known.
- A vote can read "159.07 vs 159.07 bear", because prices show two decimals: about 0.3% of the comparisons at normal prices, and the vote itself is right. Tickers below one dollar are not in the watchlist.
- The equity axis repeats "$100,000" when all closes together move equity by about a dollar: a stop costs about $40.
- A replay signal says that no reason was recorded for a missing trade: on purpose, see flow-signal.
- After the API was silent for more than 10 seconds, the Overview and /signals show "Something went wrong" until "Try again" is pressed, also when the API is back: documented in `docs/frontend/polling-and-recovery.md`, tested, and no old figures are shown.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 0, dropped 3. Stopped at the limit of 6, with G1 left. Checked in Chromium against the sample API. Not checked: Firefox, phone sizes, a real Alpaca account, a real LLM provider.
- r2 2026-12-25: fixed 3, parked 0, handed over 0, dropped 4. One owner decision. Settled flow-run/H1 and G1. Checked in Chromium with the real API on an invented journal, also at 390 pixels width. Not checked: Firefox and Safari, a real Alpaca account, live prices, a real LLM provider.
- r3 2026-12-26: fixed 0, parked 0, handed over 0, dropped 5. No bug confirmed; no code changed. Lens: real input. In Chromium with the real API: 15 invented replays (trend, crash, thin, quiet, March clock change, winter time, year end, 17 tickers), live, legacy and mixed-account journals, 17 order stages from the real broker code with a fake client. Compared with SQL: 24 filter searches through the form, P&L, counts, average win and loss and drawdown of 12 account and date views. About 15,000 signal panels rendered from 10 journals: no malformed value, levels agree with their formula. Also prices beyond stop and target, stale and missing; new signals while a row is open and between pages; three time zones; no sideways scrolling at 390 and 768 pixels. Not checked: Firefox and Safari, a real Alpaca account or price feed, a real LLM provider.
- r4 2026-12-26: fixed 3, parked 0, handed over 0, dropped 1. Settled web-data/H5 and H6. Lens: failures. In Chromium with the built app and the real API on an invented journal: the API stopped for 3 and 26 seconds and continued, killed during an explanation, the journal locked for 14 seconds; next to that Back during a search, a double click on "Apply filters", a page link right after a filter, two explanations at once, and a reopened row. Every page ended on the newest click, and /positions said that its data was old. An independent review found that the panel of a focused label stayed on the page after the label was scrolled away; corrected in 6e2ba17. Not checked: a disk that is really full, an explanation that runs into the limit of 60 seconds, a real provider or Alpaca account, touch scrolling, Firefox and Safari.
