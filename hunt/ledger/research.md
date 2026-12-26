# research

## Remaining gaps

## Worth knowing

- `research/shadow.py` hashes itself and six other modules into each run. Any edit to them, even a comment, makes a saved shadow run refuse to resume. No shipped command starts a shadow run; only Python callers and tests do.
- Shadow fills are deliberately frozen at the next completed close (`docs/execution/issue-99-step-2.md`), unlike replay, which fills at the next open. This is not a parity bug.
- Every comparison writes `registered_collection: false` and no accounting coverage, so a review of it can only end as inconclusive, whatever the numbers say.
- The registered feed is not compared with a synthetic or unknown dataset feed, because the shared fixture registration names another feed.
- A registration's `cost_policy_version` is compared with the configured costs only for the two labels frozen in `docs/experiments/cost-evidence.md`. `accounting_policy_version` and `calendar` are free text that nothing compares: no document freezes an accounting label for registrations, and every run uses XNYS.
- Nothing writes `adverse_cost_loss` into a manifest, so a review of a registered run always reports that evidence as missing.
- `concentration` and `subgroups` of a review use closed trades only; `removal` also values open positions.
- `research/shadow.py` changed in r4 and r5, and `signals/engine.py` (hashed too) changed in cb4e244, so no shadow run saved before that resumes. D1 to D3 lose nothing more by waiting for one common change.
- A shadow runner reads the saved state again before each batch, history load and artifact, but only if another runner changed it. Two runners on one run are safe and equal one runner.
- A review writes `decision-memo.md` first and `marked-review.json` last. A memo without the review file means the review was stopped; run it again.

## For other areas

- H1 -> saved-results: run `research.py --output X`, then `research.py --review X`, then import X. Expected: the marked values are imported. Actual: `ArtifactImportError: marked-review.json must be an array`, because the review writes an object with `schema_version: 2` and the rows under `trials`. The unreviewed directory does not hit this error. Accept both forms in `demo/artifacts.py`. For the new form the source pointer must be `/marked_review/trials/<i>/marked/...`; `normalize` in `docs/engine-demo/validate.py` builds it as `/marked_review/<i>/marked/...`, and `validate.py` also reads the file as an array. No change is needed in research.

## Decisions for the owner

- D1 Shadow runs ignore the price range of a bar that arrives more than 10 minutes late. Reproduced: long at 100, stop 99, a late bar with low 98, next bar at 100; the position stays open with no pending exit, while the same bar on time closes it at the stop. Options: keep; or record the trigger and exit at the next fresh close. Recommendation: record it, before the first real shadow run, because the change makes saved runs refuse to resume.
- D2 A session with a missing middle bar is written twice to `shadow_issues`, once at its last bar and once at the next session. Options: keep; or record each session once. Recommendation: fix together with D1, for the same reason.
- D3 With `SESSION_POLICY=flatten`, a shadow run without the 15:50 batch keeps its position overnight; replay did the same before replay/S1. Reproduced: long opened June 10, batch 15:50 left out, closed at 15:55 on June 11 instead of 15:55 on June 10 or the first chance on June 11. One missing symbol is enough, because the whole batch is refused. Options: keep; or mark the exit as pending at 15:55 and close at the next fresh close. Recommendation: fix together with D1, for the same reason.

## Settled

- A review of a comparison with two or more holdout windows always said "insufficient independent sessions (0 < 60)". 4ae6253, `test_review_counts_sessions_of_every_holdout_window`.
- `comparison.md` and `diagnostics.json` showed an opportunity loss of 0 for strength, rvol and both, even when a gate rejected every candidate. 4292811, `test_quality_gate_rejections_are_not_reported_as_zero`.
- The review of a registered regime run said "risk limits are unset" and never checked them; the measured share of missing sessions was dropped. 94e8daa, `test_review_applies_the_registered_risk_limits`.
- A regime run on other symbols or another feed than registered was saved as the registered evaluation. 4ce23ad, `test_registered_run_refuses_another_universe` and `test_registered_run_refuses_another_feed`.
- `research.py` accepted 15- and 30-minute bars and wrote a normal comparison with zero trades for every variant. d5f5b3d, `test_comparison_refuses_bars_the_engine_cannot_trade`. Sibling of replay/S3.
- A regime run registered with `base-modeled-v1` or `adverse-modeled-v1` was saved as the registered evaluation although the configured costs were others. 8a204f9, `test_registered_run_uses_the_costs_it_registered`. Sibling of the universe and feed checks of r1.
- The review of a window that ends between bars (15:59 New York) left out the last traded bar: the same trades showed a marked P&L of 491 instead of 585. 0321dcb, `test_review_values_every_bar_the_window_traded`.
- `removal.without_best_ticker` in `marked-review.json` took away only the closed P&L of the best ticker, not its open position; a run that lost 10 without it was shown with a gain of 57. f3ac95e, `test_result_without_the_best_ticker_leaves_out_its_open_position`.
- A review stopped by a full disk left half of `marked-review.json`; every retry said "Review already exists; preserve the saved results". Both files are now written whole or not at all. 95900a5, `test_review_stopped_by_a_full_disk_can_be_repeated`. A half file left by older code must still be deleted by hand.
- Two shadow runners on one run (the old one still alive after a restart) overwrote each other: 15 of 30 bars were gone from the state, the open position was lost and opened a second time. b1ee25b, `test_two_runners_on_one_run_keep_one_portfolio`, `test_history_cannot_be_added_after_another_runner_started_the_run`.
- Ctrl-C inside a shadow batch kept its bar in memory; the retry was refused as "out-of-order completed batch", and the event was missing from the run for good. d91695d, `test_batch_stopped_with_ctrl_c_can_be_retried`, `test_history_stopped_with_ctrl_c_can_be_loaded_again`.
- replay/H3 (15-minute bars) was fixed by d5f5b3d, and saved-results/H3 (`synthetic` in the protocol) by flow-research r1. Both are closed. saved-results/H5 (a review stopped by a full disk) was fixed by 95900a5 and is closed too.
- A shadow run refused to resume with "frozen shadow code, configuration, feed, or registration differs" after a change of `DASHBOARD_PORT`, `LLM_MODEL`, `GROQ_MODEL` or an alert setting, which no shadow decision or fill reads. 13b8697, `test_run_resumes_after_a_setting_that_no_shadow_decision_reads_has_changed`, `test_run_refuses_a_changed_setting_that_its_decisions_or_fills_read`.

