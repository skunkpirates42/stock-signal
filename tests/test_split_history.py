from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest
from alpaca.data.enums import Adjustment

from backtest import check_replayable, run_portfolio
from data import alpaca_rest
from data.sessions import bounds
from data.splits import KNOWN_SPLITS, SplitHistoryError, split_between
from demo.replay_catalog import ReplayRequestRejected, _select_window
from live.trader import LiveTrader

PRE_SPLIT = pd.Timestamp("2024-06-07T19:55Z")
POST_SPLIT = pd.Timestamp("2024-06-10T13:30Z")


def raw_bars(*timestamps):
    return pd.DataFrame(
        {"timestamp": timestamps, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 10}
    )


def test_known_boundaries_are_trading_days_with_sources():
    for symbol, notices in KNOWN_SPLITS.items():
        assert symbol == symbol.strip().upper()
        for day, source in notices.items():
            assert bounds(day.isoformat()) is not None
            assert source.startswith("https://")


def test_split_uses_new_york_trading_dates_and_first_crossed_boundary():
    assert split_between("nvda", PRE_SPLIT, POST_SPLIT) == date(2024, 6, 10)
    assert split_between("NVDA", PRE_SPLIT, "2024-06-10T01:00Z") is None
    assert split_between("NVDA", POST_SPLIT, "2024-06-11T19:30Z") is None
    assert split_between("NVDA", date(2021, 7, 19), POST_SPLIT) == date(2021, 7, 20)
    assert split_between("SPY", PRE_SPLIT, POST_SPLIT) is None


def test_import_rejects_sparse_unsorted_split_crossing_before_writing_a_run(tmp_path):
    bars = {"NVDA": raw_bars(POST_SPLIT + pd.Timedelta(days=1), PRE_SPLIT)}
    with pytest.raises(SplitHistoryError, match="NVDA.*2024-06-10"):
        check_replayable(bars)
    database = tmp_path / "replay.db"
    with pytest.raises(SplitHistoryError, match="NVDA.*2024-06-10"):
        run_portfolio(bars, str(database), evaluation_start=POST_SPLIT)
    assert not database.exists()


def test_replay_only_checks_regular_hours_and_the_affected_symbol():
    after = POST_SPLIT + pd.Timedelta(minutes=5)
    check_replayable(
        {
            "NVDA": raw_bars(PRE_SPLIT + pd.Timedelta(minutes=5), POST_SPLIT, after),
            "SPY": raw_bars(PRE_SPLIT, POST_SPLIT),
        }
    )


def test_demo_includes_warmup_when_rejecting_crossing():
    warmup = pd.date_range(end=PRE_SPLIT, periods=50, freq="5min")
    bars = {"NVDA": raw_bars(*warmup, POST_SPLIT)}
    with pytest.raises(ReplayRequestRejected, match="NVDA.*2024-06-10") as rejected:
        _select_window(bars, POST_SPLIT, POST_SPLIT + pd.Timedelta(days=1))
    assert rejected.value.code == "stock_split"


def test_live_seed_rejects_mixed_raw_history_but_allows_a_clean_tail(tmp_path, monkeypatch):
    def get_stock_bars(request):
        assert request.adjustment == Adjustment.RAW
        bars = raw_bars(PRE_SPLIT, POST_SPLIT)
        return SimpleNamespace(df=bars.set_index("timestamp"))

    monkeypatch.setenv("ALPACA_API_KEY", "test")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test")
    monkeypatch.setattr(
        alpaca_rest, "_client", lambda: SimpleNamespace(get_stock_bars=get_stock_bars)
    )
    trader = LiveTrader(["NVDA"], str(tmp_path / "journal.db"))
    with pytest.raises(SplitHistoryError, match="NVDA.*2024-06-10"):
        trader.seed()
    assert not trader.windows["NVDA"]
    assert alpaca_rest.fetch_bars("NVDA", 1).timestamp.tolist() == [POST_SPLIT]
