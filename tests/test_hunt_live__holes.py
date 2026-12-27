"""Bars missing while the engine keeps running are fetched before they distort a decision."""

import sqlite3

import pandas as pd
import pytest

import config
from data.sessions import utc
from db.logger import _connect, log_trade_open
from live.trader import LiveTrader

STEP = pd.Timedelta(minutes=5)


def bar(ts, low=99, high=101):
    return dict(timestamp=utc(ts), open=100, high=high, low=low, close=100, volume=10)


class Rest:
    """REST history; one request per call, optionally unavailable."""

    def __init__(self, monkeypatch, start, count):
        self.bars = {utc(start) + i * STEP: bar(utc(start) + i * STEP) for i in range(count)}
        self.requests = 0
        self.down = False
        monkeypatch.setattr("live.trader.get_bars", self.get)

    def get(self, symbol, limit):
        self.requests += 1
        if self.down:
            raise ConnectionError("REST unavailable")
        return pd.DataFrame(list(self.bars.values())[-limit:])


def held(trader, symbol="AAA"):
    return [b["timestamp"] for b in trader.windows[symbol]]


def send_minutes(trader, start, minutes=range(5), low=99):
    for minute in minutes:
        ts = utc(start) + pd.Timedelta(minutes=minute)
        trader.on_minute_bar("AAA", ts, 100, 101, low, 100, 2)


@pytest.fixture
def running(tmp_path, monkeypatch):
    """An engine that seeded, then processed its first live bar at 14:00."""
    rest = Rest(monkeypatch, "2026-06-10T13:30Z", 6)
    trader = LiveTrader(["AAA"], str(tmp_path / "journal.db"))
    trader.seed()
    trader.process_batch({"AAA": bar("2026-06-10T14:00Z")})
    rest.requests = 0
    return trader, rest


def open_long(trader, symbol="AAA"):
    """A long at 100 (stop 98, target 104) that enters on the 14:05 bar."""
    trader.pending[symbol] = {
        "ticker": symbol,
        "direction": "LONG",
        "entry": 100.0,
        "stop": 98.0,
        "target": 104.0,
        "signal_id": 1,
        "decision_at": "2026-06-10T14:05:00+00:00",
    }
    trader.process_batch({s: bar("2026-06-10T14:05Z") for s in trader.symbols})
    assert trader.broker.has_open(symbol)


def journaled_exit(trader):
    with sqlite3.connect(trader.db_path) as conn:
        return conn.execute("SELECT exit_reason, exit_price, exit_at FROM trades").fetchone()


def test_silence_in_the_session_is_filled_before_the_next_decision(running):
    trader, rest = running
    # A backlog: REST already knows bars later than the one being decided.
    rest.bars |= {t: bar(t) for t in pd.date_range("2026-06-10T14:00Z", periods=20, freq=STEP)}
    trader.process_batch({"AAA": bar("2026-06-10T15:00Z")})
    assert held(trader) == list(pd.date_range("2026-06-10T13:30Z", "2026-06-10T15:00Z", freq=STEP))


def test_hole_at_the_end_of_the_previous_session_is_filled(running):
    # Friday afternoon was lost; Monday's first bar arrives.
    trader, rest = running
    trader.process_batch({"AAA": bar("2026-06-12T18:00Z")})
    lost = pd.date_range("2026-06-12T18:05Z", "2026-06-12T19:55Z", freq=STEP)
    rest.bars |= {t: bar(t) for t in lost}
    trader.process_batch({"AAA": bar("2026-06-15T13:30Z")})
    assert held(trader)[-len(lost) - 1 :] == [*lost, utc("2026-06-15T13:30Z")]


def test_consecutive_bars_need_no_request_also_overnight(running):
    trader, rest = running
    trader.process_batch({"AAA": bar("2026-06-10T14:05Z")})
    rest.bars[utc("2026-06-12T19:50Z")] = bar("2026-06-12T19:50Z")
    trader.process_batch({"AAA": bar("2026-06-12T19:55Z")})
    rest.requests = 0
    trader.process_batch({"AAA": bar("2026-06-15T13:30Z")})
    trader.process_batch({"AAA": bar("2026-06-15T13:35Z")})
    assert rest.requests == 0


