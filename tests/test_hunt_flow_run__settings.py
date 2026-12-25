"""The dashboard API and the replay worker are started separately, so their settings can differ."""

import json

import pytest

import config
from dashboard.app import create_app
from demo.jobs import JobStore
from demo.worker import DemoWorker

RUN_REQUEST = {
    "strategy_id": "stock-signal",
    "dataset_id": "6f1d0a52-3c1b-4f7e-9a51-0c6a1f4e2b10",
    "window_id": "fixture-day-2",
    "cost_profile_id": "base-v2",
    "idempotency_key": "click-0001",
}


@pytest.fixture
def stack(tmp_path):
    client = create_app(
        str(tmp_path / "journal.db"),
        demo_db_path=str(tmp_path / "artifacts.db"),
        demo_job_db_path=str(tmp_path / "jobs.db"),
    ).test_client()
    worker = DemoWorker(JobStore(tmp_path / "jobs.db"), tmp_path / "worker", timeout_seconds=60)
    return client, worker


def submit(client):
    response = client.post("/api/demo/v1/runs", json=RUN_REQUEST)
    assert response.status_code == 202
    return "/api/demo/v1/runs/" + response.get_json()["data"]["status"]["run_id"]


def test_replay_uses_the_settings_recorded_with_the_run_not_those_of_the_worker(stack, monkeypatch):
    client, worker = stack
    monkeypatch.setattr(config, "SESSION_POLICY", "flatten")
    monkeypatch.setattr(config, "BAR_LATENESS_SECONDS", 12.5)
    monkeypatch.setattr(config, "ACCOUNT_NAMESPACE", "second-paper")
    monkeypatch.setenv("SESSION_POLICY", "overnight")
    monkeypatch.delenv("BAR_LATENESS_SECONDS", raising=False)
    monkeypatch.setenv("ACCOUNT_NAMESPACE", "local")
    run_url = submit(client)

    assert worker.run_once() == "completed"
    detail = client.get(run_url).get_json()["data"]
    manifest_id = next(a["id"] for a in detail["artifacts"] if a["kind"] == "manifest")
    manifest = json.loads(client.get(f"{run_url}/artifacts/{manifest_id}").data)
    assert manifest["session_policy"] == detail["run"]["session_policy"]["value"] == "flatten"
    assert manifest["settings"]["BAR_LATENESS_SECONDS"] == 12.5
    assert manifest["account"] == "second-paper"


def test_run_queued_by_an_outdated_dashboard_says_how_to_recover(stack, monkeypatch):
    client, worker = stack
    # config.py on disk differs from the values this API process loaded at startup.
    monkeypatch.setattr(config, "ATR_STOP_MULT", config.ATR_STOP_MULT + 0.1)
    run_url = submit(client)

    assert worker.run_once() == "failed"
    failure = client.get(run_url).get_json()["data"]["status"]["failure"]
    assert failure["code"] == "validation_failed"
    assert "Restart the dashboard" in failure["summary"]
