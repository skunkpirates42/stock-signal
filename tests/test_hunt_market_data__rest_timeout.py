"""Alpaca REST calls run on the trading thread; a dead connection must not block it forever."""

import importlib
import socket
import threading

import pytest
import requests

import data
from data import alpaca_rest, alpaca_stream


@pytest.fixture
def silent_server(monkeypatch):
    """Completes handshakes and never answers, like a network that died after connecting.

    The kernel accepts connections into the listen backlog, so nothing has to call accept().
    """
    monkeypatch.setenv("ALPACA_API_KEY", "test")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test")
    server = socket.create_server(("127.0.0.1", 0))
    real_request = requests.Session.request

    def to_silent_server(session, method, _url, **kwargs):
        session.trust_env = False
        url = f"http://127.0.0.1:{server.getsockname()[1]}/"
        return real_request(session, method, url, **kwargs)

    monkeypatch.setattr(requests.Session, "request", to_silent_server)
    yield
    server.close()


@pytest.mark.usefixtures("silent_server")
@pytest.mark.parametrize(
    "call",
    [lambda: alpaca_rest.fetch_bars("SPY", 120), alpaca_stream.market_clock],
    ids=["bars", "market-clock"],
)
def test_unanswered_request_raises_instead_of_hanging(monkeypatch, call):
    # Loaded here so that a slow first import does not count against the wait below.
    importlib.import_module("alpaca.data.historical")
    importlib.import_module("alpaca.trading.client")
    # The shipped limits, fifty times faster: a missing limit or minutes of silence fail here too.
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
    assert not thread.is_alive(), "the request still waits for an answer"
    assert isinstance(errors[0], requests.ReadTimeout)
