# broker

## Remaining gaps

## Worth knowing

- Nothing here was run against Alpaca. HTTP status meanings and leg behavior come from the SDK source, the docs in `docs/execution/` and the fake clients in the tests.
- `close_position` for a bracket needs three ticks: cancel legs, see them terminal, submit the exit. A refused exit is tried again every tick (5 s) with a new client ID, because the pending exit stays in the journal.
- `safe_to_flatten` is now only an account-wide status for logs. The decision per ticker uses `confirmed_exposure` plus the unfinished orders of that ticker.
- Journal rows written before r1 keep their fill times with a space instead of `T`.

## For other areas

- H1 -> live: five complete minute bars 14:00Z to 14:04Z arrive, the computer sleeps, the next `LiveTrader.tick` runs at 21:30Z with an Alpaca broker and a LONG signal. Expected: the old bar is journaled but sends no order. Actual: `_finish` runs the bar as current, because `executable` compares the bar only with its own session end, and a GTC market bracket is submitted 7 hours late, after the close. The broker cannot decide this: only `tick` knows the current time that tests and replay use.

## Decisions for the owner

- D1 An entry or exit whose submission got no answer (timeout, lost connection, 5xx) and that Alpaca does not know on lookup stays unresolved for good, stops all new entries and stops exits of that ticker until someone edits the database. Options: keep it; or call it rejected once lookups by client ID have answered 404 for several minutes. `docs/correctness-implementation.md` asks for the current behavior. Recommendation: the second, with 5 minutes, and never resend.
- D2 When both bracket legs end without a fill (canceled at Alpaca, expired after 90 days, or an entry canceled after a partial fill), the position stays open without a stop and new entries stop. Bars do not trigger an exit, because the bracket still counts as present. Options: keep it and wait for the owner; or let a bar that touches stop or target send a market exit once both legs are confirmed terminal. Recommendation: the second.

## Settled

## Parked

- Request rate: each 5 s tick sends one request per unfinished order plus two, so 8 open brackets need 18 per tick, near the 200 per minute I remember as Alpaca's limit. A 429 blocks entries until the next good tick. Next step: count requests in a paper session with 6 or more open positions.
- A leg replaced at Alpaca (state `replaced`) never counts as finished and its successor is not discovered, so entries stay blocked. No evidence that it happens without a manual change. Next step: check in a paper account whether a partly filled target resizes the stop in place or replaces it.

## Rejected

- Entry intent sent again after a restart (`pending_submission`): needs a kill in the milliseconds between two local commits; the immediate resend is documented and tested.
- Legs left without a trade ID when the process dies between the entry fill and the leg link: same millisecond window; an ordinary exception there is retried.
- P&L of an exit seen in several partial steps rounds each step: at most half a cent per step.
- `apply_accounting_posting` can stop halfway through one posting: the error ends the replay, so no result uses the state.

## Rounds
