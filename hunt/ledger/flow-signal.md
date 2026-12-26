# flow-signal

## Remaining gaps

## Worth knowing

- `signals.skip_reason` is written when the signal is journaled and, for live signals only, again when its entry is dropped later. Replay signals whose entry was dropped keep an empty reason, because research reports count them as "eligible".
- A paper order that Alpaca accepts first and rejects or expires later leaves its signal without a reason; the page then says that the entry has not filled or was dropped, and the status line lists today's refusals.
- The codes of `skip_reason` come from `live/trader.py`; `web/src/lib/skipReason.ts` turns them into text and shows an unknown code as it is.
- H1 below is settled: live fixed it in 8f7cbfe and c3bc157.
- A backfilled row whose answer was refused or cut stays selected, so the next `backfill_reasoning.py` run asks, and pays, for it again.
- An explanation written by a provider is final: `/api/signals/<id>/explain` never asks again. So `signals/llm_synthesis.py` must raise for anything that is not a finished answer; the row then keeps its template text and the button.
- Since r3 the live engine saves a signal with its waiting local entry, and removes that entry with its trade or reason, in one transaction (`transaction` in `db/logger.py`). Everything the thread writes to that journal inside the block joins it; never call a provider or the broker's network there.
- A local entry whose batch failed opens one bar later, if that bar is complete and at most 5 minutes after the decision; otherwise it is dropped as `stale_decision`.

## For other areas

- H1 -> live: the stream is silent for an hour while the engine keeps running (computer sleep, network outage), then bars arrive again. Expected: the missing bars are fetched from REST before the next decision, as D2 in your ledger already decided for a restart. Actual: the hole stays in every window, the status returns to "running" with the first complete bar, and the votes use wrong averages and a wrong VWAP. On synthetic bars, an hour without data in the morning changed the votes in 107 of 288 later decisions of that day and the direction in 60. Build it together with your D1 and D2.

## Decisions for the owner

- D1 The local simulator never enters on the last bar of a session: a LONG or SHORT decided at 15:55 New York time waits for the 15:55 bar and is then dropped, while the Alpaca path sends its order at 15:55. Options: keep; let the simulator fill at the open of the last bar; stop both paths at 15:55. Recommendation: stop both, because a position opened five minutes before the close mostly carries overnight risk. Until then the signal says "the session was over before an entry was possible".
- D2 "Explain with AI" gives the provider 10 seconds. The reason in the code, that the call runs inside the live bar handler, no longer holds: the live loop writes template text only, and the page waits 60 seconds. A model that thinks first may need longer; the page then says that the explanation failed. Options: keep; or raise it to about 45 seconds. Two tests in `tests/test_llm_synthesis.py` fix the value 10. Recommendation: raise it.

## Settled

- web-data/G1 and web-views/G1: /signals showed a LONG or SHORT that was never traded without saying so. In a simulated live run of two sessions 802 of 890 trade signals were not traded, 742 because the ticker already had a position. e390d98, `skipReason.hunt-flow-signal.test.tsx`.
- A local entry that was dropped on the next bar, or a paper entry that placed no order, left its signal in the journal without any reason. e390d98, `tests/test_hunt_flow_signal__skip_reason.py`.
- With `LLM_MODEL` set to a model that thinks first (Claude Haiku 5.5, Sonnet 5 and newer), "Explain with AI" could show a text cut off mid-sentence, which was then saved for good, or fail. The limit of 300 tokens includes the thinking. Unfinished or refused answers are now never saved, here and in `scripts/backfill_reasoning.py`. c10f017, `test_model_that_thinks_first_still_explains_the_signal`, `test_unfinished_text_is_not_saved_as_the_explanation`, `test_backfill_saves_only_finished_text`.
- With `GROQ_MODEL` set to a model outside the qwen family (gpt-oss, Llama), every explanation failed, because `reasoning_effort="none"` was sent to all. c10f017, `test_groq_models_of_other_families_explain_too`, `test_groq_scratchpad_is_not_saved_as_the_explanation`.
- When the journal could not be written halfway through a batch, or the engine died there, a local entry could be lost: its signal stayed on /signals without a trade or a reason. 34935ef, `test_entry_whose_trade_could_not_be_saved_opens_on_the_next_bar`, `test_signal_is_not_journaled_without_the_entry_it_announces`, `test_dropped_entry_whose_reason_could_not_be_saved_gets_it_later`.
- When bars had queued up and the batch completed by a new minute failed, that minute was lost too, so the ticker also missed the next bar with its signal and stop check. 9211e35, `test_failed_batch_does_not_cost_the_minute_that_completed_it`.
- `scripts/backfill_reasoning.py` stopped while it waited for an Anthropic batch (Ctrl-C, sleep, lost connection) lost the paid texts, and the next run paid again. It now prints the command that collects them (`--batch ID`), and a saved batch no longer replaces an explanation that arrived meanwhile. 4381ba5 and e42188e, `test_interrupted_backfill_collects_the_batch_it_already_paid_for`.
- One lost request for the market clock at the start ended the engine, and `start-live.sh` then stopped the API and dashboard too, also with open positions and with `BROKER=local`, which never needs that API. The answer is only printed. Sibling of live's c3cc1b1. ff59be2, `test_lost_market_clock_request_does_not_end_the_start`.

