# journal

## Remaining gaps

## Worth knowing

- `start-live.sh` starts the API and the engine at the same moment; both call `init_db`. A migration holds the write lock from its first read to the commit, and an interrupted one rolls back. Since r3 a journal with a complete, writable schema is only read.
- Reading beside a replay works while its uncommitted day fits SQLite's page cache (about 2 MB). Above that SQLite locks readers out as well: with 60 symbols a start waited 5.4 seconds and then succeeded. The default 8 symbols stay far below.
- The remote Turso probe was not run (no network, no credentials). The local probe passes.
- Accounting postings and coverage are reachable only through `run_portfolio` arguments; no command or page supplies them.
- `tag_existing_sources.py` works on one transaction; a dry run applies everything and rolls back (it still adds missing columns, as every start does). A known Alpaca account comes from `broker_observations`; a well-formed account ID is always accepted, because it may belong to an older paper account.
- A journal with the very first schema (b58a55e) was migrated, mapped, closed by the local engine and read through the API without a problem.
- A new table or index belongs in `TABLES`, a new signal or trade column in `SIGNALS` or `TRADES`: `_is_current` derives from them whether a migration is needed. A new column on any other table is added by neither.
- Journals written by the backtest of each of the seven historical versions of `db/logger.py` (b58a55e to f883b49) open with the current API, engine and report, and every old value is unchanged.
- A mapping applied while the engine runs lifts the entry block only at the engine's next start. The local engine manages the position from its next start or worker recovery.
- On a full disk every write to the journal ends with "database or disk is full", nothing is half saved, and a start on a journal with the current schema still works. A new journal needs about 112 KB. After space is free the same process goes on.

- r5: the Turso contract also passes with the real `libsql` 0.1.11 driver on local files (three runs, each with a resume). The remote service is still untested.
- r5: a journal of one year (156,000 signals, 2,800 trades, 160 MB) is fast enough: the slowest page request took 0.3 seconds.
- r5: beside a replay on the same journal the mapping tool can still end with "database is locked", because it waits only 5 seconds. Nothing is changed and a repeat works.
- r5: these lines can be broken without a failing journal test, for a reason: `remaining_shares` and `account` defaults in `trade_values` and `remaining_shares=0` in `close_values` (the local broker supplies the same values), the `WHERE` of `trade_entry_order` (SQLite treats NULLs as distinct), `os.access` in `init_db` (root ignores file modes). `transaction` is covered by `test_hunt_flow_signal__interrupted.py`.

## For other areas

- H1 -> broker: settled by flow-order in 0d866c8 (flow-order.md names it).
- H2 -> replay: settled by replay in c6e7189 (its S14): it pauses after each day's commit. Checked again in r5 with 8 invented symbols and about 7 weeks: 17 of 17 heartbeats were saved, the longest wait was 6.9 seconds.

## Decisions for the owner

- D1 `tag_existing_sources.py` requires evidence for each mapping but only prints it; the journal keeps no record of why a row changed scope. Options: keep printing, or store mapping, evidence and time in a new table. Recommendation: store it.

## Settled

- First start, or first start after an upgrade, could end with "duplicate column name" and all services stopped, because the API and engine migrated the same journal at once. dc835ea, `test_two_services_can_initialize_the_same_journal_at_once`.
- A legacy mapping with backend "paper" or the literal "unknown" was accepted: the engine's block on unknown positions disappeared and no engine managed the open position. 3d239d7 and a7195e0, `test_mapping_to_a_scope_no_engine_restores_keeps_execution_blocked`.
- G1: settled without restoring 3d3f6fc; the broker reads a missing remaining quantity as the original one (flow-order, 0d866c8).
- signals/H4: an open position saved under a blank account blocked every entry, and the mapping was refused as a conflict. A blank value now counts as unknown. 6f9b95d, `test_position_saved_under_a_blank_account_can_be_mapped`.
- An open position could still be mapped to an account that no engine restores: the documented "local" while `ACCOUNT_NAMESPACE` has another name, or an Alpaca account number, status text or misspelled ID. The block disappeared, nobody managed the position, and a second mapping was refused. 6f9b95d and 7129063, `test_mapping_to_a_scope_no_engine_restores_keeps_execution_blocked`.
- After a legacy trade was mapped, /signals said that no trade was linked to its signal, because the signal kept an unknown scope. The signal now gets the same scope where its own is unknown and ticker and direction match. 6f9b95d, `test_mapped_trade_stays_linked_to_the_signal_that_opened_it`. For trades mapped earlier, run the same mapping again.
- A mistyped `--db` left an empty database and said "Mapped row does not exist". 6f9b95d, `test_mapping_a_mistyped_database_creates_nothing`.
- A dry run accepted a file whose items contradict each other. 7129063, `test_dry_run_reports_items_that_contradict_each_other`.
- api/H4: the API could not start on a journal while a replay was writing to it; it waited 30 seconds and ended with "database is locked". 1707cd1, `test_a_service_starts_while_a_replay_writes_to_the_same_journal`. A journal the user may not write still stops the start (checked by hand as an ordinary user; root ignores file modes, so there is no test).

