# broker

## Remaining gaps

## Worth knowing

- Nothing here was run against Alpaca. HTTP status meanings and leg behavior come from the SDK source, the docs in `docs/execution/` and the fake clients in the tests.
- `close_position` for a bracket needs three ticks: cancel legs, see them terminal, submit the exit. A refused exit is tried again every tick (5 s) with a new client ID, because the pending exit stays in the journal.
- `safe_to_flatten` is now only an account-wide status for logs. The decision per ticker uses `_confirm_exposure` plus the unfinished orders of that ticker.
- An exit that Alpaca refuses for good adds one rejected order row per tick; the status stays blocked, and the reason is in `orders.last_error`.
- Journal rows written before r1 keep their fill times with a space instead of `T`.
- `reconcile` reads all open orders with one request and looks up by ID only what that list lacks: entries, `held` stops (forum reports say Alpaca leaves them out of open orders) and orders that ended. An order missing from the list proves nothing.
- `close_position` settles only its own ticker (`_confirm_exposure`), then needs the account to hold at least the journal quantity in the same direction, with or without a bracket. Extra shares stay and still block entries. The intent is stored first, so ticks go on with it after an outage or restart.
- `tests/test_hunt_broker__sdk_contract.py` drives the broker through the installed SDK with Alpaca's JSON and no network. Extend it when the question is what the SDK sends or returns (it sends quantities as `53.0`); its answers are written from the SDK models and docs, not recorded from Alpaca.
- An exit refused every tick for 2 hours left 1500 order rows; a tick then took about 0.1 s, and `/api/status` groups the rows. No problem at that size.

## For other areas

- H1 -> live: five complete minute bars 14:00Z to 14:04Z arrive, the computer sleeps, the next `LiveTrader.tick` runs at 21:30Z with an Alpaca broker and a LONG signal. Expected: the old bar is journaled but sends no order. Actual: `_finish` runs the bar as current, because `executable` compares the bar only with its own session end, and a GTC market bracket is submitted 7 hours late, after the close. The broker cannot decide this: only `tick` knows the current time that tests and replay use.
- H2 -> api: Alpaca refuses an entry (403 account restricted), then `GET /api/status`. Expected: the refused order and `orders.last_error` are visible. Actual: `unresolved_orders` is empty and the worker says `running`, because the query leaves out `rejected`; a restricted account looks healthy while no entry ever succeeds. Suggestion: also return the rejected orders of the current day.

## Decisions for the owner


## Settled

- D1 (owner's answer) an order Alpaca has not known for 5 minutes is now recorded as rejected, 5354cd8.
- D2 (owner's answer) a touching bar now sends a market exit once both bracket legs have ended, 686073b.
- One order that Alpaca refused (HTTP 4xx, for example a stop beyond the current price or no short available) stopped all new entries for good, and a refused exit at session close was never sent again after the stop was canceled. Now stored as rejected. 5a7b0f9, `test_refused_entry_is_rejected_and_does_not_block_other_tickers`, `test_flatten_retries_an_exit_the_broker_refused`.
- An uncertain submission with an empty error text did not stop the next ticker's order in the same bar. 5a7b0f9, `test_submission_without_a_definite_answer_stays_unresolved`.
- At session close, a problem with one ticker canceled the stop and target of every other position but withheld their exits, so they stayed open overnight without protection. 0a60777, `test_flatten_exits_a_position_while_another_order_is_unresolved`, `test_flatten_keeps_protection_when_exposure_is_not_confirmed`.
- Same-day Alpaca trades were listed before local and replay trades whatever their time, because fill times had another text form. 3dcfc92, `test_fill_times_sort_with_local_and_replay_trades`.
- A position without a bracket (older than brackets, or mapped) sent its stop as a market order without checking the account: journal 100 and account 60 opened a short of 40, while the journal said closed. 339962c and 466f685, `test_stop_sells_only_its_own_shares_when_the_account_holds_more`, `test_stop_never_sells_shares_the_account_does_not_hold`, `test_stop_waits_out_an_outage_and_then_exits_without_another_bar`.
- An entry that filled during the session flatten lost its stop and target before the account confirmed the quantity, so an outage left the shares unprotected. 339962c and 466f685, `test_entry_filled_during_flatten_keeps_its_legs_until_the_position_is_confirmed`.
- With 7 or 8 open brackets and 200 requests per minute (the limit that forum posts and a third-party profile report; no official page found), session flatten closed no position before the bell and 429 answers blocked entries. Settles the parked request rate of r1. 339962c, `test_whole_watchlist_is_flat_before_the_close_within_the_request_limit`.

## Parked

- A leg replaced at Alpaca (state `replaced`) never counts as finished and its successor is not discovered, so entries stay blocked. No evidence that it happens without a manual change. Next step: check in a paper account whether a partly filled target resizes the stop in place or replaces it.
- A stock split while an Alpaca position is held overnight. Fake account, 53 shares at 188.60, both legs canceled, then 530 shares and bars at 18.80: the raw price counts as a touched stop, 53 of 530 shares are sold, the journal records a loss of about 90%, and the other 477 stay without protection. Not confirmed: whether Alpaca cancels or adjusts the legs at a split; if they rest, a touched level sends no market exit, but a session flatten cancels them and sells 53 all the same. The missing part is the owner's answer to market-data/D2 on raw prices. Next step: after that answer, look up what Alpaca does with GTC bracket legs, then hold the exit back when the account shows a split.

## Rejected

- Entry intent sent again after a restart (`pending_submission`): needs a kill in the milliseconds between two local commits; the immediate resend is documented and tested.
- Legs left without a trade ID when the process dies between the entry fill and the leg link: same millisecond window; an ordinary exception there is retried.
- (until r2) A refused stop exit of a position from before brackets was not repeated until a later bar touched a level. Since 339962c the exit stays pending and every tick tries it again.
- P&L of an exit seen in several partial steps rounds each step: at most half a cent per step.
- `apply_accounting_posting` can stop halfway through one posting: the error ends the replay, so no result uses the state.
- A refused cancel (HTTP 422, the order had already ended) blocks entries for one tick only: the next lookup by ID clears it.
- Local positions mapped from old journals have no NULL that stops the simulator: `entry_cost` gets the column default 0, the other fields are read with a fallback.
- (r3) Realistic input could make the journal differ from the account: 32 single brackets (eight tickers, both directions, partial legs, a restart), 20 runs of two sessions with the real engine, and the same 20 with 429, 502 and lost answers, all through the installed SDK, ended with equal shares and P&L (at most 4 cents apart per run, from rounding partial fills).
- (r3) Local fills with costs: 4000 random portfolios of 30 steps matched an independent decimal calculation of P&L and capital, and never reserved more than the capital.

## Rounds

- r1 2026-12-25: fixed 4, parked 2, handed over 2, dropped 5. Two owner decisions. Offline only, never run against Alpaca.
- r2 2026-12-25: fixed 3, parked 0, handed over 0, dropped 2. Offline only, never run against Alpaca: the content of its open order list and the request limit are not verified there.
- r3 2026-12-26: fixed 0, parked 1, handed over 0, dropped 2. Added a test of the SDK contract and one for a short account that differs from the journal; no product code changed. Offline only, never run against Alpaca: its JSON, refusals and leg states are invented after the SDK models and docs.
