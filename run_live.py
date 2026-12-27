"""Live paper-trading run loop.

Streams 1-minute IEX bars from Alpaca, aggregates them into 5-minute bars, and runs the
signal + paper-execution pipeline on each closed bar during regular trading hours. Writes
signals and trades to the same SQLite DB the backtest/report use.

Run (during/around market hours):  python3 run_live.py     (Ctrl-C to stop)

This is the honest forward-test: unlike the historical backtest, fills happen on bars that
arrive *after* a signal, so realized R:R will start to diverge from the theoretical 2:1.
"""

import logging
import signal
import sys

import config
from alerts.desktop import notify_event
from app_logging import configure_logging, log_event
from data.alpaca_stream import BarStream, market_clock
from data.source import using_alpaca
from live.trader import LiveTrader
from live.worker import TradingWorker

logger = logging.getLogger("run_live")


def on_event(kind: str, payload) -> None:
    # Fire a native desktop notification (best-effort; no-op off macOS or on error). First,
    # because printing fails once the terminal is gone, and then only the banner is left.
    notify_event(kind, payload)

    # flush=True so output appears immediately when piped/redirected (e.g. `| tee live.log`).
    if kind == "signal":
        s = payload
        if s["direction"] == "WAIT":
            return  # keep the console quiet; WAITs are still logged to the DB
        print(
            f"  SIGNAL {s['ticker']:<5} {s['direction']:<5} conf={s['confidence']:.0%} "
            f"entry={s['entry']} stop={s['stop']} target={s['target']} rr={s['rr']}",
            flush=True,
        )
    elif kind == "open":
        p = payload
        print(
            f"  OPEN   {p['ticker']:<5} {p['direction']:<5} {p['shares']} sh @ {p['entry']}",
            flush=True,
        )
    elif kind == "close":
        t = payload
        print(
            f"  CLOSE  {t['ticker']:<5} {t['outcome']:<4} exit={t['exit_price']} "
            f"pnl={t['pnl']:+.2f} bars={t['bars_held']}",
            flush=True,
        )


def _stop_on_terminate(*_) -> None:
    # start-live.sh stops the engine with SIGTERM; take the same path as Ctrl-C.
    raise KeyboardInterrupt


def _handle_termination(handler) -> None:
    # SIGHUP: the terminal window was closed. Under nohup it is ignored and must stay so.
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, handler)


def _print_market_status() -> None:
    # Only a line for the reader. The trading API can fail while the bars still arrive, and the
    # local broker never needs it, so a lost answer must not keep open positions unwatched.
    try:
        clock = market_clock()
    except Exception as exc:
        log_event(logger, "market_clock_unavailable", logging.WARNING, exc_info=True)
        print(f"Market status unavailable ({type(exc).__name__}); starting anyway.")
        return
    status = "OPEN" if clock.is_open else "CLOSED"
    print(f"Market is {status} (now {clock.timestamp:%Y-%m-%d %H:%M %Z}).")
    if not clock.is_open:
        print(
            f"Next open: {clock.next_open:%Y-%m-%d %H:%M %Z}. "
            "The loop will connect and idle until bars start flowing."
        )


def main() -> None:
    configure_logging("live")
    _handle_termination(_stop_on_terminate)
    if not using_alpaca():
        sys.exit("No Alpaca credentials in .env — set ALPACA_API_KEY / ALPACA_SECRET_KEY.")

    broker_mode = (
        "ALPACA paper account (real orders)"
        if config.BROKER == "alpaca"
        else "local simulator (no orders leave this machine)"
    )
    print(f"Broker: {broker_mode}.")

    _print_market_status()

    trader = LiveTrader(config.WATCHLIST)
    trader.on_event = on_event
    open_n = len(trader.broker.open_positions)
    log_event(
        logger,
        "startup",
        broker=config.BROKER,
        scope=trader.scope,
        account=trader.broker.account,
        db_path=trader.db_path,
        session_policy=config.SESSION_POLICY,
        tickers=",".join(trader.symbols),
        open_positions=open_n,
        blocked=trader.broker.blocked,
    )
    print(
        f"Account capital: {trader.broker.capital:,.2f} "
        f"(reconstructed; {open_n} open position(s) from DB)."
    )

    print(f"Seeding {len(config.WATCHLIST)} watchlist windows from REST history...")
    trader.seed()
    if trader.incomplete:
        print(f"No history yet for {', '.join(sorted(trader.incomplete))}; asking again later.")
    print("Seeded. Subscribing to 1-min IEX bars, aggregating to 5-min. Ctrl-C to stop.\n")

    worker = TradingWorker(trader)

    def stop_worker_on_terminate(*_):
        # The SDK may need 10 seconds to close its stream; accept no work meanwhile.
        _handle_termination(signal.SIG_IGN)
        worker.stopping = True
        _stop_on_terminate()

    _handle_termination(stop_worker_on_terminate)
    worker.start()
    stream = BarStream(config.WATCHLIST, worker.on_minute_bar)
    try:
        stream.run()
    except KeyboardInterrupt:
        print("\nStopping. Open positions remain OPEN in the DB; run report.py for metrics.")
    finally:
        # Another signal must not cut off the journal's last writes; stop() is bounded.
        _handle_termination(signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        worker.stop()
        log_event(logger, "shutdown", scope=trader.scope)


if __name__ == "__main__":
    main()
