"""With Alpaca keys, bars come from Alpaca or not at all: never from the synthetic generator."""

import json

import pytest
import requests

from data.source import active_source_name, get_bars

BAR = {"t": "2026-06-10T14:00:00Z", "o": 1, "h": 3, "l": 1, "c": 2, "v": 7, "n": 1, "vw": 2}


@pytest.fixture
def alpaca_answers(monkeypatch):
    """Set what Alpaca's REST server answers."""
    monkeypatch.setenv("ALPACA_API_KEY", "test")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test")

    def answer(status, body):
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        monkeypatch.setattr(requests.Session, "request", lambda *_, **__: response)

    return answer


def test_bars_come_from_alpaca_when_keys_are_set(alpaca_answers):
    alpaca_answers(200, {"bars": {"SPY": [BAR]}, "next_page_token": None})
    assert active_source_name().startswith("alpaca")
    [bar] = get_bars("SPY", 120).to_dict("records")
    assert (bar["open"], bar["high"], bar["close"], bar["volume"]) == (1, 3, 2, 7)


@pytest.mark.parametrize(
    "status, body, message",
    [
        (200, {"bars": {}, "next_page_token": None}, "no bars for SPY"),
        (401, {"message": "unauthorized."}, "unauthorized"),
    ],
    ids=["no-bars", "refused-keys"],
)
def test_no_bars_from_alpaca_is_an_error(alpaca_answers, status, body, message):
    alpaca_answers(status, body)
    with pytest.raises(Exception, match=message):
        get_bars("SPY", 120)
