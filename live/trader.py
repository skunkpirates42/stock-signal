"""Shared chronological bar pipeline and live minute aggregation.

Local entries use the next observed five-minute bar's open, including entry-bar
protection. Bars are processed after completion; fills are simulated. Stop/target
exits fill on the touching bar at the level, or its open when gapped past that level,
with stop-first ties. Session flatten uses observed closes. Alpaca executes
asynchronously at confirmed market fills.
"""

import json
import logging
import time
from collections import deque
from datetime import datetime, timezone

import pandas as pd

import config
from app_logging import log_event
from data.sessions import entry_cutoff, flatten_due, in_regular_hours, session_bounds, utc
from data.source import get_bars
from data.splits import position_split, reject_split_window, split_between
from db.logger import (
    _connect,
    close_trade,
    init_db,
    load_open_positions,
    log_signal,
    log_trade_open,
    realized_pnl,
    save_position,
    set_skip_reason,
    set_status,
    transaction,
)
from signals.engine import generate_signal
from signals.indicators import compute_indicators
from signals.llm_synthesis import synthesize
from signals.regime import classify
from trades.executor import PaperBroker
from trades.tracker import check_exit

logger = logging.getLogger(__name__)

BARS_PER_SESSION = 78

# An entry is executable only this long after the bar that decided it.
MAX_ENTRY_DELAY = pd.Timedelta(minutes=5)

# Once failed requests took this long, a batch or the start asks REST for no further symbol: stop checks
# and decisions wait for these requests, and an unanswered one alone takes 10 seconds.
FAILED_FILL_SECONDS = 10


