"""The replay command: refused output, unusable datasets, provenance and unfinished runs."""

import contextlib
import json
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pandas as pd
import pytest

import backtest
from db.logger import _connect

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/bars.json"


def run_command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["backtest.py", *map(str, args)])
    backtest.main()


def small_dataset(path, freq="5min", start="2026-06-10T13:30Z", stamp=str):
    rows = [
        dict(timestamp=stamp(t), open=100, high=101, low=99, close=100, volume=1000)
        for t in pd.date_range(start, periods=8, freq=freq)
    ]
    path.write_text(json.dumps({"AAA": rows}))
    return path


@pytest.mark.parametrize("saved", ["manifest.json", "bars.json", "trades.json"])
def test_occupied_output_is_refused_before_the_replay(tmp_path, monkeypatch, saved):
    out = tmp_path / "out"
    out.mkdir()
    dataset = small_dataset(tmp_path / "input.json")
    (out / saved).write_text("mine")
    with pytest.raises(SystemExit):
        run_command(
            monkeypatch, "--dataset", dataset, "--output", out, "--db", tmp_path / "replay.db"
        )
    assert (out / saved).read_text() == "mine"
    assert [p.name for p in out.iterdir()] == [saved]
    assert not (tmp_path / "replay.db").exists()


@pytest.mark.parametrize(
    "variant",
    [
        dict(freq="1min"),
        dict(freq="15min"),
        dict(start="2026-06-10T13:32Z"),
        dict(start="2026-06-10T10:00Z"),
        # DataFrame.to_json writes epoch milliseconds, which read as 1970.
        dict(stamp=lambda t: t.value // 10**6),
    ],
)
def test_dataset_without_five_minute_session_bars_is_refused(tmp_path, monkeypatch, variant):
    dataset = small_dataset(tmp_path / "input.json", **variant)
    with pytest.raises(SystemExit):
        run_command(
            monkeypatch,
            "--dataset",
            dataset,
            "--output",
            tmp_path / "out",
            "--db",
            tmp_path / "replay.db",
        )
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "replay.db").exists()


def test_command_accepts_gaps_and_names_the_feed(tmp_path, monkeypatch, capsys):
    dataset = small_dataset(tmp_path / "input.json")
    bars = json.loads(dataset.read_text())
    del bars["AAA"][3]
    # A thinly traded symbol may have no two adjacent bars.
    bars["THIN"] = bars["AAA"][::3]
    dataset.write_text(json.dumps(bars))
    dataset.with_suffix(".meta.json").write_text(json.dumps({"feed": "synthetic: invented"}))
    run_command(
        monkeypatch,
        "--dataset",
        dataset,
        "--output",
        tmp_path / "out",
        "--db",
        tmp_path / "replay.db",
    )
    assert "synthetic: invented" in capsys.readouterr().out
    assert len(json.loads((tmp_path / "out/bars.json").read_text())["AAA"]) == 7


def test_manifest_revision_belongs_to_this_code_from_any_directory(tmp_path, monkeypatch):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.check_call([*git, "init", "-q"], cwd=tmp_path)
    subprocess.check_call([*git, "commit", "-q", "--allow-empty", "-m", "other"], cwd=tmp_path)
    inside = backtest.manifest_for({}, "fixture")
    monkeypatch.chdir(tmp_path)
    outside = backtest.manifest_for({}, "fixture")
    assert outside["revision"] == inside["revision"]
    assert outside["working_diff_sha256"] == inside["working_diff_sha256"]


def test_manifest_diff_covers_staged_edits_of_this_code(tmp_path, monkeypatch):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    code = tmp_path / "backtest.py"
    code.write_text("a = 1\n")
    subprocess.check_call([*git, "init", "-q"], cwd=tmp_path)
    subprocess.check_call([*git, "add", "backtest.py"], cwd=tmp_path)
    subprocess.check_call([*git, "commit", "-q", "-m", "code"], cwd=tmp_path)
    monkeypatch.setattr(backtest, "__file__", str(code))
    clean = backtest.manifest_for({}, "fixture")["working_diff_sha256"]
    code.write_text("a = 2\n")
    subprocess.check_call([*git, "add", "backtest.py"], cwd=tmp_path)
    assert backtest.manifest_for({}, "fixture")["working_diff_sha256"] != clean


