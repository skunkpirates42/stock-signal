# flow-research

## Remaining gaps

## Worth knowing

- The whole flow without edits by hand: `research.py` on the fixture with `--allow-synthetic` and nonzero costs, `research.py --review`, then `ArtifactIndex(db).import_directory(out, synthetic=True)`, where `db` is `demo-artifacts.db` next to the journal that the dashboard reads.
- Data of unknown origin is not declared synthetic, so its bundle cannot be imported. That is on purpose.
- Bundles already in an index keep "accounting version not recorded". Delete `demo-artifacts.db` and import again to see the version.
- `/research` lists results in import order (SQLite rowid), 50 per page. A comparison is split only where a page ends. An unknown cursor answers 404.
- Reviews and imports survive a kill: the review writes its files in the last moment, and an import is one transaction. A killed comparison stays refused by the review, the import and a second run; delete the directory and start again.
- A comparison takes its code identity and dataset digest once, before it loads the data. `run_portfolio` still reads the code again for each replay, but the metadata of `research.py` replaces it.

## For other areas

## Decisions for the owner

- D1 A comparison on real market data can be reviewed but never shown on `/research`: the import accepts only the two reviewed v2 protocol hashes and synthetic bundles, and it has no command. Options: keep; or add an import command that records the owner's explicit label (retrospective) for a new bundle. Recommendation: add the command before the next real comparison.
- D2 "Marked net per session" on a saved result divides by the sessions that have bars, while "Net/session" in `comparison.md` divides by all exchange sessions of the window. Input: invented bars that lack 12 of the 17 sessions of a window; the marked value is 815.85 per session, the realized one 238.02, for total P&L of 4,079 and 4,046. Options: keep; divide both by all sessions; or divide both by covered sessions. Recommendation: covered sessions for both, and show how many are missing.

## Settled

- saved-results/H3: the output of `research.py` on a synthetic feed was refused with "Synthetic import requires an explicit source synthetic declaration", so no new comparison could reach `/research`. The protocol now records `synthetic`. Commit "Import comparisons as research.py writes them", `test_reviewed_comparison_reaches_the_research_api`, `test_data_of_unknown_origin_is_not_declared_synthetic`.
- A comparison whose windows were written as dates (`2026-06-09`, `2026/06/09`) or with a New York offset ran and was reviewed, but its import failed with "Artifact projection fails the A1 schema". Same commit and "Read window times as research.py does", `test_window_times_that_research_accepts_can_be_imported`.
- The saved result page said "No accounting policy version in these saved sources" although the manifest of the run records version 2. Same commit as the first, `test_reviewed_comparison_reaches_the_research_api`.
- With more than 50 saved results (17 windows of a regime comparison and three other comparisons gave 54), pages were filled by random ID, so one comparison was scattered over them, and the last page said "No saved result" for results on another page, without a hint or a way back. The list now keeps import order, such cells say "No saved result on this page", and the last page links to the first. The next item under Parked loses its evidence on changing line order. Seen in Chromium. Commit "Keep a comparison together on /research and stop calling paged results missing", `test_paging_keeps_each_comparison_together_and_in_order`, `does not call a result missing when it is on another page, and links back from the last one`.
- Two comparisons started with the same `--output` (base and adverse in two terminals): both found it empty while they loaded, which takes 35 seconds for 194,000 bars. The second one replaced `protocol.json` and stopped with `FileExistsError`; the first one finished with trades at a spread of 2 and a protocol that said 5. Now the second one is refused and changes nothing. 370e622, `test_second_comparison_cannot_replace_the_costs_a_running_one_recorded`.
- A file edited or committed while a comparison ran changed the revision, source digest and diff digest of its later results, although the code in memory was the old one, so variants of one comparison showed different code on `/research`. A dataset file replaced while it loaded gave the digest of the new file. 4031c7b, `test_files_changed_during_a_comparison_do_not_change_what_it_says_it_ran`.
- After `demo-artifacts.db` was deleted to import again, a running dashboard answered 500 on `/research` and every saved result ("Something went wrong") until an import or a restart. The list is now empty and old results are not found. Seen in Chromium. 323f705, `test_pages_answer_after_the_index_is_deleted_under_a_running_dashboard`.

- The ticker shares under `concentration` in `marked-review.json` (opened from a saved result) did not add up: a ticker's net P&L was divided by the sum over single trades. In a run with five tickers they added up to 0.44, and a ticker that made 32% of the closed P&L showed 14%; a ticker that made all of it could show 9%. They are now shares of the summed net P&L per ticker, closed trades only, and unknown if every ticker nets to zero. Reviews saved before keep the old values. 15e31d2, `test_concentration_shows_how_much_of_the_result_one_ticker_made`.

