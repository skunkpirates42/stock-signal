"""One serialized state owner; websocket callbacks enqueue without broker I/O."""

import logging
import time
from datetime import datetime, timezone
from queue import Empty, Queue
from threading import Thread

from app_logging import log_event
from db.logger import set_status

logger = logging.getLogger(__name__)

RETRY_SECONDS = 5


class TradingWorker:
    def __init__(self, trader):
        self.trader = trader
        trader.wall_clock = lambda: datetime.now(timezone.utc)
        self.events = Queue()
        self.stopping = False
        self.thread = Thread(target=self._run, name="trading-worker", daemon=True)

    def start(self):
        self.thread.start()

    def on_minute_bar(self, *args):
        self.events.put(args)

    def _run(self):
        next_tick = next_recovery = 0
        while not self.stopping or not self.events.empty():
            try:
                args = self.events.get(timeout=0.2)
            except Empty:
                args = None
            try:
                if time.monotonic() >= next_recovery:
                    self.trader.recover_worker_error()
                    if self.trader.worker_recovery_required:
                        next_recovery = time.monotonic() + RETRY_SECONDS
                if args:
                    self.trader.on_minute_bar(*args)
                # The clock closes buckets, so it must not overtake minutes still queued.
                if time.monotonic() >= next_tick and self.events.empty():
                    try:
                        self.trader.tick()
                    finally:
                        next_tick = time.monotonic() + RETRY_SECONDS
            except Exception as exc:
                next_recovery = 0  # a new failure must reload durable state first
                log_event(
                    logger,
                    "worker_error",
                    logging.ERROR,
                    exc_info=True,
                    scope=self.trader.scope,
                    action="failed batch not retried",
                )
                self.trader.record_worker_error(exc)
                try:
                    set_status(
                        self.trader.scope,
                        "blocked",
                        self.trader.worker_error_detail,
                        db_path=self.trader.db_path,
                    )
                except Exception:
                    log_event(
                        logger,
                        "worker_status_unpersisted",
                        logging.ERROR,
                        exc_info=True,
                        scope=self.trader.scope,
                    )
            finally:
                if args:
                    self.events.task_done()

    def stop(self):
        self.stopping = True
        self.thread.join(timeout=15)
        set_status(
            self.trader.scope,
            "stopped" if not self.thread.is_alive() else "unresolved",
            "Process stopping; confirmed positions retained",
            db_path=self.trader.db_path,
        )
