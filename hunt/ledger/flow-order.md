# flow-order

## Remaining gaps

## Worth knowing

- `orders.updated_at` is the time of the last lookup, not of an event: unfinished orders are rewritten every tick. The time of the last fill is `filled_at` in `payload_json`; `exit_fills` in `/api/position-state` returns it, or null for a fill recorded before this round (the page then shows a dash).
- Fills of a bracket leg are booked only after the entry order is final. Until then the leg is "unresolved" and is looked up again on the next tick.
- A mapped legacy trade keeps `remaining_shares` NULL until its first exit fill; the broker and the API both read NULL as the original quantity.
- With `SESSION_POLICY=flatten`, a position that entered before today's open is overdue: it exits as soon as the engine sees an open market. Before the open the stop and target keep resting. The journal does not record the policy, so changing `overnight` to `flatten` during a session also sells older positions at once, not at 15:55.
- The broker looks up a finished entry again until both legs are linked to its trade, also after a restart. A journal that got stuck before r3 heals at the next start.

## For other areas

## Decisions for the owner

- D1 `/positions` warns "current protection is not confirmed" for a healthy position whenever Alpaca reports the stop as `held` beside a resting target. That is what the market-hours check in `docs/execution/issue-99-step-4.md` observed, so probably every position shows the warning, and a real gap looks the same. `docs/execution/issue-105-position-status.md` asks for this on purpose. Options: keep; or count a `held` stop as protection when the entry is filled, the target is resting and both quantities match; or show a third state, "stop held by the broker while the target rests". Recommendation: the third. It claims no more than was observed and makes the real warning visible again.
- D2 The local simulator never decides an entry on the bar in which the position of that ticker closed. The Alpaca path does: a stop that fills at 10:02 lets the 10:00 bar open a new position at 10:05. Read in `live/trader.py` (`exited`), not run. Options: keep; or apply the local rule to broker exits too. Recommendation: apply it, so that paper results stay comparable with replay.
- D3 After you sell a position by hand in the Alpaca dashboard, the journal keeps it open and every new entry stays blocked with "Broker/DB exposure mismatch" (run against the fake account). Nothing in this project can record such an exit; the only way out is to restore the shares by hand. Blocking follows CLAUDE.md, because the exit price is unknown. Options: keep; or add a command that records the exit from the fill that Alpaca reports for it, with that order as evidence. Recommendation: add the command.
- D4 The journal does not record under which policy a position was held, so after a change from `overnight` to `flatten` the engine sells older positions at the next open-market moment. Options: keep; or store the policy with the position and sell deliberately held ones at 15:55. Recommendation: keep, because `flatten` means no position from an earlier session.
- D5 One lost request at the session close leaves a position open overnight without stop and target. Fake account, `SESSION_POLICY=flatten`: at 15:55 both legs are canceled, the exit request never arrives (one timeout, or a kill just before sending), Alpaca answers "not found" to every lookup, and the exit is sent again only after the five minutes of `UNKNOWN_ORDER_GRACE`, so after the bell. `docs/correctness-implementation.md` says that an unknown request is never resubmitted. Options: keep; or send the exit again at the first "not found" under the same client order ID, which Alpaca should refuse if the first request did arrive. Recommendation: send it again, for exits only, after a check in a paper account that Alpaca refuses the repeated ID.

## Settled

