"""Read-only IEX marks for the dashboard; never execution or accounting inputs."""

import math
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

# The exchange stamps trades, so a computer clock that runs slow sees them in the future.
# The web app allows the same difference before it calls a price stale.
CLOCK_TOLERANCE = timedelta(seconds=5)

# `timeout` does not cover a name lookup, which can hang for much longer. Requests that queued
# behind it would hold every server thread, and /api/status could not answer any more.
# Longer than `timeout`, so a slow answer still reaches them; shorter than the web app's 5 seconds.
WAIT_FOR_OTHER_REQUEST_SECONDS = 3.5


def _now():
    return datetime.now(timezone.utc).isoformat()


class PositionPrices:
    """One bounded batch cache per Flask process, including failed requests."""

    def __init__(self):
        self._lock = threading.Lock()
        self._latest = None, None  # symbols and result, replaced together
        self._expires = 0

    def get(self, symbols):
        symbols = tuple(sorted(set(symbols)))
        if not self._lock.acquire(timeout=WAIT_FOR_OTHER_REQUEST_SECONDS):
            known, result = self._latest
            return result if known == symbols else self._unavailable()
        try:
            known, result = self._latest
            if known == symbols and time.monotonic() < self._expires:
                return result
            result = self._unavailable()
            key = os.environ.get("ALPACA_API_KEY")
            secret = os.environ.get("ALPACA_SECRET_KEY")
            if symbols and key and secret:
                headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
                try:
                    response = requests.get(
                        "https://data.alpaca.markets/v2/stocks/trades/latest",
                        params={"symbols": ",".join(symbols), "feed": "iex"},
                        headers=headers,
                        timeout=3,
                    )
                    response.raise_for_status()
                    trades = response.json()["trades"]
                    for symbol in symbols:
                        try:
                            trade = trades[symbol]
                            price = float(trade["p"])
                            # Python 3.9 accepts microseconds, while Alpaca sends nanoseconds.
                            timestamp = re.sub(
                                r"\.(\d+)",
                                lambda match: "." + match[1][:6].ljust(6, "0"),
                                trade["t"],
                            )
                            stamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                            if not math.isfinite(price) or price <= 0 or stamp.tzinfo is None:
                                continue
                            if stamp - datetime.now(timezone.utc) > CLOCK_TOLERANCE:
                                continue
                            result["prices"][symbol] = {
                                "price": price,
                                "timestamp": stamp.astimezone(timezone.utc).isoformat(),
                            }
                        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                            continue
                except (requests.RequestException, ValueError, KeyError, TypeError):
                    pass  # Do not expose HTTP exceptions, credentials, or provider bodies.
            self._latest = symbols, result
            self._expires = time.monotonic() + 5
            return result
        finally:
            self._lock.release()

    @staticmethod
    def _unavailable():
        return {"feed": "iex", "prices": {}, "checked_at": _now()}


class MarketStatus:
    """Shared regular-session status, available even with no open positions."""

    def __init__(self):
        self._lock = threading.Lock()
        self._expires = 0
        self._result = None

    def get(self):
        if not self._lock.acquire(timeout=WAIT_FOR_OTHER_REQUEST_SECONDS):
            return self._result or self._unknown()
        try:
            if time.monotonic() < self._expires:
                return self._result
            result = self._unknown()
            key = os.environ.get("ALPACA_API_KEY")
            secret = os.environ.get("ALPACA_SECRET_KEY")
            if key and secret:
                try:
                    response = requests.get(
                        "https://paper-api.alpaca.markets/v2/clock",
                        headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
                        timeout=3,
                    )
                    response.raise_for_status()
                    is_open = response.json().get("is_open")
                    if isinstance(is_open, bool):
                        result["market_open"] = is_open
                except (requests.RequestException, ValueError, AttributeError):
                    pass
            self._result = result
            self._expires = time.monotonic() + 15
            return result
        finally:
            self._lock.release()

    @staticmethod
    def _unknown():
        return {"market_open": None, "checked_at": _now()}
