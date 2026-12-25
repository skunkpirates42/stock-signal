# flow-signal

## Remaining gaps

## Worth knowing

- `signals.skip_reason` is written when the signal is journaled and, for live signals only, again when its entry is dropped later. Replay signals whose entry was dropped keep an empty reason, because research reports count them as "eligible".
- A paper order that Alpaca accepts first and rejects or expires later leaves its signal without a reason; the page then says that the entry has not filled or was dropped, and the status line lists today's refusals.
- The codes of `skip_reason` come from `live/trader.py`; `web/src/lib/skipReason.ts` turns them into text and shows an unknown code as it is.

## For other areas

- H1 -> live: the stream is silent for an hour while the engine keeps running (computer sleep, network outage), then bars arrive again. Expected: the missing bars are fetched from REST before the next decision, as D2 in your ledger already decided for a restart. Actual: the hole stays in every window, the status returns to "running" with the first complete bar, and the votes use wrong averages and a wrong VWAP. On synthetic bars, an hour without data in the morning changed the votes in 107 of 288 later decisions of that day and the direction in 60. Build it together with your D1 and D2.

## Decisions for the owner

- D1 The local simulator never enters on the last bar of a session: a LONG or SHORT decided at 15:55 New York time waits for the 15:55 bar and is then dropped, while the Alpaca path sends its order at 15:55. Options: keep; let the simulator fill at the open of the last bar; stop both paths at 15:55. Recommendation: stop both, because a position opened five minutes before the close mostly carries overnight risk. Until then the signal says "the session was over before an entry was possible".

## Settled

- web-data/G1 and web-views/G1: /signals showed a LONG or SHORT that was never traded without saying so. In a simulated live run of two sessions 802 of 890 trade signals were not traded, 742 because the ticker already had a position. e390d98, `skipReason.hunt-flow-signal.test.tsx`.
- A local entry that was dropped on the next bar, or a paper entry that placed no order, left its signal in the journal without any reason. e390d98, `tests/test_hunt_flow_signal__skip_reason.py`.

## Parked

## Rejected

- Live minute aggregation could decide differently from replay: 1,336 signals and 88 trades were identical for the same bars.
- /signals could time out on a journal of several years: 474,000 signals answer in at most about 2 seconds, and the page waits 10.
- The session calendar could fail after New Year: 2027 sessions and early closes resolve.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 1, dropped 3. Settled the open halves of web-data/G1 and web-views/G1. Checked in Chromium with the real API on a simulated live journal. Not checked: a real Alpaca stream or account, a real LLM provider, macOS notifications, Firefox.
