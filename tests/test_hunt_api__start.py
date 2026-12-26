"""The dashboard shows the journal although the store of the replay jobs is out of order."""

import sqlite3

from dashboard.app import create_app
from db.logger import init_db, log_trade_open
from demo.jobs import JobStore


def test_dashboard_starts_while_the_job_store_cannot_be_opened(tmp_path, monkeypatch):
    db = str(tmp_path / "journal.db")
    init_db(db)
    log_trade_open(dict(ticker="SPY", direction="LONG", entry=100, shares=5), db)

    # What a full disk does: SQLite cannot create the shared-memory file of this WAL database.
    def full_disk(self):
        raise sqlite3.OperationalError("disk I/O error")

    with monkeypatch.context() as broken:
        broken.setattr(JobStore, "_connect", full_disk)
        client = create_app(db, demo_job_db_path=str(tmp_path / "jobs.db")).test_client()
        assert [p["ticker"] for p in client.get("/api/open").json] == ["SPY"]
        assert client.get("/api/demo/v1/runs").status_code == 500

    # With space again, the runs return without a restart.
    assert client.get("/api/demo/v1/runs").json["data"]["runs"] == []