def test_sparse_gap_with_rest_coverage_is_asked_for_once(running):
    trader, rest = running
    rest.bars[utc("2026-06-10T14:10Z")] = bar("2026-06-10T14:10Z")
    for ts in ("14:15", "14:20", "14:25"):
        trader.process_batch({"AAA": bar(f"2026-06-10T{ts}Z")})
    assert rest.requests == 1


def test_gap_recovery_ignores_cached_bars_from_the_future(running):
    trader, rest = running
    open_long(trader)
    trader.unfilled_gaps.add("AAA")
    trader.windows["AAA"].append(bar("2026-06-10T14:20Z", low=97))
    rest.bars[utc("2026-06-10T14:10Z")] = bar("2026-06-10T14:10Z")
    trader.process_batch({"AAA": bar("2026-06-10T14:15Z")})
    assert trader.broker.has_open("AAA")
    assert max(held(trader)) == utc("2026-06-10T14:15Z")


def test_stop_touched_in_an_incomplete_bucket_closes_the_position(running):
    # One minute bar was lost, so the stream alone produces no 14:10 bar.
    trader, rest = running
    open_long(trader)
    send_minutes(trader, "2026-06-10T14:10Z", minutes=(0, 1, 3, 4), low=97)
    rest.bars |= {utc(t): bar(t) for t in ("2026-06-10T14:00Z", "2026-06-10T14:05Z")}
    rest.bars[utc("2026-06-10T14:10Z")] = bar("2026-06-10T14:10Z", low=97)
    send_minutes(trader, "2026-06-10T14:15Z")
    trader.tick("2026-06-10T14:20:36Z")
    assert journaled_exit(trader) == ("recovered_stop", 98, "2026-06-10T14:15:00+00:00")


def test_stop_touched_in_a_failed_batch_closes_the_position(running, monkeypatch):
    trader, rest = running
    open_long(trader)
    touching = bar("2026-06-10T14:10Z", low=97)
    rest.bars |= {utc(t): bar(t) for t in ("2026-06-10T14:00Z", "2026-06-10T14:05Z")}
    rest.bars[touching["timestamp"]] = touching
    with monkeypatch.context() as patch:

        def locked(*args):
            raise sqlite3.OperationalError("database is locked")

        patch.setattr("live.trader._connect", locked)
        with pytest.raises(sqlite3.OperationalError) as failure:
            trader.process_batch({"AAA": touching})
    trader.record_worker_error(failure.value)
    trader.recover_worker_error()
    trader.process_batch({"AAA": bar("2026-06-10T14:15Z")})
    assert journaled_exit(trader)[:2] == ("recovered_stop", 98)
    assert held(trader).count(touching["timestamp"]) == 1


def test_stop_touched_in_a_hole_is_found_after_a_failed_request(running):
    trader, rest = running
    open_long(trader)
    for ts in ("14:00", "14:05", "14:10", "14:15"):
        ts = utc(f"2026-06-10T{ts}Z")
        rest.bars[ts] = bar(ts, low=97 if ts.minute == 10 else 99)
    rest.down = True
    trader.process_batch({"AAA": bar("2026-06-10T14:15Z")})
    assert trader.broker.has_open("AAA")
    rest.down = False
    trader.process_batch({"AAA": bar("2026-06-10T14:20Z")})
    assert journaled_exit(trader) == ("recovered_stop", 98, "2026-06-10T14:15:00+00:00")


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize(
    "missed_low,expected",
    [
        (97, ("recovered_stop", 98, "2026-06-10T14:15:00+00:00")),
        (99, ("target", 104, "2026-06-10T14:20:00+00:00")),
    ],
)
def test_deferred_target_waits_for_earlier_stop(running, restart, missed_low, expected):
    trader, rest = running
    open_long(trader)
    missed = utc("2026-06-10T14:10Z")
    rest.bars[missed] = bar(missed, low=missed_low)
    rest.down = True
    trader.process_batch({"AAA": bar("2026-06-10T14:15Z", high=105)})
    trader.process_batch({"AAA": bar("2026-06-10T14:20Z", low=95)})
    assert trader.broker.has_open("AAA")
    assert journaled_exit(trader) == (None, None, None)
    rest.down = False
    if restart:
        trader = LiveTrader(["AAA"], trader.db_path)
        trader.seed()
    trader.process_batch({"AAA": bar("2026-06-10T14:25Z")})
    assert journaled_exit(trader) == expected


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("empty", [False, True])
def test_stale_history_does_not_confirm_a_deferred_target(running, restart, empty):
    trader, rest = running
    open_long(trader)
    rest.down = True
    trader.process_batch({"AAA": bar("2026-06-10T14:15Z", high=105)})
    rest.down = False
    if empty:
        rest.bars.clear()
    else:
        rest.bars[utc("2026-06-10T14:05Z")] = bar("2026-06-10T14:05Z")
    if restart:
        trader = LiveTrader(["AAA"], trader.db_path)
        trader.seed()
        assert trader.broker.has_open("AAA")
    trader.process_batch({"AAA": bar("2026-06-10T14:20Z")})
    assert trader.broker.has_open("AAA")
    assert "AAA" in trader.incomplete
    rest.bars[utc("2026-06-10T14:10Z")] = bar("2026-06-10T14:10Z", low=97)
    trader.process_batch({"AAA": bar("2026-06-10T14:25Z")})
    assert journaled_exit(trader) == ("recovered_stop", 98, "2026-06-10T14:15:00+00:00")


