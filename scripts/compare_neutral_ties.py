"""Paired decision audit on completed, offline baseline replay journals."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from backtest import manifest_for
from signals.engine import NEUTRAL, generate_signal, signal_from_votes


def paired_signals(ticker, indicators):
    baseline = generate_signal(ticker, indicators)
    if not baseline["votes"]:
        return baseline, baseline, []

    ties = {
        "price_vs_sma20": indicators["close"] == indicators["sma20"],
        "sma20_vs_sma50": indicators["sma20"] == indicators["sma50"],
        "price_vs_vwap": indicators["close"] == indicators["vwap"],
        "macd": indicators["macd"] == 0,
    }
    tied = [name for name, equal in ties.items() if equal]
    if not tied:
        return baseline, baseline, []
    votes = {**baseline["votes"], **dict.fromkeys(tied, NEUTRAL)}
    return baseline, signal_from_votes(ticker, indicators, votes), tied


def compare_decisions(rows):
    directions = Counter()
    ties = Counter()
    tied_rows = changed_directions = changed_confidence = archived_drift = invalid = 0
    examples = []
    drift_examples = []
    previous = None
    for row in rows:
        key = (row["decision_at"], row["ticker"])
        if not all(key) or key == previous:
            raise ValueError("Expected unique timestamped decisions per symbol")
        previous = key
        recorded = json.loads(row["indicators_json"])
        baseline, candidate, tied = paired_signals(row["ticker"], recorded["values"])
        if not baseline["votes"]:
            invalid += 1
            continue
        if (
            baseline["votes"] != recorded["votes"]
            or baseline["direction"] != row["direction"]
            or baseline["confidence"] != row["confidence"]
        ):
            archived_drift += 1
            if len(drift_examples) < 10:
                drift_examples.append(
                    dict(
                        ticker=row["ticker"],
                        decision_at=row["decision_at"],
                        archived=row["direction"],
                        baseline=baseline["direction"],
                    )
                )
        before, after = baseline["direction"], candidate["direction"]
        directions[f"{before} -> {after}"] += 1
        changed_directions += before != after
        changed_confidence += baseline["confidence"] != candidate["confidence"]
        if tied:
            tied_rows += 1
            ties.update(tied)
            if len(examples) < 10:
                examples.append(
                    dict(
                        ticker=row["ticker"],
                        decision_at=row["decision_at"],
                        ties=tied,
                        baseline=before,
                        neutral=after,
                    )
                )
    if not directions:
        raise ValueError("No valid decisions in this replay")
    return {
        "paired_decisions": directions.total(),
        "invalid_excluded": invalid,
        "archived_differences_from_current_baseline": archived_drift,
        "decisions_with_exact_ties": tied_rows,
        "ties_per_vote": dict(ties),
        "direction_transitions": dict(directions),
        "changed_directions": changed_directions,
        "changed_confidences": changed_confidence,
        "first_ten_ties": examples,
        "first_ten_archived_differences": drift_examples,
    }


def journal_digest(path):
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("Supply a closed, standalone replay database")
    with path.open("rb") as journal:
        return hashlib.file_digest(journal, "sha256").hexdigest()


def compare_journal(path):
    path = path.resolve(strict=True)
    digest = journal_digest(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        runs = db.execute("SELECT id, manifest_json FROM runs").fetchall()
        if len(runs) != 1:
            raise ValueError("Expected a single replay run")
        run = runs[0]
        manifest = json.loads(run["manifest_json"])
        if (manifest["source"], manifest["backend"], manifest["gate"]) != (
            "backtest",
            "local",
            "baseline",
        ) or manifest.get("replay_status") == "unfinished":
            raise ValueError("Expected a completed local baseline replay")
        rows = db.execute(
            """SELECT ticker, decision_at, indicators_json, direction, confidence
               FROM signals WHERE run_id=? AND source='backtest' AND backend='local'
               ORDER BY decision_at, ticker""",
            (run["id"],),
        )
        report = compare_decisions(rows)
    if digest != journal_digest(path):
        raise ValueError("Journal changed while reading")
    return {
        "journal_sha256": digest,
        "run_id": run["id"],
        "feed": manifest["feed"],
        "dataset_sha256": manifest["dataset_sha256"],
        "window": manifest.get("window"),
        **report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journals", nargs="+", type=Path)
    args = parser.parse_args()
    code = manifest_for({}, "offline")
    report = {
        "experiment": "neutral_exact_ties_v1",
        "scope": "retrospective raw decisions only, no execution or performance inference",
        "code": {key: code[key] for key in ("revision", "source_sha256", "working_diff_sha256")},
        "settings": {
            key: code["settings"][key]
            for key in (
                "ATR_STOP_MULT",
                "ATR_TARGET_MULT",
                "BB_NEAR_LOWER",
                "BB_NEAR_UPPER",
                "CONFIDENCE_THRESHOLD",
                "MIN_RR",
                "RSI_BEAR",
                "RSI_BULL",
                "VOLUME_CONFIDENCE_DELTA",
                "VOLUME_CONFIRM",
                "VOLUME_WEAKEN",
            )
        },
        "comparisons": [compare_journal(path) for path in args.journals],
    }
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