def test_interrupted_replay_stays_marked_unfinished(tmp_path, monkeypatch):
    bars = {s: pd.DataFrame(rows) for s, rows in json.loads(FIXTURE.read_text()).items()}
    db = str(tmp_path / "replay.db")
    finished = backtest.run_portfolio(bars, db)
    process = backtest.LiveTrader.process_batch
    calls = []

    def interrupt(self, batch):
        calls.append(1)
        if len(calls) > 120:
            raise KeyboardInterrupt
        return process(self, batch)

    monkeypatch.setattr(backtest.LiveTrader, "process_batch", interrupt)
    with pytest.raises(KeyboardInterrupt):
        backtest.run_portfolio(bars, db)
    with _connect(db) as conn:
        runs = {r["id"]: json.loads(r["manifest_json"]) for r in conn.execute("SELECT * FROM runs")}
        partial = conn.execute(
            "SELECT count(*) FROM signals WHERE run_id<>?", (finished["run_id"],)
        ).fetchone()[0]
    assert partial  # the interrupted run really left rows behind
    # A finished journal manifest equals the exported one; research_review matches on that.
    assert runs.pop(finished["run_id"]) == finished["manifest"]
    assert [m["replay_status"] for m in runs.values()] == ["unfinished"]


def test_output_that_cannot_be_created_is_refused_before_the_replay(tmp_path, monkeypatch):
    (tmp_path / "notes").write_text("mine")
    dataset = small_dataset(tmp_path / "input.json")
    with pytest.raises(SystemExit):
        run_command(
            monkeypatch,
            "--dataset",
            dataset,
            "--output",
            tmp_path / "notes/out",
            "--db",
            tmp_path / "replay.db",
        )
    assert not (tmp_path / "replay.db").exists()


def test_symbols_that_can_never_trade_are_named(tmp_path, monkeypatch, capsys):
    bars = json.loads(FIXTURE.read_text())
    assert set(bars) == {"AAA", "SPY", "QQQ"}
    bars["AAA"] = bars["AAA"][::3]  # 52 bars, but no next bar in time for any entry
    bars["QQQ"] = bars["QQQ"][:50]  # the first signal comes with the last bar
    bars["NEW"] = bars["SPY"][:51]  # just enough: one signal and one bar to fill it
    bars["EVEN"] = bars["SPY"][::2]  # a bar ten minutes later still fills an entry
    bars["LATE"] = bars["SPY"][27:78]  # the only bar to fill on is the last of the session
    dataset = tmp_path / "input.json"
    dataset.write_text(json.dumps(bars))
    out = tmp_path / "out"
    run_command(monkeypatch, "--dataset", dataset, "--output", out, "--db", tmp_path / "replay.db")
    for text in (capsys.readouterr().out, (out / "report.txt").read_text()):
        (line,) = [line for line in text.splitlines() if "AAA" in line]
        named = line.split(":")[0].removeprefix("No trade was possible in ")
        assert named.split(", ") == ["AAA", "LATE", "QQQ"]
    trades = json.loads((out / "trades.json").read_text())
    assert "EVEN" in {t["ticker"] for t in trades}


def test_bars_before_the_evaluation_do_not_count_as_a_chance_to_trade(tmp_path):
    rows = json.loads(FIXTURE.read_text())["SPY"]
    bars = {"SPY": pd.DataFrame(rows), "GAPS": pd.DataFrame(rows[:78] + rows[78::3])}
    result = backtest.run_portfolio(
        bars, str(tmp_path / "replay.db"), evaluation_start=rows[78]["timestamp"]
    )
    (line,) = [n for n in backtest.result_notes(result) if n.startswith("No trade")]
    assert "GAPS" in line and "SPY" not in line


@pytest.mark.parametrize("fee,modeled", [(0, False), (0.01, True)])
def test_result_without_costs_does_not_claim_modeled_costs(
    tmp_path, monkeypatch, capsys, fee, modeled
):
    monkeypatch.setattr(backtest.config, "FEE_PER_SHARE", fee)
    out = tmp_path / "out"
    run_command(monkeypatch, "--dataset", FIXTURE, "--output", out, "--db", tmp_path / "replay.db")
    for text in (capsys.readouterr().out, (out / "report.txt").read_text()):
        (line,) = [line for line in text.splitlines() if line.startswith("Costs")]
        assert ("modeled, not measured" in line) == modeled
        assert ("before any trading cost" in line) != modeled


