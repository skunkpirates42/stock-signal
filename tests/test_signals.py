"""Unit tests for the rule-based voting engine.

These pin the voting math with hand-built indicator dicts — no data fetch, no network,
no pandas-ta — so they're fast and stable.
"""

import pandas as pd

import config
from signals.engine import generate_signal, vote
from signals.indicators import compute_indicators
from signals.regime import classify


def _indicators(**overrides):
    """A neutral-ish baseline indicator dict; override keys per test."""
    base = {
        "close": 100.0,
        "rsi": 50.0,
        "sma20": 100.0,
        "sma50": 100.0,
        "vwap": 100.0,
        "macd": 0.0,
        "bb_pct": 0.5,
        "volume_ratio": 1.0,
        "atr": 2.0,
    }
    base.update(overrides)
    return base


ALL_BULL = _indicators(
    rsi=30.0, close=110.0, sma20=100.0, sma50=90.0, vwap=105.0, macd=1.0, bb_pct=0.10
)
ALL_BEAR = _indicators(
    rsi=70.0, close=90.0, sma20=100.0, sma50=110.0, vwap=95.0, macd=-1.0, bb_pct=0.90
)
# 3 bull (rsi/sma20/sma50-trend) vs 3 bear (vwap/macd/bb) -> 50% agreement.
SPLIT = _indicators(
    rsi=30.0, close=110.0, sma20=100.0, sma50=90.0, vwap=120.0, macd=-1.0, bb_pct=0.90
)


def test_all_bullish_is_long():
    sig = generate_signal("TEST", ALL_BULL)
    assert sig["direction"] == "LONG"
    assert sig["vote_tally"]["bull"] == 6
    assert sig["entry"] == 110.0
    assert sig["stop"] < sig["entry"] < sig["target"]
    assert sig["rr"] == 2.0


def test_all_bearish_is_short():
    sig = generate_signal("TEST", ALL_BEAR)
    assert sig["direction"] == "SHORT"
    assert sig["vote_tally"]["bear"] == 6
    assert sig["target"] < sig["entry"] < sig["stop"]
    assert sig["rr"] == 2.0


def test_split_vote_is_wait():
    sig = generate_signal("TEST", SPLIT)
    assert sig["direction"] == "WAIT"
    assert sig["stop"] is None and sig["target"] is None and sig["rr"] is None


def test_low_rr_downgrades_to_wait(monkeypatch):
    # Make target distance < 2x stop distance so R:R falls below MIN_RR (2.0).
    monkeypatch.setattr(config, "ATR_TARGET_MULT", 2.0)
    monkeypatch.setattr(config, "ATR_STOP_MULT", 1.5)
    sig = generate_signal("TEST", ALL_BULL)
    assert sig["direction"] == "WAIT"  # would be LONG, but R:R ~1.33 < 2.0


def test_clean_2to1_survives_fp_rounding():
    # Regression: a fractional ATR makes rr land at ~1.9999999999 from price
    # subtraction; the MIN_RR check must not reject this valid 2:1 setup.
    sig = generate_signal("TEST", _indicators(**{**ALL_BULL, "atr": 0.564559744428803}))
    assert sig["direction"] == "LONG"
    assert sig["rr"] == 2.0


def test_volume_modifier_boosts_and_dampens():
    strong = generate_signal("TEST", _indicators(**{**ALL_BULL, "volume_ratio": 2.0}))
    weak = generate_signal("TEST", _indicators(**{**ALL_BULL, "volume_ratio": 0.5}))
    assert strong["confidence"] > weak["confidence"]


def test_vote_neutral_bands():
    v = vote(_indicators(rsi=50.0, bb_pct=0.5))
    assert v["rsi"] == "neutral"
    assert v["bb"] == "neutral"


def _bars(closes, end):
    """Five-minute bars that each traded at a single price, as in a thinly traded name."""
    return pd.DataFrame(
        {
            "timestamp": pd.date_range(end=end, periods=len(closes), freq="5min"),
            **{name: closes for name in ("open", "high", "low", "close")},
            "volume": 300,
        }
    )


def test_rounding_noise_on_an_exact_tie_does_not_open_a_long():
    # The first bar of a session trades at one price, so its close equals the VWAP. Three
    # votes are bullish and three, the tie included, are not: the engine must stand aside.
    prior = _bars([round(20.0 + 0.02 * i, 2) for i in range(70)], "2026-06-01T19:55Z")
    first = _bars([21.40], "2026-06-02T13:30Z")
    ind = compute_indicators(pd.concat([prior, first], ignore_index=True))
    assert ind["vwap"] < ind["close"]  # only by float noise: (3 * 21.40) / 3
    sig = generate_signal("TEST", ind)
    assert sig["votes"]["price_vs_vwap"] == "bear"
    assert sig["direction"] == "WAIT"


def test_equal_averages_are_no_trend_whatever_way_the_float_sum_rounds():
    # Prices that repeat every ten bars have equal 20 and 50 bar averages.
    up = [round(175.62 + 0.03 * (i * 7 % 10), 2) for i in range(120)]
    down = [round(412.30 + 0.01 * (9 - i * 7 % 10), 2) for i in range(120)]
    up_ind, down_ind = (compute_indicators(_bars(c, "2026-06-01T19:55Z")) for c in (up, down))
    up_ind["close"] += 1.0
    down_ind["close"] -= 1.0
    assert up_ind["sma20"] > up_ind["sma50"] and down_ind["sma20"] < down_ind["sma50"]
    assert vote(up_ind)["sma20_vs_sma50"] == vote(down_ind)["sma20_vs_sma50"] == "bear"
    assert classify(up_ind) == classify(down_ind) == "CHOPPY"


def test_close_equal_to_its_average_is_not_above_or_below_it():
    level = [0.01 * d for d in (1, -1, 2, -2, 3, -3) * 3 + (0, 0)]
    rising = [round(20.37 + d, 2) for d in [0.01 * i for i in range(-100, 0)] + level]
    falling = [round(20.74 + d, 2) for d in [-0.01 * i for i in range(-100, 0)] + level]
    up, down = (compute_indicators(_bars(c, "2026-06-01T19:55Z")) for c in (rising, falling))
    assert up["close"] > up["sma20"] > up["sma50"]
    assert down["close"] < down["sma20"] < down["sma50"]
    assert vote(up)["price_vs_sma20"] == vote(down)["price_vs_sma20"] == "bear"
    assert classify(up) == classify(down) == "CHOPPY"


def test_one_cent_of_difference_still_decides_the_vote():
    # The smallest real gap to a 50 bar average, at the highest price of any US stock.
    ind = _indicators(close=742000.0002, sma20=742000.0001, sma50=742000.0, vwap=742000.0)
    votes = vote(ind)
    assert {votes[k] for k in ("price_vs_sma20", "sma20_vs_sma50", "price_vs_vwap")} == {"bull"}
    assert classify(ind) == "BULL"
