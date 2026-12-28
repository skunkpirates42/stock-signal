"""Gate comparison and review must report the evidence they actually hold."""

import json
import resource
from pathlib import Path

import pandas as pd
import pytest

import config
from analytics.research_review import _marked_net_by_ticker, marked_metrics, review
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
    # The holdouts share June 10, and AAA has no bars on June 11: two comparable sessions.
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
            ("first", "2026-06-09", "2026-06-10T16:30Z", "holdout"),
            ("second", "2026-06-10T16:30Z", "2026-06-12", "holdout"),
        )
    ]
    (tmp_path / "windows.json").write_text(json.dumps(windows))
    run_comparison(
        tmp_path / "bars.json", tmp_path / "windows.json", tmp_path / "out", allow_synthetic=True
    )
    report = review(tmp_path / "out")
    decision = report["decision"]
    assert decision["sessions_observed"] == 2
    assert "insufficient independent sessions (2 < 60)" in decision["reasons"]
    missing = {row["window"]: row["stale_data_fraction"] for row in report["trials"]}
    assert missing == {"dev": 0, "first": 0, "second": 0.5}
    second = next(row for row in report["trials"] if row["window"] == "second")
    assert second["session_coverage"] == {
        "expected": 2,
        "observed": 2,
        "missing": 0,
        "eligible": 1,
        "paired": 1,
    }


def assert_reported_loss(summary, tmp_path):
    table = [
        [cell.strip() for cell in line.split("|")[1:-1]]
        for line in (tmp_path / "out" / "comparison.md").read_text().splitlines()
        if line.startswith("|")
    ]
    column = table[0].index("Opportunity loss")
    shown = {(row[0], row[1]): row[column] for row in table[2:]}
    for row in summary:
        checks = row["diagnostics"]["candidate_gate_checks"]
        loss = row["diagnostics"]["opportunity_loss"]
        rejected = checks.get("rejected", 0)
        assert loss["rejected_candidates"] == sum(loss["by_reason"].values()) == rejected
        assert shown[(row["window"]["name"], row["variant"])] == str(rejected)
        if row["variant"] == "baseline":
            assert loss["rejection_rate"] is None
        else:
            assert loss["rejection_rate"] == rejected / (rejected + checks.get("accepted", 0)) > 0


def test_quality_gate_rejections_are_not_reported_as_zero(tmp_path):
    summary = run_comparison(
        FIXTURES / "bars.json", FIXTURES / "windows.json", tmp_path / "out", allow_synthetic=True
    )
    assert_reported_loss(summary, tmp_path)


def test_review_applies_the_registered_risk_limits(tmp_path):
    # Between the holdout drawdowns of the regime variant (242) and the baseline (382).
    limits = {**REGISTRATION["risk_limits"], "max_marked_drawdown": 300, "max_stale_fraction": 0}
    summary = run_regime(tmp_path, {"risk_limits": limits})
    assert_reported_loss(summary, tmp_path)
    report = review(tmp_path / "out")
    reasons = report["decision"]["reasons"]
    assert "risk limits are unset" not in reasons
    exceeded = [reason for reason in reasons if "exceeds registered risk limit" in reason]
    assert exceeded == ["holdout/baseline: max_marked_drawdown exceeds registered risk limit"]
    # The comparison measured missing sessions, but nobody supplied an adverse-cost run.
    assert [reason for reason in reasons if "risk evidence is missing" in reason] == [
        "holdout/baseline: adverse_cost_loss risk evidence is missing",
        "holdout/regime: adverse_cost_loss risk evidence is missing",
    ]
    assert report["status"] == "inconclusive"


@pytest.mark.parametrize("symbols", [["SPY", "QQQ"], ["SPY", "QQQ", "AAA", "BBB"]])
def test_registered_run_refuses_another_universe(tmp_path, symbols):
    with pytest.raises(ValueError, match="symbols"):
        run_regime(tmp_path, {"symbols": symbols})
    assert not (tmp_path / "out").exists()


def test_registered_run_refuses_another_feed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # identity only; no signals needed
    dataset = tmp_path / "bars.json"
    dataset.write_bytes((FIXTURES / "bars.json").read_bytes())
    dataset.with_suffix(".meta.json").write_text(json.dumps({"feed": "alpaca:sip"}))
    for allow_synthetic in (False, True):
        with pytest.raises(ValueError, match="feed"):
            run_regime(tmp_path, {"feed": "alpaca:iex"}, dataset, allow_synthetic)
    assert not (tmp_path / "out").exists()
    assert run_regime(tmp_path, {"feed": "alpaca:sip"}, dataset, allow_synthetic=False)


