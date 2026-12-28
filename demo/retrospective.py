"""Verify a current research comparison before local retrospective import."""

import hashlib
import json
import re

import pandas as pd

from analytics.research_review import _canonical_dataset_hash
from backtest import normalize_bars
from data.sessions import utc
from research import validate_windows

from .artifacts import ArtifactImportError, _open_root, _read_file, _read_json


def _market_bars(dataset, protocol):
    with _open_root(dataset.parent) as root:
        content, digest = _read_file(root, dataset.name, required=True)
        metadata, _, _ = _read_json(root, dataset.with_suffix(".meta.json").name, required=True)
    if (
        digest != protocol.get("dataset_file_sha256")
        or metadata != protocol.get("dataset_metadata")
        or metadata.get("dataset_file_sha256") != digest
        or metadata.get("provider") != "Alpaca"
        or metadata.get("feed") not in ("alpaca:iex", "alpaca:sip")
        or metadata.get("synthetic", False) is not False
        or metadata.get("adjustment") != "raw"
        or metadata.get("timeframe") != "5Min"
    ):
        raise ArtifactImportError("Market dataset or its provenance does not match the protocol")
    bars = {
        symbol: normalize_bars(pd.DataFrame(rows)) for symbol, rows in json.loads(content).items()
    }
    if sorted(bars) != sorted(metadata["symbols"]) or "SPY" not in bars or len(bars) < 2:
        raise ArtifactImportError("Market symbols do not match the dataset")
    return bars


def _selected_hashes(bars, windows):
    hashes = {}
    for window in windows:
        end = utc(window["end"])
        selected = {
            symbol: frame[frame.timestamp < end].to_dict("records")
            for symbol, frame in bars.items()
        }
        hashes[window["name"]] = _canonical_dataset_hash(selected)
    return hashes


def verify_comparison(dataset, protocol, rows, parsed, marked_by_key):
    validate_windows(protocol["windows"])
    review = parsed.get("marked-review.json")
    inventory = [(trial["window"], trial["variant"]) for trial in protocol["registered_trials"]]
    trials = {(source["window"], source["variant"]) for source in rows}
    if (
        not isinstance(review, dict)
        or review.get("schema_version") != 2
        or review["policy"].get("all_trials_retained") is not True
        or protocol.get("all_trials_retained") is not True
        or len(inventory) != len(trials)
        or len(rows) != len(trials)
        or set(inventory) != trials
        or set(marked_by_key) != trials
        or any((w["name"], "baseline") not in trials for w in protocol["windows"])
    ):
        raise ArtifactImportError("A complete marked review of all registered trials is required")
    bars = _market_bars(dataset, protocol)
    selected = _selected_hashes(bars, protocol["windows"])
    population = {key: protocol[key] for key in ("dataset_file_sha256", "windows", "policy")}
    fingerprint = hashlib.sha256(
        json.dumps(population, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if fingerprint != protocol.get("population_fingerprint"):
        raise ArtifactImportError("Population fingerprint does not match the protocol")
    feed = protocol["dataset_metadata"]["feed"]
    first = rows[0]["manifest"]
    if not re.fullmatch(r"[0-9a-f]{64}", first.get("source_sha256", "")):
        raise ArtifactImportError("Missing comparison source fingerprint")
    for source in rows:
        manifest = source["manifest"]
        window = source["window"]
        variant = source["variant"]
        trial = source["marked"][1]
        if (
            manifest.get("input_dataset_sha256") != protocol["dataset_file_sha256"]
            or manifest.get("dataset_metadata") != protocol["dataset_metadata"]
            or manifest.get("feed") != feed
            or parsed[f"{window}/{variant}/bars.meta.json"]["feed"] != feed
            or sorted(manifest["symbols"]) != sorted(bars)
            or manifest.get("dataset_sha256") != selected[window]
            or manifest.get("population_fingerprint") != fingerprint
            or manifest.get("quality_policy") != protocol["policy"]
            or any(
                manifest[key] != first[key]
                for key in (
                    "source_sha256",
                    "revision",
                    "working_diff_sha256",
                    "fill_policy",
                    "session_policy",
                )
            )
            or review["policy"]["candidate_feed_calendar"]
            != [manifest["fill_policy"], manifest["session_policy"], feed]
            or trial.get("role") != manifest["window"]["role"]
            or trial["marked"].get("marked_net_pnl") is None
            or trial["marked"]["marked_net_pnl"]
            != trial["absolute_profitability"]["marked_net_pnl"]
        ):
            raise ArtifactImportError("Inconsistent trial provenance or marked review")
