"""The Groq backfill makes one request per signal, so it runs for minutes and meets refusals."""

from types import SimpleNamespace

import httpx
import openai
import pytest

import config
from db.logger import init_db, log_signal
from scripts import backfill_reasoning


@pytest.fixture
def journal(tmp_path, monkeypatch):
    db = str(tmp_path / "live.db")
    init_db(db)
    monkeypatch.setattr("sys.argv", ["backfill", "--db", db, "--provider", "groq"])
    return db


def log_waits(db, count):
    for n in range(count):
        log_signal({"ticker": f"T{n}", "direction": "WAIT", "confidence": 0.5}, db_path=db)


@pytest.mark.parametrize("key", ["", None])
def test_missing_groq_key_is_named(journal, monkeypatch, capsys, key):
    """.env.example ships a blank GROQ_API_KEY, and the SDK would ask for OPENAI_API_KEY."""
    log_waits(journal, 1)
    if key is None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
    else:
        monkeypatch.setenv("GROQ_API_KEY", key)
    monkeypatch.setattr(config, "GROQ_BASE_URL", "http://127.0.0.1:9/v1")

    backfill_reasoning.main()

    out = capsys.readouterr().out
    assert "GROQ_API_KEY" in out
    assert "OPENAI" not in out
    assert "updated 0 of 1 rows" in out


def test_rate_limit_is_waited_out_and_an_interrupt_keeps_the_checkpoint(journal, monkeypatch):
    log_waits(journal, 30)
    waits = []
    requests = []

    def create(messages, **_):
        requests.append(messages[0]["content"])
        if len(requests) == 3:
            request = httpx.Request("POST", "http://groq.invalid")
            response = httpx.Response(429, headers={"retry-after": "7.5"}, request=request)
            raise openai.RateLimitError("slow down", response=response, body=None)
        if len(requests) == 28:
            raise KeyboardInterrupt
        ticker = requests[-1].split('"ticker": "')[1].split('"')[0]
        message = SimpleNamespace(content=f"About {ticker}.")
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")])

    chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(openai, "OpenAI", lambda **_: SimpleNamespace(chat=chat))
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(backfill_reasoning.time, "sleep", waits.append)

    with pytest.raises(KeyboardInterrupt):
        backfill_reasoning.main()

    assert waits == [7.5]
    # The refused signal was asked again, and the second run needs only what was not saved.
    left = [row["ticker"] for row in backfill_reasoning.load_blank(journal)]
    assert left == [f"T{n}" for n in range(25, 30)]
    backfill_reasoning.main()
    with backfill_reasoning.closing(backfill_reasoning.sqlite3.connect(journal)) as conn:
        saved = conn.execute("SELECT ticker, reasoning FROM signals").fetchall()
    assert saved == [(f"T{n}", f"About T{n}.") for n in range(30)]