## Parked

## Rejected

- Mapping two open positions of one ticker to the same scope stops the engine at start: it says that they need reconciliation, and an engine blocked by unknown positions cannot open the second one itself.
- Equal cash amounts written "5" and "5.00" for one payment count as a conflict: no shipped feature supplies such postings.
- PoC signals have no backend or account: the /signals search filters by source only, which is set.
- `ACCOUNT_NAMESPACE=all` or `unknown` would act as a filter word in `scope_sql`: nobody names an account like that.
- Reads followed by writes in `record_cashflow_posting` are not one locked transaction: only one replay writes to its run, and no shipped feature supplies postings.
- A remote Turso probe that fails between its two databases can neither resume nor start again there: its README asks for disposable databases, and new ones work.
- A replay run with aa3ab66 saved its trades as live, and the mapping refuses to change a known source: that commit was current for about two hours, and earlier journals have no source and can be mapped.
- A mapping file with a byte order mark, a single object instead of a list, or no ID ends with a Python traceback: nothing is changed and the message names the cause.
- A numpy integer would be stored as a blob: no shipped caller passes one (all columns of eight replays and eight live simulations checked).
- (r4) An interruption could leave a half migrated, half mapped or damaged journal: processes killed before each SQL statement of a migration (57) and of a mapping of two trades (13) left all or nothing, and the same command then succeeded.
- (r4) Writers with short transactions could lose a write, deadlock or fail with "database is locked" (a replay is different, see H2): two engine-like writers, the mapping tool and a starting service on one file for 35 seconds, no error, no signal without its trade, longest wait 4.1 seconds.
- (r4) A replay killed, stopped with Ctrl-C or out of disk space could spoil the next one: 8 interrupted runs and one full disk stayed marked unfinished, and each of the 8 repeats in the same file gave 30 trades and +732.78.
- (r4) A killed Turso client could block or duplicate a job: killed before each statement of migrate, submit, claim and complete (29) on local files; after one kill, repeating the call or recovering the lease finished the job once. Two expired attempts end a job as failed, as documented.
- (r5) A mapping that gives an open position a wrong account and no backend cannot be corrected later, because a known value is never replaced: an account without its backend is no realistic evidence, and entries stay blocked meanwhile.

## Rounds

- r1 2026-12-25: fixed 2, parked 0, handed over 1, dropped 3. One gap left (G1). Lens: user flows and error paths. Not checked: remote Turso, a real old journal file, disk-full behavior.
- r2 2026-12-25: fixed 5, parked 0, handed over 0, dropped 3. Settled G1 and signals/H4. Assumptions traced: a check and its write are safe apart, a valid-looking scope is one an engine restores, each row is mapped alone, a missing value is NULL. Not checked: remote Turso, a real old journal file, disk-full behavior, a real Alpaca account, the pages in a browser.
- r3 2026-12-26: fixed 1, parked 0, handed over 0, dropped 3. Settled api/H4. Lens: 20+ real inputs: seven historical journals, eight data sets through replay and live simulation with random restarts, unusual paths, nine mapping files, 60 starts at once, a start beside a real replay, the local Turso probe. Not checked: remote Turso, the owner's own journal, disk-full behavior, a real Alpaca account, the pages in a browser.
- r4 2026-12-26: fixed 0, parked 0, handed over 1, dropped 4. Lens: failures. No open gaps or handovers were waiting. Ran kills, a real full disk (a small tmpfs), competing processes and an engine that cannot save an exit until space returns. Not checked: remote Turso, a real power loss, the owner's own journal, a real Alpaca account. The review corrected three entries and found H2.
- r5 2026-12-26: fixed 0, parked 0, handed over 0, dropped 1. Settled H2. Lens: untested branches. Branch coverage of the whole backend suite, then 31 deliberate breaks of reachable lines: 15 that no journal test noticed are now caught (upgrade of a nearly complete journal, data time across heartbeats, the mapping command, mapping in steps and for old accounts, refusals of the remote Turso probe). Not checked: remote Turso, the owner's own journal, a real Alpaca account, the pages in a browser, accounting branches that no shipped feature reaches. The review found one test that passed for the wrong reason; it was corrected.