def test_comparison_refuses_bars_the_engine_cannot_trade(tmp_path):
    # Each 15-minute bar starts on a five-minute boundary, so alignment alone accepts it, but
    # every entry then waits for a bar that never comes and all variants report zero trades.
    bars = {
        symbol: [row for row in rows if pd.Timestamp(row["timestamp"]).minute % 15 == 0]
        for symbol, rows in json.loads((FIXTURES / "bars.json").read_text()).items()
    }
    dataset = tmp_path / "bars.json"
    dataset.write_text(json.dumps(bars))
    with pytest.raises(ValueError, match="five-minute bars"):
        run_comparison(dataset, FIXTURES / "windows.json", tmp_path / "out", allow_synthetic=True)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("name,spread,slippage", [("base", 2, 1), ("adverse", 5, 2)])
def test_registered_run_uses_the_costs_it_registered(tmp_path, monkeypatch, name, spread, slippage):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # identity only; no signals needed
    registration = {"cost_policy_version": f"{name}-modeled-v1"}
    for costs in ((spread, 0, 0), (spread, slippage, 0.01), (7 - spread, slippage, 0)):
        for key, value in zip(("SPREAD_BPS", "SLIPPAGE_BPS", "FEE_PER_SHARE"), costs):
            monkeypatch.setattr(config, key, value)
        with pytest.raises(ValueError, match="registered cost policy"):
            run_regime(tmp_path, registration)
        assert not (tmp_path / "out").exists()
    for key, value in (("SPREAD_BPS", spread), ("SLIPPAGE_BPS", slippage), ("FEE_PER_SHARE", 0)):
        monkeypatch.setattr(config, key, value)
    assert run_regime(tmp_path, registration)


@pytest.mark.parametrize("end", ["2026-06-10T16:00-04:00", "2026-06-10T15:59-04:00"])
def test_review_values_every_bar_the_window_traded(end):
    # The replay trades each bar that starts before the end, so the 15:55 bar belongs to both.
    trade = {
        "ticker": "AAA",
        "direction": "LONG",
        "shares": 10,
        "entry": 100,
        "entry_cost": 0,
        "entry_at": "2026-06-10T19:50Z",
    }
    closed = {**trade, "ticker": "BBB", "exit_at": "2026-06-10T20:00Z", "exit_price": 97}
    closed.update(pnl=-30, costs=0)
    bars = {
        symbol: [
            {"timestamp": f"2026-06-10T{at}Z", "close": close}
            for at, close in (("19:45", 500), ("19:50", 101), ("19:55", 104))
        ]
        for symbol in ("AAA", "BBB")
    }
    marked = marked_metrics([trade, closed], bars, "2026-06-10T15:50-04:00", end)
    assert marked["marked_net_pnl"] == 40 - 30
    assert marked["open_position_net_contribution"] == 40
    assert marked["max_marked_drawdown"] == 20 - 10


