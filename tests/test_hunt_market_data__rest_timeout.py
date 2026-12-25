"""Alpaca REST calls run on the trading thread; a dead connection must not block it forever."""

import socket
import threading

import pytest
import requests

import data
from data import alpaca_rest, alpaca_stream


@pytest.fixture
def silent_server(monkeypatch):
    """Accepts connections and never answers, like a network that died after the handshake."""
    monkeypatch.setenv("ALPACA_API_KEY", "test")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test")
    server = socket.create_server(("127.0.0.1", 0))
    connections, contacted = [], threading.Event()

    def accept():
        while True:
            try:
                connections.append(server.accept()[0])
            except OSError:
                return
            contacted.set()

    threading.Thread(target=accept, daemon=True).start()
    real_request = requests.Session.request

    def to_silent_server(session, method, _url, **kwargs):
        session.trust_env = False
        url = f"http://127.0.0.1:{server.getsockname()[1]}/"
        return real_request(session, method, url, **kwargs)

    monkeypatch.setattr(requests.Session, "request", to_silent_server)
    yield contacted
    server.shutdown(socket.SHUT_RDWR)
    server.close()
    for connection in connections:
        connection.close()


@pytest.mark.parametrize(
    "call",
    [lambda: alpaca_rest.fetch_bars("SPY", 120), alpaca_stream.market_clock],
    ids=["bars", "market-clock"],
)
def test_unanswered_request_raises_instead_of_hanging(monkeypatch, silent_server, call):
    # The shipped limits, fifty times faster: a missing or far too long limit fails here too.
    shipped = getattr(data, "REST_TIMEOUT", (3, 10))
    monkeypatch.setattr(data, "REST_TIMEOUT", tuple(t / 50 for t in shipped), raising=False)
    errors = []

    def run():
        try:
            call()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(3)
    assert silent_server.is_set()
    assert not thread.is_alive(), "the request still waits for an answer"
    assert isinstance(errors[0], requests.Timeout)