def floor_5min(ts):
    return ts.replace(minute=ts.minute // 5 * 5, second=0, microsecond=0)


class LiveTrader:
    def __init__(
        self,
        symbols,
        db_path=None,
        window_size=120,
        source="live",
        broker=None,
        run_id=None,
        gate=None,
        evaluation_start=None,
        indicator_cache=None,
    ):
        self.symbols = sorted(symbols)
        self.db_path = db_path or config.DB_PATH
        self.window_size = window_size
        self.source = source
        self.run_id = run_id
        self.gate = gate
        # Optional cache scoped to one immutable research dataset and configuration.
        self.indicator_cache = indicator_cache
        self.evaluation_start = utc(evaluation_start) if evaluation_start else None
        self.windows = {s: deque(maxlen=window_size) for s in self.symbols}
        self.buckets = {s: None for s in self.symbols}
        self.bar_count = {s: 0 for s in self.symbols}
        self.last_minute = {}
        self.last_closed = {}
        self.pending = {}
        self.ready = {}
        self.incomplete = set()  # symbols whose recent bars were dropped or are absent
        self.first_tick = None
        self.processed = {}
        self.seeded = False
        self.unfilled_gaps = set()  # symbols whose window may miss bars that REST can supply
        self.gap_through = {}
        self.fill_failed_at = {}  # monotonic time of each symbol's last failed request
        self.watermark = None
        self.worker_error = None
        self.worker_failure_count = 0
        self.worker_recovery_required = False
        self._last_logged_execution_state = None
        self.on_event = None
        # Set by the live worker only; replay has no wall clock.
        self.wall_clock = None
        init_db(self.db_path)
        self.broker = broker or self._rebuild_broker()
        self.scope = f"{source}:{'alpaca' if self.is_alpaca else 'local'}:{self.broker.account}"
        if source == "live" and not self.is_alpaca:
            with _connect(self.db_path) as conn:
                self.pending = {
                    r["ticker"]: json.loads(r["payload_json"])
                    for r in conn.execute(
                        "SELECT * FROM local_pending WHERE scope=?", (self.scope,)
                    )
                }
        self.legacy_blocked = (
            self.broker.blocked if self.broker.blocked and "Legacy" in self.broker.blocked else None
        )

    @property
    def is_alpaca(self):
        return hasattr(self.broker, "reconcile")

    def _rebuild_broker(self):
        if config.BROKER == "alpaca" and self.source == "live":
            from trades.alpaca_broker import AlpacaBroker

            broker = AlpacaBroker(db_path=self.db_path)
            broker.reconcile()
        else:
            broker = PaperBroker(
                starting_capital=config.STARTING_CAPITAL
                + realized_pnl(
                    self.db_path, self.source, "local", exact_account=config.ACCOUNT_NAMESPACE
                )
            )
            for row in load_open_positions(
                self.db_path, self.source, "local", exact_account=config.ACCOUNT_NAMESPACE
            ):
                if row["ticker"] in broker.open_positions:
                    raise RuntimeError("Duplicate scoped open positions require reconciliation")
                row.update(
                    db_id=row["id"],
                    status="OPEN",
                    pending_exit=json.loads(row["state_json"] or "null"),
                )
                broker.open_positions[row["ticker"]] = row
        ambiguous = [
            p
            for p in load_open_positions(self.db_path)
            if p["source"] in (None, "live") and (not p["backend"] or not p["account"])
        ]
        if ambiguous:
            broker.blocked = (
                "Legacy open positions have unknown execution scope; reconcile explicitly"
            )
        return broker

    def seed(self):
        """Load the history. A symbol whose request fails is filled with its first live bar."""
        failed = None
        lost = 0.0
        # Open positions first: a stop may have been touched while the engine was off.
        for s in sorted(self.symbols, key=lambda s: (not self.broker.has_open(s), s)):
            if lost >= FAILED_FILL_SECONDS:
                self.incomplete.add(s)
                continue
            started = time.monotonic()
            try:
                records = self._completed_history(s)
            except Exception as exc:
                failed = exc
                lost += time.monotonic() - started
                self.incomplete.add(s)
                self._log_unfilled(s)
                continue
            if self._history_covers_exit(s, records):
                self._exit_on_missed_bars(s, records)
            else:
                self.incomplete.add(s)
            self.windows[s] = deque(records, maxlen=self.window_size)
            if records:
                self.last_closed[s] = records[-1]["timestamp"]
        if failed and self.incomplete.issuperset(self.symbols):
            raise failed  # nothing works: say so instead of starting without any history
        self.seeded = True
        self.unfilled_gaps = set(self.symbols)

    def _log_unfilled(self, symbol):
        log_event(
            logger,
            "bar_gap_unfilled",
            logging.WARNING,
            exc_info=True,
            scope=self.scope,
            ticker=symbol,
        )

    def _completed_history(self, symbol):
        cutoff = utc(datetime.now(timezone.utc)) - pd.Timedelta(seconds=config.BAR_LATENESS_SECONDS)
        df = get_bars(symbol, self._history_length(symbol))
        # REST timestamps carry alpaca-py's TzInfo; mixing it with live bars' stdlib UTC breaks indicators.
        records = [{**r, "timestamp": utc(r["timestamp"])} for r in df.to_dict("records")]
        completed = [
            r
            for r in records
            if in_regular_hours(r["timestamp"])
            and r["timestamp"] + pd.Timedelta(minutes=5) <= cutoff
        ]

        if completed:
            reject_split_window(symbol, completed[0]["timestamp"], cutoff)
        return completed

    def _history_length(self, symbol):
        """Enough bars for the indicators and for every bar an open position may have missed."""
        position = self.broker.open_positions.get(symbol)
        since = position and (position.get("observed_at") or position.get("entry_at"))
        if not since:
            return self.window_size
        days = (datetime.now(timezone.utc).date() - utc(since).date()).days + 1
        return max(self.window_size, BARS_PER_SESSION * days)

    def _gap_before(self, symbol, ts):
        """True if the window ends before the session bar that precedes `ts`.

        Silence, lost minutes and failed batches all leave such a gap in a running engine.
        """
        if not self.seeded:  # replay and direct use have no REST history to ask for
            return False
        window = self.windows[symbol]
        return not window or utc(window[-1]["timestamp"]) < self._previous_bar(ts)

    @staticmethod
    def _previous_bar(ts):
        day = opened = session_bounds(ts)[0]
        while ts == opened:  # the bar before the open is the last one of the previous session
            day -= pd.Timedelta(days=1)
            earlier = session_bounds(day)
            ts = earlier[1] if earlier else ts
        return ts - pd.Timedelta(minutes=5)

    def _history_covers_exit(self, symbol, history, until=None):
        position = self.broker.open_positions.get(symbol)
        if self.is_alpaca or not position:
            return True
        pending = position.get("pending_exit") or {}
        boundary = utc(pending["bar_at"]) if pending.get("bar_at") else until
        if boundary is None:
            return True
        if until is not None and boundary > until:
            return False
        required = self._previous_bar(boundary)
        cached = {utc(bar["timestamp"]) for bar in self.windows[symbol]}
        while required in cached:
            required = self._previous_bar(required)
        if position.get("observed_at") and required <= utc(position["observed_at"]):
            return True
        if position.get("entry_at") and required < utc(position["entry_at"]):
            return True
        return any(bar["timestamp"] >= required for bar in history)

    def _fill_gaps(self, symbols, until):
        """Fill what REST supplies; after long failures the rest waits for the next bar."""
        recovered = set()
        lost = 0.0
        # The longest-ago failure first, so that one bad symbol cannot starve the others;
        # then open positions, because a stop may have been touched in their missed bars.
        order = sorted(
            self.unfilled_gaps.intersection(symbols),
            key=lambda s: (self.fill_failed_at.get(s, 0), not self.broker.has_open(s), s),
        )
        for symbol in order:
            if lost >= FAILED_FILL_SECONDS:
                break
            started = time.monotonic()
            if self._fill_gap(symbol, until):
                recovered.add(symbol)
            if symbol in self.unfilled_gaps:
                self.fill_failed_at[symbol] = time.monotonic()
                lost += self.fill_failed_at[symbol] - started
            else:
                self.fill_failed_at.pop(symbol, None)
        return recovered

    def _fill_gap(self, symbol, until):
        """Add the bars the engine missed before `until`. True if one closed a position."""
        try:
            history = self._completed_history(symbol)
        except Exception:
            self._log_unfilled(symbol)
            return False
        history = [bar for bar in history if bar["timestamp"] < until]
        if history and split_between(symbol, history[0]["timestamp"], until):
            return False
        if not self._history_covers_exit(symbol, history, until):
            return False
        # Sparse symbols can have no trades in a bucket. Wait for REST to reach the gap.
        required = self.gap_through.get(symbol)
        if required is None or any(bar["timestamp"] >= required for bar in history):
            self.gap_through.pop(symbol, None)
            self.unfilled_gaps.discard(symbol)
        window = self.windows[symbol]
        by_time = {bar["timestamp"]: bar for bar in history}
        by_time.update(
            (utc(bar["timestamp"]), bar) for bar in window if utc(bar["timestamp"]) < until
        )
        chronological = [by_time[ts] for ts in sorted(by_time)]
        self.windows[symbol] = deque(chronological, maxlen=self.window_size)
        return self._exit_on_missed_bars(symbol, chronological)

    def _exit_on_missed_bars(self, symbol, bars):
        """Close a local position at the first level touched by a bar the engine never saw."""
        position = self.broker.open_positions.get(symbol)
        if self.is_alpaca or self.source != "live" or not position:
            return False
        if bars and self._position_crosses_split(symbol, bars[-1]["timestamp"]):
            return False
        pending = position.get("pending_exit") or {}
        deferred_at = utc(pending["bar_at"]) if pending.get("bar_at") else None
        for bar in self._unobserved(position, bars):
            ts = utc(bar["timestamp"])
            if deferred_at is not None and ts >= deferred_at:
                break
            self._observe(position, ts)
            trigger = check_exit(position, bar)
            if trigger:
                self._close_local(
                    symbol,
                    self._gapped_price(position, bar, trigger),
                    trigger["outcome"],
                    f"recovered_{trigger['reason']}",
                    ts + pd.Timedelta(minutes=5),
                )
                return True
        if deferred_at is not None:
            self._observe(position, deferred_at)
            self._close_local(
                symbol,
                pending["price"],
                pending["outcome"],
                pending["reason"],
                deferred_at + pd.Timedelta(minutes=5),
            )
            return True
        save_position(position, self.db_path)
        return False

    def _defer_local_exit(self, position, bar, ts, session_exit):
        # Retain the first observed exit across window eviction and restart until earlier bars arrive.
        if (position.get("pending_exit") or {}).get("bar_at"):
            return
        trigger = check_exit(position, bar)
        if trigger:
            price = self._gapped_price(position, bar, trigger)
            reason, outcome = trigger["reason"], trigger["outcome"]
        elif session_exit:
            price = float(bar["close"])
            reason = outcome = "session_close"
        else:
            return
        position["pending_exit"] = {
            "bar_at": ts.isoformat(),
            "price": price,
            "reason": reason,
            "outcome": outcome,
        }
        save_position(position, self.db_path)

    @staticmethod
    def _unobserved(position, bars):
        seen, entered = position.get("observed_at"), position.get("entry_at")
        if seen:
            return [bar for bar in bars if utc(bar["timestamp"]) > utc(seen)]
        return [bar for bar in bars if entered and utc(bar["timestamp"]) >= utc(entered)]

    @staticmethod
    def _observe(position, ts):
        position["observed_bars"] = (position.get("observed_bars") or 0) + 1
        position["observed_at"] = ts.isoformat()

    @staticmethod
    def _gapped_price(position, bar, trigger):
        """The touched level, or the open when the bar opened beyond it."""
        price, open_price = trigger["exit_price"], float(bar["open"])
        lower_level = (position["direction"] == "LONG") == (trigger["reason"] == "stop")
        return min(price, open_price) if lower_level else max(price, open_price)

    def _close_local(self, symbol, price, outcome, reason, exit_at):
        position = self.broker.open_positions[symbol]
        trade = self.broker.close_position(
            symbol,
            price,
            outcome,
            self.bar_count[symbol],
            bars_held=position["observed_bars"],
            exit_reason=reason,
            exit_at=exit_at.isoformat(),
        )
        close_trade(position["db_id"], trade, self.db_path)
        self._emit("close", trade)

    def _emit(self, kind, payload):
        if kind in ("open", "close"):
            self._log_position_event(kind, payload)
        if self.on_event:
            try:
                self.on_event(kind, payload)
            except Exception:
                # Console output and alerts only report. Without a terminal every print fails,
                # and that must not stop the other symbols' exits or the order of this signal.
                log_event(
                    logger,
                    "event_not_shown",
                    logging.WARNING,
                    exc_info=True,
                    scope=self.scope,
                    kind=kind,
                    ticker=payload.get("ticker"),
                )

    def _log_position_event(self, kind, payload):
        fields = dict(
            scope=self.scope,
            ticker=payload.get("ticker"),
            direction=payload.get("direction"),
            signal_id=payload.get("signal_id"),
            trade_id=payload.get("db_id") or payload.get("id"),
            order_id=payload.get("entry_order_id"),
            shares=payload.get("shares"),
            entry=payload.get("entry"),
        )
        if kind == "close":
            fields.update(
                exit_price=payload.get("exit_price"),
                outcome=payload.get("outcome"),
                pnl=payload.get("pnl"),
                exit_reason=payload.get("exit_reason"),
            )
        log_event(logger, "position_opened" if kind == "open" else "position_closed", **fields)

    def on_minute_bar(self, symbol, ts, open_, high, low, close, volume):
        ts = utc(ts)
        if symbol not in self.buckets or not in_regular_hours(ts):
            return None
        if ts <= self.last_minute.get(symbol, pd.Timestamp.min.tz_localize("UTC")):
            return None
        self.last_minute[symbol] = ts
        start = floor_5min(ts)
        if start <= self.last_closed.get(symbol, pd.Timestamp.min.tz_localize("UTC")):
            return None
        previous = self.buckets[symbol]
        if previous and start == previous["start"]:
            previous["high"] = max(previous["high"], high)
            previous["low"] = min(previous["low"], low)
            previous["close"] = close
            previous["volume"] += volume
            previous["minutes"].add(ts.minute)
            return None
        # Keep this minute first: if the finished bar's batch fails, the next bar needs it.
        self.buckets[symbol] = {
            "start": start,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "minutes": {ts.minute},
        }
        return self._finish(symbol, previous) if previous else None

    def _finish(self, symbol, b):
        self.last_closed[symbol] = b["start"]
        if len(b["minutes"]) != 5:
            log_event(
                logger,
                "bar_incomplete",
                logging.WARNING,
                scope=self.scope,
                ticker=symbol,
                bar_at=b["start"].isoformat(),
                minutes=len(b["minutes"]),
            )
            self.incomplete.add(symbol)
            detail = self.worker_error_detail or self.broker.blocked
            set_status(
                self.scope,
                "blocked" if detail else self._data_status,
                self._status_detail(detail),
                b["start"],
                self.db_path,
            )
            return None
        bar = {k: b[k] for k in ("open", "high", "low", "close", "volume")}
        bar["timestamp"] = b["start"]
        self.ready.setdefault(b["start"], {})[symbol] = bar
        self._drain_ready()
        return bar

    @staticmethod
    def _bucket_overdue(start, at):
        return at >= utc(start) + pd.Timedelta(minutes=5, seconds=config.BAR_LATENESS_SECONDS)

    def _drain_ready(self, force=False, at=None):
        for ts in sorted(list(self.ready)):
            overdue = force or (at is not None and self._bucket_overdue(ts, at))
            if overdue or set(self.ready[ts]) == set(self.symbols):
                batch = self.ready.pop(ts)
                self.incomplete.update(set(self.symbols) - set(batch))
                self.process_batch(batch)
            else:
                break

    @property
    def worker_error_detail(self):
        if not self.worker_failure_count:
            return None
        detail = (
            f"{self.worker_error}; consecutive worker failures: {self.worker_failure_count}; "
            "failed batch not retried; awaiting a successful new batch"
        )
        # The failure stays until the broker reconciles, which may need the owner to act.
        block = self.broker.blocked
        return (
            f"{detail}. Also blocked: {block}" if block not in (None, self.worker_error) else detail
        )

    def record_worker_error(self, exc):
        self.worker_error = f"{type(exc).__name__}: {exc}"
        self.worker_failure_count += 1
        self.worker_recovery_required = True
        self.broker.blocked = self.worker_error

    def recover_worker_error(self):
        """Restore execution state without clearing the outstanding worker failure."""
        if not self.worker_recovery_required:
            return
        if self.is_alpaca:
            self.broker._reload_open_positions()
            if not self.broker.reconcile():
                return
        else:
            self.broker = self._rebuild_broker()
            with _connect(self.db_path) as conn:
                self.pending = {
                    r["ticker"]: json.loads(r["payload_json"])
                    for r in conn.execute(
                        "SELECT * FROM local_pending WHERE scope=?", (self.scope,)
                    )
                }
        if self.seeded:
            self.unfilled_gaps.update(self.symbols)
        if self.legacy_blocked:
            self.broker.blocked = self.legacy_blocked
        self.worker_recovery_required = False
        log_event(logger, "worker_recovered", scope=self.scope)

    def tick(self, ts=None):
        ts = utc(ts or datetime.now(timezone.utc))
        for s, b in list(self.buckets.items()):
            if b and self._bucket_overdue(b["start"], ts):
                self.buckets[s] = None
                self._finish(s, b)
        self._drain_ready(at=ts)
        if self.is_alpaca:
            if self._flatten_due(ts):
                self.broker.request_session_flatten()
            self.broker.reconcile()
            for s, pos in list(self.broker.open_positions.items()):
                pending = pos.get("pending_exit")
                if pending or self._session_exit_due(pos, ts):
                    reason = pending["reason"] if pending else "session_close"
                    self.broker.close_position(
                        s, pos["entry"], reason, self.bar_count.get(s, 0), exit_reason=reason
                    )
            # Every reconciliation above, close_position's included, resets the block.
            if self.legacy_blocked:
                self.broker.blocked = self.legacy_blocked
        if not self.is_alpaca:
            for pos in self.broker.open_positions.values():
                if not pos.get("pending_exit") and self._session_exit_due(pos, ts):
                    pos["pending_exit"] = {"reason": "session_close"}
                    save_position(pos, self.db_path)
        if self.worker_recovery_required:
            self.broker.blocked = self.broker.blocked or self.worker_error
        self._broker_events()
        silent_since = self._silent_since(ts)
        silence = silent_since and f"No market data since {silent_since:%Y-%m-%d %H:%M} UTC"
        waiting = any(
            (p.get("pending_exit") or {}).get("reason") == "session_close"
            or self._held_past_its_close(p, ts)
            for p in self.broker.open_positions.values()
        )
        if waiting and not self.broker.blocked and not self.worker_failure_count:
            reason = "Session flatten awaiting an observed executable price"
            self._log_execution_state_change("unresolved", reason)
            set_status(
                self.scope,
                "unresolved",
                self._status_detail(reason, silence),
                db_path=self.db_path,
            )
            return
        detail = self.worker_error_detail or self.broker.blocked
        self._log_execution_state_change("blocked" if detail else "running", detail)
        set_status(
            self.scope,
            "blocked" if detail else "no data" if silence else self._data_status,
            self._status_detail(detail, silence) or "Worker heartbeat; data freshness is separate",
            db_path=self.db_path,
        )

    def _flatten_due(self, at):
        if config.SESSION_POLICY != "flatten" or not in_regular_hours(at):
            return False
        if self.is_alpaca:
            # Start at the entry cutoff to leave time for a lost exit to reconcile.
            return utc(at) >= entry_cutoff(session_bounds(at)[1], config.SESSION_POLICY)
        return flatten_due(at)

    def _session_exit_due(self, position, at):
        """True shortly before the close, and all day for a position of an earlier session.

        That session closed without an exit: usually the engine was stopped, or the policy
        was still overnight. The journal does not record which.
        """
        if config.SESSION_POLICY != "flatten" or not in_regular_hours(at):
            return False
        entered = position.get("entry_at") or position.get("created_at")
        return self._flatten_due(at) or bool(entered and utc(entered) < session_bounds(at)[0])

    @staticmethod
    def _held_past_its_close(position, at):
        """True if the flatten policy missed a position, usually because the engine was off.

        Its exit becomes due in the next session; until then nothing else says it is open.
        """
        entered = position.get("entry_at") or position.get("created_at")
        if config.SESSION_POLICY != "flatten" or not entered:
            return False
        session = session_bounds(entered)
        return at >= (session[1] if session else utc(entered))

    def _silent_since(self, at):
        """Start of a silence, over all symbols, in which a five-minute bar should have arrived.

        Session time only; a silence that lasts until the close stays reported after it.
        """
        self.first_tick = self.first_tick or at
        session = session_bounds(at)
        if not session:
            return None
        opened, closed = session
        heard = max(self.last_minute.values(), default=None)
        since = max(opened, heard + pd.Timedelta(minutes=1) if heard else self.first_tick)
        return since if self._bucket_overdue(since, min(at, closed)) else None

    @property
    def _data_status(self):
        return "incomplete" if self.incomplete else "running"

    @property
    def _incomplete_detail(self):
        if not self.incomplete:
            return ""
        return f"{', '.join(sorted(self.incomplete))}: missing five-minute bars"

    def _status_detail(self, problem, silence=None):
        """The problem, then what is missing: open positions need bars in every state."""
        return ". ".join(filter(None, (problem, silence or self._incomplete_detail)))

    def _log_execution_state_change(self, status, detail):
        # Reasons embed exception text (object addresses, counts) that changes every
        # attempt; the text before the first colon is the stable category.
        category = detail.split(":", 1)[0] if detail else None
        safe_to_flatten = getattr(self.broker, "safe_to_flatten", None)
        state = (status, category, safe_to_flatten)
        if state == self._last_logged_execution_state:
            return
        self._last_logged_execution_state = state
        blocked = status == "blocked"
        log_event(
            logger,
            "execution_blocked" if blocked else f"execution_{status}",
            logging.WARNING if blocked else logging.INFO,
            scope=self.scope,
            safe_to_flatten=safe_to_flatten,
            reason=detail,
        )

    def _broker_events(self):
        if self.is_alpaca:
            while self.broker.events:
                kind, payload = self.broker.events.pop(0)
                self._emit(kind, payload)

    def _indicators(self, symbol, window):
        if self.indicator_cache is None:
            return compute_indicators(pd.DataFrame(list(window)))
        key = (symbol, utc(window[0]["timestamp"]), utc(window[-1]["timestamp"]), len(window))
        if key not in self.indicator_cache:
            self.indicator_cache[key] = compute_indicators(pd.DataFrame(list(window)))
        return self.indicator_cache[key]

    def _regime(self, decision_at):
        values = {}
        for sym in ("SPY", "QQQ"):
            window = [
                b
                for b in self.windows.get(sym, [])
                if utc(b["timestamp"]) + pd.Timedelta(minutes=5) <= decision_at
            ]
            if len(window) < config.WARMUP_BARS or decision_at - utc(
                window[-1]["timestamp"]
            ) > pd.Timedelta(minutes=10):
                if sym == "SPY":
                    return None
                values[sym] = None
                continue
            values[sym] = self._indicators(sym, window)
        return classify(values["SPY"], values["QQQ"])

    def _paper_exits_during_bar(self, start, decision_at):
        # Reconciliation can drain the close event before this batch, even in a prior process.
        with _connect(self.db_path) as conn:
            exits = conn.execute(
                """SELECT ticker, exit_at FROM trades
                   WHERE source=? AND backend='alpaca' AND account=?
                     AND outcome!='OPEN' AND date(exit_at)=?""",
                (self.source, self.broker.account, start.date().isoformat()),
            )
            return {row["ticker"] for row in exits if start <= utc(row["exit_at"]) < decision_at}

    def _paper_entry_skip_reason(self, decision_at, session_close):
        checked_at = utc(self.wall_clock()) if self.wall_clock else decision_at
        if checked_at - decision_at > MAX_ENTRY_DELAY:
            return "stale_decision"
        if max(decision_at, checked_at) >= entry_cutoff(session_close, config.SESSION_POLICY):
            return "session_closing"
        return None

    def _drop_reason(self, pending, ts, executable):
        """Why a pending local entry could not open at this bar, in the words of skip_reason."""
        decided = utc(pending["decision_at"])
        if decided.date() != ts.date() or ts - decided > MAX_ENTRY_DELAY:
            return "stale_decision"
        if not executable:
            return "session_closed"
        if self.broker.blocked:
            return "execution_unresolved"
        if config.SESSION_POLICY == "flatten" and flatten_due(ts + pd.Timedelta(minutes=5)):
            return "session_closing"
        return "entry_not_accepted"

    def _position_crosses_split(self, symbol, at):
        position = self.broker.open_positions.get(symbol)
        if not (split := position_split(symbol, position, at)):
            return False
        self.broker.blocked = (
            f"{symbol} stock split on {split}. Reconcile shares and protection explicitly"
        )
        return True

    def _post_split_bars(self, bars, ts):
        eligible = {}
        for symbol, bar in bars.items():
            window = self.windows[symbol]
            if window and split_between(symbol, window[0]["timestamp"], ts):
                window.clear()
                self.incomplete.add(symbol)
                if self.seeded:
                    self.unfilled_gaps.add(symbol)
            if not self._position_crosses_split(symbol, ts):
                eligible[symbol] = bar
        return eligible

    def process_batch(self, bars):
        """All bars share a start time; local open entries precede intrabar exits."""
        bars = {
            s: b
            for s, b in bars.items()
            if s not in self.processed or utc(b["timestamp"]) > self.processed[s]
        }
        if not bars:
            return {}
        times = {utc(b["timestamp"]) for b in bars.values()}
        if len(times) != 1:
            raise ValueError("Batch timestamps differ")
        ts = times.pop()
        if not in_regular_hours(ts):
            return {}
        if self.watermark is not None and ts <= self.watermark:
            return {}
        self.watermark = ts
        if self.source == "live":
            bars = self._post_split_bars(bars, ts)
            if not bars:
                return {}
        log_event(
            logger,
            "bar_batch",
            scope=self.scope,
            bar_at=ts.isoformat(),
            tickers=",".join(sorted(bars)),
        )
        decision_at = ts + pd.Timedelta(minutes=5)
        for symbol in bars:
            if self._gap_before(symbol, ts):
                self.unfilled_gaps.add(symbol)
                self.gap_through[symbol] = self._previous_bar(ts)
        recovered = self._fill_gaps(bars, ts)
        for s, bar in sorted(bars.items()):
            self.processed[s] = ts
            if s in self.unfilled_gaps:
                self.incomplete.add(s)
            else:
                self.incomplete.discard(s)
            self.windows[s].append({**bar, "timestamp": ts})
            self.bar_count[s] += 1
        if self.evaluation_start is not None and ts < self.evaluation_start:
            return {}
        session_close = session_bounds(ts)[1]
        executable = decision_at < session_close
        exited = set(recovered)
        # Allocate at the open before any later intrabar exits can release capital.
        for s, bar in sorted(bars.items()):
            pending = self.pending.pop(s, None)
            pos = None
            # One transaction: an entry leaves the journal only together with its trade or reason.
            with transaction(self.db_path):
                if self.source == "live" and not self.is_alpaca:
                    with _connect(self.db_path) as conn:
                        conn.execute(
                            "DELETE FROM local_pending WHERE scope=? AND ticker=?", (self.scope, s)
                        )
                if (
                    pending
                    and executable
                    and s not in self.unfilled_gaps
                    and not self.broker.has_open(s)
                    and not self.broker.blocked
                ):
                    same_session = utc(pending["decision_at"]).date() == ts.date()
                    if (
                        same_session
                        and pd.Timedelta(0) <= ts - utc(pending["decision_at"]) <= MAX_ENTRY_DELAY
                        and not (
                            config.SESSION_POLICY == "flatten"
                            and decision_at >= session_bounds(ts)[1] - pd.Timedelta(minutes=5)
                        )
                    ):
                        fill = {
                            **pending,
                            "entry": float(bar["open"]),
                            "entry_at": ts.isoformat(),
                        }
                        pos = self.broker.open_position(
                            fill, self.bar_count[s], pending["signal_id"]
                        )
                if pos:
                    pos["db_id"] = log_trade_open(pos, self.db_path, self.source)
                elif pending and self.source == "live":
                    # Replay keeps its journal as decided; saved comparisons count these reasons.
                    set_skip_reason(
                        pending["signal_id"],
                        "incomplete_data"
                        if s in self.unfilled_gaps
                        else self._drop_reason(pending, ts, executable),
                        self.db_path,
                    )
            if pos:
                self._emit("open", pos)
            elif pending:
                log_event(
                    logger,
                    "entry_dropped",
                    scope=self.scope,
                    ticker=s,
                    signal_id=pending.get("signal_id"),
                    decision_at=pending.get("decision_at"),
                    bar_at=ts.isoformat(),
                    executable=executable,
                    position_or_order_open=self.broker.has_open(s),
                    blocked=self.broker.blocked,
                )
        # Resolve local protective exits on the touching bar before close-time flatten/allocation.
        for s, bar in sorted(bars.items()):
            pos = self.broker.open_positions.get(s)
            if not pos:
                continue
            pending_exit = pos.get("pending_exit")
            flatten = config.SESSION_POLICY == "flatten" and flatten_due(decision_at)
            if (
                not self.is_alpaca
                and s in self.unfilled_gaps
                and (not pos.get("entry_at") or utc(pos["entry_at"]) < ts)
            ):
                self._defer_local_exit(pos, bar, ts, executable and (pending_exit or flatten))
                continue
            self._observe(pos, ts)
            trigger = check_exit(pos, bar)
            if trigger and not self.is_alpaca:
                # Keep check_exit's stop-first tie rule; apply gaps only to the
                # selected level. The final regular-hours bar can touch intrabar.
                self._close_local(
                    s,
                    self._gapped_price(pos, bar, trigger),
                    trigger["outcome"],
                    trigger["reason"],
                    decision_at,
                )
                exited.add(s)
                continue
            if not self.is_alpaca and executable and (pending_exit or flatten):
                reason = pending_exit["reason"] if pending_exit else "session_close"
                self._close_local(s, float(bar["close"]), reason, reason, decision_at)
                exited.add(s)
                continue
            if trigger:
                if self.is_alpaca and self.broker.can_exit_on_trigger(s):
                    self.broker.close_position(
                        s,
                        trigger["exit_price"],
                        trigger["outcome"],
                        self.bar_count[s],
                        exit_reason=trigger["reason"],
                    )
                    self._broker_events()
                    exited.add(s)
            save_position(pos, self.db_path)
        if self.is_alpaca:
            exited.update(self._paper_exits_during_bar(ts, decision_at))
        results = {}
        regime = self._regime(decision_at)
        for s, bar in sorted(bars.items()):
            if len(self.windows[s]) < config.WARMUP_BARS:
                continue
            signal = generate_signal(s, self._indicators(s, self.windows[s]))
            signal.update(
                regime=regime,
                decision_at=decision_at.isoformat(),
                run_id=self.run_id,
                backend="alpaca" if self.is_alpaca else "local",
                account=self.broker.account,
            )
            reason = signal.get("skip_reason") or (
                "wait" if signal["direction"] == "WAIT" else None
            )
            if not executable:
                reason = "session_closed"
            if self.broker.has_open(s):
                reason = "position_or_order_open"
            elif s in exited:
                reason = "exited_this_bar"
            elif self.broker.blocked:
                reason = "execution_unresolved"
            elif config.SESSION_POLICY == "flatten" and decision_at >= entry_cutoff(
                session_close, config.SESSION_POLICY
            ):
                reason = "session_closing"
            elif s in self.unfilled_gaps and not reason:
                reason = "incomplete_data"
            if self.is_alpaca and not reason:
                reason = self._paper_entry_skip_reason(decision_at, session_close)
            # Record gate context even when portfolio state prevents execution, so
            # rejection rates compare the same raw candidates across variants.
            if self.gate and signal["direction"] in ("LONG", "SHORT"):
                accepted, detail = self.gate(s, self.windows, decision_at, signal["direction"])
                signal["gate_json"] = json.dumps(detail)
                if not accepted and not reason:
                    reason = "quality_gate"
            signal["skip_reason"] = reason
            synthesize(signal, provider="template")
            pending = None
            # One transaction: a local signal without a reason has its entry on record. A paper
            # order commits its own intent before it is sent, so it stays outside.
            with transaction(self.db_path) as conn:
                sid = log_signal(signal, ts, self.db_path, self.source)
                if not reason and not self.is_alpaca:
                    pending = {**signal, "signal_id": sid}
                    if self.source == "live":
                        conn.execute(
                            "INSERT OR REPLACE INTO local_pending VALUES (?,?,?)",
                            (self.scope, s, json.dumps(pending)),
                        )
            if pending:
                self.pending[s] = pending
            log_event(
                logger,
                "signal",
                scope=self.scope,
                ticker=s,
                direction=signal["direction"],
                confidence=signal.get("confidence"),
                signal_id=sid,
                skip_reason=reason,
                run_id=self.run_id,
            )
            self._emit("signal", signal)
            if pending:
                log_event(logger, "entry_pending", scope=self.scope, ticker=s, signal_id=sid)
            elif not reason:
                self.broker.open_position(signal, self.bar_count[s], sid)
                if not self.broker.has_open(s):
                    # Uncertain requests stay open; this one was refused or never sent.
                    with _connect(self.db_path) as conn:
                        conn.execute(
                            "UPDATE signals SET skip_reason='entry_not_accepted' "
                            "WHERE id=? AND skip_reason IS NULL",
                            (sid,),
                        )
                self._broker_events()
            results[s] = signal
        # A completed batch proves pipeline recovery only after durable execution
        # state has also recovered. Empty/stale batches above never clear failures.
        detail = (
            self.worker_error_detail if self.worker_recovery_required else None
        ) or self.broker.blocked
        self._log_execution_state_change("blocked" if detail else "running", detail)
        set_status(
            self.scope,
            "blocked" if detail else self._data_status,
            self._status_detail(detail),
            decision_at,
            self.db_path,
        )
        if not self.worker_recovery_required:
            self.worker_error = None
            self.worker_failure_count = 0
        return results

    def _on_bar_close(self, symbol, bar):
        return self.process_batch({symbol: bar}).get(symbol)

    @staticmethod
    def _bars_between(entry_ts, exit_ts):
        # Kept for consumers needing elapsed duration; persisted bars use observed counts.
        return max(0, round((exit_ts - entry_ts).total_seconds() / 300)) if entry_ts else None
