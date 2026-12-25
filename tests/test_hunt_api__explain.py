"""An explanation that was paid for must reach the reader."""

import sqlite3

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