## Parked

- A dataset whose holdout alone has 15-minute bars still passes, because `check_replayable` in `backtest.py` judges the whole dataset so that thin symbols are not refused; the holdout then has no trades. It needs a file spliced by hand. Next step if one turns up: ask for one five-minute gap per window.

## Rejected

- A review would fail when no session of a window has bars for every symbol: this needs symbols that never trade on the same day. Seen again in r3 with a two-day holdout where two symbols each miss a different full day (`Out of range float values are not JSON compliant: nan`); still not realistic.
- `--min-sessions` with any value but 60 is refused: the criterion is frozen on purpose.
- An interrupted comparison leaves a directory that a second run refuses: intended, and the message says why.
- A cost label with a typing difference, such as `Adverse-Modeled-v1`, is not compared: unknown labels are allowed on purpose.
- The share of missing sessions counts a session with a single bar as present: that is its documented definition, and sparse IEX bars are normal.
- The cost inventory calls a source "missing" when its only file is unreadable: `exclusions` names the file and the reason, as documented.
- A comparison stopped by a full disk must start again from zero, also when only `comparison.json` or `comparison.md` was missing: it fails loudly, and the rule on interrupted comparisons above applies.
- A full disk while `scripts/cost_evidence.py --output` replaces an old report leaves half a report: the command fails visibly and makes it again in a second.

## Rounds

- r1 2026-12-25: fixed 4, parked 0, handed over 1, dropped 3. Two questions on shadow runs for the owner. Lens: user flows and error paths of comparison, registration, review, shadow and cost inventory. An independent review found one gap in the feed check, unnamed trials in the risk reasons and three weak tests; all are corrected. Not checked: real market data, a successful import of a real comparison, a shadow run on real events, the pages in a browser.
- r2 2026-12-25: fixed 2, parked 1, handed over 0, dropped 3. One owner decision. Lens applied to the bugs of research, replay, accounting and live. Marked P&L of two invented 19-session datasets with gaps (overnight and flatten, two holdouts) equals a separate calculation, and the cost inventory counts their trades correctly. An independent review broke neither fix and found one weak test case and two inexact ledger lines; corrected. Not checked: real market data, a shadow run on real events, the pages in a browser.
- r3 2026-12-26: fixed 2, parked 0, handed over 0, dropped 1. No new owner decision; D1 to D3 are still unanswered. Lens: 20 invented five-minute datasets through `run_comparison` and `review` (sparse bars, pre-market bars, New York timestamps, high and low volatility, a missing day, a late listing, halts, DST, early closes, a year change, a stock split, flatten, fees, two holdouts, two symbols), a registered regime run through the command line on the data with halts, nine shadow runs, one of them on three sessions, and the cost inventory of one comparison. Separate calculations of marked P&L, session inventory and the strength and RVOL gates agree, except for the two fixes. Shadow runs restarted every seven batches equal uninterrupted ones, and their RVOL and P&L agree with separate calculations. Not checked: real market data, the pages in a browser, whether the raw split jump should be traded (market-data/D2). An independent review broke the first version of the window fix (a window starting at 15:59 crashed the review) and did not break the second fix; corrected, `test_review_accepts_windows_that_meet_inside_the_last_bar`.
- r4 2026-12-26: fixed 3, parked 0, handed over 0, dropped 2. No new owner decision; D1 to D3 are still unanswered. Lens: failures. A comparison on disks of six sizes, all too small, always failed loudly. Reviews: a full disk, eight killed while writing (seven repeated, one finished), two at once, a locked `run.db`. Shadow runs: a full disk, a locked database, Ctrl-C, and 12 rounds of two processes with one killed each time, all equal to an uninterrupted run (7 of 12 rounds differed on the old code). The cost inventory of an interrupted tree names the broken file. An independent review found that Ctrl-C in `artifact()` could still lose the portfolio after the second fix, and four gaps in the tests; three are closed, 958ab81, `test_artifact_stopped_with_ctrl_c_does_not_lose_the_portfolio`. No test covers the write lock itself: without it two runners at the same instant get an `IntegrityError`, and nothing is lost. Not checked: real market data, power loss, network drives, macOS.
- r5 2026-12-26: fixed 1, parked 0, handed over 0, dropped 0. No new owner decision; D1 to D3 are still unanswered. Lens: branches that no test covers, found with a coverage run of the area's tests. The real commands ran on the fixture: a comparison and its review through `analytics.research_review`, a comparison reviewed through `research.py --review` (no saved file changed), 14 refused registrations, four wrong or repeated calls, and the cost inventory with FILL rows, a quotes file and a missing root; every refusal named its reason and left no output. Totals per side, asset group, best session and best ticker in `diagnostics.json` equal a separate sum of the saved trades. Two shadow runs of six invented sessions over New Year (overnight and flatten) filled at the close of the saved bars, and the flatten run closed its positions at 15:55. `scripts/cost_evidence.py` still has no test: it was only run by hand. Not checked: real market data, the pages in a browser, a review with cash flows (no shipped command writes them).