@pytest.mark.parametrize("missed_low", [97, 99])
def test_deferred_flatten_keeps_the_first_executable_close(running, monkeypatch, missed_low):
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    trader, rest = running
    open_long(trader)
    missed = utc("2026-06-10T19:45Z")
    rest.bars[missed] = bar(missed, low=missed_low)
    rest.down = True
    trader.process_batch({"AAA": bar("2026-06-10T19:50Z") | {"close": 100.5}})
    trader.tick("2026-06-10T19:55:45Z")
    assert trader.broker.has_open("AAA")
    rest.down = False
    trader.process_batch({"AAA": bar("2026-06-10T19:55Z", high=105)})
    assert journaled_exit(trader) == (
        ("recovered_stop", 98, "2026-06-10T19:50:00+00:00")
        if missed_low == 97
        else ("session_close", 100.5, "2026-06-10T19:55:00+00:00")
    )


@pytest.mark.parametrize("back_at", ["14:25", "14:35"])
def test_bars_seen_beside_an_open_hole_are_counted_once(running, back_at):
    trader, rest = running
    open_long(trader)
    for ts in pd.date_range("2026-06-10T14:00Z", periods=5, freq=STEP):
        rest.bars[ts] = bar(ts)
    rest.down = True
    for ts in ("14:15", "14:20", "14:25", "14:30", "14:35"):
        rest.down = rest.down and ts != back_at
        high = 105 if ts == "14:30" else 101
        trader.process_batch({"AAA": bar(f"2026-06-10T{ts}Z", high=high)})
    with sqlite3.connect(trader.db_path) as conn:
        assert conn.execute("SELECT exit_reason, bars_held FROM trades").fetchone() == (
            "target",
            6,
        )


def test_hole_that_could_not_be_filled_stays_visible(running):
    trader, rest = running

    def reported():
        with _connect(trader.db_path) as conn:
            return tuple(conn.execute("SELECT status, detail FROM runtime_status").fetchone())

    rest.down = True
    trader.process_batch({"AAA": bar("2026-06-10T14:15Z")})
    assert reported()[0] == "incomplete"
    assert "AAA" in reported()[1]
    rest.down = False
    trader.process_batch({"AAA": bar("2026-06-10T14:20Z")})
    assert reported()[0] == "incomplete"
    rest.bars[utc("2026-06-10T14:10Z")] = bar("2026-06-10T14:10Z")
    trader.process_batch({"AAA": bar("2026-06-10T14:25Z")})
    assert reported()[0] == "running"


