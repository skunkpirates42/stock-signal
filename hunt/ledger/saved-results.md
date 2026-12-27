# saved-results

## Remaining gaps

## Worth knowing

- The real January-August v2 bundles are not in the repository, so two contract tests skip here. Round 1 used bundles made by `research.py --allow-synthetic` with `synthetic: true` added to `protocol.json` by hand.
- H1 was withdrawn before this round ended (see D3); do not reuse the number.
- Import has no command; it is a Python call (`docs/ui-clarity-plan.md`). Only the two reviewed v2 protocol hashes, or a protocol that declares `synthetic: true`, can be imported. `research.py` declares it for a synthetic feed since flow-research r1; new market data still waits for flow-research/D1.
- Rows already in an index keep the text and IDs of the import that made them. To get the corrected labels, delete `demo-artifacts.db` and import again; it holds nothing else.
- The marked basis says dividends and borrow are excluded. That holds while `research.py` runs replays without cash flows; a review with a nonzero `accounting_equity_delta` would make it wrong.
- `/research` with 50 results of current reviewed bundles is 346 KB; the response limit is 512 KB.

- `validate.py --saved` is tested with an invented bundle in the v2 shape (`tests/test_engine_demo_contract.py`), so a change to `normalize` that breaks it shows up without the real bundles.

## For other areas

- H2 -> web-runs: open an artifact link larger than 1 MiB from `/research/{id}`, for example the trades of a bundle with over about 1,200 trades. The proxy answers 413 with an empty body, so the user gets a blank error page. Expected the page to say that the file is too large to open; it already has `byte_size`.
- H3 -> research: run `research.py --allow-synthetic` on the fixture and import the output with `synthetic=True`. Expected an import; actual "Synthetic import requires an explicit source synthetic declaration", because the protocol only records `allow_synthetic`. If the feed is synthetic, the protocol should also record `synthetic: true`.
- H4 -> run-queue: call `build_replay_request` for the fixture where git cannot be run. `code.revision` is unavailable, as expected, but `code.working_diff_sha256` is available with `e3b0c442...`, the digest of empty output, which is also what a clean tree gives; `/runs/{id}` shows it as "Working diff SHA-256". Expected: unavailable, like the revision. The code is in `demo/replay_catalog.py`; saved results had the same bug, see Settled.
- H5 -> research: run `research.py --review X` while the disk is full (reproduced with a file size limit of 8 KB on the fixture comparison), free space, and run it again. Expected: the second review works, or says that the saved file is incomplete. Actual: the first stops with `OSError` and leaves the first 8 KB of `marked-review.json`; every later one is refused with "Review already exists; preserve the saved results", and the import with "Invalid JSON artifact: marked-review.json". Deleting that file by hand recovers. Writing to a temporary name and renaming it in `analytics/research_review.py` would avoid it.

## Decisions for the owner

- D1 When the base and adverse bundles are both imported, each `/research` cell shows two P&L values and nothing says which cost scenario each has, because the v1 result record has no scenario. Options: (a) leave it, the detail page shows the rates; (b) return a map from result ID to cost policy next to `results` and show it in the cell; (c) add it to the record as schema v2. Recommendation: b, it leaves the v1 record unchanged.
- D2 Saved artifacts over 1 MiB can never be opened. At about 900 bytes per trade, the trades file of a long window passes that. Options: keep the limit and say so in the page (H2), or raise it in `demo/read_service.py`, `web/src/lib/artifact-proxy.ts` and `web/src/lib/demo/server.ts` together. Recommendation: keep it for now.
- D3 The saved result page and the run page show gross P&L and recorded costs under the basis "net of recorded costs", because the frozen contract (`docs/engine-demo/README.md`, metric mapping) keeps the exact saved `metric_basis` on all three amounts. Read literally, the label is wrong for gross and costs. Options: keep the contract, or give both amounts their own basis in `docs/engine-demo/validate.py`, `demo/worker.py` and that table together. Recommendation: give them their own basis.

## Settled

- Importing a bundle after the current `research.py --review` failed with "marked-review.json must be an array"; both saved forms are read now. This is the first half: a new bundle still needs H3, or `synthetic: true` added by hand, before it can be imported at all. Commit "Import bundles reviewed by the current research review", test `test_marked_review_values_are_projected_from_both_saved_forms`.
- A reviewed scenario's cost policy was named by a random import ID, on the detail page and in `/cost-profiles`. It now has the scenario name. Commit "Name a reviewed scenario's cost policy instead of a random ID", test `test_reviewed_scenario_names_its_cost_policy`.
- The first item answers research/H1; its second half was closed by flow-research r1.
- A comparison run without git (for example from a downloaded ZIP) showed revision "unknown" and the digest of an empty diff as recorded values, so its code read as a clean tree. Both are now not recorded; a bundle already in an index keeps the old values until the index is deleted and imported again. Commit "Do not show an unread git state as a known, clean one", test `test_code_state_is_only_known_when_git_was_read`.
- A window written as `2026-06-09T9:30Z`, or a plain date as `requested_start` in the dataset metadata, passed `research.py` but failed its import (no shipped command writes those metadata dates; a user adds them by hand) with "Artifact projection fails the A1 schema". Commit "Import every UTC time that research.py accepts", tests `test_utc_window_times_without_leading_zeros_can_be_imported`, `test_requested_dataset_dates_do_not_block_an_import`.

