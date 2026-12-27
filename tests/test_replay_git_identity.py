import subprocess

from backtest import manifest_for


def test_manifest_ignores_personal_git_settings_and_foreign_git_dir(monkeypatch, tmp_path):
    import backtest

    git = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com"]
    subprocess.check_call([*git, "init", "-q"], cwd=tmp_path)
    code = tmp_path / "backtest.py"
    code.write_text("a = 1\n")
    subprocess.check_call([*git, "add", "backtest.py"], cwd=tmp_path)
    subprocess.check_call([*git, "commit", "-qm", "initial"], cwd=tmp_path)
    monkeypatch.setattr(backtest, "__file__", str(code))
    code.write_text("a = 2\n")
    baseline = manifest_for({}, "fixture")
    assert baseline["revision"] != "unknown"
    personal_settings = tmp_path / "personal"
    personal_settings.write_text("[diff]\n  noprefix = true\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(personal_settings))
    assert manifest_for({}, "fixture")["working_diff_sha256"] == baseline["working_diff_sha256"]
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "foreign"))
    assert manifest_for({}, "fixture")["revision"] == baseline["revision"]


def test_unreadable_git_diff_is_not_a_clean_tree(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    manifest = manifest_for({}, "fixture")
    assert manifest["revision"] == "unknown"
    assert manifest["working_diff_sha256"] is None
