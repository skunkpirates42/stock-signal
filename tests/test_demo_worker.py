import errno
import hashlib
import importlib.util
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import demo.worker as worker_module
from demo.jobs import FAILURE_SUMMARIES, JobStore, LeaseLost
from demo.read_service import DemoNotFound
from demo.replay_catalog import COST_PROFILES, build_replay_request
from demo.replay_child import EXIT_VALIDATION_FAILED
from demo.worker import DemoWorker

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "engine_demo_contract", ROOT / "docs/engine-demo/validate.py"
)
contract = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(contract)
FIXTURE_ID = "6f1d0a52-3c1b-4f7e-9a51-0c6a1f4e2b10"


def run_request(**overrides):
    return {
        "strategy_id": "stock-signal",
        "dataset_id": FIXTURE_ID,
        "window_id": "fixture-day-2",
        "cost_profile_id": "base-v2",
        "idempotency_key": "click-0001",
        **overrides,
    }


def child_env(**overrides):
    return {
        "PATH": os.environ["PATH"],
        "BROKER": "local",
        "LLM_PROVIDER": "template",
        **COST_PROFILES["base-v2"].child_environment(),
        **overrides,
    }


def write_attempt(attempt_dir, **run_overrides):
    built = build_replay_request(run_request())
    attempt_dir.mkdir()
    (attempt_dir / "job.json").write_text(
        json.dumps(
            {
                "request": run_request(),
                "normalized_run": {**built.normalized_run, **run_overrides},
                "strategy_configuration": built.strategy_configuration,
            }
        )
    )


