"""Offline A2 artifact-index checks using a small, synthetic legacy-shaped tree."""

import copy
import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from demo import artifacts
from demo.artifacts import ArtifactImportError, ArtifactIndex

ROOT = Path(__file__).resolve().parents[1]


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True))


def artifact_tree(tmp_path):
    fixture = json.loads((ROOT / "docs/engine-demo/fixtures/synthetic-source.json").read_text())
    source = tmp_path / "synthetic-result"
    protocol = copy.deepcopy(fixture["protocol"])
    digest = "a" * 64
    protocol.update(
        synthetic=True,
        dataset_file_sha256=digest,
        unprojected_protocol_field={"keep": ["unknown", "source", "data"]},
    )
    protocol["dataset_metadata"]["dataset_file_sha256"] = digest
    row = copy.deepcopy(fixture["comparison"][0])
    manifest = copy.deepcopy(fixture["manifest"])
    manifest.update(
        window=row["window"],
        gate=row["variant"],
        input_dataset_sha256=digest,
        dataset_metadata={"dataset_file_sha256": digest},
        settings={"SPREAD_BPS": 2.0, "SLIPPAGE_BPS": 1.0, "FEE_PER_SHARE": 0.0},
        unprojected_manifest_field="preserved internally",
    )
    _write_json(source / "protocol.json", protocol)
    _write_json(source / "comparison.json", [row])
    _write_json(source / "fixture/baseline/manifest.json", manifest)
    _write_json(source / "fixture/baseline/metrics.json", row["metrics"])
    _write_json(source / "fixture/baseline/diagnostics.json", row["diagnostics"])
    # These must remain excluded even when present next to allowed result files.
    (source / "fixture/baseline/bars.json").write_text("raw bars must not be indexed")
    (source / "fixture/baseline/run.db").write_bytes(b"not a browser artifact")
    return source


