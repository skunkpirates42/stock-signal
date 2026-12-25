# live

## Remaining gaps

## Worth knowing

- `TradingWorker` sets `trader.wall_clock`; a `LiveTrader` used without a worker (replay, direct tests) has none and never expires a decision.
- `tick(ts)` closes buckets and batches only after `BAR_LATENESS_SECONDS`; the worker calls it only when its queue is empty.
- `runtime_status.status` can stay `incomplete` after the close when a symbol's last bucket was dropped. It clears with that symbol's next complete bar. A start in the middle of a bucket also shows it for about five minutes.
- An exception in `process_batch` still loses that batch; this is documented in `docs/execution/issue-98-worker-errors.md`.
- `start-live.sh` waits 30 seconds: the SDK takes up to 10 to close its stream, then `worker.stop()` may join for 15. No automated test covers that number.

## For other areas

## Decisions for the owner

- D1 Local simulator: bars missed while the engine is down, or dropped as incomplete, are never checked against stop and target, so a position can stay open past its stop. Options: (a) keep, exposure is preserved when data is missing; (b) after a restart, check the REST bars since the last observed bar and close at the first touched level; (c) only show a warning on such positions. Recommendation: (b), with an exit reason that marks it as recovered. ANSWER: (b): after a restart, check the REST bars since the last observed bar, close at the first touched level, with an exit reason that marks it as recovered.
- D2 A restart in the middle of a session leaves a hole of one or two bars in every indicator window, because the seed skips the newest bar and the stream misses its first minutes. Options: (a) keep; (b) fetch the missing bars from REST after the first complete live bucket. Recommendation: (b), together with D1. ANSWER: (b): fetch the missing bars from REST after the first complete live bucket, together with D1.

## Settled

- Stopping `start-live.sh` killed the engine without a shutdown, so the status line kept "running" and queued bars were lost. f0ebfdb, 22f8cdb, `test_terminate_signal_records_an_orderly_shutdown`.
- After a slow broker call, or with a lateness above 60 seconds, complete bars were dropped, with their signals and local stop checks. 2e7c0f4, `test_heartbeat_does_not_close_a_bucket_whose_minutes_are_still_queued`, `test_heartbeat_waits_for_lateness_before_dropping_symbols_from_a_batch`.
- After computer sleep or a slow broker, a paper entry went out long after its decision, with old levels. abf219c, `test_alpaca_entry_is_not_sent_long_after_its_decision`.
- During a failure the worker retried five times a second, above the Alpaca request limit, flooded the log, and lost queued bars when recovery raised. 251ea3b, 22f8cdb, `test_unfinished_broker_recovery_is_not_retried_on_every_loop`, `test_failing_heartbeat_keeps_its_interval`, `test_raising_recovery_waits_and_keeps_queued_bars`.
- A symbol with missing minutes showed as "running". e072774, `test_missing_minutes_stay_visible_until_the_symbol_completes_a_bar`.
- A pending paper exit lifted the block for legacy positions of unknown scope, so new entries were allowed. 5c29079, `test_pending_broker_exit_does_not_lift_the_legacy_block`.

## Parked

## Rejected

- An incomplete five-minute bucket produces no bar: intended, `test_incomplete_bucket_does_not_fabricate_bar`.
- Duplicate open positions in one scope stop the start with an error: intended, they need reconciliation.
- Two engines at the same time: README says to run one.
- A position in a ticker that left the watchlist gets no bars: the watchlist is a source constant, not a shipped setting.

## Rounds

- r1 2026-12-25: fixed 6, parked 0, handed over 0, dropped 4. Not checked: a real Alpaca connection, macOS sleep on a real machine, `start-live.sh` end to end.