def test_review_accepts_windows_that_meet_inside_the_last_bar(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # sessions only; no signals needed
    windows = json.loads((FIXTURES / "windows.json").read_text())
    windows[0]["end"] = windows[1]["start"] = "2026-06-09T15:59-04:00"
    (tmp_path / "windows.json").write_text(json.dumps(windows))
    run_comparison(
        FIXTURES / "bars.json", tmp_path / "windows.json", tmp_path / "out", allow_synthetic=True
    )
    for row in review(tmp_path / "out")["trials"]:
        assert set(row["eligible_sessions"]) <= set(row["marked"]["marked_pnl_by_session"])


def test_result_without_the_best_ticker_leaves_out_its_open_position(tmp_path, monkeypatch):
    # The window ends while positions are open, and part of the best ticker's gain is unrealized.
    windows = json.loads((FIXTURES / "windows.json").read_text())
    windows[1]["end"] = "2026-06-10T19:30Z"
    (tmp_path / "windows.json").write_text(json.dumps(windows))
    out = tmp_path / "out"
    run_comparison(FIXTURES / "bars.json", tmp_path / "windows.json", out, allow_synthetic=True)
    open_gains = 0
    for row in review(out)["trials"]:
        folder = out / row["window"] / row["variant"]
        last = {
            symbol: rows[-1]["close"]
            for symbol, rows in json.loads((folder / "bars.json").read_text()).items()
        }
        by_ticker = {}
        for trade in json.loads((folder / "trades.json").read_text()):
            pnl = trade["pnl"]
            if trade["outcome"] == "OPEN":
                sign = 1 if trade["direction"] == "LONG" else -1
                pnl = sign * (last[trade["ticker"]] - trade["entry"]) * trade["shares"]
                pnl -= trade["entry_cost"]
            by_ticker.setdefault(trade["ticker"], {}).setdefault(trade["outcome"], []).append(pnl)
        totals = {t: sum(map(sum, outcomes.values())) for t, outcomes in by_ticker.items()}
        best = max(totals, key=totals.get, default=None)
        open_gains += abs(sum(by_ticker.get(best, {}).get("OPEN", []))) > 1
        others = sum(total for ticker, total in totals.items() if ticker != best)
        assert row["removal"]["without_best_ticker"] == pytest.approx(others, abs=0.01)
    assert open_gains


def test_ticker_removal_includes_attributable_cashflows_on_mark_timeline():
    start, end = "2026-06-09T13:30Z", "2026-06-09T13:35Z"
    trades = [{"ticker": "ONE", "direction": "LONG", "entry_at": start, "entry": 100, "shares": 1}]
    bars = {"ONE": [{"timestamp": start, "close": 110}]}
    cashflows = [
        {
            "logical_key": "dividend-1",
            "occurred_at": end,
            "receivable_delta": 2,
            "payload_json": json.dumps({"symbol": "ONE"}),
        }
    ]

    total = marked_metrics(trades, bars, start, end, 100000, cashflows)["marked_net_pnl"]
    by_ticker = _marked_net_by_ticker(trades, bars, start, end, 100000, cashflows)

    assert total == pytest.approx(12)
    assert total - max(by_ticker.values()) == pytest.approx(0)


def test_ticker_removal_is_unavailable_for_unattributed_cashflow():
    start, end = "2026-06-09T13:30Z", "2026-06-09T13:35Z"
    trades = [{"ticker": "ONE", "direction": "LONG", "entry_at": start, "entry": 100, "shares": 1}]
    bars = {"ONE": [{"timestamp": start, "close": 110}]}
    cashflows = [{"logical_key": "dividend-1", "occurred_at": end, "receivable_delta": 2}]

    assert _marked_net_by_ticker(trades, bars, start, end, 100000, cashflows) is None


def test_ticker_contribution_uses_portfolio_timeline_and_keeps_flow_only_ticker():
    start, end = "2026-06-09T13:30Z", "2026-06-09T13:40Z"
    trades = [{"ticker": "ONE", "direction": "LONG", "entry_at": start, "entry": 100, "shares": 1}]
    bars = {
        "ONE": [{"timestamp": start, "close": 110}],
        "OTHER": [{"timestamp": "2026-06-09T13:35Z", "close": 50}],
    }
    cashflows = [
        {
            "logical_key": "dividend-1",
            "occurred_at": end,
            "receivable_delta": 2,
            "payload_json": json.dumps({"symbol": "ONE"}),
        },
        {
            "logical_key": "adjustment-1",
            "occurred_at": end,
            "cash_delta": 3,
            "payload_json": json.dumps({"ticker": "FLOW_ONLY"}),
        },
    ]

    by_ticker = _marked_net_by_ticker(trades, bars, start, end, 100000, cashflows)

    assert by_ticker["ONE"] == pytest.approx(12)
    assert by_ticker["FLOW_ONLY"] == pytest.approx(3)


def test_review_stopped_by_a_full_disk_can_be_repeated(tmp_path):
    out = tmp_path / "out"
    run_comparison(FIXTURES / "bars.json", FIXTURES / "windows.json", out, allow_synthetic=True)
    before = {path.name for path in out.iterdir()}

    # Like a full disk, a file size limit cuts a write halfway with an OSError.
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (8192, limits[1]))
    try:
        with pytest.raises(OSError):
            review(out)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    assert {path.name for path in out.iterdir()} == before | {"decision-memo.md"}

    report = review(out)
    saved = json.loads((out / "marked-review.json").read_text())
    assert (saved["trials"], saved["decision"]) == (report["trials"], report["decision"])
    memo = (out / "decision-memo.md").read_text()
    assert all(reason in memo for reason in report["decision"]["reasons"])
    assert {path.name for path in out.iterdir()} == before | {
        "marked-review.json",
        "decision-memo.md",
    }