def _artifact_id(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT id FROM demo_artifact_files WHERE kind='metrics'").fetchone()[0]


def test_valid_import_is_idempotent_preserves_unknown_metadata_and_excludes_raw_files(tmp_path):
    source = artifact_tree(tmp_path)
    db = tmp_path / "demo.db"
    index = ArtifactIndex(db)
    original_hashes = {
        path.relative_to(source): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in source.rglob("*")
        if path.is_file()
    }

    first = index.import_directory(source, synthetic=True)
    second = index.import_directory(source, synthetic=True)

    assert first.imported is True
    assert second.imported is False
    assert second.import_id == first.import_id
    assert len(first.result_ids) == 1
    artifact = index.resolve_artifact(_artifact_id(db))
    assert artifact.content == (source / "fixture/baseline/metrics.json").read_bytes()
    with sqlite3.connect(db) as conn:
        metadata = json.loads(
            conn.execute("SELECT metadata_json FROM demo_artifact_imports").fetchone()[0]
        )
        paths = {row[0] for row in conn.execute("SELECT relative_path FROM demo_artifact_files")}
    assert metadata["protocol.json"]["unprojected_protocol_field"]["keep"] == [
        "unknown",
        "source",
        "data",
    ]
    assert (
        metadata["fixture/baseline/manifest.json"]["unprojected_manifest_field"]
        == "preserved internally"
    )
    assert "fixture/baseline/bars.json" not in paths
    assert "fixture/baseline/run.db" not in paths
    assert {
        path.relative_to(source): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in source.rglob("*")
        if path.is_file()
    } == original_hashes


def test_synthetic_projection_uses_explicit_source_evidence(tmp_path):
    source = artifact_tree(tmp_path)
    db = tmp_path / "demo.db"
    ArtifactIndex(db).import_directory(source, synthetic=True)

    with sqlite3.connect(db) as conn:
        result_json, run_json = conn.execute(
            "SELECT result_json, run_json FROM demo_artifact_results"
        ).fetchone()
    metrics = json.loads(result_json)["metrics"]
    assert "before recorded costs" in metrics["gross_pnl"]["basis"]
    assert metrics["recorded_costs"]["basis"].startswith("Recorded costs")
    assert json.loads(result_json)["provenance"]["label_evidence"] == ["protocol.synthetic=true"]
    assert json.loads(run_json)["provenance"]["label_evidence"] == ["protocol.synthetic=true"]
    # An arbitrary local directory name must not reach a public record.
    assert source.name not in result_json + run_json


def test_tampered_source_fails_on_resolution_and_reimport(tmp_path):
    source = artifact_tree(tmp_path)
    db = tmp_path / "demo.db"
    index = ArtifactIndex(db)
    index.import_directory(source, synthetic=True)
    artifact_id = _artifact_id(db)
    (source / "fixture/baseline/metrics.json").write_text('{"tampered": true}')

    with pytest.raises(ArtifactImportError, match="checksum"):
        index.resolve_artifact(artifact_id)
    with pytest.raises(ArtifactImportError):
        index.import_directory(source, synthetic=True)


def test_resolution_byte_cap_rejects_a_stale_enlarged_file_without_reading_it(
    tmp_path, monkeypatch
):
    source = artifact_tree(tmp_path)
    report_path = source / "comparison.md"
    report_path.write_bytes(b"small saved report")
    db = tmp_path / "demo.db"
    index = ArtifactIndex(db)
    index.import_directory(source, synthetic=True)
    with sqlite3.connect(db) as conn:
        artifact_id = conn.execute(
            "SELECT id FROM demo_artifact_files WHERE kind='report'"
        ).fetchone()[0]

    # The index still records the small file.  Replacing it with a large regular file
    # must fail at descriptor stat/cap validation, before a complete read is attempted.
    report_path.write_bytes(b"x" * (2 * 1024 * 1024))
    read_sizes = []
    original_read = artifacts.os.read

    def counted_read(fd, count):
        read_sizes.append(count)
        return original_read(fd, count)

    monkeypatch.setattr(artifacts.os, "read", counted_read)
    with pytest.raises(ArtifactImportError, match="maximum byte size"):
        index.resolve_artifact(artifact_id, max_bytes=1024)
    assert sum(read_sizes) <= 1025


def test_unsafe_window_component_is_rejected_before_any_path_resolution(tmp_path):
    source = artifact_tree(tmp_path)
    comparison_path = source / "comparison.json"
    rows = json.loads(comparison_path.read_text())
    rows[0]["window"]["name"] = "../outside"
    _write_json(comparison_path, rows)

    with pytest.raises(ArtifactImportError, match="Unsafe window"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_symlinked_allowed_filename_is_rejected(tmp_path):
    source = artifact_tree(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    metrics = source / "fixture/baseline/metrics.json"
    metrics.unlink()
    metrics.symlink_to(outside)

    with pytest.raises(ArtifactImportError, match="Unsafe artifact path"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


@pytest.mark.skipif(
    not hasattr(os, "mkfifo"), reason="named pipes are unavailable on this platform"
)
def test_named_pipe_with_allowed_filename_is_rejected_without_blocking(tmp_path):
    source = artifact_tree(tmp_path)
    metrics = source / "fixture/baseline/metrics.json"
    metrics.unlink()
    os.mkfifo(metrics)

    with pytest.raises(ArtifactImportError, match="Unsafe artifact path"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_declared_dataset_identities_must_agree(tmp_path):
    source = artifact_tree(tmp_path)
    manifest_path = source / "fixture/baseline/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["input_dataset_sha256"] = "b" * 64
    _write_json(manifest_path, manifest)

    with pytest.raises(ArtifactImportError, match="dataset identities"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_missing_required_run_artifact_is_rejected(tmp_path):
    source = artifact_tree(tmp_path)
    (source / "fixture/baseline/diagnostics.json").unlink()

    with pytest.raises(ArtifactImportError, match="Missing required artifact"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_manifest_cost_settings_must_match_protocol(tmp_path):
    source = artifact_tree(tmp_path)
    manifest_path = source / "fixture/baseline/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["settings"]["SPREAD_BPS"] = 0.0
    _write_json(manifest_path, manifest)

    with pytest.raises(ArtifactImportError, match="costs disagree"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_synthetic_label_must_match_explicit_source_evidence(tmp_path):
    source = artifact_tree(tmp_path)

    with pytest.raises(ArtifactImportError, match="must retain that label"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=False)


def test_an_unreviewed_market_comparison_is_not_imported_as_reviewed(tmp_path):
    source = artifact_tree(tmp_path)
    protocol = json.loads((source / "protocol.json").read_text())
    _write_json(source / "protocol.json", dict(protocol, synthetic=False))

    with pytest.raises(ArtifactImportError, match="reviewed v2"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source)


def test_saved_provenance_must_be_backtest_local(tmp_path):
    source = artifact_tree(tmp_path)
    manifest_path = source / "fixture/baseline/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["backend"] = "paper"
    _write_json(manifest_path, manifest)

    with pytest.raises(ArtifactImportError, match="backtest/local"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_source_change_between_snapshot_and_commit_is_rejected(tmp_path, monkeypatch):
    source = artifact_tree(tmp_path)
    original_verify = artifacts._SourceSnapshot.verify_unchanged

    def mutate_then_verify(snapshot):
        (source / "fixture/baseline/metrics.json").write_text('{"changed": true}')
        original_verify(snapshot)

    monkeypatch.setattr(artifacts._SourceSnapshot, "verify_unchanged", mutate_then_verify)
    with pytest.raises(ArtifactImportError, match="changed during import"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_same_content_at_a_different_source_directory_is_rejected(tmp_path):
    source = artifact_tree(tmp_path)
    relocated = tmp_path / "relocated-synthetic-result"
    shutil.copytree(source, relocated)
    index = ArtifactIndex(tmp_path / "demo.db")
    index.import_directory(source, synthetic=True)

    with pytest.raises(ArtifactImportError, match="different source directory"):
        index.import_directory(relocated, synthetic=True)


def test_projection_column_migrates_old_index_before_import(tmp_path):
    db = tmp_path / "old-demo.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            """CREATE TABLE demo_artifact_imports (
                id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, source_directory TEXT NOT NULL UNIQUE,
                scenario_name TEXT NOT NULL, protocol_sha256 TEXT NOT NULL,
                source_manifest_sha256 TEXT NOT NULL, metadata_json TEXT NOT NULL,
                imported_at TEXT NOT NULL)"""
        )
    ArtifactIndex(db).import_directory(artifact_tree(tmp_path), synthetic=True)

    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT projection_sha256, metadata_json, imported_at FROM demo_artifact_imports"
        ).fetchone()
    assert len(row[0]) == 64
    assert "protocol.json" in row[1]
    assert row[2]


def test_owner_scope_does_not_reuse_another_owners_index(tmp_path):
    source = artifact_tree(tmp_path)
    index = ArtifactIndex(tmp_path / "demo.db")
    index.import_directory(source, owner_id="owner-a", synthetic=True)

    with pytest.raises(ArtifactImportError, match="different owner"):
        index.import_directory(source, owner_id="owner-b", synthetic=True)


def _projected_result(db):
    with sqlite3.connect(db) as conn:
        return json.loads(
            conn.execute("SELECT result_json FROM demo_artifact_results").fetchone()[0]
        )


def _marked_trial(variant="baseline", net_pnl=-12.5):
    return {
        "window": "fixture",
        "variant": variant,
        "marked": {
            "marked_net_pnl": net_pnl,
            "max_marked_drawdown": 40.0,
            "marked_net_per_session": -12.5,
            "max_gross_exposure": 9000.0,
            "valuation_policy": "Latest observed completed close.",
            "limitations": ["Marks can be stale."],
        },
    }


@pytest.mark.parametrize(
    "review, pointer",
    [
        (
            [_marked_trial("strength", 99.0), _marked_trial()],
            "/marked_review/1/marked/marked_net_pnl",
        ),
        (
            {
                "schema_version": 2,
                "status": "inconclusive",
                "trials": [_marked_trial("strength", 99.0), _marked_trial()],
            },
            "/marked_review/trials/1/marked/marked_net_pnl",
        ),
    ],
    ids=["saved v2 array", "current review report"],
)
def test_marked_review_values_are_projected_from_both_saved_forms(tmp_path, review, pointer):
    source = artifact_tree(tmp_path)
    _write_json(source / "marked-review.json", review)
    db = tmp_path / "demo.db"
    ArtifactIndex(db).import_directory(source, synthetic=True)

    metric = _projected_result(db)["metrics"]["marked_net_pnl"]
    assert metric["observation"]["value"] == -12.5
    assert metric["source_pointer"] == pointer

    per_session = _projected_result(db)["metrics"]["marked_net_per_session"]
    assert "Session count unavailable" in per_session["basis"]


def test_saved_marked_rate_discloses_missing_sessions(tmp_path):
    source = artifact_tree(tmp_path)
    comparison = json.loads((source / "comparison.json").read_text())
    diagnostics = comparison[0]["diagnostics"]
    diagnostics["session_inventory"] = {"expected": ["2026-01-05", "2026-01-06"]}
    _write_json(source / "comparison.json", comparison)
    _write_json(source / "fixture/baseline/diagnostics.json", diagnostics)
    trial = _marked_trial()
    trial["marked"]["marked_pnl_by_session"] = {"2026-01-05": -12.5}
    _write_json(source / "marked-review.json", [trial])
    db = tmp_path / "demo.db"
    ArtifactIndex(db).import_directory(source, synthetic=True)

    rate = _projected_result(db)["metrics"]["marked_net_per_session"]
    assert rate["observation"]["value"] == -12.5
    assert "The mean uses 1 session with valuations" in rate["basis"]
    assert "Valuations are missing for 1 of 2 scheduled sessions" in rate["basis"]


def test_unknown_marked_review_version_is_rejected(tmp_path):
    source = artifact_tree(tmp_path)
    _write_json(source / "marked-review.json", {"schema_version": 3, "trials": [_marked_trial()]})

    with pytest.raises(ArtifactImportError, match="marked-review.json"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True)


def test_reviewed_scenario_names_its_cost_policy(tmp_path, monkeypatch):
    source = artifact_tree(tmp_path)
    protocol = json.loads((source / "protocol.json").read_text())
    del protocol["synthetic"]
    _write_json(source / "protocol.json", protocol)
    monkeypatch.setitem(
        artifacts.REVIEWED_V2_PROTOCOLS,
        source.name,
        hashlib.sha256((source / "protocol.json").read_bytes()).hexdigest(),
    )
    db = tmp_path / "demo.db"
    ArtifactIndex(db).import_directory(source)

    with sqlite3.connect(db) as conn:
        run = json.loads(conn.execute("SELECT run_json FROM demo_artifact_results").fetchone()[0])
    assert run["provenance"]["evaluation"] == "retrospective"
    assert run["cost_policy"]["id"] == source.name


def _projected_run(db):
    with sqlite3.connect(db) as conn:
        return json.loads(conn.execute("SELECT run_json FROM demo_artifact_results").fetchone()[0])


@pytest.mark.parametrize("revision, known", [("unknown", False), ("c" * 40, True)])
def test_code_state_is_only_known_when_git_was_read(tmp_path, revision, known):
    # Without git, backtest.manifest_for saves this pair: the digest of no output at all,
    # which is also what a clean working tree gives.
    empty_diff = hashlib.sha256(b"").hexdigest()
    source = artifact_tree(tmp_path)
    manifest_path = source / "fixture/baseline/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(revision=revision, source_sha256="d" * 64, working_diff_sha256=empty_diff)
    _write_json(manifest_path, manifest)
    db = tmp_path / "demo.db"
    ArtifactIndex(db).import_directory(source, synthetic=True)

    code = _projected_run(db)["code"]
    assert code["revision"]["value"] == (revision if known else None)
    assert code["working_diff_sha256"]["value"] == (empty_diff if known else None)
    assert code["source_sha256"]["value"] == "d" * 64


def test_utc_window_times_without_leading_zeros_can_be_imported(tmp_path):
    start, end = "2026-06-09T9:30Z", "2026-06-09T20:00Z"
    source = artifact_tree(tmp_path)
    rows = json.loads((source / "comparison.json").read_text())
    protocol = json.loads((source / "protocol.json").read_text())
    manifest_path = source / "fixture/baseline/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    window = dict(rows[0]["window"], start=start, end=end)
    rows[0]["window"] = manifest["window"] = window
    protocol["windows"] = [window]
    _write_json(source / "comparison.json", rows)
    _write_json(source / "protocol.json", protocol)
    _write_json(manifest_path, manifest)
    db = tmp_path / "demo.db"
    ArtifactIndex(db).import_directory(source, synthetic=True)

    shown = _projected_result(db)["window"]
    assert datetime.fromisoformat(shown["start"]) == pd.Timestamp(start)
    assert datetime.fromisoformat(shown["end_exclusive"]) == pd.Timestamp(end)


def test_requested_dataset_dates_do_not_block_an_import(tmp_path):
    source = artifact_tree(tmp_path)
    protocol = json.loads((source / "protocol.json").read_text())
    protocol["dataset_metadata"].update(
        requested_start="2026-06-09", requested_end_exclusive="2026-06-11T00:00:00-04:00"
    )
    _write_json(source / "protocol.json", protocol)

    assert ArtifactIndex(tmp_path / "demo.db").import_directory(source, synthetic=True).imported


@pytest.mark.parametrize(
    "notes, symbols",
    [
        ("SPY", ["AAA"]),
        (["SPY", "AAA", "SPY"], ["AAA"]),
        (["SPY", None], ["AAA"]),
        (None, ["AAA"]),
        (["SPY", "AAA"], ["SPY", "AAA"]),
    ],
)
def test_noted_symbols_do_not_block_an_import(tmp_path, notes, symbols):
    assert _imported_dataset(tmp_path, {"symbols": notes})["symbols"] == symbols


@pytest.mark.parametrize(
    "start, end, shown",
    [
        (1767312000, 1788134400, None),
        ("2026-01-02", "today", None),
        ("2026-01-02 09:30 ET", "2026-08-31", None),
        ("2026-08-31", "2026-01-02", None),
        (
            "2026-01-02",
            "2026-08-31T00:00-04:00",
            {"start": "2026-01-02T00:00:00+00:00", "end_exclusive": "2026-08-31T04:00:00+00:00"},
        ),
    ],
)
def test_noted_request_dates_are_known_only_when_unambiguous(tmp_path, start, end, shown):
    dataset = _imported_dataset(
        tmp_path, {"requested_start": start, "requested_end_exclusive": end}
    )
    assert dataset["requested_bounds"]["value"] == shown


def _imported_dataset(tmp_path, notes):
    """Import a bundle with these bars.meta.json notes, which research.py keeps as written."""
    source = artifact_tree(tmp_path)
    protocol = json.loads((source / "protocol.json").read_text())
    protocol["dataset_metadata"].update(notes)
    _write_json(source / "protocol.json", protocol)
    index = ArtifactIndex(tmp_path / "demo.db")
    assert index.import_directory(source, synthetic=True).imported
    row = json.loads((source / "comparison.json").read_text())[0]
    manifest = json.loads((source / "fixture/baseline/manifest.json").read_text())
    records = index._contract_module().normalize(protocol, row, manifest, None, "notes", True)
    return records[1]["data"]
