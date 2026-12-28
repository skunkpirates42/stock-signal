import hashlib
import json
import math

import pytest

from db.logger import init_db, log_signal, start_run
from scripts.compare_neutral_ties import compare_journal, paired_signals
from signals.engine import generate_signal

FLAT = dict(
    close=100.0,
    sma20=100.0,
    sma50=100.0,
    vwap=100.0,
    macd=0.0,
    rsi=50.0,
    bb_pct=0.5,
    volume_ratio=1.0,
    atr=2.0,
)


def test_neutral_ties_only_affect_the_experimental_arm():
    original = generate_signal("TEST", FLAT)
    baseline, candidate, ties = paired_signals("TEST", FLAT)
    assert baseline == original == generate_signal("TEST", FLAT)
    assert set(ties) == {"price_vs_sma20", "sma20_vs_sma50", "price_vs_vwap", "macd"}
    assert baseline["direction"] == "SHORT" and baseline["vote_tally"]["bear"] == 4
    assert candidate["direction"] == "WAIT" and candidate["confidence"] == 0
    assert candidate["stop"] is candidate["target"] is None
    assert json.loads(candidate["indicators_json"])["tally"]["neutral"] == 6


def test_single_tie_preserves_six_vote_denominator_and_volume_modifier():
    indicators = dict(FLAT, sma20=101, sma50=102, vwap=103, rsi=70, volume_ratio=1.3)
    baseline, candidate, ties = paired_signals("TEST", indicators)
    assert ties == ["macd"]
    assert candidate["direction"] == baseline["direction"] == "SHORT"
    assert candidate["stop"] == baseline["stop"]
    assert candidate["confidence"] == round(4 / 6 + 0.05, 4)
    assert candidate["votes"] == {**baseline["votes"], "macd": "neutral"}


def test_roundoff_and_invalid_values_are_never_reclassified_as_ties():
    indicators = dict(FLAT, sma20=math.nextafter(100, 0), sma50=101, vwap=102, macd=-1e-13)
    baseline, candidate, ties = paired_signals("TEST", indicators)
    assert not ties and baseline == candidate
    assert baseline["votes"]["price_vs_sma20"] == "bear"
    baseline, candidate, ties = paired_signals("TEST", dict(FLAT, atr=None))
    assert not ties and baseline == candidate
    assert baseline["skip_reason"] == "invalid_indicators"


def journal(tmp_path, **metadata):
    path = tmp_path / "run.db"
    init_db(path)
    run_id = start_run(
        dict(
            source="backtest",
            backend="local",
            gate="baseline",
            feed="fixture",
            dataset_sha256="a" * 64,
            **metadata,
        ),
        path,
    )
    for ticker, indicators in [("TEST", FLAT), ("INVALID", dict(FLAT, atr=None))]:
        signal = generate_signal(ticker, indicators)
        signal.update(backend="local", run_id=run_id, decision_at="2026-06-01T17:00:00+00:00")
        log_signal(signal, db_path=path, source="backtest")
    return path


def test_reads_saved_decisions_without_mutating_journal(tmp_path):
    path = journal(tmp_path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    report = compare_journal(path)
    assert report["journal_sha256"] == digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["paired_decisions"] == report["invalid_excluded"] == 1
    assert report["decisions_with_exact_ties"] == 1
    assert report["direction_transitions"] == {"SHORT -> WAIT": 1}
    assert report["changed_directions"] == report["changed_confidences"] == 1
    assert report["archived_differences_from_current_baseline"] == 0


def test_rejects_unfinished_or_active_journals(tmp_path):
    path = journal(tmp_path, replay_status="unfinished")
    with pytest.raises(ValueError, match="completed"):
        compare_journal(path)
    path.with_suffix(".db-wal").touch()
    with pytest.raises(ValueError, match="standalone"):
        compare_journal(path)