- Hand-written notes in `bars.meta.json` that `research.py` never reads refused the import of a finished, reviewed comparison: `symbols` as `"SPY,QQQ,AAA"`, with a repeat or null gave "Artifact projection fails the A1 schema"; a request date such as `1767312000` or `first bar` gave "Malformed source artifact". The dataset record now takes the symbols of the run, and dates only when they are an unambiguous ISO range. No page shows either value. Commits "Do not refuse a comparison over notes in its dataset metadata" and "Accept only unambiguous request dates", tests `test_noted_symbols_do_not_block_an_import`, `test_noted_request_dates_are_known_only_when_unambiguous`.

## Parked

## Rejected

- A moved bundle directory cannot be imported again and its artifacts answer 404. Documented fail-closed behavior with a test; deleting the index and importing again recovers.
- A second import after `--review` added a file is refused with "Indexed source artifacts changed". Documented; same recovery.
- `/datasets?limit=N` stops at N without a warning. Needs an artificial limit; the default is 20 and no page calls it.
- A duplicate comparison row raises a raw SQLite error. `research.py` cannot write one.
- An index from before the `projection_sha256` column refuses a repeat import with a wrong reason. No commit in this history lacked that column.
- `/datasets` says that requested bounds are not recorded although the protocol can hold them, and lists the same data once per import. No page calls it, and the README says it reads only the public projections.
- The base and adverse results of one dataset show different dataset IDs. The IDs are opaque on purpose; the equal SHA-256 stands next to them.
- A result with marked values still lists the limitation "not marked to market". The contract keeps saved limitations verbatim, and that line is about the realized values.
- A `dataset_file_sha256` note that is empty or in capitals is refused with "Declared dataset identities disagree". The digest is evidence, and the import fails closed on purpose.
- `/datasets` and `/cost-profiles` do not list everything when an index holds many comparisons. They say so in a warning, and no page calls them.
- (r4) A raw `IntegrityError` when one directory, or a copy of it, is imported twice at once: seen again; flow-research rejected it, because nothing is lost or shown twice and a repeat gives the normal answer.
- (r4) A review that finishes while an import reads the same bundle is left out, and the next import is refused with "Indexed source artifacts changed". Only forced: reading the fixture bundle takes 8 ms. The result is the same as importing before the review, which is documented.
- (r4) Deleting the index under four threads that read it without a pause gives passing SQLite errors ("disk I/O error", "malformed"), also in 4 of 12 imports. With three readers every 50 ms, 10 deletions and imports gave no error and an intact index each time.
- (r4) The read API leaves closing its SQLite connections to Python's garbage collector. At most about 60 files were open in 2,400 requests, so no limit is reached.
- (r5) A symbolic link to a bundle folder is refused with "Artifact directory must be a real directory". Deliberate no-follow check; the message says it, and the real path works, also below a linked parent folder.
- (r5) A repeat import returns the same result IDs in another order than the first one. Nothing reads that order; `/research` pages keep the import order.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 2, dropped 5. A third fix (gross and cost labels) was reverted and became D3. The real v2 bundles were not available. The pages were read as code, not opened in a browser. The 1 MiB case is an estimate from the fixture's trade size.
- r2 2026-12-25: fixed 2, parked 0, handed over 1, dropped 3. Lens: the assumptions behind the review, label, time and accounting-version fixes. Seven real `research.py` comparisons (quality, regime, zero cost, fee only, no trades, no git) went through review, import and the API; the artifacts of 12 results opened. An independent review broke no fix; one duplicate test case was removed. Not checked: the real v2 bundles, the pages in a browser, two imports at once.
- r3 2026-12-26: fixed 1, parked 0, handed over 0, dropped 2. Lens: 26 invented datasets through the real `research.py`, review, import and API: costs, flatten, regime, clock change, early close, year end, thin or missing symbols, extended hours, prices from 0.12 to 720,000, 25 symbols, odd names, eight windows, no trades, date forms and metadata notes. Amounts matched `trades.json` and the review, source pointers resolved, and every artifact opened. 30 bundles (260 results) in one index, imported three at a time, paged completely. 23 more note and date forms were tried by editing one saved bundle. An independent review found that "today" and "09:30 ET" were read as known dates; corrected. Not checked: the real v2 bundles, the pages in a browser, a review with cash flows, files over 1 MiB.
- r4 2026-12-26: fixed 0, parked 0, handed over 1, dropped 4. Lens: failures. No open gaps or handovers were waiting. With the fixture's tree or a real `research.py` comparison of it: 14 imports killed at spread moments and three stopped by a size limit on the index (as a full disk) left all or nothing, and the next import worked; a reader does not wait for a writer; a bundle folder that is away answers "not found" and opens again when it is back; after a broken review file is replaced, the import shows the marked values. No code changed, so there was no fix for a reviewer to break. Not checked: the real v2 bundles, a really full disk, a power loss, the pages in a browser, macOS.
- r5 2026-12-26: fixed 0, parked 0, handed over 0, dropped 2. Lens: untested branches. No open gaps or handovers were waiting. Real `research.py` comparisons of the fixture (quality with review, regime with review, without git), and two of them reshaped as v2 bundles, went through `validate.py --saved`, import and the API: paging with seven page sizes over 24 results, repeat imports, 288 artifacts, 19 import situations (unfinished, half-written, linked, missing or edited files), an artifact changed, restored and moved, a deleted index; every record met the v1 schema and every amount its source. Added tests for the `--saved` check, an unreviewed market comparison and the schema of the API records; each failed under a deliberate break. An independent review found no product bug, two added cases that repeated `tests/test_hunt_flow_research__import.py` (removed) and a thin `--saved` test (extended). Not checked: the real v2 bundles, the pages in a browser, files over 1 MiB, macOS.