def test_numbers_saved_as_text_replay_like_numbers(tmp_path, monkeypatch):
    # csv.DictReader gives every value as text, which crashed the command.
    bars = {"SPY": json.loads(FIXTURE.read_text())["SPY"]}
    text = {"SPY": [{k: str(v) for k, v in row.items()} for row in bars["SPY"]]}
    trades, hashes = [], set()
    for name, data in (("numbers", bars), ("text", text)):
        dataset = tmp_path / f"{name}.json"
        dataset.write_text(json.dumps(data))
        out = tmp_path / name
        run_command(
            monkeypatch, "--dataset", dataset, "--output", out, "--db", tmp_path / f"{name}.db"
        )
        saved = json.loads((out / "trades.json").read_text())
        trades.append([(t["entry_at"], t["shares"], t["exit_at"], t["pnl"]) for t in saved])
        assert json.loads((out / "bars.json").read_text()) == bars
        hashes.add(json.loads((out / "manifest.json").read_text())["dataset_sha256"])
    assert len(hashes) == 1
    assert trades[0] and trades[0] == trades[1]


@pytest.mark.parametrize("broken", ["empty", "null close", "high below close"])
def test_refused_dataset_names_the_symbol_at_fault(tmp_path, monkeypatch, capsys, broken):
    bars = json.loads(FIXTURE.read_text())
    if broken == "empty":
        bars["QQQ"] = []
    elif broken == "high below close":
        bars["QQQ"][70]["high"] = bars["QQQ"][70]["low"]
    else:
        bars["QQQ"][70]["close"] = None
    dataset = tmp_path / "input.json"
    dataset.write_text(json.dumps(bars))
    with pytest.raises(SystemExit):
        run_command(
            monkeypatch, "--dataset", dataset, "--output", tmp_path / "out", "--db", tmp_path / "db"
        )
    error = capsys.readouterr().err
    assert "QQQ" in error
    # A symbol without bars is not a file with the wrong columns.
    assert "columns" not in error


def test_share_price_above_the_position_size_is_named(tmp_path, monkeypatch, capsys):
    bars = json.loads(FIXTURE.read_text())
    prices = ("open", "high", "low", "close")
    bars["BRK.A"] = [{**r, **{k: r[k] * 100 for k in prices}} for r in bars["SPY"]]
    bars["BRK.A"][0].update(open=5000, low=5000)  # affordable only before any entry can happen
    bars["FLAT"] = [{**r, **dict.fromkeys(prices, 100)} for r in bars["SPY"]]  # never a signal
    dataset = tmp_path / "input.json"
    dataset.write_text(json.dumps(bars))
    out = tmp_path / "out"
    run_command(monkeypatch, "--dataset", dataset, "--output", out, "--db", tmp_path / "replay.db")
    traded = {t["ticker"] for t in json.loads((out / "trades.json").read_text())}
    assert traded == {"AAA", "QQQ", "SPY"}
    for text in (capsys.readouterr().out, (out / "report.txt").read_text()):
        (line,) = [line for line in text.splitlines() if "BRK.A" in line]
        assert "one share" in line
        assert not any(name in line for name in [*traded, "FLAT"])


