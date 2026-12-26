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
- `above()` in `signals/engine.py` compares a price with an average; votes and regimes both use it. A plain `>` lets float noise decide an exact tie.
- `tests/test_signals.py` pins ties as bearish in three tests (search "tie", "equal"); change them if D2 is answered with neutral.
- The rvol and strength gates equal an independent oracle on 1,980 decisions (no exact tie among them) across DST changes, early closes, holidays and 30% missing bars.
- A replay can hold the write lock of its journal for nearly its whole run (13.8 of 14.3 seconds with eight symbols and five sessions).
- `scripts/backfill_reasoning.py` with the real SDKs against a local fake provider keeps every saved text and can be continued: killed halfway, a full disk, two runs at once, cut results, a batch with failed answers, and 429, 503 and dropped connections. A second Groq run asks only for rows that were not saved, so it pays again for up to 24 lost answers; an Anthropic batch must be collected with `--batch`, because a plain second run pays for all of it again.
- Reading the journal works while a replay of the eight watchlist symbols writes to it (2,145 reads of the backfill's selection during a 48-second replay, none failed or took over 0.01 seconds). The replay commits once per session; in the review's simulation, a session of 24 or more symbols outgrew SQLite's cache and readers got "database is locked" after 5 seconds.
- The regime gate and the engine's `regime` column agree on 648 synthetic decisions with QQQ absent, too short, stopped or full of holes. They differ only when a QQQ close is missing inside a bar, which replay refuses and the live path never builds.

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
- A close exactly equal to its average (a session's first bar that traded at one price, repeating cent prices) could cast a bull vote, or name a BULL or BEAR regime, through float noise alone, and turn a WAIT into a LONG or a SHORT into a WAIT. Ties now always count as not above, as the rule says. Rare on liquid prices (2 false SMA votes in 60,600 synthetic decisions), frequent on thin or low-priced symbols. cb4e244, `test_rounding_noise_on_an_exact_tie_does_not_open_a_long`, `test_equal_averages_are_no_trend_whatever_way_the_float_sum_rounds`, `test_close_equal_to_its_average_is_not_above_or_below_it`.
- `scripts/backfill_reasoning.py` ended in "database is locked" and lost the texts of a paid batch when a replay into the same journal held the write lock for over 5 seconds. It now waits. "Keep a paid backfill when a replay holds the journal's write lock", `test_paid_batch_is_saved_although_a_replay_holds_the_write_lock`. Sibling of the api fix ea8acee.
- `scripts/backfill_reasoning.py --provider groq` with the blank `GROQ_API_KEY=` of `.env.example` told the user for every signal to set `OPENAI_API_KEY`, which does not help. It now names `GROQ_API_KEY`. 7ac6f55, `test_missing_groq_key_is_named`; the Groq loop (rate limit, checkpoint, second run) got its first test, `test_rate_limit_is_waited_out_and_an_interrupt_keeps_the_checkpoint`.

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
- A `~` or an unbraced `$HOME` in `DB_PATH` inside `.env` stays literal: `.env.example` asks for an absolute path.
- A byte order mark before the first `.env` line hides that setting: the shipped file starts with a comment, and the usual editors write none.
- The strength gate can accept exactly equal returns through float noise (AAPL 208.08 to 209.10 against SPY 675.24 to 678.55), although equality should fail: the review found 2 cases in 20 million simulated pairs, and the gate is opt-in.
- The backfill replaced an explanation that "Explain with AI" saved while the batch ran: no longer possible since e42188e, which keeps the saved one.
- `poc.py` ends in "database is locked" when a replay writes to the same journal for over 30 seconds (reproduced): replays have a file of their own by default, its rows are marked `poc` and take no part in trading, and a second start works. At most one paid text is lost.
- The Anthropic SDK sends the creation of a batch again when the connection breaks before the answer, so the backfill can pay for the same batch two or three times (reproduced with a fake server that had accepted the first): without the retry the user would start it again and pay just the same.
- Two backfills at once pay twice, and the second says "updated 60 of 60 rows" although the first had saved them: nobody needs a second run, and every row ends with one complete text.
- A full disk stops a Groq backfill at its next save and loses up to 25 paid texts: they cannot be saved then, and the limit is the one the script chose (flow-signal rejected it for Ctrl-C). An Anthropic batch is collected with the printed command.
- `--resynthesize-template` skips live rows marked "template (fell back from ...)": the engine wrote those only between 2026-08-26 (6d45d79) and 2026-08-28 (cb18543), and "Explain with AI" still works on them.
- A blank `ANTHROPIC_API_KEY` gives "Could not resolve authentication method": generic, but it names the right kind of setting and nothing is saved wrongly.
- A blank `GROQ_API_KEY` beside a filled `OPENAI_API_KEY` does not send the OpenAI key to Groq: checked against a local fake server, no request leaves.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 3, dropped 3. Restarted twice after failed merges, which needed no code change (H3), and a third time when the coordinator reopened the card: merged the newest bug-hunt, reread the area and its callers in live, api and research, found no new bug. The two fixes are unchanged since their independent review, so it was not repeated. Not checked: real provider responses, real market data, the pages in a browser, the network of the machine that ran the merge.
- r2 2026-12-25: fixed 2, parked 0, handed over 1, dropped 5. Looked for the assumptions behind the r1 fixes and the r1 handovers (configured path, missing value read as a real one, confidence equal to agreement) in every file of the area and its callers. Not checked: real provider responses, real market data, the pages in a browser.
- r3 2026-12-26: fixed 2, parked 0, handed over 0, dropped 4. Ran the real code on 20 bar shapes (quiet, crash, gap, halt, thin, penny, pinned, DST, early close, zero volume and others) against exact arithmetic, 24 `.env` variants, and the backfill with the real SDKs against a local fake provider. All bars were synthetic. Not checked: real market data, real provider responses, live against replay on the same bars, the pages in a browser.
- r4 2026-12-26: fixed 0, parked 0, handed over 0, dropped 5. Lens: failures. Ran the backfill through eight interruptions, `poc.py` and the backfill's reads beside a real replay, and the gates on 560 decisions over bars with holes: a new gate that knows only the past, a reused one and a repeated call agreed. No open gaps or handovers were waiting. Not checked: a real provider, Alpaca, real market data, a power loss, `poc.py` on a full disk, the pages in a browser.
- r5 2026-12-26: fixed 1, parked 0, handed over 0, dropped 2. Lens: untested. Measured branch coverage of the area, then ran the branches no test reached: refused settings in `config.py`, the Groq loop, provider keys left blank, the regime gate without a usable QQQ. No open gaps or handovers were waiting. Coverage excludes four slow test files that hit the time limit of the measurement. Not checked: a real provider, Alpaca, real market data, the pages in a browser.
