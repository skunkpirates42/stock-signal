# signals

## Remaining gaps

## Worth knowing

- All four research gates (strength, rvol, both, regime) gave identical results with and without future bars on 320 synthetic decisions.
- The first two merges of this branch failed only in `web-build`, on Google Fonts (H3), on the machine that runs the coordinator. Accounting, broker and live round 1 have since been merged into bug-hunt, and this branch passes the full test command, web build included, on top of them. If only `web-build` fails again, restarting this card cannot repair it: see H3.
- The live loop writes template text for every signal, so `backfill_reasoning.py` finds nothing in its default mode; new rows need `--resynthesize-template`.
- `skip_reason` can be overwritten by portfolio state; `invalid` inside `indicators_json` is the reliable mark of a signal without votes.
- Indicators and votes equal an independent recomputation from the definitions (408 windows of synthetic bars, no mismatch).
- With 30% of the index bars missing, the `regime` column and the regime gate named the same regime on all 697 candidates (the column is empty where the gate says UNKNOWN).
- In `config.py` a blank `BROKER`, `ACCOUNT_NAMESPACE`, `LLM_PROVIDER`, `SESSION_POLICY` or number stops the start with an error; other blank settings mean unset.

## For other areas

- H1 -> web-views: a LONG with 4 of 6 votes and volume ratio 0.5 is stored with confidence 0.6167; expected the meter to show the vote threshold as cleared, actual `ConfidenceMeter` compares the volume-adjusted value with 0.62 and shows it as not cleared (70 of 177 actionable signals on synthetic bars).
- H2 -> web-views: a WAIT row with `"votes": {}, "invalid": ["vwap"]` in `indicators_json`; expected the panel to say that no votes were cast, actual `RationalePanel` says "indicator agreement fell short of the threshold" and that confidence includes a volume modifier.
- H3 -> web-shell: `pnpm build` while fonts.gstatic.com does not answer; expected a build that does not depend on a font download, actual exit 1 with `module-not-found` for `next/font/google` from `web/src/styles/fonts.ts`. Reproduced on a clean copy of origin/bug-hunt at 462d986 with only that host refused (blocking fonts.googleapis.com also fails, with another message); the same copy builds with the network. Next step: serve the three font families from local files.
- H4 -> journal: `scripts/tag_existing_sources.py` with `{"table": "trades", "id": 1, "source": "live", "backend": "local", "account": "local", "evidence": "..."}` for a trade saved with account `''` (a blank `ACCOUNT_NAMESPACE` before r2); expected the blank account to count as unknown and accept the mapping, actual "Mapping conflicts with existing provenance", so the engine's block on that open position has no supported repair.

## Decisions for the owner

- D1 docs/research-notes.md says an explicit `DB_PATH` overrides both the live and the replay database, but config.py and .env.example keep `BACKTEST_DB_PATH` separate. Options: correct the note, or make replay follow `DB_PATH`. Recommendation: correct the note, because separate files keep replays out of the live journal.
- D2 The four two-way votes count an exact tie (close equal to SMA20, MACD equal to 0) as bearish, so a completely flat series casts 4 bear votes. Options: keep, or vote neutral on a tie. Recommendation: neutral, tested as a separate experiment because it changes the votes.

## Settled

- `scripts/backfill_reasoning.py` ignored `DB_PATH`: with another database configured it created an empty papertrader.db in the current directory and crashed, or would have rewritten the wrong journal. Fixed in 1f736b4, test `test_default_database_follows_the_configured_path`.
- A bar whose indicators could not be computed (a replay session that opens on a zero-volume bar has no VWAP) was explained as "indicators are split (0 / 0 / 6 neutral)", and the LLM was asked which votes disagreed. Fixed in 00c4a12, test `test_missing_vwap_is_not_explained_as_a_split_vote`.
- A blank `ACCOUNT_NAMESPACE=` in `.env` stored positions without an account; after the next restart the local engine refused every entry with "Legacy open positions have unknown execution scope". Now every program refuses a blank name at start; falling back to `local` would silently orphan positions and P&L already saved under the blank name. A blank `LLM_MODEL` or `GROQ_MODEL` means the default model (no test). 16ab89d and "Refuse a blank account namespace instead of renaming it", `test_blank_account_namespace_is_refused_before_a_position_is_saved_under_it`.
- `scripts/backfill_reasoning.py` with a mistyped `--db`, or before the first live run, ended in a traceback "no such table: signals" and left an empty database file. c09378c, `test_missing_database_is_refused_without_creating_it`.

## Parked

## Rejected

- `poc.py` would crash while printing a signal without a volume ratio: neither the synthetic bars nor the regular-hours Alpaca fetch of 120 bars produces one.
- `_last` could reuse an older value when the newest close is missing: replay rejects missing prices and the live path never builds such bars.
- `--limit 0` in the backfill selects every row: nobody asks for zero rows.
- "4 bullish vs 0 bearish votes give 72% confidence" leaves out the volume modifier (4 of 6 is 67%): the panel beside the text on /signals names the modifier.
- A relative `DB_PATH` in `.env` follows the current directory: `.env.example` asks for an absolute path, and `start-live.sh` changes to the repository first.
- `--resynthesize-template` skips template rows without a `synthesis_source`, although a comment in the script mentions them: their origin is unknown and must not be overwritten.
- Raw bars across a stock split distort votes and ATR (ATR near 70% of the price on the first bar): already market-data/D2.
- `classify(None)` returns CHOPPY for a missing SPY: no caller passes None; the engine stores no regime and the gate says UNKNOWN.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 3, dropped 3. Restarted twice after failed merges, which needed no code change (H3), and a third time when the coordinator reopened the card: merged the newest bug-hunt, reread the area and its callers in live, api and research, found no new bug. The two fixes are unchanged since their independent review, so it was not repeated. Not checked: real provider responses, real market data, the pages in a browser, the network of the machine that ran the merge.
- r2 2026-12-25: fixed 2, parked 0, handed over 1, dropped 5. Looked for the assumptions behind the r1 fixes and the r1 handovers (configured path, missing value read as a real one, confidence equal to agreement) in every file of the area and its callers. Not checked: real provider responses, real market data, the pages in a browser.
