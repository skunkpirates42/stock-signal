"""The live bar stream must survive an outage without hammering Alpaca or flooding the log."""

import socket
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import msgpack
import pytest
from websockets.exceptions import ConnectionClosedError
from websockets.legacy import client as websockets_client

from data import alpaca_stream

BASE_DELAY = 0.05
CONNECTED = [{"T": "success", "msg": "connected"}]
AUTHENTICATED = [{"T": "success", "msg": "authenticated"}]
CONNECTION_LIMIT = [{"T": "error", "code": 406, "msg": "connection limit exceeded"}]
SPY_BAR = [
    {
        "T": "b",
        "S": "SPY",
        "t": msgpack.Timestamp.from_datetime(datetime(2026, 6, 10, 14, tzinfo=timezone.utc)),
        "o": 100.0,
        "h": 101.0,
        "l": 99.0,
        "c": 100.5,
        "v": 10,
        "n": 3,
        "vw": 100.2,
    }
]


class FakeSocket:
    """Plays the given server messages, then drops the connection."""

    def __init__(self, *messages):
        self.messages = [msgpack.packb(m) for m in messages]
        self.closed = False

    async def recv(self):
        if not self.messages:
            raise ConnectionClosedError(None, None)
        return self.messages.pop(0)

    async def send(self, _):
        pass

    async def close(self):
        self.closed = True


def run_until_bar(monkeypatch, outcomes):
    """Feed connection outcomes to a BarStream; return received bars and attempt times."""
    monkeypatch.setenv("ALPACA_API_KEY", "test")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test")
    monkeypatch.setattr(alpaca_stream, "RECONNECT_BASE_SECONDS", BASE_DELAY, raising=False)
    outcomes = iter(outcomes)
    attempts, bars, received = [], [], threading.Event()

    async def connect(*_args, **_kwargs):
        attempts.append(time.monotonic())
        outcome = next(outcomes, None) or FakeSocket(CONNECTED, AUTHENTICATED, SPY_BAR)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def on_bar(*bar):
        bars.append(bar)
        received.set()

    monkeypatch.setattr(websockets_client, "connect", connect)
    stream = alpaca_stream.BarStream(["SPY"], on_bar)
    thread = threading.Thread(target=stream.run, daemon=True)
    thread.start()
    recovered = received.wait(10)
    stream.stop()
    thread.join(10)
    assert recovered, "the stream never recovered"
    assert not thread.is_alive()
    return bars, attempts


def assert_backs_off(attempts, failures):
    gaps = [b - a for a, b in zip(attempts, attempts[1:])][:failures]
    assert len(gaps) == failures
    for n, gap in enumerate(gaps):
        assert gap >= BASE_DELAY * 2**n * 0.9


@pytest.mark.parametrize(
    "failure",
    [
        lambda: socket.gaierror(-3, "Temporary failure in name resolution"),
        lambda: FakeSocket(CONNECTED, CONNECTION_LIMIT),
        lambda: FakeSocket(CONNECTED, AUTHENTICATED),
    ],
    ids=["network-down", "login-refused", "dropped-after-login"],
)
def test_repeated_connection_failures_back_off_then_recover(monkeypatch, failure):
    bars, attempts = run_until_bar(monkeypatch, [failure() for _ in range(3)])
    assert bars[0][0] == "SPY" and bars[0][5] == 100.5
    assert_backs_off(attempts, 3)


def test_refused_login_closes_its_socket(monkeypatch):
    # Alpaca allows one stream per account: a leaked socket keeps the next login refused.
    refused = [FakeSocket(CONNECTED, CONNECTION_LIMIT) for _ in range(2)]
    run_until_bar(monkeypatch, list(refused))
    assert all(s.closed for s in refused)


def test_delay_is_capped_and_starts_over_after_a_stable_connection(monkeypatch):
    clock, delays = [0.0], []

    async def sleep(seconds):
        delays.append(seconds)
        clock[0] += seconds

    class LongLivedSocket(FakeSocket):
        async def close(self):
            clock[0] += 3600
            await super().close()

    monkeypatch.setattr(alpaca_stream, "asyncio", SimpleNamespace(sleep=sleep), raising=False)
    monkeypatch.setattr(
        alpaca_stream, "time", SimpleNamespace(monotonic=lambda: clock[0]), raising=False
    )
    monkeypatch.setattr(alpaca_stream, "RECONNECT_MAX_SECONDS", BASE_DELAY * 3, raising=False)
    outage = [OSError("network down") for _ in range(3)]
    run_until_bar(
        monkeypatch,
        [*outage, LongLivedSocket(CONNECTED, AUTHENTICATED), OSError("network down")],
    )
    # No delay follows the hour-long connection, then the delays start from the base again.
    assert delays[:4] == [BASE_DELAY, BASE_DELAY * 2, BASE_DELAY * 3, BASE_DELAY]
