"""A bar that was still forming when Alpaca was asked must not be returned as a finished one."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from data import alpaca_rest

SENT = datetime(2026, 6, 10, 14, 4, 58, tzinfo=timezone.utc)
FINISHED = "2026-06-10T13:55:00Z"
FORMING = "2026-06-10T14:00:00Z"


@pytest.fixture
def busy_alpaca(monkeypatch):
    """Answers 429 first, so the SDK waits and asks again, as it does when Alpaca is busy."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            busy = len(asked) == 1
            rows = [
                {"t": t, "o": 1, "h": 1, "l": 1, "c": 1, "v": 1, "n": 1, "vw": 1}
                for t in (FINISHED, FORMING)
            ]
            body = {} if busy else {"bars": {"SPY": rows}, "next_page_token": None}
            self.send_response(429 if busy else 200)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    real_request = requests.Session.request

    def to_local_server(session, method, _url, **kwargs):
        session.trust_env = False
        url = f"http://127.0.0.1:{server.server_port}/"
        return real_request(session, method, url, **kwargs)

    monkeypatch.setattr(requests.Session, "request", to_local_server)
    monkeypatch.setenv("ALPACA_API_KEY", "test")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test")
    yield asked
    server.shutdown()
    thread.join()
    server.server_close()


def test_bar_that_ends_while_the_request_is_retried_is_left_out(monkeypatch, busy_alpaca):
    now = [SENT]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    def wait(seconds):  # the SDK's pause before it asks again
        now[0] += timedelta(seconds=seconds)

    monkeypatch.setattr(alpaca_rest, "datetime", Clock)
    monkeypatch.setattr(time, "sleep", wait)

    bars = alpaca_rest.fetch_bars("SPY", 10)

    assert len(busy_alpaca) == 2 and now[0].minute == 5
    assert [t.strftime("%H:%M") for t in bars.timestamp] == ["13:55"]