def run_child(attempt_dir, env):
    return subprocess.run(
        [sys.executable, "-E", "-s", "-m", "demo.replay_child", str(attempt_dir)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize(
    "statement",
    [
        "import trades.alpaca_broker",
        "import alpaca",
        "import anthropic",
        "import socket; socket.create_connection(('127.0.0.1', 9))",
        "import socket; socket.socket().connect(('127.0.0.1', 9))",
    ],
)
def test_isolated_child_cannot_reach_a_broker_llm_or_network(statement):
    script = "from demo.replay_child import isolate; isolate(); " + statement
    completed = subprocess.run(
        [sys.executable, "-c", script], cwd=str(ROOT), capture_output=True, text=True
    )
    assert completed.returncode != 0
    assert (
        "halted; None in sys.modules" in completed.stderr
        or "Network access is disabled" in completed.stderr
    )


def test_isolated_child_does_not_load_credentials_from_a_dotenv_file(tmp_path):
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text("ALPACA_API_KEY=sentinel-secret-0123456789\n")
    script = (
        "import os, dotenv; from demo.replay_child import isolate; isolate(); import config; "
        "dotenv.load_dotenv(%r); from dotenv import load_dotenv; load_dotenv(%r); "
        "print('ALPACA_API_KEY' in os.environ)" % (str(dotenv_file), str(dotenv_file))
    )
    completed = subprocess.run(
        [sys.executable, "-E", "-s", "-c", script],
        cwd=str(ROOT),
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
    )
    assert completed.stdout.strip() == "False", completed.stderr


def test_child_refuses_to_replay_while_holding_a_credential(tmp_path):
    attempt_dir = tmp_path / "attempt"
    write_attempt(attempt_dir)
    completed = run_child(attempt_dir, child_env(ALPACA_API_KEY="sentinel-secret-0123456789"))
    assert completed.returncode == EXIT_VALIDATION_FAILED
    assert "ALPACA_API_KEY" in completed.stderr and "sentinel-secret" not in completed.stderr
    assert not (attempt_dir / "run.db").exists()


@pytest.mark.parametrize(
    "env_overrides, run_overrides",
    [
        ({"SPREAD_BPS": "0"}, {}),
        ({"BROKER": "alpaca"}, {}),
        (
            {},
            {
                "selected_data_sha256": {
                    "availability": "available",
                    "value": "0" * 64,
                    "reason": None,
                    "detail": None,
                }
            },
        ),
    ],
)
def test_child_refuses_a_replay_that_no_longer_matches_the_queued_run(
    tmp_path, env_overrides, run_overrides
):
    attempt_dir = tmp_path / "attempt"
    write_attempt(attempt_dir, **run_overrides)
    completed = run_child(attempt_dir, child_env(**env_overrides))
    assert completed.returncode == EXIT_VALIDATION_FAILED
    assert not (attempt_dir / "output").exists() and not (attempt_dir / "run.db").exists()


@pytest.fixture
def store(tmp_path):
    return JobStore(tmp_path / "jobs.db")


@pytest.fixture
def worker(store, tmp_path):
    return DemoWorker(
        store, tmp_path / "worker", lease_seconds=5, heartbeat_seconds=0.1, timeout_seconds=60
    )


def fake_child(monkeypatch, tmp_path, body):
    script = tmp_path / "fake_child.py"
    script.write_text(
        "import json, os, sys, time\nfrom pathlib import Path\nattempt = Path(sys.argv[1])\n" + body
    )
    monkeypatch.setattr(worker_module, "CHILD_COMMAND", (sys.executable, str(script)))


def wait_for(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.05)


def run_in_background(worker):
    outcome = {}
    thread = threading.Thread(target=lambda: outcome.setdefault("value", worker.run_once()))
    thread.start()
    return thread, outcome


def process_is_gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_fixture_job_completes_offline_and_publishes_only_verified_files(store, worker, tmp_path):
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "completed"
    data = store.job_detail("local", job_id)["data"]
    status, result, artifacts = data["status"], data["result"], data["artifacts"]
    contract.validate(
        [contract.envelope(data["run"]), contract.envelope(status), contract.envelope(result)]
        + [contract.envelope(artifact) for artifact in artifacts]
    )
    assert (status["state"], status["result_id"]["value"]) == ("completed", result["id"])
    assert status["engine_run_id"]["availability"] == "available"
    assert result["metrics"]["recorded_costs"]["observation"]["value"] > 0
    assert "before recorded costs" in result["metrics"]["gross_pnl"]["basis"]
    assert result["metrics"]["recorded_costs"]["basis"].startswith("Recorded costs")
    names = {artifact["kind"] for artifact in artifacts}
    assert names == {
        "manifest",
        "metrics",
        "trades",
        "accounting",
        "cashflows",
        "report",
        "dataset_metadata",
    }
    published = tmp_path / "worker" / "results" / result["id"]
    for artifact in artifacts:
        content = store.artifact_content("local", job_id, artifact["id"]).content
        assert hashlib.sha256(content).hexdigest() == artifact["sha256"]
    assert not (published / "bars.json").exists()
    assert json.loads((published / "manifest.json").read_text())["settings"]["SPREAD_BPS"] == 2.0
    assert sorted(path.name for path in (tmp_path / "worker" / "results").iterdir()) == [
        result["id"]
    ]
    assert list((tmp_path / "worker" / "attempts").iterdir()) == []
    assert (tmp_path / "worker" / "logs" / job_id / "attempt-1.log").is_file()
    assert worker.run_once() is None


def test_child_main_blocks_broker_llm_and_network_before_replaying(tmp_path):
    sentinel = tmp_path / "sentinel.json"
    script = (
        "import json, socket, sys\n"
        "import demo.replay_child as child\n"
        "def probe(attempt_dir):\n"
        "    reached = []\n"
        "    for module in ('trades.alpaca_broker', 'alpaca', 'anthropic', 'groq'):\n"
        "        try:\n"
        "            __import__(module)\n"
        "            reached.append(module)\n"
        "        except ImportError:\n"
        "            pass\n"
        "    try:\n"
        "        socket.create_connection(('127.0.0.1', 9))\n"
        "        reached.append('network')\n"
        "    except OSError as exc:\n"
        "        if 'disabled' not in str(exc):\n"
        "            reached.append('network')\n"
        "    open(%r, 'w').write(json.dumps(reached))\n"
        "    return 0\n"
        "child.replay = probe\n"
        "sys.exit(child.main(['replay_child', %r]))\n" % (str(sentinel), str(tmp_path))
    )
    completed = subprocess.run(
        [sys.executable, "-E", "-s", "-c", script],
        cwd=str(ROOT),
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(sentinel.read_text()) == []


def test_importing_the_child_loads_no_engine_module_before_isolation():
    script = (
        "import sys, demo.replay_child; "
        "print(sorted({'config', 'backtest', 'demo.replay_catalog', 'dotenv'} & set(sys.modules)))"
    )
    completed = subprocess.run(
        [sys.executable, "-E", "-s", "-c", script],
        cwd=str(ROOT),
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
    )
    assert completed.stdout.strip() == "[]", completed.stderr


def test_worker_starts_the_child_without_python_environment_or_user_site():
    assert worker_module.CHILD_COMMAND == (sys.executable, "-E", "-s", "-m", "demo.replay_child")


def test_hostile_parent_environment_does_not_reach_the_replay(store, worker, tmp_path, monkeypatch):
    secret = "sentinel-secret-0123456789"
    for name, value in (
        ("PYTHONPATH", str(tmp_path)),
        ("BROKER", "alpaca"),
        ("LLM_PROVIDER", "anthropic"),
        ("ALPACA_API_KEY", secret),
        ("ALPACA_SECRET_KEY", secret),
        ("ANTHROPIC_API_KEY", secret),
        ("DB_PATH", str(tmp_path / "journal.db")),
        ("BACKTEST_DB_PATH", str(tmp_path / "backtest.db")),
    ):
        monkeypatch.setenv(name, value)
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "completed"
    assert not (tmp_path / "journal.db").exists() and not (tmp_path / "backtest.db").exists()
    log = (tmp_path / "worker" / "logs" / job_id / "attempt-1.log").read_text()
    assert secret not in log


def test_child_environment_carries_no_credentials(store, worker, tmp_path, monkeypatch):
    monkeypatch.setenv("ALPACA_SECRET_KEY", "sentinel-secret-0123456789")
    monkeypatch.setenv("SESSION_POLICY", "overnight")
    dump = tmp_path / "child-env.json"
    fake_child(
        monkeypatch,
        tmp_path,
        "Path(%r).write_text(json.dumps(dict(os.environ)))\nsys.exit(1)\n" % str(dump),
    )
    store.submit("local", run_request(cost_profile_id="adverse-v2"))
    assert worker.run_once() == "failed"
    environment = json.loads(dump.read_text())
    assert not {"ALPACA_SECRET_KEY", "PYTHONPATH", "HOME"} & set(environment)
    assert (environment["BROKER"], environment["LLM_PROVIDER"], environment["SPREAD_BPS"]) == (
        "local",
        "template",
        "5.0",
    )
    assert environment["SESSION_POLICY"] == "overnight"


def test_cancel_stops_a_running_child(store, worker, tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    fake_child(
        monkeypatch,
        tmp_path,
        "Path(%r).write_text(str(os.getpid()))\ntime.sleep(60)\n" % str(pid_file),
    )
    job_id, _ = store.submit("local", run_request())
    thread, outcome = run_in_background(worker)
    wait_for(pid_file.exists)
    store.request_cancel("local", job_id)
    thread.join(timeout=15)
    assert outcome["value"] == "cancelled"
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "cancelled"
    assert process_is_gone(int(pid_file.read_text()))


def test_timeout_stops_the_child_and_fails_the_job(store, tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    fake_child(
        monkeypatch,
        tmp_path,
        "Path(%r).write_text(str(os.getpid()))\ntime.sleep(60)\n" % str(pid_file),
    )
    job_id, _ = store.submit("local", run_request())
    worker = DemoWorker(
        store, tmp_path / "worker", lease_seconds=5, heartbeat_seconds=0.1, timeout_seconds=0.5
    )
    assert worker.run_once() == "failed"
    assert store.job_detail("local", job_id)["data"]["status"]["failure"]["code"] == "timeout"
    assert process_is_gone(int(pid_file.read_text()))


@pytest.mark.parametrize("child_exit", ["sys.exit(1)", "time.sleep(60)"])
def test_stopping_reaches_processes_the_child_started(store, tmp_path, monkeypatch, child_exit):
    pid_file = tmp_path / "grandchild-pid"
    fake_child(
        monkeypatch,
        tmp_path,
        (
            "import subprocess\n"
            "grandchild = subprocess.Popen(['/bin/sleep', '60'])\n"
            "Path(%r).write_text(str(grandchild.pid))\n" % str(pid_file) + child_exit + "\n"
        ),
    )
    store.submit("local", run_request())
    worker = DemoWorker(
        store, tmp_path / "worker", lease_seconds=5, heartbeat_seconds=0.1, timeout_seconds=1
    )
    assert worker.run_once() == "failed"
    wait_for(lambda: process_is_gone(int(pid_file.read_text())))


def test_stop_handles_an_exited_child_that_was_not_reaped_yet(tmp_path):
    pid_file = tmp_path / "grandchild-pid"
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import subprocess, pathlib; grandchild = subprocess.Popen(['/bin/sleep', '60']); "
                "pathlib.Path(%r).write_text(str(grandchild.pid))" % str(pid_file)
            ),
        ],
        start_new_session=True,
    )
    wait_for(pid_file.exists)
    time.sleep(0.5)
    worker_module._stop(child)
    assert child.returncode == 0
    wait_for(lambda: process_is_gone(int(pid_file.read_text())))


@pytest.mark.parametrize("ending", ["cancel", "timeout", "exit"])
def test_each_attempt_stops_its_process_group_once(store, tmp_path, monkeypatch, ending):
    signals = []
    real_signal_group = worker_module._signal_group
    monkeypatch.setattr(
        worker_module,
        "_signal_group",
        lambda child, number: signals.append(number) or real_signal_group(child, number),
    )
    pid_file = tmp_path / "pid"
    fake_child(
        monkeypatch,
        tmp_path,
        "Path(%r).write_text(str(os.getpid()))\n%s\n"
        % (str(pid_file), "sys.exit(1)" if ending == "exit" else "time.sleep(60)"),
    )
    job_id, _ = store.submit("local", run_request())
    worker = DemoWorker(
        store,
        tmp_path / "worker",
        lease_seconds=5,
        heartbeat_seconds=0.1,
        timeout_seconds=1 if ending == "timeout" else 60,
    )
    thread, outcome = run_in_background(worker)
    wait_for(pid_file.exists)
    if ending == "cancel":
        store.request_cancel("local", job_id)
    thread.join(timeout=15)
    assert (
        outcome["value"] == {"cancel": "cancelled", "timeout": "failed", "exit": "failed"}[ending]
    )
    assert signals.count(signal.SIGTERM) == 1


@pytest.mark.parametrize(
    "exit_code, failure_code",
    [(3, "validation_failed"), (4, "input_unavailable"), (1, "execution_failed")],
)
def test_child_exit_codes_map_to_fixed_failures(
    store, worker, tmp_path, monkeypatch, exit_code, failure_code
):
    fake_child(monkeypatch, tmp_path, "sys.exit(%d)\n" % exit_code)
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "failed"
    failure = store.job_detail("local", job_id)["data"]["status"]["failure"]
    assert (failure["code"], failure["summary"]) == (failure_code, FAILURE_SUMMARIES[failure_code])


def test_dataset_that_vanished_after_queueing_is_reported_as_unreadable(
    store, worker, tmp_path, monkeypatch
):
    # The approved market file can sit on a drive that is unplugged while the run waits.
    fake_child(
        monkeypatch,
        tmp_path,
        "sys.path.insert(0, %r)\n"
        "from demo.replay_child import isolate, replay\n"
        "isolate()\n"
        "import dataclasses\n"
        "from demo import replay_catalog as catalog\n"
        "fixture = catalog.DATASETS[%r]\n"
        "catalog.DATASETS[fixture.id] = dataclasses.replace(fixture, relative_path='unplugged/bars.json')\n"
        "sys.exit(replay(attempt))\n" % (str(ROOT), FIXTURE_ID),
    )
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "failed"
    failure = store.job_detail("local", job_id)["data"]["status"]["failure"]
    assert failure["code"] == "input_unavailable"


@pytest.mark.parametrize("removed", ["trades.json", "metrics.json"])
def test_partial_output_is_never_published(store, worker, tmp_path, monkeypatch, removed):
    fake_child(
        monkeypatch,
        tmp_path,
        (
            "import subprocess\n"
            "subprocess.run([sys.executable, '-E', '-s', '-m', 'demo.replay_child', str(attempt)], check=True)\n"
            "(attempt / 'output' / %r).unlink()\n" % removed
        ),
    )
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "failed"
    data = store.job_detail("local", job_id)["data"]
    assert (data["status"]["failure"]["code"], data["result"], data["artifacts"]) == (
        "artifact_invalid",
        None,
        [],
    )
    assert list((tmp_path / "worker" / "results").iterdir()) == []


@pytest.mark.parametrize(
    "tamper",
    [
        "manifest = json.loads((output / 'manifest.json').read_text())\n"
        "manifest['working_diff_sha256'] = 'f' * 64\n"
        "(output / 'manifest.json').write_text(json.dumps(manifest))\n",
        "manifest = json.loads((output / 'manifest.json').read_text())\n"
        "manifest['settings']['SPREAD_BPS'] = 0.0\n"
        "(output / 'manifest.json').write_text(json.dumps(manifest))\n",
        "(attempt / 'elsewhere.json').write_bytes((output / 'trades.json').read_bytes())\n"
        "(output / 'trades.json').unlink()\n"
        "(output / 'trades.json').symlink_to(attempt / 'elsewhere.json')\n",
    ],
)
def test_output_that_does_not_match_the_queued_run_is_never_published(
    store, worker, tmp_path, monkeypatch, tamper
):
    fake_child(
        monkeypatch,
        tmp_path,
        (
            "import subprocess\n"
            "subprocess.run([sys.executable, '-E', '-s', '-m', 'demo.replay_child', str(attempt)], check=True)\n"
            "output = attempt / 'output'\n" + tamper
        ),
    )
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "failed"
    data = store.job_detail("local", job_id)["data"]
    assert (data["status"]["failure"]["code"], data["result"]) == ("artifact_invalid", None)
    assert list((tmp_path / "worker" / "results").iterdir()) == []


def test_cancel_that_arrives_before_publishing_wins(store, tmp_path, monkeypatch):
    # The child exits before the first heartbeat, so only the verifying check sees the cancel.
    worker = DemoWorker(
        store, tmp_path / "worker", lease_seconds=10, heartbeat_seconds=8, timeout_seconds=60
    )
    fake_child(
        monkeypatch,
        tmp_path,
        (
            "sys.path.insert(0, %r)\n"
            "from demo.jobs import JobStore\n"
            "job_id = json.loads((attempt / 'job.json').read_text())['normalized_run']['id']\n"
            "JobStore(%r).request_cancel('local', job_id)\n"
            % (str(ROOT), str(tmp_path / "jobs.db"))
        ),
    )
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "cancelled"
    data = store.job_detail("local", job_id)["data"]
    assert (data["status"]["state"], data["result"]) == ("cancelled", None)


def test_lost_lease_stops_the_child_without_publishing(store, worker, tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    fake_child(
        monkeypatch,
        tmp_path,
        "Path(%r).write_text(str(os.getpid()))\ntime.sleep(60)\n" % str(pid_file),
    )
    job_id, _ = store.submit("local", run_request())
    thread, outcome = run_in_background(worker)
    wait_for(pid_file.exists)
    with sqlite3.connect(str(tmp_path / "jobs.db")) as conn:
        conn.execute("UPDATE demo_jobs SET lease_expires_at=0 WHERE id=?", (job_id,))
    assert store.recover_expired_leases() == {job_id: "queued"}
    thread.join(timeout=15)
    assert outcome["value"] == "lease_lost"
    assert process_is_gone(int(pid_file.read_text()))
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "queued"
    assert list((tmp_path / "worker" / "results").iterdir()) == []


def start_worker_process(store, tmp_path, ignored_signal=None, child_setup="", worker_setup=""):
    """Run the real command line, with a child that never finishes on its own."""
    pid_file = tmp_path / "pid"
    child = tmp_path / "endless_child.py"
    child.write_text(
        "import os, signal, time\nfrom pathlib import Path\n" + child_setup + "\n"
        "pending = Path(%r)\npending.write_text(str(os.getpid()))\npending.rename(%r)\n"
        "time.sleep(60)\n" % (str(pid_file) + ".tmp", str(pid_file))
    )
    script = (
        "import signal, sys, demo.worker as worker\n"
        "worker.configure_logging = lambda name: None\n"
        "worker.CHILD_COMMAND = (sys.executable, %r)\n"
        # A test run in the background or under nohup would pass on ignored signals.
        "signal.signal(signal.SIGINT, signal.default_int_handler)\n"
        "signal.signal(signal.SIGHUP, signal.SIG_DFL)\n"
        "ignored = %r\n"
        "if ignored: signal.signal(ignored, signal.SIG_IGN)\n"
        "%s\n"
        "sys.exit(worker.main(['--job-db', %r, '--root', %r]))\n"
        % (str(child), ignored_signal, worker_setup, str(store.db_path), str(tmp_path / "worker"))
    )
    process = subprocess.Popen([sys.executable, "-c", script], cwd=str(ROOT))
    wait_for(pid_file.exists, seconds=30)
    return process, int(pid_file.read_text())


def test_worker_names_the_queue_it_reads(tmp_path):
    # Started with another DB_PATH than the dashboard, a worker waits on an empty queue of its own.
    # The user can only find out by comparing the paths that both print.
    completed = subprocess.run(
        [sys.executable, "-m", "demo.worker", "--once"],
        cwd=str(tmp_path),
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(ROOT),
            "DB_PATH": "fixture.db",
            "DEMO_JOB_DB_PATH": "",
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert str(tmp_path / "demo-jobs.db") in completed.stdout


@pytest.mark.parametrize("signal_name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_stopping_the_worker_returns_its_run_to_the_queue(store, tmp_path, signal_name):
    job_id, _ = store.submit("local", run_request())
    process, child_pid = start_worker_process(store, tmp_path)
    try:
        process.send_signal(getattr(signal, signal_name))
        process.wait(timeout=20)
    finally:
        process.kill()
    assert process_is_gone(child_pid)
    assert list((tmp_path / "worker" / "attempts").iterdir()) == []
    status = store.job_detail("local", job_id)["data"]["status"]
    # A stop the user asked for must not use up an attempt of a run that did nothing wrong.
    assert (status["state"], status["attempt"]["value"]) == ("queued", 0)
    contract.validate(contract.envelope(status))
    assert store.claim_next(lease_seconds=5).attempt == 1


def test_stop_that_arrives_while_the_replay_starts_leaves_no_replay_behind(store, tmp_path):
    job_id, _ = store.submit("local", run_request())
    # Ctrl-C lands after the replay process exists, but before its worker watches it.
    process, child_pid = start_worker_process(
        store,
        tmp_path,
        worker_setup=(
            "import os, pathlib, time\n"
            "start = worker.subprocess.Popen\n"
            "def interrupted_start(command, *args, **kwargs):\n"
            "    child = start(command, *args, **kwargs)\n"
            "    if command[0] == sys.executable:\n"
            "        while not pathlib.Path(%r).exists(): time.sleep(0.05)\n"
            "        os.kill(os.getpid(), signal.SIGINT)\n"
            "        time.sleep(0.2)\n"
            "    return child\n"
            "worker.subprocess.Popen = interrupted_start\n" % str(tmp_path / "pid")
        ),
    )
    try:
        assert process.wait(timeout=20) == 0
        assert process_is_gone(child_pid)
    finally:
        process.kill()
        if not process_is_gone(child_pid):
            os.kill(child_pid, signal.SIGKILL)
    status = store.job_detail("local", job_id)["data"]["status"]
    assert (status["state"], status["attempt"]["value"]) == ("queued", 0)


def test_stop_during_a_replay_that_cannot_start_still_ends_the_worker(store, worker, monkeypatch):
    job_id, _ = store.submit("local", run_request())

    def stopped_and_failed(*args, **kwargs):
        worker.request_stop()
        raise OSError(errno.EAGAIN, "Resource temporarily unavailable")

    monkeypatch.setattr(worker_module.subprocess, "Popen", stopped_and_failed)
    assert worker.run_once() == "queued"
    with pytest.raises(SystemExit):
        worker.run_once()
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "queued"


def test_stop_right_after_the_claim_returns_the_run_without_starting_it(store, worker, monkeypatch):
    job_id, _ = store.submit("local", run_request())
    claim = store.claim_next

    def stopped_after_the_claim(**kwargs):
        job = claim(**kwargs)
        worker.request_stop()
        return job

    monkeypatch.setattr(store, "claim_next", stopped_after_the_claim)
    monkeypatch.setattr(worker_module.subprocess, "Popen", lambda *a, **k: pytest.fail("started"))
    with pytest.raises(SystemExit):
        worker.run_once()
    status = store.job_detail("local", job_id)["data"]["status"]
    assert (status["state"], status["attempt"]["value"]) == ("queued", 0)


@pytest.mark.parametrize("ending, state", [("broken", "queued"), ("finished", "completed")])
def test_stop_while_an_attempt_is_wrapped_up_settles_its_run_first(
    store, worker, tmp_path, monkeypatch, ending, state
):
    job_id, _ = store.submit("local", run_request())
    if ending == "broken":
        fake_child(monkeypatch, tmp_path, "time.sleep(60)\n")

        def disk_full(*args, **kwargs):
            raise sqlite3.OperationalError("database or disk is full")

        monkeypatch.setattr(store, "heartbeat", disk_full)
    stop = worker_module._stop

    def interrupted_stop(child):
        worker.request_stop()
        stop(child)

    monkeypatch.setattr(worker_module, "_stop", interrupted_stop)
    assert worker.run_once() == state
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == state
    with pytest.raises(SystemExit):
        worker.run_once()


def test_second_ctrl_c_does_not_interrupt_the_cleanup(store, tmp_path):
    job_id, _ = store.submit("local", run_request())
    process, child_pid = start_worker_process(
        store, tmp_path, child_setup="signal.signal(signal.SIGTERM, signal.SIG_IGN)"
    )
    try:
        process.send_signal(signal.SIGINT)
        time.sleep(1)
        process.send_signal(signal.SIGINT)
        process.wait(timeout=20)
    finally:
        process.kill()
    wait_for(lambda: process_is_gone(child_pid))
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "queued"


def test_stopping_the_worker_settles_a_pending_cancel(store, worker, monkeypatch):
    job_id, _ = store.submit("local", run_request())

    def stopped(job, attempt_dir):
        store.request_cancel("local", job.id)
        raise SystemExit(0)

    monkeypatch.setattr(worker, "_supervise", stopped)
    with pytest.raises(SystemExit):
        worker.run_once()
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "cancelled"


def test_worker_started_with_nohup_survives_the_closed_terminal(store, tmp_path):
    job_id, _ = store.submit("local", run_request())
    process, child_pid = start_worker_process(store, tmp_path, int(signal.SIGHUP))
    try:
        process.send_signal(signal.SIGHUP)
        time.sleep(1)
        assert process.poll() is None and not process_is_gone(child_pid)
    finally:
        process.terminate()
        process.wait(timeout=20)
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "queued"


@pytest.mark.parametrize("deleted", ["attempts", "logs", "results"])
def test_worker_survives_a_deleted_working_folder(store, worker, tmp_path, deleted):
    # The worker never sweeps leftovers itself, so a user may clear these folders while it waits.
    job_id, _ = store.submit("local", run_request())
    shutil.rmtree(tmp_path / "worker" / deleted)
    assert worker.run_once() == "completed"
    assert store.job_detail("local", job_id)["data"]["result"] is not None
    assert (tmp_path / "worker" / "logs" / job_id / "attempt-1.log").is_file()
    assert list((tmp_path / "worker" / "attempts").iterdir()) == []


def test_full_disk_retries_the_run_once_and_keeps_the_worker(store, worker, tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    fake_child(
        monkeypatch,
        tmp_path,
        "Path(%r).write_text(str(os.getpid()))\ntime.sleep(60)\n" % str(pid_file),
    )
    job_id, _ = store.submit("local", run_request())
    heartbeat, abandon = store.heartbeat, store.abandon

    def attempt_files():
        return list((tmp_path / "worker" / "attempts").iterdir())

    def disk_full(*args, **kwargs):
        wait_for(lambda: pid_file.exists() and pid_file.read_text())
        raise sqlite3.OperationalError("database or disk is full")

    def settling_needs_the_space_of_the_attempt(*args, **kwargs):
        if attempt_files():
            raise sqlite3.OperationalError("database or disk is full")
        return abandon(*args, **kwargs)

    monkeypatch.setattr(store, "heartbeat", disk_full)
    monkeypatch.setattr(store, "abandon", settling_needs_the_space_of_the_attempt)
    assert worker.run_once() == "queued"
    assert process_is_gone(int(pid_file.read_text()))
    assert worker.run_once() == "failed"
    status = store.job_detail("local", job_id)["data"]["status"]
    assert (status["state"], status["failure"]["code"]) == ("failed", "execution_failed")

    monkeypatch.setattr(store, "heartbeat", heartbeat)
    fake_child(monkeypatch, tmp_path, "sys.exit(1)\n")
    next_id, _ = store.submit("local", run_request(idempotency_key="click-0002"))
    assert worker.run_once() == "failed"
    assert store.job_detail("local", next_id)["data"]["status"]["state"] == "failed"


def test_result_that_could_not_be_recorded_is_replayed(store, worker, monkeypatch):
    job_id, _ = store.submit("local", run_request())
    complete = store.complete

    def disk_full(*args, **kwargs):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(store, "complete", disk_full)
    assert worker.run_once() == "queued"
    monkeypatch.setattr(store, "complete", complete)
    assert worker.run_once() == "completed"
    assert store.job_detail("local", job_id)["data"]["result"] is not None


def test_broken_attempt_with_a_pending_cancel_ends_cancelled(store, worker, tmp_path, monkeypatch):
    fake_child(monkeypatch, tmp_path, "time.sleep(60)\n")
    job_id, _ = store.submit("local", run_request())

    def cancelled_on_a_full_disk(*args, **kwargs):
        store.request_cancel("local", job_id)
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(store, "heartbeat", cancelled_on_a_full_disk)
    assert worker.run_once() == "cancelled"
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "cancelled"


def test_worker_that_cannot_prepare_an_attempt_leaves_the_queue_alone(store, worker, monkeypatch):
    job_id, _ = store.submit("local", run_request())
    write_text = Path.write_text

    def disk_full(path, *args, **kwargs):
        if path.name == "job.json":
            raise OSError(errno.ENOSPC, "No space left on device")
        return write_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", disk_full)
    with pytest.raises(OSError):
        worker.run_once()
    status = store.job_detail("local", job_id)["data"]["status"]
    assert (status["state"], status["attempt"]["value"]) == ("queued", 0)


FAIL_FOR_A_MOMENT = """
import sqlite3
from pathlib import Path
worker.POLL_SECONDS = 0.05
worker.DemoWorker.__init__.__kwdefaults__.update(lease_seconds=2.0, heartbeat_seconds=0.2)
def fail(owner, name, error, times=3, applies=lambda *args: True):
    original, failures = getattr(owner, name), [error] * times
    def wrapped(*args, **kwargs):
        if failures and applies(*args):
            raise failures.pop()
        return original(*args, **kwargs)
    setattr(owner, name, wrapped)
locked = sqlite3.OperationalError("database is locked")
full = sqlite3.OperationalError("database or disk is full")
"""


@pytest.mark.parametrize(
    "fault, attempt",
    [
        ("fail(worker.JobStore, 'recover_expired_leases', locked)", 1),
        ("fail(worker.JobStore, 'claim_next', full)", 1),
        (
            "fail(Path, 'write_text', OSError(28, 'No space left on device'),"
            " applies=lambda path, *_: path.name == 'job.json')",
            1,
        ),
        (
            "fail(worker.JobStore, 'heartbeat', full, times=1)\n"
            "fail(worker.JobStore, 'abandon', full, times=1)",
            2,
        ),
    ],
    ids=["recover", "claim", "prepare", "settle"],
)
def test_worker_outlives_a_job_store_that_fails_for_a_moment(store, tmp_path, fault, attempt):
    # A worker that ends here leaves every later run waiting, long after the disk has space again.
    job_id, _ = store.submit("local", run_request())
    process, _ = start_worker_process(store, tmp_path, worker_setup=FAIL_FOR_A_MOMENT + fault)

    def status():
        return store.job_detail("local", job_id)["data"]["status"]

    try:
        wait_for(
            lambda: (status()["state"], status()["attempt"]["value"]) == ("running", attempt),
            seconds=20,
        )
        assert process.poll() is None
    finally:
        process.terminate()
        process.wait(timeout=20)
    assert status()["state"] == "queued"


def test_single_run_worker_still_reports_a_broken_job_store(tmp_path):
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sqlite3, sys, demo.worker as worker\n"
            "worker.configure_logging = lambda name: None\n"
            "def broken(self): raise sqlite3.OperationalError('database is locked')\n"
            "worker.JobStore.recover_expired_leases = broken\n"
            "sys.exit(worker.main(['--once', '--job-db', %r]))" % str(tmp_path / "jobs.db"),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode != 0
    assert "database is locked" in completed.stderr


def test_log_that_cannot_be_kept_does_not_end_the_worker(store, worker, tmp_path, monkeypatch):
    fake_child(
        monkeypatch,
        tmp_path,
        "import shutil\nshutil.rmtree(attempt.parents[1] / 'logs')\nsys.exit(1)\n",
    )
    store.submit("local", run_request())
    assert worker.run_once() == "failed"
    assert list((tmp_path / "worker" / "attempts").iterdir()) == []


def test_result_that_does_not_fit_on_the_disk_fails_its_run_and_leaves_nothing(
    store, worker, tmp_path, monkeypatch
):
    job_id, _ = store.submit("local", run_request())
    fsync, synced = os.fsync, []

    def disk_fills_up(fd):
        synced.append(fd)
        if len(synced) == 3:
            raise OSError(errno.ENOSPC, "No space left on device")
        return fsync(fd)

    monkeypatch.setattr(worker_module.os, "fsync", disk_fills_up)
    assert worker.run_once() == "failed"
    data = store.job_detail("local", job_id)["data"]
    assert (data["status"]["failure"]["code"], data["result"]) == ("execution_failed", None)
    assert list((tmp_path / "worker" / "results").iterdir()) == []
    log = (tmp_path / "worker" / "logs" / job_id / "attempt-1.log").read_text()
    assert "No space left on device" in log


def test_result_published_after_recovery_took_the_job_is_removed(
    store, worker, tmp_path, monkeypatch
):
    job_id, _ = store.submit("local", run_request())

    def recovered_first(*args, **kwargs):
        raise LeaseLost("recovered")

    monkeypatch.setattr(store, "complete", recovered_first)
    assert worker.run_once() == "lease_lost"
    assert list((tmp_path / "worker" / "results").iterdir()) == []
    assert store.job_detail("local", job_id)["data"]["result"] is None


def test_kept_log_is_sanitized(store, worker, tmp_path, monkeypatch):
    secret = "sentinel-secret-0123456789"
    monkeypatch.setenv("ALPACA_SECRET_KEY", secret)
    fake_child(
        monkeypatch,
        tmp_path,
        "print(attempt, %r, %r, %r)\nsys.exit(1)\n"
        % (str(ROOT / "backtest.py"), secret, str(Path.home() / "notes")),
    )
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "failed"
    log_path = tmp_path / "worker" / "logs" / job_id / "attempt-1.log"
    log = log_path.read_text()
    assert "<attempt> <repo>/backtest.py [redacted] ~/notes" in log
    assert secret not in log and str(tmp_path) not in log
    assert log_path.stat().st_mode & 0o077 == 0


def test_log_redaction_survives_truncation_and_covers_dotenv_values(
    store, worker, tmp_path, monkeypatch
):
    secret = "sentinel-secret-0123456789"
    dotenv_only = "dotenv-only-secret-abcdefghij"
    monkeypatch.setenv("ALPACA_SECRET_KEY", secret)
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text("DATABASE_URL=%s\n" % dotenv_only)
    monkeypatch.setattr(worker_module, "DOTENV_PATH", dotenv_file)
    # The kept tail starts ten characters before the end of the secret.
    padding = worker_module.MAX_LOG_BYTES - len(dotenv_only) - 12
    fake_child(
        monkeypatch,
        tmp_path,
        "print('x' * 100 + %r + %r + 'y' * %d)\nsys.exit(1)\n" % (secret, dotenv_only, padding),
    )
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "failed"
    log = (tmp_path / "worker" / "logs" / job_id / "attempt-1.log").read_text()
    assert log.startswith("[earlier output truncated]")
    assert secret[-10:] not in log and dotenv_only not in log


@pytest.mark.parametrize(
    "filler", ['File "%s/backtest.py", line 1, in run\n' % ROOT, "\u00e9" * 50 + "\n"]
)
def test_kept_log_never_holds_part_of_a_secret_split_at_the_read_start(
    worker, tmp_path, monkeypatch, filler
):
    secret = "sentinel-secret-0123456789"
    monkeypatch.setenv("ALPACA_SECRET_KEY", secret)
    read_bytes = worker_module.MAX_LOG_BYTES + worker_module.REDACTION_MARGIN_BYTES
    # The read window starts ten characters before the secret ends; the filler shrinks when sanitized.
    window = (secret[-10:] + "\n" + filler * (read_bytes // len(filler.encode()) + 1)).encode()[
        :read_bytes
    ]
    attempt_dir = tmp_path / "attempt"
    attempt_dir.mkdir()
    (attempt_dir / "child.log").write_bytes(b"x" * 5000 + secret[:-10].encode() + window)
    worker._keep_sanitized_log(SimpleNamespace(id="job", attempt=1), attempt_dir)
    kept = (tmp_path / "worker" / "logs" / "job" / "attempt-1.log").read_bytes()
    header = b"[earlier output truncated]\n"
    assert kept.startswith(header) and secret[-10:].encode() not in kept
    assert len(kept) <= len(header) + worker_module.MAX_LOG_BYTES


def test_heartbeat_must_be_shorter_than_the_lease(store, tmp_path):
    with pytest.raises(ValueError):
        DemoWorker(store, tmp_path / "worker", lease_seconds=5, heartbeat_seconds=5)


def test_deleted_job_database_starts_an_empty_queue_for_the_running_worker(store, worker):
    lost_id, _ = store.submit("local", run_request())
    for suffix in ("", "-wal", "-shm"):
        Path(str(store.db_path) + suffix).unlink(missing_ok=True)
    # The worker looks for work first: it must neither die nor find the deleted run.
    assert worker.run_once() is None
    assert store.list_jobs("local")["data"]["runs"] == []
    with pytest.raises(DemoNotFound):
        store.job_detail("local", lost_id)
    job_id, _ = store.submit("local", run_request())
    assert worker.run_once() == "completed"
    assert store.job_detail("local", job_id)["data"]["status"]["state"] == "completed"


def test_job_database_deleted_during_a_replay_ends_only_that_replay(
    store, worker, tmp_path, monkeypatch
):
    store.submit("local", run_request())
    delete_the_history = (
        "import pathlib, time\n"
        "[pathlib.Path(%r + end).unlink(missing_ok=True) for end in ('', '-wal', '-shm')]\n"
        "time.sleep(60)\n" % str(store.db_path)
    )
    monkeypatch.setattr(worker_module, "CHILD_COMMAND", (sys.executable, "-c", delete_the_history))
    worker.heartbeat_seconds = 0.2
    assert worker.run_once() == "lease_lost"
    assert list((tmp_path / "worker" / "attempts").iterdir()) == []
    assert worker.run_once() is None
