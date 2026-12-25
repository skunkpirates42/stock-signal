# saved-results

## Remaining gaps

## Worth knowing

- The real January-August v2 bundles are not in the repository, so two contract tests skip here. Round 1 used bundles made by `research.py --allow-synthetic` with `synthetic: true` added to `protocol.json` by hand.
- Import has no command; it is a Python call (`docs/ui-clarity-plan.md`). Only the two reviewed v2 protocol hashes, or a protocol that declares `synthetic: true`, can be imported. `research.py` writes neither for a new run (H3).
- Rows already in an index keep the text and IDs of the import that made them. To get the corrected labels, delete `demo-artifacts.db` and import again; it holds nothing else.
- The marked basis says dividends and borrow are excluded. That holds while `research.py` runs replays without cash flows; a review with a nonzero `accounting_equity_delta` would make it wrong.

## For other areas

- H1 -> run-queue: complete any replay, then read its result. `demo/worker.py` gives `gross_pnl` and `recorded_costs` the basis "Realized closed trades; net of recorded costs; ...". Expected a gross basis and a cost basis, as `normalize` in `docs/engine-demo/validate.py` now writes.
- H2 -> web-runs: open an artifact link larger than 1 MiB from `/research/{id}`, for example the trades of a bundle with over about 1,200 trades. The proxy answers 413 with an empty body, so the user gets a blank error page. Expected the page to say that the file is too large to open; it already has `byte_size`.
- H3 -> research: run `research.py --allow-synthetic` on the fixture and import the output with `synthetic=True`. Expected an import; actual "Synthetic import requires an explicit source synthetic declaration", because the protocol only records `allow_synthetic`. If the feed is synthetic, the protocol should also record `synthetic: true`.

## Decisions for the owner

- D1 When the base and adverse bundles are both imported, each `/research` cell shows two P&L values and nothing says which cost scenario each has, because the v1 result record has no scenario. Options: (a) leave it, the detail page shows the rates; (b) return a map from result ID to cost policy next to `results` and show it in the cell; (c) add it to the record as schema v2. Recommendation: b, it leaves the v1 record unchanged.
- D2 Saved artifacts over 1 MiB can never be opened. At about 900 bytes per trade, the trades file of a long window passes that. Options: keep the limit and say so in the page (H2), or raise it in `demo/read_service.py`, `web/src/lib/artifact-proxy.ts` and `web/src/lib/demo/server.ts` together. Recommendation: keep it for now.

## Settled

- Importing a bundle after the current `research.py --review` failed with "marked-review.json must be an array"; both saved forms are read now. Commit "Import bundles reviewed by the current research review", test `test_marked_review_values_are_projected_from_both_saved_forms`.
- The saved result page showed gross P&L and costs under "net of recorded costs". Commit "Stop labelling saved gross P&L and costs as net of costs", test `test_gross_and_cost_amounts_are_not_labelled_net_of_costs`.
- A reviewed scenario's cost policy was named by a random import ID, on the detail page and in `/cost-profiles`. It now has the scenario name. Commit "Name a reviewed scenario's cost policy instead of a random ID", test `test_reviewed_scenario_names_its_cost_policy`.

## Parked

## Rejected

- A moved bundle directory cannot be imported again and its artifacts answer 404. Documented fail-closed behavior with a test; deleting the index and importing again recovers.
- A second import after `--review` added a file is refused with "Indexed source artifacts changed". Documented; same recovery.
- `/datasets?limit=N` stops at N without a warning. Needs an artificial limit; the default is 20 and no page calls it.
- A duplicate comparison row raises a raw SQLite error. `research.py` cannot write one.
- An index from before the `projection_sha256` column refuses a repeat import with a wrong reason. No commit in this history lacked that column.

## Rounds

- r1 2026-12-25: fixed 3, parked 0, handed over 3, dropped 5. The real v2 bundles were not available. The pages were read as code, not opened in a browser. The 1 MiB case is an estimate from the fixture's trade size.