## Parked

## Rejected

- Live minute aggregation could decide differently from replay: 1,336 signals and 88 trades were identical for the same bars.
- /signals could time out on a journal of several years: 474,000 signals answer in at most about 2 seconds, and the page waits 10.
- The session calendar could fail after New Year: 2027 sessions and early closes resolve.
- `SESSION_POLICY=flatten`, another `ACCOUNT_NAMESPACE`, spreads and other lateness values could leave an untraded signal without a reason, or a position open after the close: not in four simulated runs of four sessions, one with an early close.
- The filters of the signal search (every source, ticker, direction, confidence, dates, WAIT, page, snapshot) could disagree with each other: 1,500 random combinations equal an independent filter on 899 rows with mixed time formats.
- `BAR_LATENESS_SECONDS=0` can close a bar before its last minute arrives: the setting asks for exactly that, `.env.example` names 35, and the status says `incomplete`.
- A restart, or a single failed journal connection anywhere in a session, could open a trade or send a paper order twice: not in simulated runs that failed at each connection in turn, local and with a fake Alpaca account.
- A paper signal stays without an order and without a reason when the journal fails between the two (3 of 60 failure points): no order was sent, the status reports the failure, and the page says that the entry may have been dropped without a recorded reason.
- "Explain with AI" pressed again after a reload, while the first request still runs, asks and pays twice: at most one short answer. Read in the code, not run.
- An interrupted Groq backfill loses up to 25 texts: a comment in the script chooses that limit.
- `run_live.py` ends at the start when REST does not answer: it stops with the error before anything trades.
- (r4) Figures or reasons on /signals could differ from what happened: 32 simulated runs of three or four sessions (lost minutes, failing REST, restarts, both session policies, clock change, early closes) and 8 paper runs with asynchronous, refused and rejected orders. Indicators, entry prices, outcomes and skip reasons in the search answer equal an independent calculation; no duplicates. All 785 rows of one run render with a matching tally, ATR arithmetic and missing-trade note.
- (r4) A signal can say "a position in this ticker closed on the same bar" although the stop was touched in an earlier, missed bar: the engine closes it while it handles this bar, and it takes no new entry then on purpose.
- (r4) With `BROKER=alpaca`, a lost account request at the start still ends the engine: without the account ID it cannot know which positions are its own, and the stop and target rest at Alpaca. Read in the code, not run.
- (r4) The default `LLM_MODEL`, Claude Haiku 4.5, might no longer be served: listed as active on 2026-12-10.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 1, dropped 3. Settled the open halves of web-data/G1 and web-views/G1. Checked in Chromium with the real API on a simulated live journal. Not checked: a real Alpaca stream or account, a real LLM provider, macOS notifications, Firefox.
- r2 2026-12-26: fixed 2, parked 0, handed over 0, dropped 3. One owner decision. Lens: rarely used settings and filters. The provider rules come from the documentation in the Groq SDK and from Claude API documentation; the fixes ran only against fakes. Not checked: a real LLM provider, a real Alpaca stream or account, the pages in a browser (no web file changed).
- r3 2026-12-26: fixed 3, parked 0, handed over 0, dropped 5. Lens: interruptions. Failed, and for the local engine also killed, at each journal connection of a simulated session. Not checked: a real power loss, a replay that really holds the lock for 30 seconds, a real Alpaca stream or account, a real Anthropic batch, the pages in a browser (no web file changed). The review found that the first form of the backfill fix could save into the default journal instead of the one named with `--db`, and could replace a newer explanation; both fixed.
- r4 2026-12-26: fixed 1, parked 0, handed over 0, dropped 4. Lens: fresh eyes. No new owner decision; D1 and D2 are still unanswered. Not checked: a real Alpaca stream or account, a real LLM provider, `start-live.sh` end to end, the pages in a browser (no web file changed; rows were rendered in jsdom). The review found that the test missed an HTTP error answer (503), which the SDK raises as a class of its own; added.
