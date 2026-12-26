"""argparse's `choices` only validates a value the user typed, not a default drawn from
config — so this covers the explicit post-parse check that catches an unsupported
LLM_PROVIDER (e.g. "template") slipping through as the --provider default.
"""

import sqlite3
import threading

import pytest

import config
from db.logger import init_db, log_signal
from scripts import backfill_reasoning


def test_unsupported_default_provider_exits_with_error(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "LLM_PROVIDER", "template")
    monkeypatch.setattr("sys.argv", ["backfill_reasoning.py", "--db", str(tmp_path / "d.db")])

    with pytest.raises(SystemExit) as exc_info:
        backfill_reasoning.main()

    assert exc_info.value.code == 2
    assert "anthropic" in capsys.readouterr().err


def test_explicit_provider_overrides_bad_default(monkeypatch, tmp_path):
    db = str(tmp_path / "d.db")
    init_db(db)
    monkeypatch.setattr(config, "LLM_PROVIDER", "template")
    monkeypatch.setattr(
        "sys.argv",
        ["backfill_reasoning.py", "--db", db, "--provider", "groq", "--dry-run"],
    )

    assert backfill_reasoning.main() == 0


def test_default_database_follows_the_configured_path(monkeypatch, tmp_path, capsys):
    db = str(tmp_path / "configured.db")
    init_db(db)
    log_signal({"ticker": "AAPL", "direction": "WAIT", "confidence": 0.5}, db_path=db)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(config, "DB_PATH", db)
    monkeypatch.setattr("sys.argv", ["backfill_reasoning.py", "--provider", "groq", "--dry-run"])

    assert backfill_reasoning.main() == 0

    assert "1 live signals with blank reasoning" in capsys.readouterr().out
    assert list(elsewhere.iterdir()) == []


def test_missing_database_is_refused_without_creating_it(monkeypatch, tmp_path, capsys):
    typo = tmp_path / "papertrade.db"
    monkeypatch.setattr(
        "sys.argv", ["backfill_reasoning.py", "--db", str(typo), "--provider", "groq", "--dry-run"]
    )

    with pytest.raises(SystemExit) as exc_info:
        backfill_reasoning.main()

    assert exc_info.value.code == 2
    assert str(typo) in capsys.readouterr().err
    assert not typo.exists()


def test_paid_batch_is_saved_although_a_replay_holds_the_write_lock(monkeypatch, tmp_path):
    db = str(tmp_path / "journal.db")
    init_db(db)
    row_id = log_signal({"ticker": "AAPL", "direction": "WAIT", "confidence": 0.5}, db_path=db)
    replay = sqlite3.connect(db, isolation_level=None, check_same_thread=False)
    release = threading.Timer(0.5, lambda: replay.execute("ROLLBACK"))

    def paid_batch(rows, db_path):
        replay.execute("BEGIN IMMEDIATE")
        release.start()
        return [("Three votes each way.", "anthropic:model", row["id"]) for row in rows]

    # Every connection gives up after 50 ms, so the lock outlasts one attempt.
    connect = sqlite3.connect
    monkeypatch.setattr(
        sqlite3, "connect", lambda *args, **kwargs: connect(*args, **{**kwargs, "timeout": 0.05})
    )
    monkeypatch.setattr(backfill_reasoning, "run_anthropic_batch", paid_batch)
    monkeypatch.setattr(
        "sys.argv", ["backfill_reasoning.py", "--db", db, "--provider", "anthropic"]
    )

    assert backfill_reasoning.main() == 0

    release.join()
    saved = replay.execute("SELECT id, reasoning, synthesis_source FROM signals").fetchall()
    replay.close()
    assert saved == [(row_id, "Three votes each way.", "anthropic:model")]