## Parked

- saved-results/D1 waits for the owner. New evidence from the browser: with a base, an adverse and a regime comparison imported, the values in one cell follow random IDs, so the first line is the adverse one for development/baseline and the base one for holdout/baseline. Reading along one line compares different cost scenarios. Since r2 every cell lists its values in import order, so the lines match again, but nothing names the scenario; two comparisons that differ only in `SESSION_POLICY` are equally alike. Next step: the owner's answer there.

## Rejected

- The cost policy of a synthetic result is named by an ID: the directory name is private on purpose, and the rates stand next to it.
- Gross P&L minus costs differs from net P&L by two cents (427.42, 51.40, 376.04): amounts are rounded per trade.
- `--registration` without `--experiment regime`, and `--min-sessions` without `--review`, are ignored without a message. The output is labelled as the four quality variants and its protocol records no registration and 60 sessions, so nothing false is shown.
- A regime rejection is counted as "quality gate" under "Execution and skip reasons": wording; "Candidate gate checks" next to it names the regime reason.
- The button under the paging note touches the text: appearance only, `research-pagination` in `web/src/styles`.
- Importing one directory twice at the same time shows a raw `IntegrityError` for the second import: nothing is lost or shown twice.
- The same comparison run twice into two directories can be imported twice and then appears twice: these are two comparisons, and their saved files differ.
- (r4) A window that starts between the last bar and the close (17:58Z on an early close) counts that day as a session without trades, which lowers the marked value per session: no usual start time lies there.
- (r4) `cash_equity_status` compares with a fixed limit of 1e-8 dollars: with 5,000 invented trades the rounding error stays below 1e-9.
- (r4) "eligible" signals outnumber the trades when bars are missing (128 and 111): replay keeps the decision as made, see `live/trader.py`.

## Rounds

- r1 2026-12-25: fixed 3, parked 1, handed over 0, dropped 2. Two owner decisions. Three comparisons went through review, import, API and the list in Chromium; one saved result and its 12 artifact links were opened. Marked P&L of a second, 13-session invented dataset equals a separate calculation from its trades. An independent review found that slash dates still failed; corrected. Not checked: the two real v2 bundles and real market data, a review with cash flows, browsers other than Chromium.
- r2 2026-12-26: fixed 1, parked 0, handed over 0, dropped 3. Lens: rarely used options and settings. An invented 37-session dataset with two early closes and a year end ran with flatten and a fee, zero costs, the regime gate, and 17 windows; four more runs of the fixture used the real commands with another account name, `BROKER=alpaca`, flatten and unused options. For the 54 results of the first dataset, realized P&L equals the sum of the saved trades, gross minus costs agrees to within a few cents of rounding, the session counts agree, and every artifact opened. Three saved results and both list pages were opened in Chromium. An independent review broke no fix and found one gap in a test; closed. Not checked: the two real v2 bundles and real market data, marked P&L against a separate calculation (done in r1), browsers other than Chromium, the Playwright suite.
- r3 2026-12-26: fixed 3, parked 0, handed over 0, dropped 2. D1 and D2 are still unanswered. Lens: interruptions. The real commands ran on the fixture: two comparisons at once into one directory, one killed halfway, 20 imports killed (19 before their commit) and 16 reviews killed (4 before they wrote), four imports at once, a source file edited during a run. In Chromium against the real API: import with the page open, API killed, restarted and hung, index deleted and imported again. An independent review broke no fix and found that a test did not cover the git revision and diff; closed. Not checked: the two real v2 bundles and real market data, a full disk, a kill in the instant between the two files of a review, browsers other than Chromium, the Playwright suite.
- r4 2026-12-26: fixed 1, parked 0, handed over 0, dropped 3. D1 and D2 are still unanswered. Lens: fresh eyes. Eight invented comparisons (66 results; overnight and flatten, five cost settings, both experiments, up to 30% missing bars, an early close, a clock change, a year end, windows that meet during a session) went through the real commands. A separate calculation that shares no code with the engine agreed on gate decisions (every 15th for regime), entry prices, costs, realized and marked P&L, both drawdowns, exposure, turnover and sessions; the only difference is the first rejected item of this round. In Chromium, 24 result pages matched the saved files, their artifacts opened, and paging worked. An independent review broke nothing. Not checked: the two real v2 bundles and real market data, a review with cash flows, whether votes and exits themselves are right, browsers other than Chromium, the Playwright suite.
