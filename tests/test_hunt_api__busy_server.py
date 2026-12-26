"""Requests that wait for a provider must leave the server able to answer from the journal."""

import http.client
import threading
from unittest.mock import Mock

import pytest
import waitress
from waitress import wasyncore

import run_dashboard
from dashboard import app as dashboard_app
from db.logger import init_db, log_signal, log_trade_open


@pytest.fixture
def hanging_providers(monkeypatch):
    """Prices, clock and LLM do not answer until the test ends, as when a name lookup hangs."""
    monkeypatch.setenv("ALPACA_API_KEY", "offline-key")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "offline-secret")
    released = threading.Event()
    waiting = threading.Semaphore(0)

    def hang(*_, **__):
        waiting.release()
        released.wait(20)
        raise dashboard_app.sqlite3.OperationalError("the test has ended")

    monkeypatch.setattr("dashboard.prices.requests.get", hang)
    monkeypatch.setattr(dashboard_app, "synthesize", hang)
    yield Mock(waiting=waiting, released=released)
    released.set()


@pytest.fixture
def served_port(monkeypatch, tmp_path, hanging_providers):
    """The port of the server that run_dashboard.main() starts, on a free port."""
    db = str(tmp_path / "journal.db")
    init_db(db)
    for ticker in ("AAA", "BBB"):
        log_signal({"ticker": ticker, "direction": "LONG", "confidence": 0.7}, db_path=db)
    log_trade_open(
        {
            "ticker": "SPY",
            "direction": "LONG",
            "entry": 100,
            "stop": 95,
            "target": 110,
            "shares": 1,
        },
        db,
    )
    monkeypatch.setattr(run_dashboard.config, "DB_PATH", db)
    monkeypatch.setattr(run_dashboard, "configure_logging", Mock())
    monkeypatch.setattr(run_dashboard, "keep_request_log_on_console", Mock())
    serve = Mock()
    monkeypatch.setattr(run_dashboard, "serve", serve)
    run_dashboard.main()
    sockets = {}
    options = {**serve.call_args.kwargs, "port": 0}
    server = waitress.create_server(*serve.call_args.args, map=sockets, **options)
    stopped = threading.Event()

    def run():
        while not stopped.is_set():
            wasyncore.loop(timeout=0.1, map=sockets, count=1)

    loop = threading.Thread(target=run, daemon=True)
    loop.start()
    yield server.effective_port
    # In this order, or a late handler writes to a descriptor that the next test's file has reused.
    hanging_providers.released.set()
    server.task_dispatcher.shutdown(timeout=10)
    assert not server.task_dispatcher.threads
    stopped.set()
    loop.join(10)
    assert not loop.is_alive()
    wasyncore.close_all(sockets)


def test_status_answers_while_every_provider_hangs(served_port, hanging_providers):
    connections = []

    def send(method, path):
        connection = http.client.HTTPConnection("127.0.0.1", served_port, timeout=5)
        connections.append(connection)
        connection.request(method, path)
        return connection

    # One open positions page, and explanations asked for in two tabs or before and after a reload.
    for method, path in [
        ("GET", "/api/position-prices"),
        ("GET", "/api/market-status"),
        ("POST", "/api/signals/1/explain"),
        ("POST", "/api/signals/2/explain"),
    ]:
        send(method, path)
        assert hanging_providers.waiting.acquire(timeout=5), path

    try:
        # The web app calls the status unavailable after 10 seconds.
        assert send("GET", "/api/status").getresponse().status == 200
    finally:
        for connection in connections:
            connection.close()
