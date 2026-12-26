"""A provider that does not answer must not take the journal's own pages down with it."""

import threading
import time
from unittest.mock import Mock

import pytest

from dashboard.prices import MarketStatus, PositionPrices


@pytest.fixture
def provider(monkeypatch):
    """Answers at once, or, while `silent` is set, only when the test ends."""
    monkeypatch.setenv("ALPACA_API_KEY", "offline-key")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "offline-secret")
    released = threading.Event()
    body = {
        "is_open": True,
        "trades": {"SPY": {"p": 105, "t": "2026-01-02T15:00:00Z"}},
    }
    provider = Mock(silent=False, asked=threading.Event(), released=released)

    def answer(*_, **__):
        if provider.silent:
            provider.asked.set()
            released.wait(10)
        return Mock(json=Mock(return_value=body))

    monkeypatch.setattr("dashboard.prices.requests.get", answer)
    yield provider
    released.set()


def ask_twice(provider, ask):
    """The answer to a second request while the first one still waits for the provider."""
    provider.silent = True
    threading.Thread(target=ask, daemon=True).start()
    assert provider.asked.wait(5)
    started = time.monotonic()
    answer = ask()
    # The web app gives up after five seconds; until then the request keeps a server thread.
    assert time.monotonic() - started < 5
    return answer


def test_second_request_gets_the_last_prices_of_its_own_symbols(provider):
    prices = PositionPrices()
    known = prices.get(["SPY"])
    assert known["prices"]["SPY"]["price"] == 105
    prices._expires = 0
    assert ask_twice(provider, lambda: prices.get(["SPY"])) == known
    assert prices.get(["QQQ"])["prices"] == {}


def test_second_request_gets_the_last_market_status_with_its_age(provider):
    market = MarketStatus()
    known = market.get()
    market._expires = 0
    assert ask_twice(provider, market.get) == known


def test_market_status_is_unknown_while_the_first_answer_is_missing(provider):
    assert ask_twice(provider, MarketStatus().get)["market_open"] is None


def test_second_request_waits_for_a_slow_provider_that_answers(provider):
    provider.silent = True
    prices = PositionPrices()
    threading.Thread(target=prices.get, args=(["SPY"],), daemon=True).start()
    assert provider.asked.wait(5)
    threading.Timer(1.5, provider.released.set).start()
    assert prices.get(["SPY"])["prices"]["SPY"]["price"] == 105
