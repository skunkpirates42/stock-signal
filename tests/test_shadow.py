import json
import sqlite3
import sys

import pandas as pd
import pytest

import config
from data.sessions import calendar, session_bounds
from research.shadow import ShadowRunner, replay_shadow
from trades.executor import PaperBroker

REGISTRATION = {
    "operator": "fixture-operator",
    "prospective_start": "2026-06-10T13:30Z",
    "review_after_completed_sessions": 60,
}


def signal(symbol, _window):
    return {"ticker": symbol, "direction": "LONG", "entry": 100, "stop": 99, "target": 102}


def bar(timestamp, volume=100, close=100):
    return {
        "timestamp": timestamp,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": volume,
    }


def prior_history(day):
    days = [
        str(value.date()) for value in calendar(int(day[:4])).sessions if str(value.date()) < day
    ][-20:]
    rows = []
    for value in days:
        opening, closing = session_bounds(value + "T17:00Z")
        rows.extend(
            bar(timestamp, 100)
            for timestamp in pd.date_range(opening, closing - pd.Timedelta(minutes=5), freq="5min")
        )
    return days, {"AAA": rows}


def session_bars(day, volume=100):
    opening, closing = session_bounds(day + "T17:00Z")
    return [
        bar(timestamp, volume)
        for timestamp in pd.date_range(opening, closing - pd.Timedelta(minutes=5), freq="5min")
    ]