def test_dead_rest_server_delays_a_batch_only_briefly(tmp_path, monkeypatch):
    # Every request waits out its 10 second limit, as when the network died after connecting.
    symbols = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"]
    rest = Rest(monkeypatch, "2026-06-10T13:30Z", 6)
    trader = LiveTrader(symbols, str(tmp_path / "journal.db"))
    trader.seed()
    trader.process_batch({s: bar("2026-06-10T14:00Z") for s in symbols})
    open_long(trader, "HHH")
    clock, asked = [0.0], []

    def unanswered(symbol, limit):
        clock[0] += 10
        asked.append(symbol)
        raise ConnectionError("read timed out")

    monkeypatch.setattr("time.monotonic", lambda: clock[0])
    monkeypatch.setattr("live.trader.get_bars", unanswered)
    ts = "2026-06-10T14:15Z"
    trader.process_batch({s: bar(ts) for s in symbols})
    assert clock[0] == 10
    assert asked[0] == "HHH"  # an open position may have a missed stop
    assert trader.incomplete == set(symbols)

    monkeypatch.setattr("live.trader.get_bars", rest.get)
    rest.bars |= {t: bar(t) for t in pd.date_range("2026-06-10T14:00Z", ts, freq=STEP)}
    trader.process_batch({s: bar("2026-06-10T14:20Z") for s in symbols})
    assert not trader.incomplete
    assert {len(trader.windows[s]) for s in symbols} == {11}


@pytest.mark.parametrize("dead", [set(), {"AAA"}])
def test_slow_or_single_failing_requests_do_not_starve_other_symbols(tmp_path, monkeypatch, dead):
    symbols = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    rest = Rest(monkeypatch, "2026-06-10T13:30Z", 20)
    trader = LiveTrader(symbols, str(tmp_path / "journal.db"))
    trader.seed()
    clock = [0.0]

    def slow(symbol, limit):
        clock[0] += 10 if symbol in dead else 3
        if symbol in dead:
            raise ConnectionError("read timed out")
        return rest.get(symbol, limit)

    monkeypatch.setattr("time.monotonic", lambda: clock[0])
    monkeypatch.setattr("live.trader.get_bars", slow)
    if dead:  # a full outage first, so that every symbol has failed before
        monkeypatch.setattr("live.trader.get_bars", lambda s, n: slow("AAA", n))
        for ts in pd.date_range("2026-06-10T15:15Z", periods=6, freq=STEP):
            trader.process_batch({s: bar(ts) for s in symbols})
        monkeypatch.setattr("live.trader.get_bars", slow)
    rest.bars[utc("2026-06-10T15:40Z")] = bar("2026-06-10T15:40Z")
    for ts in pd.date_range("2026-06-10T15:45Z", periods=2 if dead else 1, freq=STEP):
        trader.process_batch({s: bar(ts) for s in symbols})
    assert trader.incomplete == dead


def test_position_closed_by_a_missed_bar_is_not_reentered_on_the_same_bar(tmp_path, monkeypatch):
    rest = Rest(monkeypatch, "2026-06-10T13:30Z", 60)
    trader = LiveTrader(["AAA"], str(tmp_path / "journal.db"))
    trader.seed()
    trader.broker.open_positions["AAA"] = opened = {
        "ticker": "AAA",
        "direction": "LONG",
        "entry": 100.0,
        "stop": 98.0,
        "target": 104.0,
        "shares": 1,
        "entry_bar": 0,
        "entry_at": "2026-06-10T18:30:00+00:00",
    }
    opened["db_id"] = log_trade_open(opened, trader.db_path, "live")
    rest.bars[utc("2026-06-10T18:30Z")] = bar("2026-06-10T18:30Z", low=97)
    signals = trader.process_batch({"AAA": bar("2026-06-10T18:35Z")})
    assert journaled_exit(trader)[0] == "recovered_stop"
    assert signals["AAA"]["skip_reason"] == "exited_this_bar"


def test_one_failed_request_does_not_end_the_start(tmp_path, monkeypatch):
    rest = Rest(monkeypatch, "2026-06-10T13:30Z", 6)
    down = {"AAA"}

    def get(symbol, limit):
        if symbol in down:
            raise ConnectionError("connection reset")
        return rest.get(symbol, limit)

    monkeypatch.setattr("live.trader.get_bars", get)
    trader = LiveTrader(["AAA", "BBB"], str(tmp_path / "journal.db"))
    opened = {
        "ticker": "AAA",
        "direction": "LONG",
        "entry": 100.0,
        "stop": 98.0,
        "target": 104.0,
        "shares": 1,
        "entry_bar": 0,
        "entry_at": "2026-06-10T13:35:00+00:00",
    }
    log_trade_open(opened, trader.db_path, "live")
    trader = LiveTrader(["AAA", "BBB"], trader.db_path)
    rest.bars[utc("2026-06-10T13:45Z")] = bar("2026-06-10T13:45Z", low=97)
    trader.seed()
    trader.tick("2026-06-10T13:59Z")
    with _connect(trader.db_path) as conn:
        status, detail = conn.execute("SELECT status, detail FROM runtime_status").fetchone()
    assert status == "incomplete" and "AAA" in detail and "BBB" not in detail

    down.clear()
    trader.process_batch({s: bar("2026-06-10T14:00Z") for s in trader.symbols})
    assert held(trader, "AAA") == held(trader, "BBB")
    assert len(held(trader, "AAA")) == 7
    assert journaled_exit(trader) == ("recovered_stop", 98, "2026-06-10T13:50:00+00:00")


