"""Exercise the local market import with invented bars and a simulated provider sidecar."""

import hashlib
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

import config
from analytics.research_review import review
from demo.artifacts import ArtifactImportError, ArtifactIndex
from demo.import_research import main
from demo.read_service import DemoReadService
from research import run_comparison

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def comparison(tmp_path_factory):
    root = tmp_path_factory.mktemp("import")
    dataset = root / "bars.json"
    bars = json.loads((FIXTURES / "bars.json").read_text())
    dataset.write_text(json.dumps(bars, sort_keys=True))
    metadata = {
        "provider": "Alpaca",
        "feed": "alpaca:iex",
        "adjustment": "raw",
        "timeframe": "5Min",
        "symbols": sorted(bars),
        "dataset_file_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
    }
    dataset.with_suffix(".meta.json").write_text(json.dumps(metadata))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "SPREAD_BPS", 2)
        run_comparison(dataset, FIXTURES / "windows.json", root / "private-folder")
    review(root / "private-folder")
    return root


@pytest.fixture
def bundle(comparison, tmp_path, monkeypatch):
    root = shutil.copytree(comparison, tmp_path / "comparison")
    db = tmp_path / "demo.db"
    monkeypatch.setenv("DEMO_ARTIFACT_DB_PATH", str(db))
    monkeypatch.setenv("DEMO_OPERATOR_OWNER_ID", "operator")
    return root / "private-folder", root / "bars.json", db


def test_operator_approves_an_exact_retrospective_comparison(bundle, capsys):
    source, dataset, db = bundle
    args = [str(source), "--dataset", str(dataset)]
    main(args)
    preview = json.loads(capsys.readouterr().out)
    assert not db.exists()
    assert preview["evaluation"] == "retrospective"
    digest = preview["source_manifest_sha256"]
    assert len(digest) == 64
    with pytest.raises(ArtifactImportError, match="reviewed v2"):
        ArtifactIndex(db).import_directory(source)
    with pytest.raises(ArtifactImportError, match="dataset and reviewed"):
        ArtifactIndex(db).import_directory(source, market_dataset=dataset)
    approval = args + ["--approve-retrospective", digest]
    main(approval)
    imported = json.loads(capsys.readouterr().out)
    assert imported["imported"] and len(imported["result_ids"]) == 8
    main(approval)
    assert json.loads(capsys.readouterr().out)["imported"] is False
    assert DemoReadService(db).list_research()["data"]["results"] == []
    service = DemoReadService(db, owner_id="operator")
    results = service.list_research()["data"]["results"]
    assert len(results) == 8
    for result in results:
        assert result["provenance"]["evaluation"] == "retrospective"
        assert result["provenance"]["synthetic"] is False
        assert digest in result["provenance"]["label_evidence"][0]
        detail = json.dumps(service.result_detail(result["id"]))
        assert source.name not in detail and "January-August 2026" not in detail
    with sqlite3.connect(db) as conn:
        paths = [row[0] for row in conn.execute("SELECT relative_path FROM demo_artifact_files")]
    assert all(not path.endswith(("bars.json", "run.db")) for path in paths)


def test_approval_does_not_cover_changed_evidence(bundle, capsys):
    source, dataset, db = bundle
    args = [str(source), "--dataset", str(dataset)]
    main(args)
    digest = json.loads(capsys.readouterr().out)["source_manifest_sha256"]
    (source / "comparison.md").write_text("changed after preview")
    with pytest.raises(SystemExit):
        main(args + ["--approve-retrospective", digest])
    assert "reviewed retrospective digest" in capsys.readouterr().err
    assert DemoReadService(db, owner_id="operator").list_research()["data"]["results"] == []


@pytest.mark.parametrize(
    "change",
    ["bytes", "metadata", "synthetic", "missing", "feed", "selection", "incomplete", "marked"],
)
def test_preview_refuses_unverified_market_evidence(bundle, change):
    source, dataset, db = bundle
    if change == "bytes":
        dataset.write_bytes(dataset.read_bytes() + b" ")
    elif change == "metadata":
        dataset.with_suffix(".meta.json").write_text("{}")
    elif change == "synthetic":
        protocol = source / "protocol.json"
        protocol.write_text(json.dumps(dict(json.loads(protocol.read_text()), synthetic=True)))
    elif change == "missing":
        (source / "marked-review.json").unlink()
    elif change in ("incomplete", "marked"):
        report = source / "marked-review.json"
        contents = json.loads(report.read_text())
        if change == "marked":
            contents["trials"][0]["marked"]["marked_net_pnl"] += 100
        else:
            contents["trials"].pop()
        report.write_text(json.dumps(contents))
    else:
        path = source / "holdout/baseline/manifest.json"
        manifest = json.loads(path.read_text())
        if change == "feed":
            manifest["feed"] = "synthetic:fixture"
        else:
            manifest["dataset_sha256"] = "0" * 64
        path.write_text(json.dumps(manifest))
    with pytest.raises(SystemExit):
        main([str(source), "--dataset", str(dataset)])
    assert not db.exists()
