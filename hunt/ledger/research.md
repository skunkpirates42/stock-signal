# research

## Remaining gaps

## Worth knowing

- `research/shadow.py` hashes itself and six other modules into each run. Any edit to them, even a comment, makes a saved shadow run refuse to resume. No shipped command starts a shadow run; only Python callers and tests do.
- Shadow fills are deliberately frozen at the next completed close (`docs/execution/issue-99-step-2.md`), unlike replay, which fills at the next open. This is not a parity bug.
- Every comparison writes `registered_collection: false` and no accounting coverage, so a review of it can only end as inconclusive, whatever the numbers say.
- The registered feed is not compared with a synthetic or unknown dataset feed, because the shared fixture registration names another feed.
- A registration's `cost_policy_version` is compared with the configured costs only for the two labels frozen in `docs/experiments/cost-evidence.md`. `accounting_policy_version` and `calendar` are free text that nothing compares: no document freezes an accounting label for registrations, and every run uses XNYS.
- Nothing writes `adverse_cost_loss` into a manifest, so a review of a registered run always reports that evidence as missing.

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

## Parked

- A dataset whose holdout alone has 15-minute bars still passes, because `check_replayable` in `backtest.py` judges the whole dataset so that thin symbols are not refused; the holdout then has no trades. It needs a file spliced by hand. Next step if one turns up: ask for one five-minute gap per window.

## Rejected

- A review would fail when no session of a window has bars for every symbol: this needs symbols that never trade on the same day.
- `--min-sessions` with any value but 60 is refused: the criterion is frozen on purpose.
- An interrupted comparison leaves a directory that a second run refuses: intended, and the message says why.
- A cost label with a typing difference, such as `Adverse-Modeled-v1`, is not compared: unknown labels are allowed on purpose.
- The share of missing sessions counts a session with a single bar as present: that is its documented definition, and sparse IEX bars are normal.
- The cost inventory calls a source "missing" when its only file is unreadable: `exclusions` names the file and the reason, as documented.

## Rounds

- r1 2026-12-25: fixed 4, parked 0, handed over 1, dropped 3. Two questions on shadow runs for the owner. Lens: user flows and error paths of comparison, registration, review, shadow and cost inventory. An independent review found one gap in the feed check, unnamed trials in the risk reasons and three weak tests; all are corrected. Not checked: real market data, a successful import of a real comparison, a shadow run on real events, the pages in a browser.
- r2 2026-12-25: fixed 2, parked 1, handed over 0, dropped 3. One owner decision. Lens applied to the bugs of research, replay, accounting and live. Marked P&L of two invented 19-session datasets with gaps (overnight and flatten, two holdouts) equals a separate calculation, and the cost inventory counts their trades correctly. An independent review broke neither fix and found one weak test case and two inexact ledger lines; corrected. Not checked: real market data, a shadow run on real events, the pages in a browser.