def test_start_without_any_history_says_why(tmp_path, monkeypatch):
    Rest(monkeypatch, "2026-06-10T13:30Z", 6).down = True
    trader = LiveTrader(["AAA", "BBB"], str(tmp_path / "journal.db"))
    with pytest.raises(ConnectionError, match="REST unavailable"):
        trader.seed()


@pytest.mark.parametrize("answering", [{"HHH"}, set()])
def test_dead_rest_server_delays_the_start_only_briefly(tmp_path, monkeypatch, answering):
    rest = Rest(monkeypatch, "2026-06-10T13:30Z", 6)
    symbols = ["AAA", "BBB", "CCC", "HHH"]
    trader = LiveTrader(symbols, str(tmp_path / "journal.db"))
    trader.broker.open_positions["HHH"] = {"ticker": "HHH", "direction": "LONG"}
    clock = [0.0]

    def get(symbol, limit):
        if symbol in answering:
            return rest.get(symbol, limit)
        clock[0] += 10
        raise ConnectionError("read timed out")

    monkeypatch.setattr("time.monotonic", lambda: clock[0])
    monkeypatch.setattr("live.trader.get_bars", get)
    if answering:
        trader.seed()
        assert trader.incomplete == {"AAA", "BBB", "CCC"}
    else:
        with pytest.raises(ConnectionError, match="read timed out"):
            trader.seed()
    assert clock[0] == 10


@pytest.mark.parametrize("missing", ["empty", "stale", "unavailable"])
@pytest.mark.parametrize("alpaca", [False, True])
def test_live_entries_wait_for_rest_coverage(running, monkeypatch, missing, alpaca):
    from tests.test_alpaca_brackets import BracketClient
    from tests.test_hunt_flow_signal__skip_reason import candidate
    from trades.alpaca_broker import AlpacaBroker

    trader, rest = running
    client = BracketClient()
    monkeypatch.setattr("trades.alpaca_broker.now", lambda: "2026-06-10T14:30:00+00:00")
    if alpaca:
        trader = LiveTrader(
            ["AAA"], trader.db_path, broker=AlpacaBroker(client=client, db_path=trader.db_path)
        )
        trader.seed()
        trader.process_batch({"AAA": bar("2026-06-10T14:00Z")})
    monkeypatch.setattr(config, "WARMUP_BARS", 1)
    monkeypatch.setattr("live.trader.compute_indicators", lambda df: {"close": 100.0})
    monkeypatch.setattr("live.trader.generate_signal", candidate)
    if not alpaca:
        trader.process_batch({"AAA": bar("2026-06-10T14:05Z")})
        assert trader.pending
    if missing == "empty":
        rest.bars.clear()
    rest.down = missing == "unavailable"
    for ts in ("14:15", "14:20"):
        signal = trader.process_batch({"AAA": bar(f"2026-06-10T{ts}Z")})["AAA"]
        assert signal["skip_reason"] == "incomplete_data"
        assert not trader.pending and not trader.broker.open_positions and not client.submitted
    with _connect(trader.db_path) as conn:
        reasons = [row[0] for row in conn.execute("SELECT skip_reason FROM signals")]
        assert reasons == ["incomplete_data"] * (2 if alpaca else 3)
        assert not conn.execute("SELECT * FROM local_pending").fetchall()
    rest.down = False
    rest.bars[utc("2026-06-10T14:10Z")] = bar("2026-06-10T14:10Z")
    trader.process_batch({"AAA": bar("2026-06-10T14:25Z")})
    assert client.submitted if alpaca else trader.pending