def test_rvol_history_is_explicit_and_restart_duplicate_is_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    days, history = prior_history("2026-06-10")
    db = str(tmp_path / "shadow.db")
    runner = ShadowRunner(
        ["AAA"],
        db_path=db,
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    runner.initialize_history(history, completed_sessions=days, feed_identity="fixture:IEX")
    assert runner.artifact()["completed_sessions"] == 0
    assert runner.artifact()["seeded_history_sessions"] == 20
    with pytest.raises(ValueError, match="one-time"):
        runner.initialize_history(history, completed_sessions=days, feed_identity="fixture:IEX")
    event = {"AAA": bar("2026-06-10T13:30Z", 150)}
    assert runner.process_completed_batch(event)["processed"]
    with sqlite3.connect(db) as conn:
        baseline, rvol = [
            json.loads(row[0])
            for row in conn.execute(
                "SELECT gate_json FROM shadow_candidates WHERE variant IN ('baseline','rvol') ORDER BY variant"
            )
        ]
    assert baseline["accepted"] and rvol["checks"]["rvol"]["observations"] == 20
    assert rvol["checks"]["rvol"]["value"] == 1.5
    restarted = ShadowRunner(
        ["AAA"],
        db_path=db,
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        run_id=runner.run_id,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    assert restarted.process_completed_batch(event)["duplicate"]
    assert (
        restarted.artifact()["variants"]["baseline"]["account"]
        != restarted.artifact()["variants"]["rvol"]["account"]
    )


def test_shadow_is_offline_stale_and_replay_parity(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr(config, "BROKER", "alpaca")

    class NoBrokerClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("shadow must never instantiate a broker client")

    monkeypatch.setitem(
        sys.modules, "trades.alpaca_broker", type("SpyModule", (), {"AlpacaBroker": NoBrokerClient})
    )

    def order_submission_spy(*_args, **_kwargs):
        raise AssertionError("shadow must never submit an order")

    monkeypatch.setattr(PaperBroker, "submit_order", order_submission_spy, raising=False)
    event = {"AAA": bar("2026-06-10T13:30Z", 150)}
    result = replay_shadow(
        [event],
        symbols=["AAA"],
        db_path=str(tmp_path / "replay.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    live = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "live.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    assert live.process_completed_batch(event)["event_sha256"]
    assert live.process_completed_batch({"AAA": bar("2026-06-10T13:35Z")})["processed"]
    assert result["variants"].keys() == live.artifact()["variants"].keys()
    stale = live.process_completed_batch(
        {"AAA": bar("2026-06-10T13:40Z")}, received_at="2026-06-10T14:00Z"
    )
    assert stale["stale"]
    with sqlite3.connect(str(tmp_path / "live.db")) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM shadow_candidates WHERE status='rejected'"
            ).fetchone()[0]
            >= 2
        )


def test_replay_preserves_original_receipt_time_and_stale_decision(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    event = {"AAA": bar("2026-06-10T13:30Z")}
    received = "2026-06-10T14:00Z"
    live = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "live-stale.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    live.process_completed_batch(event, received_at=received)
    replay_shadow(
        [{"bars": event, "received_at": received}],
        symbols=["AAA"],
        db_path=str(tmp_path / "replay-stale.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    with (
        sqlite3.connect(str(tmp_path / "live-stale.db")) as live_db,
        sqlite3.connect(str(tmp_path / "replay-stale.db")) as replay_db,
    ):
        live_rows = live_db.execute(
            "SELECT eligibility_json,gate_json,status FROM shadow_candidates ORDER BY variant"
        ).fetchall()
        replay_rows = replay_db.execute(
            "SELECT eligibility_json,gate_json,status FROM shadow_candidates ORDER BY variant"
        ).fetchall()
    assert [(json.loads(row[0])["reason"], row[1], row[2]) for row in live_rows] == [
        (json.loads(row[0])["reason"], row[1], row[2]) for row in replay_rows
    ]


def test_entry_does_not_trigger_exit_until_next_observation_and_cash_is_isolated(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    runner = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "cash.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    runner.process_completed_batch(
        {"AAA": bar("2026-06-10T13:30Z")}
    )  # baseline queues; RVOL lacks history
    runner.process_completed_batch(
        {"AAA": {**bar("2026-06-10T13:35Z"), "high": 103}}
    )  # baseline opens after exit scan
    baseline = runner.variants["baseline"]["broker"]
    assert baseline.has_open("AAA") and "pending_exit" not in baseline.open_positions["AAA"]
    runner.process_completed_batch({"AAA": {**bar("2026-06-10T13:40Z"), "high": 103}})
    assert baseline.open_positions["AAA"]["pending_exit"]["reason"] == "target"
    runner.process_completed_batch({"AAA": bar("2026-06-10T13:45Z", close=102)})
    assert baseline.capital > runner.variants["rvol"]["broker"].capital


def test_history_and_events_reject_future_incomplete_duplicate_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    runner = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "validity.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    days, history = prior_history("2026-06-10")
    with pytest.raises(ValueError, match="incomplete"):
        runner.initialize_history(
            {"AAA": history["AAA"][:-1]}, completed_sessions=days, feed_identity="fixture:IEX"
        )
    with pytest.raises(ValueError, match="completed"):
        runner.process_completed_batch(
            {"AAA": bar("2026-06-10T13:30Z")}, received_at="2026-06-10T13:34Z"
        )
    with pytest.raises(ValueError, match="aligned"):
        runner.process_completed_batch({"AAA": bar("2026-06-10T13:31Z")})

    def fail(*_args):
        raise RuntimeError("simulated crash")

    runner.candidate_factory = fail
    with pytest.raises(RuntimeError, match="simulated crash"):
        runner.process_completed_batch({"AAA": bar("2026-06-10T13:30Z")})
    assert runner.watermark is None
    with sqlite3.connect(str(tmp_path / "validity.db")) as conn:
        assert conn.execute("SELECT count(*) FROM shadow_events").fetchone()[0] == 0
    runner.candidate_factory = signal
    assert runner.process_completed_batch({"AAA": bar("2026-06-10T13:30Z")})["processed"]


def test_capture_cannot_consume_pre_registration_bars_or_late_history(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    runner = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "causal.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    days, history = prior_history("2026-06-10")
    runner.initialize_history(history, completed_sessions=days, feed_identity="fixture:IEX")
    with pytest.raises(ValueError, match="precedes"):
        runner.process_completed_batch({"AAA": bar("2026-06-08T13:30Z")})
    runner.process_completed_batch({"AAA": bar("2026-06-10T13:30Z")})
    with pytest.raises(ValueError, match="locked"):
        runner.initialize_history(history, completed_sessions=days, feed_identity="fixture:IEX")


def test_restart_rejects_config_change_and_future_events_do_not_change_prior_candidates(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    db = str(tmp_path / "frozen.db")
    runner = ShadowRunner(
        ["AAA"],
        db_path=db,
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    runner.process_completed_batch({"AAA": bar("2026-06-10T13:30Z")})
    with sqlite3.connect(db) as conn:
        before = conn.execute(
            "SELECT raw_json,gate_json FROM shadow_candidates ORDER BY variant"
        ).fetchall()
    runner.process_completed_batch({"AAA": bar("2026-06-10T13:35Z", volume=999999)})
    with sqlite3.connect(db) as conn:
        assert (
            conn.execute(
                "SELECT raw_json,gate_json FROM shadow_candidates WHERE timestamp=? ORDER BY variant",
                ("2026-06-10T13:30:00+00:00",),
            ).fetchall()
            == before
        )
    monkeypatch.setattr(config, "POSITION_PCT", config.POSITION_PCT / 2)
    with pytest.raises(ValueError, match="frozen shadow"):
        ShadowRunner(
            ["AAA"],
            db_path=db,
            feed_identity="fixture:IEX",
            registration=REGISTRATION,
            run_id=runner.run_id,
            candidate_factory=signal,
            candidate_factory_identity="fixture-v1",
        )


@pytest.mark.parametrize(
    "name,value",
    [
        ("LLM_MODEL", "other"),
        ("DASHBOARD_PORT", 8123),
        ("ALERT_SOUND", ""),
        ("BACKTEST_BARS", 500),
        ("ACCOUNT_NAMESPACE", "other"),
    ],
)
def test_run_resumes_after_a_setting_that_no_shadow_decision_reads_has_changed(
    tmp_path, monkeypatch, name, value
):
    runner = _runner(tmp_path / "shadow.db")
    monkeypatch.setattr(config, name, value)
    assert _runner(tmp_path / "shadow.db", runner.run_id).run_id == runner.run_id


@pytest.mark.parametrize(
    "name,value",
    [("SESSION_POLICY", "flatten"), ("SPREAD_BPS", 7.0), ("ATR_STOP_MULT", 9.0), ("MIN_RR", 9.0)],
)
def test_run_refuses_a_changed_setting_that_its_decisions_or_fills_read(
    tmp_path, monkeypatch, name, value
):
    runner = _runner(tmp_path / "shadow.db")
    monkeypatch.setattr(config, name, value)
    with pytest.raises(ValueError, match="frozen shadow"):
        _runner(tmp_path / "shadow.db", runner.run_id)


def test_expired_candidates_do_not_cross_sessions_and_rvol_handles_early_close_and_dst(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    runner = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "expiry.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    runner.process_completed_batch({"AAA": bar("2026-06-10T13:30Z")})
    runner.process_completed_batch({"AAA": bar("2026-06-11T13:30Z")})
    assert not runner.variants["baseline"]["broker"].has_open("AAA")
    assert runner.artifact()["completed_sessions"] == 0
    with sqlite3.connect(str(tmp_path / "expiry.db")) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM shadow_issues WHERE reason='incomplete_session'"
            ).fetchone()[0]
            == 1
        )
    registration = {**REGISTRATION, "prospective_start": "2026-11-30T19:30Z"}
    days, history = prior_history("2026-11-30")
    early = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "early.db"),
        feed_identity="fixture:IEX",
        registration=registration,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    early.initialize_history(history, completed_sessions=days, feed_identity="fixture:IEX")
    early.process_completed_batch({"AAA": bar("2026-11-30T19:30Z", 150)})
    with sqlite3.connect(str(tmp_path / "early.db")) as conn:
        detail = json.loads(
            conn.execute("SELECT gate_json FROM shadow_candidates WHERE variant='rvol'").fetchone()[
                0
            ]
        )
    assert detail["checks"]["rvol"]["observations"] == 19  # Black Friday lacks this late bucket.
    march_registration = {**REGISTRATION, "prospective_start": "2026-03-10T14:00Z"}
    days, history = prior_history("2026-03-10")
    dst = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "dst.db"),
        feed_identity="fixture:IEX",
        registration=march_registration,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    dst.initialize_history(history, completed_sessions=days, feed_identity="fixture:IEX")
    dst.process_completed_batch({"AAA": bar("2026-03-10T14:00Z", 150)})
    with sqlite3.connect(str(tmp_path / "dst.db")) as conn:
        detail = json.loads(
            conn.execute("SELECT gate_json FROM shadow_candidates WHERE variant='rvol'").fetchone()[
                0
            ]
        )
    assert detail["checks"]["rvol"]["value"] == 1.5


def test_full_prospective_session_is_counted_without_next_day(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    runner = ShadowRunner(
        ["AAA"],
        db_path=str(tmp_path / "complete.db"),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=signal,
        candidate_factory_identity="fixture-v1",
    )
    for current in session_bars("2026-06-10"):
        assert runner.process_completed_batch({"AAA": current})["processed"]
    artifact = runner.artifact()
    assert artifact["completed_sessions"] == 1
    assert artifact["seeded_history_sessions"] == 0


def _hold(symbol, _window):
    return {"ticker": symbol, "direction": "LONG", "entry": 100, "stop": 90, "target": 120}


def _runner(path, run_id=None, factory=_hold):
    return ShadowRunner(
        ["AAA"],
        db_path=str(path),
        feed_identity="fixture:IEX",
        registration=REGISTRATION,
        candidate_factory=factory,
        candidate_factory_identity="fixture-v1",
        run_id=run_id,
    )


def _saved(runner):
    with sqlite3.connect(runner.db_path) as conn:
        state = conn.execute(
            "SELECT state_json FROM shadow_state WHERE run_id=?", (runner.run_id,)
        ).fetchone()[0]
        opened = conn.execute(
            "SELECT variant,timestamp,payload_json FROM shadow_positions WHERE run_id=?",
            (runner.run_id,),
        ).fetchall()
    return json.loads(json.dumps([json.loads(state), opened]).replace(runner.run_id, "run"))


def test_two_runners_on_one_run_keep_one_portfolio(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    # The third price reaches the target, so the first runner closes a trade.
    prices = [100, 100, 125, 125, 125, 126, 127, 128]
    batches = [
        {"AAA": bar(value["timestamp"], close=price)}
        for value, price in zip(session_bars("2026-06-10"), prices, strict=False)
    ]
    alone = _runner(tmp_path / "alone.db")
    for batch in batches:
        alone.process_completed_batch(batch)

    first = _runner(tmp_path / "shared.db")
    second = _runner(tmp_path / "shared.db", first.run_id)
    for batch in batches[:4]:
        first.process_completed_batch(batch)
    assert first.artifact()["variants"]["baseline"]["capital"] > config.STARTING_CAPITAL
    assert second.artifact() == first.artifact()
    assert second.process_completed_batch(batches[3])["duplicate"]
    for batch in batches[4:]:
        second.process_completed_batch(batch)
    assert first.process_completed_batch(batches[7])["duplicate"]

    assert _saved(second) == _saved(alone)
    assert len(first.windows["AAA"]) == len(batches)


def test_history_cannot_be_added_after_another_runner_started_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    days, history = prior_history("2026-06-10")
    first = _runner(tmp_path / "shared.db")
    second = _runner(tmp_path / "shared.db", first.run_id)
    first.process_completed_batch({"AAA": bar("2026-06-10T13:30Z")})
    with pytest.raises(ValueError, match="locked"):
        second.initialize_history(history, completed_sessions=days)
    assert len(_saved(first)[0]["windows"]["AAA"]) == 1


def test_batch_stopped_with_ctrl_c_can_be_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    batches = [{"AAA": value} for value in session_bars("2026-06-10")[:4]]
    alone = _runner(tmp_path / "alone.db")
    for batch in batches:
        alone.process_completed_batch(batch)

    stop = []

    def interrupted(symbol, window):
        if stop:
            raise stop.pop()
        return _hold(symbol, window)

    runner = _runner(tmp_path / "stopped.db", factory=interrupted)
    runner.process_completed_batch(batches[0])
    stop.append(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        runner.process_completed_batch(batches[1])
    for batch in batches[1:]:
        assert runner.process_completed_batch(batch)["processed"]
    assert _saved(runner) == _saved(alone)


def test_artifact_stopped_with_ctrl_c_does_not_lose_the_portfolio(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    batches = [{"AAA": value} for value in session_bars("2026-06-10")[:6]]
    alone = _runner(tmp_path / "alone.db")
    for batch in batches:
        alone.process_completed_batch(batch)
    first = _runner(tmp_path / "shared.db")
    second = _runner(tmp_path / "shared.db", first.run_id)
    for batch in batches[:4]:
        first.process_completed_batch(batch)

    def stop(**_kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("research.shadow.PaperBroker", stop)
        with pytest.raises(KeyboardInterrupt):
            second.artifact()
    for batch in batches[4:]:
        second.process_completed_batch(batch)
    assert _saved(second) == _saved(alone)


def test_history_stopped_with_ctrl_c_can_be_loaded_again(tmp_path):
    # One session is shorter than the window, so a bar loaded twice would show.
    history = {"AAA": session_bars("2026-06-09")}
    loaded = _runner(tmp_path / "alone.db")
    loaded.initialize_history(history, completed_sessions=["2026-06-09"])
    runner = _runner(tmp_path / "stopped.db")
    save = runner._save

    def stop(_conn):
        raise KeyboardInterrupt

    runner._save = stop
    with pytest.raises(KeyboardInterrupt):
        runner.initialize_history(history, completed_sessions=["2026-06-09"])
    runner._save = save
    runner.initialize_history(history, completed_sessions=["2026-06-09"])
    assert _saved(runner) == _saved(loaded)


@pytest.mark.parametrize("stop_received_at", ["2026-06-10T14:00Z", "2026-06-10T14:01Z"])
def test_late_shadow_stop_survives_another_trigger_and_restart(
    tmp_path, monkeypatch, stop_received_at
):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    path = tmp_path / "shadow.db"
    runner = _runner(path, factory=signal)
    for minute in (30, 35):
        runner.process_completed_batch({"AAA": bar(f"2026-06-10T13:{minute}Z")})
    for minute, price_range in [(40, {"low": 98}), (45, {"high": 103})]:
        result = runner.process_completed_batch(
            {"AAA": {**bar(f"2026-06-10T13:{minute}Z"), **price_range}},
            received_at=stop_received_at if minute == 40 else "2026-06-10T14:01Z",
        )
        assert result["stale"]
        position = runner.variants["baseline"]["broker"].open_positions["AAA"]
        assert position["pending_exit"]["reason"] == "stop"
    resumed = _runner(path, runner.run_id, factory=signal)
    resumed.process_completed_batch(
        {"AAA": bar("2026-06-10T13:55Z", close=100)}, received_at="2026-06-10T14:02Z"
    )
    broker = resumed.variants["baseline"]["broker"]
    assert broker.has_open("AAA")
    assert (
        broker.open_positions["AAA"]["pending_exit"]["received_at"]
        == pd.Timestamp(stop_received_at).isoformat()
    )
    resumed.process_completed_batch({"AAA": bar("2026-06-10T14:00Z", close=101)})
    (trade,) = broker.closed_trades
    assert trade["exit_reason"] == "stop"
    assert trade["exit_price"] == 101
    assert trade["exit_at"] == "2026-06-10T14:05:00+00:00"


@pytest.mark.parametrize("final_batch", ["missing", "late", "last_bucket_only"])
def test_shadow_flatten_waits_for_first_fresh_close_across_sessions(
    tmp_path, monkeypatch, final_batch
):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    path = tmp_path / "shadow.db"
    runner = _runner(path)
    for minute in (30, 35):
        runner.process_completed_batch({"AAA": bar(f"2026-06-10T13:{minute}Z")})
    if final_batch == "late":
        runner.process_completed_batch(
            {"AAA": bar("2026-06-10T19:50Z")}, received_at="2026-06-10T20:07Z"
        )
    if final_batch == "last_bucket_only":
        runner.process_completed_batch({"AAA": bar("2026-06-10T19:55Z")})
    if final_batch != "missing":
        position = runner.variants["baseline"]["broker"].open_positions["AAA"]
        assert position["pending_exit"]["reason"] == "session_close"
    resumed = _runner(path, runner.run_id)
    resumed.process_completed_batch({"AAA": bar("2026-06-11T13:30Z", close=101)})
    (trade,) = resumed.variants["baseline"]["broker"].closed_trades
    assert trade["exit_reason"] == "session_close"
    assert trade["exit_price"] == 101
    assert trade["exit_at"] == "2026-06-11T13:35:00+00:00"


def test_incomplete_shadow_session_recorded_once_across_restart(tmp_path):
    path = tmp_path / "shadow.db"
    runner = _runner(path)
    for row in (session_bars("2026-06-10")[0], session_bars("2026-06-10")[-1]):
        runner.process_completed_batch({"AAA": row})
    resumed = _runner(path, runner.run_id)
    resumed.process_completed_batch({"AAA": bar("2026-06-11T13:30Z")})
    resumed.process_completed_batch({"AAA": bar("2026-06-12T13:30Z")})
    with sqlite3.connect(path) as conn:
        issues = conn.execute(
            "SELECT payload_json FROM shadow_issues WHERE reason='incomplete_session' ORDER BY timestamp"
        ).fetchall()
    assert [json.loads(row[0])["session_day"] for row in issues] == ["2026-06-10", "2026-06-11"]


@pytest.mark.parametrize("policy", ["flatten", "overnight"])
def test_shadow_observes_the_entry_sessions_early_close(tmp_path, monkeypatch, policy):
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr(config, "SESSION_POLICY", policy)
    runner = _runner(tmp_path / "shadow.db")
    for timestamp in ["14:30", "14:35", "17:45", "17:50"]:
        runner.process_completed_batch({"AAA": bar(f"2026-11-27T{timestamp}Z")})
    broker = runner.variants["baseline"]["broker"]
    if policy == "flatten":
        (trade,) = broker.closed_trades
        assert trade["exit_at"] == "2026-11-27T17:55:00+00:00"
        assert trade["exit_reason"] == "session_close"
    else:
        runner.process_completed_batch({"AAA": bar("2026-11-30T14:30Z")})
        assert broker.has_open("AAA")
        assert "pending_exit" not in broker.open_positions["AAA"]
