"""What research.py writes must be importable and reach the /research API unchanged."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

import backtest
import config
import research
from analytics.research_review import review
from dashboard.app import create_app
from demo.artifacts import ArtifactImportError, ArtifactIndex
from research import run_comparison

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def declared_costs(monkeypatch):
    monkeypatch.setattr(config, "SPREAD_BPS", 2)
    monkeypatch.setattr(config, "SLIPPAGE_BPS", 1)


def compare(output, windows=FIXTURES / "windows.json", dataset=FIXTURES / "bars.json"):
    return run_comparison(
        dataset,
        windows,
        output,
        allow_synthetic=True,
        experiment="regime",
        registration_path=FIXTURES / "regime_registration.json",
    )


def saved_details(tmp_path, bundle):
    """Every result of a bundle as the web pages receive it: list first, then detail."""
    demo_db = tmp_path / "demo.db"
    ArtifactIndex(demo_db).import_directory(bundle, synthetic=True)
    client = create_app(str(tmp_path / "journal.db"), demo_db_path=str(demo_db)).test_client()
    listed = client.get("/api/demo/v1/research?limit=50").get_json()["data"]["results"]
    details = [
        client.get(f"/api/demo/v1/results/{result['id']}").get_json()["data"] for result in listed
    ]
    return {(d["result"]["window"]["name"], d["result"]["variant"]): d for d in details}


def test_reviewed_comparison_reaches_the_research_api(tmp_path):
    summary = compare(tmp_path / "out")
    trials = {(t["window"], t["variant"]): t for t in review(tmp_path / "out")["trials"]}
    details = saved_details(tmp_path, tmp_path / "out")
    assert len(details) == len(summary) == 4
    for row in summary:
        key = (row["window"]["name"], row["variant"])
        result, run = details[key]["result"], details[key]["run"]
        shown = {name: m["observation"]["value"] for name, m in result["metrics"].items()}
        assert shown["realized_net_pnl"] == row["metrics"]["total_pnl"] != 0
        assert shown["marked_net_pnl"] == trials[key]["marked"]["marked_net_pnl"] != 0
        assert result["provenance"]["synthetic"] is True
        manifest = json.loads((tmp_path / "out" / key[0] / key[1] / "manifest.json").read_text())
        for record in (result, run):
            assert record["accounting"]["version"]["value"] == str(manifest["accounting_version"])


def test_concentration_shows_how_much_of_the_result_one_ticker_made(tmp_path):
    summary = compare(tmp_path / "out")
    checked = 0
    for row, trial in zip(summary, review(tmp_path / "out")["trials"], strict=True):
        shares = trial["concentration"]["ticker_abs_pnl_share"]
        nets = {name: ticker["pnl"] for name, ticker in row["metrics"]["by_ticker"].items()}
        assert set(shares) == set(nets)
        assert sum(shares.values()) == pytest.approx(1)
        first = max(nets, key=lambda name: abs(nets[name]))
        for name, net in nets.items():
            assert shares[name] / shares[first] == pytest.approx(abs(net / nets[first]))
        checked += len(nets) > 1
    assert checked  # one ticker alone would hide a wrong split


@pytest.mark.parametrize(
    "development, holdout",
    [
        (("2026/06/09", "2026-06-10"), ("2026-06-10T13:30Z", "2026-06-10T20:00Z")),
        (
            ("2026-06-09T09:30:00-04:00", "2026-06-09T16:00:00-04:00"),
            ("2026-06-10T09:30:00-04:00", "2026-06-10T16:00:00-04:00"),
        ),
    ],
)
def test_window_times_that_research_accepts_can_be_imported(
    tmp_path, monkeypatch, development, holdout
):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # times only; no signals needed
    windows = [
        {"name": name, "role": name, "start": start, "end": end}
        for name, (start, end) in (("development", development), ("holdout", holdout))
    ]
    (tmp_path / "windows.json").write_text(json.dumps(windows))
    compare(tmp_path / "out", tmp_path / "windows.json")
    details = saved_details(tmp_path, tmp_path / "out")
    for window in windows:
        shown = details[(window["name"], "regime")]["result"]["window"]
        for key, saved in (("start", window["start"]), ("end_exclusive", window["end"])):
            assert pd.Timestamp(shown[key]) == pd.to_datetime(saved, utc=True)


def test_data_of_unknown_origin_is_not_declared_synthetic(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # label only; no signals needed
    shutil.copy(FIXTURES / "bars.json", tmp_path / "bars.json")  # without its feed metadata
    compare(tmp_path / "out", dataset=tmp_path / "bars.json")
    with pytest.raises(ArtifactImportError, match="synthetic declaration"):
        ArtifactIndex(tmp_path / "demo.db").import_directory(tmp_path / "out", synthetic=True)


def test_paging_keeps_each_comparison_together_and_in_order(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # order only; no signals needed
    demo_db = tmp_path / "demo.db"
    imported = []
    spreads = {}
    for name, spread in (("base", 2), ("adverse", 5)):
        monkeypatch.setattr(config, "SPREAD_BPS", spread)
        compare(tmp_path / name)
        report = ArtifactIndex(demo_db).import_directory(tmp_path / name, synthetic=True)
        imported += report.result_ids
        spreads.update(dict.fromkeys(report.result_ids, spread))
    client = create_app(str(tmp_path / "journal.db"), demo_db_path=str(demo_db)).test_client()

    shown, query = [], "limit=3"
    while query:
        page = client.get("/api/demo/v1/research?" + query).get_json()["data"]
        shown += [result["id"] for result in page["results"]]
        assert set(page["policies"]) == {result["id"] for result in page["results"]}
        for result_id, policy in page["policies"].items():
            assert policy["spread_bps"] == spreads[result_id]
            assert policy["cost_id"]
            assert policy["session_policy"] == config.SESSION_POLICY
        query = page["next_cursor"] and f"limit=3&cursor={page['next_cursor']}"
    assert shown == imported

    # A bookmarked page of an index that was deleted and imported again.
    forgotten = "/api/demo/v1/research?cursor=123e4567-e89b-12d3-a456-426614174000"
    assert client.get(forgotten).status_code == 404


def test_second_comparison_cannot_replace_the_costs_a_running_one_recorded(tmp_path, monkeypatch):
    # Base and adverse started at about the same time with one --output by mistake: both find it
    # empty while they load, and the second one writes its protocol while the first one replays.
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # records only; no signals needed
    first_found_empty, second_is_ahead = [], []
    load = research.check_replayable

    def load_slowly(bars):
        if not first_found_empty:
            first_found_empty.append(True)
            monkeypatch.setattr(config, "SPREAD_BPS", 5)
            compare(tmp_path / "out")
            second_is_ahead.append((tmp_path / "out" / "protocol.json").read_bytes())
            monkeypatch.setattr(config, "SPREAD_BPS", 2)
        load(bars)

    monkeypatch.setattr(research, "check_replayable", load_slowly)
    with pytest.raises(ValueError, match="Output directory must be empty"):
        compare(tmp_path / "out")
    assert (tmp_path / "out" / "protocol.json").read_bytes() == second_is_ahead[0]
    details = saved_details(tmp_path, tmp_path / "out")
    assert {d["run"]["cost_policy"]["spread_bps"] for d in details.values()} == {5}


def test_files_changed_during_a_comparison_do_not_change_what_it_says_it_ran(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # records only; no signals needed
    dataset, code = tmp_path / "bars.json", tmp_path / "code"
    shutil.copy(FIXTURES / "bars.json", dataset)
    (tmp_path / "bars.meta.json").write_text('{"feed": "synthetic:copy"}')
    digest = hashlib.sha256(dataset.read_bytes()).hexdigest()
    code.mkdir()

    def commit():
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        for command in (["add", "."], [*identity, "commit", "-qm", "x", "--no-gpg-sign"]):
            subprocess.run(["git", *command], cwd=code, check=True)

    subprocess.run(["git", "init", "-q"], cwd=code, check=True)
    (code / "engine.py").write_text("LOADED = 1\n")
    commit()
    monkeypatch.setattr(backtest, "__file__", str(code / "backtest.py"))
    loaded = backtest.manifest_for({}, "fixture")
    check = research.check_replayable

    def work_on_while_it_loads(bars):
        dataset.write_text("{}")
        (code / "engine.py").write_text("LOADED = 2\n")
        commit()
        (code / "engine.py").write_text("LOADED = 3\n")
        check(bars)

    monkeypatch.setattr(research, "check_replayable", work_on_while_it_loads)
    compare(tmp_path / "out", dataset=dataset)
    for detail in saved_details(tmp_path, tmp_path / "out").values():
        assert detail["run"]["dataset_sha256"]["value"] == digest
        for name, saved in detail["run"]["code"].items():
            assert saved["value"] == loaded[name]


def test_pages_answer_after_the_index_is_deleted_under_a_running_dashboard(tmp_path, monkeypatch):
    # Deleting the index and importing again is how saved results are refreshed.
    monkeypatch.setattr(config, "WARMUP_BARS", 10**6)  # records only; no signals needed
    demo_db = tmp_path / "demo.db"
    compare(tmp_path / "out")
    old = ArtifactIndex(demo_db).import_directory(tmp_path / "out", synthetic=True).result_ids[0]
    client = create_app(str(tmp_path / "journal.db"), demo_db_path=str(demo_db)).test_client()
    artifact = client.get(f"/api/demo/v1/results/{old}").get_json()["data"]["artifacts"][0]["id"]
    for gone in (
        f"/results/{old}",
        f"/results/{old}/artifacts/{artifact}",
        f"/research?cursor={old}",
    ):
        demo_db.unlink()
        assert client.get("/api/demo/v1" + gone).status_code == 404
    demo_db.unlink()
    for catalog in ("research", "datasets", "cost-profiles"):
        response = client.get("/api/demo/v1/" + catalog)
        assert response.status_code == 200
        assert not any(response.get_json()["data"].values())
    ArtifactIndex(demo_db).import_directory(tmp_path / "out", synthetic=True)
    assert len(client.get("/api/demo/v1/research").get_json()["data"]["results"]) == 4