def test_manifest_ignores_a_repository_that_does_not_track_this_code(tmp_path, monkeypatch):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.check_call([*git, "init", "-q"], cwd=tmp_path)
    subprocess.check_call([*git, "commit", "-q", "--allow-empty", "-m", "other"], cwd=tmp_path)
    copy = tmp_path / "stock-signal"
    copy.mkdir()
    (copy / "README.md").write_text("theirs\n")
    subprocess.check_call([*git, "add", "."], cwd=tmp_path)
    subprocess.check_call([*git, "commit", "-q", "-m", "their file"], cwd=tmp_path)
    (copy / "backtest.py").write_text("a = 1\n")
    monkeypatch.setattr(backtest, "__file__", str(copy / "backtest.py"))
    assert backtest.manifest_for({}, "fixture")["revision"] == "unknown"
    # Committed there, the same code is identified by that repository.
    subprocess.check_call([*git, "add", "."], cwd=tmp_path)
    subprocess.check_call([*git, "commit", "-q", "-m", "vendored"], cwd=tmp_path)
    head = subprocess.check_output([*git, "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    assert backtest.manifest_for({}, "fixture")["revision"] == head


def test_full_disk_during_the_export_shows_the_result_and_allows_a_retry(
    tmp_path, monkeypatch, capsys
):
    out = tmp_path / "out"
    args = ("--dataset", FIXTURE, "--output", out, "--db", tmp_path / "replay.db")
    write_text = Path.write_text

    def full_disk(path, text, *a, **k):
        if path.name == "report.txt":
            write_text(path, text[:10])
            raise OSError(28, "No space left on device")
        return write_text(path, text, *a, **k)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", full_disk)
        with pytest.raises(SystemExit) as stopped:
            run_command(patch, *args)
    shown = capsys.readouterr()
    assert "Closed trades" in shown.out and "Artifacts:" not in shown.out
    assert "No space left on device" in str(stopped.value.code)
    assert list(out.iterdir()) == []
    run_command(monkeypatch, *args)
    assert {p.name for p in out.iterdir()} == set(backtest.RESULT_FILES)


def test_closed_pipe_does_not_cost_the_saved_result(tmp_path, monkeypatch):
    def closed_pipe(metrics):
        raise BrokenPipeError

    report = backtest.format_report
    # The report file is rendered first; the terminal, as with `| head -1`, is gone after that.
    uses = iter([report, closed_pipe])
    monkeypatch.setattr(backtest, "format_report", lambda metrics: next(uses)(metrics))
    out = tmp_path / "out"
    with pytest.raises(BrokenPipeError):
        run_command(
            monkeypatch, "--dataset", FIXTURE, "--output", out, "--db", tmp_path / "replay.db"
        )
    assert {p.name for p in out.iterdir()} == set(backtest.RESULT_FILES)


@pytest.mark.parametrize("moment", ["run_portfolio", "_result_files"])
def test_output_taken_by_another_replay_meanwhile_is_kept_and_the_result_shown(
    tmp_path, monkeypatch, capsys, moment
):
    out = tmp_path / "out"
    step = getattr(backtest, moment)

    def slower_than_the_other(*args, **kwargs):
        result = step(*args, **kwargs)
        (out / "manifest.json").write_text("theirs")
        return result

    monkeypatch.setattr(backtest, moment, slower_than_the_other)
    with pytest.raises(SystemExit) as stopped:
        run_command(
            monkeypatch, "--dataset", FIXTURE, "--output", out, "--db", tmp_path / "replay.db"
        )
    shown = capsys.readouterr()
    assert "Closed trades" in shown.out
    assert "Refusing to overwrite" in str(stopped.value.code)
    assert [p.name for p in out.iterdir()] == ["manifest.json"]
    assert (out / "manifest.json").read_text() == "theirs"


def test_another_writer_gets_the_journal_between_the_days_of_a_replay(tmp_path, monkeypatch):
    # A second replay, or the live engine with a shared DB_PATH, waits in SQLite's busy
    # handler, which looks at the lock only every 100 ms and gives up after 30 seconds.
    bars = {s: pd.DataFrame(rows) for s, rows in json.loads(FIXTURE.read_text()).items()}
    db = str(tmp_path / "replay.db")

    def write():
        with contextlib.closing(sqlite3.connect(db, timeout=30)) as conn, conn:
            conn.execute("INSERT INTO signals(ticker) VALUES ('OTHER')")

    writer = threading.Thread(target=write)
    process = backtest.LiveTrader.process_batch
    calls, written = [], []

    def with_a_waiting_writer(self, batch):
        process(self, batch)
        calls.append(1)
        if len(calls) == 78:  # the last batch of the first day; its rows are not committed yet
            writer.start()
            time.sleep(0.5)
        if len(calls) == 79:
            with _connect(db) as conn:
                query = "SELECT count(*) FROM signals WHERE ticker='OTHER'"
                written.append(conn.execute(query).fetchone()[0])

    monkeypatch.setattr(backtest.LiveTrader, "process_batch", with_a_waiting_writer)
    backtest.run_portfolio(bars, db)
    writer.join()
    assert written == [1]


def test_replay_without_a_dataset_covers_the_watchlist_and_says_the_bars_are_synthetic(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(backtest.config, "WATCHLIST", ["AAPL", "SPY"])
    monkeypatch.setattr(backtest.config, "BACKTEST_BARS", 60)
    out = tmp_path / "out"
    run_command(monkeypatch, "--output", out, "--db", tmp_path / "replay.db")
    saved = {
        name: json.loads((out / name).read_text())
        for name in ("bars.json", "bars.meta.json", "manifest.json")
    }
    assert {s: len(rows) for s, rows in saved["bars.json"].items()} == {"AAPL": 60, "SPY": 60}
    # Prices nobody ever traded at must not pass for market data, here or when used again.
    for feed in (
        capsys.readouterr().out,
        (out / "report.txt").read_text(),
        saved["bars.meta.json"]["feed"],
        saved["manifest.json"]["feed"],
    ):
        assert "synthetic" in feed


def test_dataset_saved_newest_first_with_repeated_bars_gives_the_same_result(tmp_path, monkeypatch):
    # Some providers answer newest first, and joined downloads repeat the bars where they meet.
    bars = {s: rows[:78] for s, rows in json.loads(FIXTURE.read_text()).items()}
    results = []
    for name, rows_of in (
        ("sorted", lambda rows: rows),
        ("reversed", lambda rows: rows[::-1] + rows[:5]),
    ):
        dataset = tmp_path / f"{name}.json"
        dataset.write_text(json.dumps({s: rows_of(rows) for s, rows in bars.items()}))
        out = tmp_path / name
        run_command(monkeypatch, "--dataset", dataset, "--output", out, "--db", tmp_path / "db")
        manifest = json.loads((out / "manifest.json").read_text())
        metrics = json.loads((out / "metrics.json").read_text())
        results.append((manifest["dataset_sha256"], metrics))
    assert results[0] == results[1]
    assert results[0][1]["n_closed"] > 0


@pytest.mark.parametrize("policy,held_overnight", [("overnight", True), ("flatten", False)])
def test_report_describes_the_session_policy_that_was_replayed(
    tmp_path, monkeypatch, policy, held_overnight
):
    monkeypatch.setattr(backtest.config, "SESSION_POLICY", policy)
    out = tmp_path / "out"
    run_command(monkeypatch, "--dataset", FIXTURE, "--output", out, "--db", tmp_path / "replay.db")
    trades = [t for t in json.loads((out / "trades.json").read_text()) if t["exit_at"]]
    assert any(t["entry_at"][:10] < t["exit_at"][:10] for t in trades) == held_overnight
    (line,) = [
        line
        for line in (out / "report.txt").read_text().splitlines()
        if line.startswith("Session exits")
    ]
    assert ("none" in line) == held_overnight
    assert ("before session end" in line) != held_overnight


def test_simultaneous_exports_cannot_mix_results(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    ready = threading.Barrier(2)
    publish = backtest._publish_result

    def simultaneous_publish(staging, destination):
        ready.wait(timeout=5)
        publish(staging, destination)

    monkeypatch.setattr(backtest, "_publish_result", simultaneous_publish)
    monkeypatch.setattr(
        backtest, "_result_files", lambda tag: dict.fromkeys(backtest.RESULT_FILES, tag)
    )
    with ThreadPoolExecutor(2) as pool:
        writers = [pool.submit(backtest.export_result, tag, tmp_path) for tag in ("one", "two")]
    assert sum(writer.exception() is None for writer in writers) == 1
    assert any(isinstance(writer.exception(), ValueError) for writer in writers)
    assert {file.name for file in tmp_path.iterdir()} == set(backtest.RESULT_FILES)
    assert len({file.read_text() for file in tmp_path.iterdir()}) == 1


def test_publication_conflict_rolls_back_only_own_files(tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    for name in backtest.RESULT_FILES:
        (staging / name).write_text("new")
    saved = tmp_path / "metrics.json"
    saved.write_text("original")
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        backtest._publish_result(staging, tmp_path)
    assert set(tmp_path.iterdir()) == {saved, staging}
    assert saved.read_text() == "original"


@pytest.mark.parametrize("mixed", [False, True])
def test_dataset_requires_an_explicit_offset_on_every_bar(tmp_path, monkeypatch, capsys, mixed):
    dataset = small_dataset(tmp_path / "input.json")
    bars = json.loads(dataset.read_text())
    for row in bars["AAA"][3:4] if mixed else bars["AAA"]:
        row["timestamp"] = row["timestamp"].removesuffix("+00:00")
    dataset.write_text(json.dumps(bars))
    with pytest.raises(SystemExit):
        run_command(
            monkeypatch,
            "--dataset",
            dataset,
            "--output",
            tmp_path / "out",
            "--db",
            tmp_path / "run.db",
        )
    assert "AAA" in (error := capsys.readouterr().err)
    assert "offset" in error
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "run.db").exists()


def test_explicit_replay_offsets_refer_to_the_same_session(tmp_path):
    dataset = small_dataset(tmp_path / "input.json")
    bars = json.loads(dataset.read_text())["AAA"]
    bars[0]["timestamp"] = "2026-06-10T09:30:00-04:00"
    bars[1]["timestamp"] = "2026-06-10T13:35:00Z"
    frame = pd.DataFrame(bars)
    backtest.check_replayable({"AAA": frame})
    assert list(backtest.normalize_bars(frame).timestamp) == list(
        pd.date_range("2026-06-10T13:30Z", periods=8, freq="5min")
    )
