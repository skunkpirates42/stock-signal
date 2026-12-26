"""An explanation that was paid for must reach the reader."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

import config
from dashboard import app as dashboard_app
from db.logger import init_db, log_signal


def test_explanation_is_shown_although_a_replay_holds_the_write_lock(tmp_path, monkeypatch):
    db = str(tmp_path / "journal.db")
    init_db(db)
    signal_id = log_signal({"ticker": "AAA", "direction": "LONG", "confidence": 0.7}, db_path=db)
    monkeypatch.setattr(config, "LLM_PROVIDER", "anthropic")
    answers = []

    def answer(signal):
        answers.append(signal)
        return {"reasoning": "paid text", "synthesis_source": "anthropic:test"}

    monkeypatch.setattr(dashboard_app, "synthesize", answer)
    client = dashboard_app.create_app(db).test_client()
    url = f"/api/signals/{signal_id}/explain"

    writer = sqlite3.connect(db)
    writer.execute("BEGIN IMMEDIATE")
    response = client.post(url)
    writer.rollback()
    writer.close()

    assert response.status_code == 200
    assert response.json["reasoning"] == "paid text"
    # The text is kept, so asking again does not pay again.
    assert client.post(url).json["reasoning"] == "paid text"
    assert len(answers) == 1


@pytest.mark.parametrize(
    "source", ["anthropic:test", "template (fell back from anthropic: timeout)"]
)
def test_asking_twice_at_once_calls_the_provider_once(tmp_path, monkeypatch, source):
    db = str(tmp_path / "journal.db")
    init_db(db)
    signal_id = log_signal({"ticker": "AAA", "direction": "LONG", "confidence": 0.7}, db_path=db)
    answers = []
    second_request_asks = threading.Event()

    def answer(signal):
        answers.append(signal)
        if len(answers) > 1:
            second_request_asks.set()
        # A provider needs seconds, so a second request arrives before the first is answered.
        second_request_asks.wait(1)
        return {"reasoning": f"text {len(answers)}", "synthesis_source": source}

    monkeypatch.setattr(dashboard_app, "synthesize", answer)
    app = dashboard_app.create_app(db)

    def ask(_):
        return app.test_client().post(f"/api/signals/{signal_id}/explain").json["reasoning"]

    with ThreadPoolExecutor(2) as pool:
        texts = list(pool.map(ask, range(2)))

    assert texts == ["text 1", "text 1"]
    assert len(answers) == 1
    # Asking again later tries a failed provider again, but never pays for a saved text.
    assert ask(0) == ("text 2" if source.startswith("template") else "text 1")
