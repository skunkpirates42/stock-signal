"""Alpaca websocket transport.

Thin wrapper around alpaca-py's live `StockDataStream`. Alpaca streams **1-minute** bars
(there is no native 5-minute stream), so this just delivers each 1-min bar to a callback;
the 5-minute aggregation happens in `live.trader.LiveTrader`.

Also exposes `market_clock()` so the runner can report whether the market is open.
"""

import asyncio
import os
import time

from data import bounded_client

# A connection that lasted this long was healthy, so its first reconnect is immediate.
STABLE_CONNECTION_SECONDS = 60
RECONNECT_BASE_SECONDS = 1
RECONNECT_MAX_SECONDS = 15


def market_clock():
    """Return Alpaca's market clock (is_open, next_open, next_close, timestamp)."""
    from alpaca.trading.client import TradingClient

    client = bounded_client(TradingClient)(
        os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"], paper=True
    )
    return client.get_clock()


def _paced_stream_class():
    """`StockDataStream` retries a failed connection at once, forever, logging a traceback each
    time. Offline that is thousands of attempts a second, which wipes the rotating event log.
    It also leaves the socket of a refused login open, and Alpaca allows only one per account.
    """
    from alpaca.data.live import StockDataStream

    class PacedStockDataStream(StockDataStream):
        _last_attempt = None
        _short_attempts = 0

        async def _start_ws(self):
            if (
                self._last_attempt is None
                or time.monotonic() - self._last_attempt >= STABLE_CONNECTION_SECONDS
            ):
                self._short_attempts = 0
            else:
                delay = RECONNECT_BASE_SECONDS * 2 ** min(self._short_attempts, 10)
                self._short_attempts += 1
                await asyncio.sleep(min(delay, RECONNECT_MAX_SECONDS))
            self._last_attempt = time.monotonic()
            try:
                await super()._start_ws()
            except Exception:
                try:
                    await self.close()
                except Exception:
                    self._ws = None
                raise

    return PacedStockDataStream


class BarStream:
    """Subscribes to 1-minute IEX bars for `symbols` and forwards each to `on_minute_bar`.

    `on_minute_bar(symbol, timestamp, open, high, low, close, volume)` is called for every
    incoming 1-minute bar.
    """

    def __init__(self, symbols, on_minute_bar):
        from alpaca.data.enums import DataFeed

        self._stream = _paced_stream_class()(
            os.environ["ALPACA_API_KEY"],
            os.environ["ALPACA_SECRET_KEY"],
            feed=DataFeed.IEX,  # free tier
        )
        self._cb = on_minute_bar

        async def _handler(bar):
            self._cb(bar.symbol, bar.timestamp, bar.open, bar.high, bar.low, bar.close, bar.volume)

        self._stream.subscribe_bars(_handler, *symbols)

    def run(self):
        """Block, processing bars until interrupted. Manages its own event loop."""
        self._stream.run()

    def stop(self):
        self._stream.stop()