- When the lookup of a partly filled entry failed while its target had already started to fill, the journal kept shares that the account no longer held, with a wrong P&L, and new entries stayed blocked for good. 6be95c5, `test_exit_seen_before_the_rest_of_its_entry_leaves_no_phantom_shares`.
- journal/H1, and the cause of journal/G1: a mapped legacy Alpaca position could neither reconcile nor close, so execution stayed blocked. 0d866c8, `test_mapped_legacy_position_closes_through_the_broker`. 3d3f6fc does not need to be restored, because the broker now reads the missing quantity itself, also for rows mapped earlier.
- /positions listed a partly filled exit with the current time all day, instead of the time it filled. b1982e9, `test_exit_fill_keeps_its_time_while_the_rest_of_the_order_works`, `test_exit_fills_are_listed_by_fill_time_and_an_unrecorded_time_stays_unknown`, `exitFills.hunt-flow-order.test.ts`.
- web-runs/H2: `hunt/test.sh` could fail on a 4-core machine because the first case of `responseValidation.test.ts` also loaded ESLint (5.3 of 5 seconds here). It now loads before the cases, with its own limit; every case keeps the limit of 5 seconds.
- With `SESSION_POLICY=flatten`, an engine that was stopped before 15:55 and started the next day kept its positions for a whole extra session, local and Alpaca. They now exit when the market is open again, as replay already does. 862f5ca, `test_position_whose_session_close_was_missed_exits_on_the_next_bar`, `test_paper_position_whose_session_close_was_missed_exits_when_the_market_opens`.
- An overdue local session exit ignored a stop touched in missed bars when REST failed at the first bar of the morning; it was booked as a session exit at that bar's close. It now waits for the missed bars. 61d441a, `test_missed_session_close_does_not_hide_a_stop_touched_in_the_missed_bars`.
- web-data/H4: an Alpaca account that has only closed trades, as after mapping a legacy trade, could not be selected on /positions, which said "No closed trades yet". 3483b81 and e2bdd8b, `test_account_with_only_closed_trades_can_be_selected`, `opens on an account with positions when no worker of any account was seen`.
- When the engine died between saving a complete entry fill and linking its stop and target to the trade, the position stayed open in the journal after its exit, and new entries stayed blocked at every later start. Rare (two commits milliseconds apart; broker had rejected it for that), but nothing repaired it. 6f577c0, `test_entry_fill_survives_a_kill_after_any_commit`.

## Parked

## Rejected

- A restart could change local trades: 4 runs of 510 bars with 40 random restarts each gave the same signals, trades and capital as without a restart (windows complete; the hole after a real restart is live/D2).
- Lost answers, HTTP 429 and 5xx, killed processes and restarts could duplicate an order or lose a position: about 500 random runs against an asynchronous fake account ended with the journal equal to the account. Only the known states remain: an entry that Alpaca does not know (broker/D1) and an entry canceled after a partial fill (broker/D2).
- Session flatten could leave positions overnight: none left in the simulated sessions, also with failing requests and restarts. It missed the case of an engine stopped across the close (r2, see Settled).
- Changing `BROKER`, `SESSION_POLICY`, `ACCOUNT_NAMESPACE`, the costs, `BAR_LATENESS_SECONDS` or the paper account between restarts could lose, duplicate or misprice a position: over 30 simulated runs of four sessions, one with an early close, with partial fills, lost answers and lost minutes, ended with the shares and P&L of each fake account equal to the journal and no local stop passed over. All but two ran before 61d441a. The P&L of local trades was not recomputed.
- A session exit that fills partly and expires at the bell could be sent twice or not at all: the rest is sent once, for longs and shorts.
- /positions shows an open position of an engine that is not running (after a change of `BROKER` or `ACCOUNT_NAMESPACE`) like any other: the status line on the same page names that engine as "stopped", and its missed bars are checked when it returns. Read in the code, not opened in a browser.
- An entry that is still unfilled when the engine stops under `flatten` would rest overnight and fill at the open: a market order stays unfilled that long only in a trading halt. Read in the code, not run.
- (r3) Another single interruption could lose, duplicate or misprice an order: killed or failed before and after broker calls and after journal connections in five simulated trades (target, stop, session flatten, partial entry at the close, position kept), about 3,770 runs with partial fills and a sample of 500 with fills in one step; also 780 runs with two to five faults and 300 with outages of 3 to 120 calls in a row. The final shares and P&L equal the fake account, except for the fixed case, D5, and faults that lasted past the bell. Points while nothing changes were sampled; one ticker only.
- (r3) An entry that Alpaca rejects after five unknown minutes leaves its signal without a reason: known, see flow-signal under Worth knowing.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 0, dropped 3. Two owner decisions. Settled journal/H1. Checked in Chromium with the real worker and API on a fake account, with a restart. Not checked: a real Alpaca account, live prices on /positions, Firefox, phone sizes.
- r2 2026-12-26: fixed 3, parked 0, handed over 0, dropped 3. Two owner decisions (D3, D4). Lens: rarely used settings, changed between restarts. Settled web-data/H4. The review found that the first fix could hide a stop touched in missed bars, and that a closed-only account could be the default; both fixed. Offline only. Not checked: a real Alpaca account, the pages in a browser, a real stop overnight.
- r3 2026-12-26: fixed 1, parked 0, handed over 0, dropped 2. One owner decision (D5). Lens: interruptions. Offline only, with an invented asynchronous account. Not checked: a real Alpaca account, a real power loss, several tickers interrupted at once, the pages in a browser (no web file changed; their code was read).
