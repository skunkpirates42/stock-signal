#!/usr/bin/env python3
"""Run the coordinator against a scratch repository and a fake claude command."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAKE = """#!/usr/bin/env python3
import json, os, sys
home = os.environ["FAKE_HOME"]
with open(home + "/calls", "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if "-p" in sys.argv:
    answer = open(home + "/answer").read()
    print(answer)
    sys.exit(0 if answer == "ok" else 1)
if os.path.exists(home + "/no-session"):
    sys.exit("Please sign in")
assert sys.stdout.isatty()
number = sum(1 for _ in open(home + "/calls"))
print(f"\\x1b[1mView: https://claude.ai/code/session_fake{number:04d}?m=0\\x1b[0m")
"""


class Hunt(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hunt-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.clock = time.time()
        self.env = {
            **os.environ, "FAKE_HOME": str(self.tmp), "PATH": f"{self.tmp}/bin:{os.environ['PATH']}",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_COUNT": "0",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }  # fmt: skip
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin/claude").write_text(FAKE)
        (self.tmp / "bin/claude").chmod(0o755)
        (self.tmp / "answer").write_text("ok")
        self.root = self.tmp / "work"
        self.sh("git", "init", "-q", "--bare", "origin.git", cwd=self.tmp)
        self.sh("git", "init", "-q", "-b", "bug-hunt", "work", cwd=self.tmp)
        self.sh("git", "remote", "add", "origin", str(self.tmp / "origin.git"))
        for folder in ("hunt/cards", "hunt/ledger", "a", "b", "c"):
            (self.root / folder).mkdir(parents=True)
        for name in ("hunt.py", "statusline.py", "refuse.py"):
            shutil.copy(HERE / name, self.root / "hunt" / name)
        for name in "abc":
            (self.root / name / "x.py").write_text("ok = 1\n")
        self.areas = {
            "source_extensions": [".py"],
            "areas": [{"id": n, "title": n, "files": [f"{n}/**"], "docs": []} for n in "abc"],
            "flows": [{"id": "flow-ab", "title": "f", "areas": ["a", "b"], "docs": []}],
        }
        self.write("hunt/areas.json", json.dumps(self.areas))
        self.cfg = {
            "hunt_branch": "bug-hunt", "stop_at": "2100-01-01T00:00:00Z", "finish_minutes": 90,
            "hunting_model": "opus", "five_hour_target": 90, "weekly_target": 90,
            "max_sessions": 4, "start_sessions": 2, "no_five_hour_limit": False,
            "no_weekly_limit": False, "setup_command": "true", "base_commit": "HEAD",
            "test_command": "sh -c '! grep -rn broken a b c'",
        }  # fmt: skip
        self.write("hunt/config.json", json.dumps(self.cfg))
        self.write(".gitignore", ".hunt/\n__pycache__/\n")
        self.python(
            "import hunt; a = hunt.Areas(); [hunt.write_card(a, k, r) for k in a.all for r in (1, 2)]"
        )
        self.push_root()
        self.usage(10, 10)
        self.set_state(trial="passed")

    # helpers

    def sh(self, *args, cwd=None, code=0):
        done = subprocess.run(
            args, cwd=cwd or self.root, env=self.env, capture_output=True, text=True
        )
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout.strip()

    def python(self, code):
        return self.sh(
            sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, 'hunt'); {code}"
        )

    def write(self, path, text):
        (self.root / path).write_text(text)

    def push_root(self):
        self.sh("git", "add", "-A")
        self.sh("git", "commit", "-q", "-m", "setup")
        self.sh("git", "push", "-q", "origin", "HEAD:refs/heads/bug-hunt")

    def usage(self, five, week, resets=4 * 3600, age=0):
        (self.root / ".hunt").mkdir(exist_ok=True)
        self.write(".hunt/usage.json", json.dumps({
            "at": self.clock - age * 60,
            "five_hour": {"used_percentage": five, "resets_at": self.clock + resets},
            "seven_day": {"used_percentage": week, "resets_at": self.clock + 5 * 86400},
        }))  # fmt: skip

    def state(self):
        path = self.root / ".hunt/state.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def set_state(self, **changes):
        self.write(".hunt/state.json", json.dumps({**self.state(), **changes}))

    def status(self, card):
        return self.state()["cards"].get(card, {}).get("status")

    def tick(self, minutes=0):
        self.clock += minutes * 60
        self.env["HUNT_NOW"] = str(self.clock)
        return self.sh(sys.executable, "-B", "hunt/hunt.py", "tick")

    def calls(self, kind="--model"):
        path = self.tmp / "calls"
        calls = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
        return [c for c in calls if kind in c]

    def session(self, card, path=None, text="ok = 2\n", status="Hunt-Status: done", ledger=None):
        """Act as a cloud session: push one commit to the branch of a card."""
        clone = self.tmp / f"clone{time.time_ns()}"
        branch = f"hunt/{card}"
        self.sh("git", "clone", "-q", "-b", "bug-hunt", str(self.tmp / "origin.git"), str(clone))
        if self.sh("git", "ls-remote", "origin", f"refs/heads/{branch}", cwd=clone):
            self.sh("git", "checkout", "-q", branch, cwd=clone)
        if path:
            (clone / path).write_text(text)
        if ledger:
            (clone / "hunt/ledger").mkdir(exist_ok=True)
            (clone / f"hunt/ledger/{card.rsplit('-r', 1)[0]}.md").write_text(ledger)
        self.sh("git", "add", "-A", cwd=clone)
        self.sh("git", "commit", "-q", "--allow-empty", "-m", f"work\n\n{status}", cwd=clone)
        self.sh("git", "push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=clone)

    # tests

    def test_a_file_without_exactly_one_owner_fails_the_check(self):
        self.assertIn("ok", self.sh(sys.executable, "-B", "hunt/hunt.py", "check"))
        self.write("stray.py", "")
        self.areas["areas"][1]["files"].append("a/**")
        self.write("hunt/areas.json", json.dumps(self.areas))
        out = self.sh(sys.executable, "-B", "hunt/hunt.py", "check", code=1)
        self.assertIn("stray.py: no owner", out)
        self.assertIn("a/x.py: owners a, b", out)

    def test_nothing_starts_before_the_trial_or_without_fresh_usage(self):
        self.set_state(trial=None)
        self.assertIn("TRIAL", self.tick())
        self.set_state(trial="passed")
        self.usage(10, 10, age=46)
        self.assertIn("USAGE", self.tick())
        self.usage(90, 10)
        self.tick()
        self.usage(10, 91)
        self.tick()
        self.assertEqual(self.calls(), [])

    def test_two_sessions_start_first_and_rounds_keep_their_order(self):
        self.assertEqual(self.tick(), "")
        self.assertEqual([c[3][:28] for c in self.calls()],
                         ["Do the card hunt/cards/a-r1.", "Do the card hunt/cards/b-r1."])  # fmt: skip
        self.assertEqual(self.tick(), "")
        self.assertEqual(len(self.calls()), 2)
        self.session("a-r1", "a/x.py")
        self.session("b-r1", "b/x.py")
        self.tick(5)  # the merge frees both slots: c, then the flow that needs a and b
        self.assertEqual((self.status("a-r1"), self.status("b-r1")), ("merged", "merged"))
        self.assertEqual((self.status("c-r1"), self.status("flow-ab-r1")), ("running", "running"))
        self.assertIn("ok = 2", (self.root / "a/x.py").read_text())
        self.session("c-r1")
        self.tick(5)  # a-r2 and b-r2 wait for the flow; c-r2 does not
        self.assertEqual([self.status(f"{n}-r2") for n in "abc"], [None, None, "running"])

    def test_learned_cost_limits_the_number_of_sessions(self):
        self.tick()
        self.usage(30, 12, resets=4 * 3600)
        self.clock += 40 * 60
        self.usage(50, 14, resets=4 * 3600 - 2400)
        for card in ("a-r1", "b-r1"):
            self.session(card, status="wip")
        self.tick()
        learned = self.state()["learn"]["five_hour"]
        self.assertAlmostEqual(learned["minutes"], 80, delta=1)
        # 40% in 80 session minutes is 37.5% for 75 minutes; 40% is left, so only one fits.
        out = self.sh(sys.executable, "-B", "hunt/hunt.py", "status")
        self.assertIn("allowed    1 session(s) (five_hour usage)", out)
        self.assertEqual(len(self.calls()), 2)

    def test_a_silent_session_is_reminded_then_restarted_only_if_it_ended(self):
        self.tick()
        self.usage(10, 10, age=-60)
        self.tick(26)
        self.assertEqual(len(self.calls("-p")), 2)
        self.tick(5)
        self.assertEqual(len(self.calls("-p")), 2)
        out = self.tick(16)  # it answers, so it may still be alive
        self.assertIn("ASIDE a-r1", out)
        self.assertEqual(self.status("a-r1"), "aside")
        self.session("a-r1", status="wip")
        self.tick(1)
        self.assertEqual(self.status("a-r1"), "running")
        (self.tmp / "answer").write_text("Session not found: x")
        self.usage(10, 10, age=-60)
        self.tick(26)
        self.tick(20)
        card = self.state()["cards"]["a-r1"]
        self.assertEqual((card["status"], card["retries"]), ("running", 1))
        self.assertIn("This is a restart", self.calls()[-1][3])

    def test_a_session_gives_up_after_three_retries(self):
        self.tick()
        for _ in range(4):
            self.usage(10, 10)
            self.session("a-r1", status="Hunt-Status: failed\nReason: no disk")
            out = self.tick(1)
        self.assertIn("GAVE UP a-r1: no disk", out)
        self.assertEqual(self.status("a-r1"), "gave_up")

    def test_a_usage_cutoff_resumes_the_same_session_without_a_retry(self):
        self.tick()
        self.clock += 60
        self.usage(99, 40, resets=40 * 60, age=-30)
        self.tick()
        self.tick(26)
        self.assertEqual(self.status("a-r1"), "cutoff")
        self.assertEqual((len(self.calls()), len(self.calls("-p"))), (2, 0))
        self.clock += 20 * 60
        self.usage(1, 40)
        self.tick()
        card = self.state()["cards"]["a-r1"]
        self.assertEqual((card["status"], card.get("retries", 0)), ("running", 0))
        self.assertIn("Usage has reset", self.calls("-p")[0][1])
        self.assertEqual(len(self.calls()), 2)

    def test_a_red_merge_is_never_pushed_and_gets_two_repairs(self):
        self.tick()
        before = self.sh("git", "ls-remote", "origin", "refs/heads/bug-hunt")
        for number in range(3):
            self.usage(10, 10)
            self.session("a-r1", "a/x.py", f"broken = {number}\n")
            out = self.tick(1)
        self.assertIn("GAVE UP a-r1: still red", out)
        self.assertEqual(self.state()["cards"]["a-r1"]["repairs"], 3)
        self.assertIn("broken = 1", self.calls()[-1][3] + self.calls()[-2][3])
        self.assertEqual(self.sh("git", "ls-remote", "origin", "refs/heads/bug-hunt"), before)

    def test_a_branch_outside_its_card_is_not_merged(self):
        self.tick()
        self.session("a-r1", "b/x.py")
        self.tick(1)
        self.assertIn("b/x.py is outside this card", self.calls()[-1][3])
        self.session("b-r1", "b/x.py", "@pytest.mark.skip\n")
        self.tick(1)
        self.assertIn("a test may be skipped", self.calls()[-1][3])

    def test_open_work_creates_a_round_and_quiet_areas_finish(self):
        quiet = "- r{} 2026-12-27: fixed 0, parked 0, handed over 0, dropped 1. none\n"
        names = [f"{n}-r{r}" for n in ("a", "b", "c", "flow-ab") for r in (1, 2)]
        self.set_state(cards={n: {"status": "merged", "area": n[:-3], "branch": n} for n in names})
        for name in "bc":
            self.write(f"hunt/ledger/{name}.md", "## Rounds\n" + quiet.format(1) + quiet.format(2))
        self.write("hunt/ledger/flow-ab.md", "## For other areas\n- H1 -> b: x, 1, 2\n"
                   "- H2 -> c: y, 1, 2\n## Rounds\n" + quiet.format(1) + quiet.format(2))  # fmt: skip
        with open(self.root / "hunt/ledger/c.md", "a") as ledger:
            ledger.write("## Rejected\n- flow-ab/H2 not a bug\n")
        self.push_root()
        self.tick()
        written = sorted(p.stem for p in (self.root / "hunt/cards").glob("*-r3.md"))
        self.assertEqual(written, ["a-r3", "b-r3"])
        self.assertIn("b-r3", self.sh("git", "ls-tree", "-r", "--name-only", "origin/bug-hunt"))

    def test_questions_come_once_a_day(self):
        self.write("hunt/ledger/a.md", "## Decisions for the owner\n- D1 keep x? yes\n")
        self.push_root()
        self.assertIn("a/D1 keep x?", self.tick())
        self.write("hunt/ledger/b.md", "## Decisions for the owner\n- D1 keep y? no\n")
        self.push_root()
        self.assertNotIn("QUESTIONS", self.tick(60))
        out = self.tick(24 * 60)
        self.assertIn("b/D1", out)
        self.assertNotIn("a/D1", out)

    def test_the_stop_time_blocks_starts_but_still_merges(self):
        self.tick()
        self.session("a-r1", "a/x.py")
        self.cfg["stop_at"] = "2020-01-01T00:00:00Z"
        self.write("hunt/config.json", json.dumps(self.cfg))
        self.push_root()
        out = self.tick(1)
        self.assertIn("STOP", out)
        self.assertEqual(self.status("a-r1"), "merged")
        self.assertEqual(len(self.calls()), 2)

    def test_a_failed_start_is_reported_and_tried_again(self):
        (self.tmp / "no-session").touch()
        self.assertIn("Please sign in", self.tick())
        self.assertEqual(self.state()["cards"], {})
        (self.tmp / "no-session").unlink()
        self.tick()
        self.assertEqual(self.status("a-r1"), "running")

    def test_a_second_tick_does_nothing_while_one_runs(self):
        holder = subprocess.Popen(
            [sys.executable, "-c", "import fcntl, sys; f = open('.hunt/lock', 'w'); "
             "fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); sys.stdin.read()"],
            cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )  # fmt: skip
        holder.stdout.readline()
        self.tick()
        self.assertEqual(self.calls(), [])
        holder.communicate()

    def test_the_status_line_saves_limits_and_keeps_the_old_line(self):
        (self.tmp / ".claude").mkdir()
        (self.tmp / ".claude/settings.json").write_text(
            json.dumps({"statusLine": {"type": "command", "command": "echo mine"}})
        )
        env = {**self.env, "HOME": str(self.tmp)}
        saved = (self.root / ".hunt/usage.json").read_text()
        for limits in ({}, {"seven_day": {"used_percentage": 41.2, "resets_at": 5}}):
            done = subprocess.run([sys.executable, "hunt/statusline.py"], cwd=self.root, env=env,
                                  input=json.dumps({"rate_limits": limits}), text=True,
                                  capture_output=True, check=True)  # fmt: skip
            self.assertEqual(done.stdout.strip(), "mine")
            now = (self.root / ".hunt/usage.json").read_text()
            self.assertEqual(now == saved, not limits)

    def test_the_hook_refuses_in_the_cloud_and_is_silent_elsewhere(self):
        for value, expected in (("true", "deny"), ("", None)):
            done = subprocess.run([sys.executable, "hunt/refuse.py"], cwd=self.root, input="{}",
                                  env={**self.env, "CLAUDE_CODE_REMOTE": value}, text=True,
                                  capture_output=True, check=True)  # fmt: skip
            seen = done.stdout and json.loads(done.stdout)["hookSpecificOutput"]["decision"]
            self.assertEqual(seen["behavior"] if seen else None, expected)


if __name__ == "__main__":
    unittest.main()
