"""Gate comparison and review must report the evidence they actually hold."""

import json
from pathlib import Path

import pandas as pd
import pytest

import config
from analytics.research_review import review
from data.sessions import session_bounds
from research import run_comparison

FIXTURES = Path(__file__).parent / "fixtures"
REGISTRATION = json.loads((FIXTURES / "regime_registration.json").read_text())


@pytest.fixture(autouse=True)
def declared_costs(monkeypatch):
    monkeypatch.setattr(config, "SPREAD_BPS", 2)


def run_regime(tmp_path, registration, dataset=FIXTURES / "bars.json", allow_synthetic=True):
    path = tmp_path / "registration.json"
    path.write_text(json.dumps({**REGISTRATION, **registration}))
    return run_comparison(
        dataset,
        FIXTURES / "windows.json",
        tmp_path / "out",
        allow_synthetic=allow_synthetic,
        experiment="regime",
        registration_path=path,
    )


def test_review_counts_sessions_of_every_holdout_window(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # sessions only; no signals needed
    days = ("2026-06-08", "2026-06-09", "2026-06-10", "2026-06-11")
    starts = [
        ts
        for day in days
        for ts in pd.date_range(session_bounds(day + "T17:00Z")[0], periods=78, freq="5min")
    ]
    # AAA has no bars on the last day, so only three of the four sessions are comparable.
    bars = {
        symbol: [
            {
                "timestamp": ts.isoformat(),
                "open": 100,
                "high": 100.1,
                "low": 99.9,
                "close": 100,
                "volume": 1000,
            }
            for ts in starts
            if symbol == "SPY" or ts < pd.Timestamp("2026-06-11", tz="UTC")
        ]
        for symbol in ("AAA", "SPY")
    }
    (tmp_path / "bars.json").write_text(json.dumps(bars))
    windows = [
        {"name": name, "start": start, "end": end, "role": role}
        for name, start, end, role in (
            ("dev", "2026-06-08", "2026-06-09", "development"),
            ("first", "2026-06-09", "2026-06-10", "holdout"),
            ("second", "2026-06-10", "2026-06-12", "holdout"),
        )
    ]
    (tmp_path / "windows.json").write_text(json.dumps(windows))
    run_comparison(
        tmp_path / "bars.json", tmp_path / "windows.json", tmp_path / "out", allow_synthetic=True
    )
    decision = review(tmp_path / "out")["decision"]
    assert decision["sessions_observed"] == 2
    assert "insufficient independent sessions (2 < 60)" in decision["reasons"]
