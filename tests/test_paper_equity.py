import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from db.logger import _connect, init_db, transaction
from db.paper_equity import (
    paper_equity_accounts,
    paper_equity_summary,
    record_paper_equity,
    utc_timestamp,
)
from tests.test_alpaca_broker import FakeClient
from trades.alpaca_broker import AlpacaBroker
from trades.review_paper_flows import review_paper_flows

FIRST = "2026-01-05T15:00:00Z"
SECOND = "2026-01-06T00:00:00Z"
LAST = "2026-01-06T23:59:59.999999Z"
HEADER = "reference,effective_at,amount\n"


@pytest.fixture
def journal(tmp_path):
    path = tmp_path / "paper.db"
    init_db(path)
    record_paper_equity(path, "Paper", FIRST, 25000)
    record_paper_equity(path, "Paper", SECOND, 24500)
    return path


@pytest.fixture
def statement(tmp_path):
    path = tmp_path / "flows.csv"
    path.write_text(HEADER)
    return path


def test_no_historical_basis_created_on_upgrade(tmp_path):
    path = tmp_path / "legacy.db"
    with _connect(path) as conn:
        conn.execute("CREATE TABLE trades(id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO trades VALUES (1)")
    assert paper_equity_accounts(path) == []
    assert paper_equity_summary(path, "Paper") is None
    init_db(path)
    assert paper_equity_summary(path, "Paper") is None


def test_capture_existing_reads_only_no_fallback_record_or_mixed_account(tmp_path):
    client = FakeClient()
    client.get_account = Mock(
        side_effect=[
            SimpleNamespace(id="Paper", equity="25000"),
            SimpleNamespace(id="Paper", equity="NaN"),
            SimpleNamespace(id="other", equity="5000"),
            SimpleNamespace(id="Paper", equity="24500"),
        ]
    )
    broker = AlpacaBroker(client=client, db_path=tmp_path / "paper.db")
    assert broker.reconcile() and broker.capital == 25000
    assert not broker.reconcile() and broker.capital == 25000
    assert broker.reconcile() and broker.capital == 24500
    assert client.get_account.call_count == 4
    assert paper_equity_accounts(broker.db_path) == ["Paper"]
    report = paper_equity_summary(broker.db_path, "Paper")
    assert report["observations"] == 2
    assert (report["first_equity"], report["last_equity"]) == (25000, 24500)
    assert report["deposits"] is report["withdrawals"] is report["net_pnl"] is None


def test_telemetry_write_failure_does_not_block_reconciliation(monkeypatch, tmp_path):
    def fail(*args):
        raise sqlite3.OperationalError("busy")

    monkeypatch.setattr("trades.alpaca_broker.record_paper_equity", fail)
    broker = AlpacaBroker(client=FakeClient(), db_path=tmp_path / "paper.db")
    assert broker.reconcile()
    assert paper_equity_accounts(broker.db_path) == []


def test_reviewed_zero_flows_explicitly_establish_return(journal, statement):
    review = review_paper_flows(journal, "Paper", SECOND, "ref", statement)
    assert review["applied"] is False
    assert paper_equity_summary(journal, "Paper")["net_pnl"] is None
    review_paper_flows(journal, "Paper", SECOND, "ref", statement, apply=True)
    result = paper_equity_summary(journal, "Paper")
    assert result["net_pnl"] == -500
    assert result["reviewed_return_pct"] == -2
    assert result["deposits"] == result["withdrawals"] == 0
    record_paper_equity(journal, "Paper", LAST, 24700)
    result = paper_equity_summary(journal, "Paper")
    assert result["net_pnl"] is None
    assert result["last_equity"] == 24700
    assert result["reviewed_end_at"] == utc_timestamp(SECOND)
    assert result["reviewed_end_equity"] == 24500
    assert result["reviewed_net_pnl"] == -500
    assert result["reviewed_return_pct"] == -2
    assert (
        paper_equity_summary(journal, "Paper", closed_from="2026-01-06")["reviewed_net_pnl"] is None
    )


def test_account_scope_dates_transfer_boundaries_and_corrections(journal, statement):
    record_paper_equity(journal, "paper", SECOND, 100000)
    record_paper_equity(journal, "paper", LAST, 110000)
    record_paper_equity(journal, "Paper", LAST, 24400)
    statement.write_text(HEADER + "dep,2026-01-05T19:00:00-05:00,100.45\n" + f"wd,{LAST},-90.12\n")
    review_paper_flows(journal, "Paper", LAST, "statement-1", statement, apply=True)
    with transaction(journal) as conn:
        conn.execute("BEGIN")
        assert paper_equity_accounts(journal) == ["Paper", "paper"]
        assert paper_equity_summary(journal, "paper")["net_pnl"] is None
        report = paper_equity_summary(journal, "Paper")
        assert report["net_pnl"] == -610.33
        assert report["reviewed_return_pct"] is None
        report = paper_equity_summary(
            journal, "Paper", closed_from="2026-01-06", closed_to="2026-01-06"
        )
        assert report["deposits"] == 0
        assert report["withdrawals"] == 90.12
        assert report["net_pnl"] == -9.88
        assert paper_equity_summary(journal, "Paper", closed_to="2026-01-04") is None
        assert paper_equity_summary(journal, "Paper", closed_to="2026-01-05")["net_pnl"] is None
    statement.write_text(HEADER)
    with pytest.raises(ValueError, match="replace"):
        review_paper_flows(journal, "Paper", LAST, "corrected", statement, apply=True)
    with pytest.raises(ValueError, match="previous coverage"):
        review_paper_flows(
            journal, "Paper", SECOND, "corrected", statement, apply=True, replace=True
        )
    review_paper_flows(journal, "Paper", LAST, "corrected", statement, apply=True, replace=True)
    assert paper_equity_summary(journal, "Paper")["net_pnl"] == -600
    with _connect(journal) as conn:
        assert [
            row[0] for row in conn.execute("SELECT evidence FROM paper_flow_reviews ORDER BY id")
        ] == ["statement-1", "corrected"]


@pytest.mark.parametrize(
    "rows",
    [
        f"dep,{FIRST},100",
        f"dep,{LAST},100",
        "dep,2026-01-05T20:00:00,100",
        f"dep,{SECOND},100\ndep,{SECOND},200",
        f"dep,{SECOND},0",
        f"dep,{SECOND},1.001",
        f"dep,{SECOND},NaN",
        f",{SECOND},100",
        f"dep,{SECOND},100,200",
    ],
)
def test_invalid_flow_input_does_not_certify_coverage(journal, statement, rows):
    statement.write_text(HEADER + rows + "\n")
    with pytest.raises(ValueError):
        review_paper_flows(journal, "Paper", SECOND, "ref", statement, apply=True)
    assert paper_equity_summary(journal, "Paper")["flows_reviewed_through"] is None


@pytest.mark.parametrize("opening", [0, -100])
def test_nonpositive_opening_has_no_percentage(journal, statement, opening):
    record_paper_equity(journal, "other", FIRST, opening)
    record_paper_equity(journal, "other", LAST, 100)
    review_paper_flows(journal, "other", LAST, "ref", statement, apply=True)
    report = paper_equity_summary(journal, "other")
    assert report["reviewed_return_pct"] is None
    assert report["net_pnl"] == 100 - opening
