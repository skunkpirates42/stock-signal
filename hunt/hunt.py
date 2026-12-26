#!/usr/bin/env python3
"""Coordinator for the bug hunt. Standard library only. Run it from the hunt worktree.

Commands: check, status, usage, tick, install, trial, trial-passed, reopen, drop, report
"""

import contextlib
import datetime as dt
import fcntl
import json
import os
import pty
import re
import select
import shlex
import statistics
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HUNT = ROOT / "hunt"
LOCAL = ROOT / ".hunt"
STATE = LOCAL / "state.json"
USAGE = LOCAL / "usage.json"
MERGE = LOCAL / "merge"

AREA_LENSES = [
    "flows: follow each user flow through the area, including every error path",
    "siblings: take each bug fixed so far, name the wrong assumption behind it, and look "
    "for the same assumption elsewhere",
    "real input: run the real code on 20 varied, realistic inputs",
    "failures: cancel, retry, two actions at once, a locked file, a full disk, a restart halfway",
    "untested: branches that real users reach and no test covers",
    "fresh eyes: pick the three places where a mistake would hurt most and try hard to break "
    "them, without trusting earlier conclusions",
]
FLOW_LENSES = [
    "whole flow: walk it end to end and compare what one side sends with what the other reads",
    "less common choices: the options, filters and settings few people use",
    "interruptions: stop, restart, time out or repeat a step halfway",
    "fresh eyes: try hard to break the flow without trusting earlier conclusions",
]
SECTIONS = [
    "Remaining gaps",
    "Worth knowing",
    "For other areas",
    "Decisions for the owner",
    "Settled",
    "Parked",
    "Rejected",
    "Rounds",
]
ITEM = {
    "Remaining gaps": re.compile(r"- (G\d+) \S"),
    "For other areas": re.compile(r"- (H\d+) -> ([a-z-]+): \S"),
    "Decisions for the owner": re.compile(r"- (D\d+) \S"),
    "Rounds": re.compile(
        r"- r(\d+) [\d-]+: fixed (\d+), parked (\d+), handed over (\d+), dropped (\d+)\."
    ),
}
REMIND, SILENT, STALE = 25, 45, 45  # minutes
MAX_RETRIES, MAX_REPAIRS, MERGE_BUDGET = 3, 2, 180
SKIPPED_TEST = re.compile(
    r"pytest\.mark\.(skip|xfail)|pytest\.(skip|xfail)\(|\.(skip|skipIf|todo|fails)\b|\bx(it|describe)\("
)


def now():
    return float(os.environ.get("HUNT_NOW") or time.time())


def when(stamp):
    return dt.datetime.fromtimestamp(stamp).strftime("%a %d %b %H:%M") if stamp else "unknown"


def load(path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return default


def save(path, value):
    path.parent.mkdir(exist_ok=True)
    part = path.with_suffix(f".{os.getpid()}.part")
    part.write_text(json.dumps(value, indent=1))
    part.replace(path)


def config():
    cfg = json.loads((HUNT / "config.json").read_text())
    cfg["stop"] = dt.datetime.fromisoformat(cfg["stop_at"].replace("Z", "+00:00")).timestamp()
    return cfg


def git(*args, cwd=ROOT, ok=False):
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode and not ok:
        raise RuntimeError(f"git {' '.join(args)}: {done.stderr.strip()[-600:]}")
    return done.stdout.strip() if not done.returncode else None


# ---- areas, cards and ledgers ----


def matcher(pattern):
    """'**' crosses folders, '*' does not, everything else is literal (also [brackets])."""
    parts = re.split(r"(\*\*|\*)", pattern)
    return re.compile(
        "".join({"**": ".*", "*": "[^/]*"}.get(p, re.escape(p)) for p in parts) + r"\Z"
    )


class Areas:
    def __init__(self):
        data = json.loads((HUNT / "areas.json").read_text())
        self.extensions = tuple(data["source_extensions"])
        self.areas = {a["id"]: a for a in data["areas"]}
        self.flows = {f["id"]: f for f in data["flows"]}
        self.all = {**self.areas, **self.flows}
        self.rules = {
            key: (
                [matcher(p) for p in a["files"]],
                [matcher(p) for p in a.get("except", [])],
            )
            for key, a in self.areas.items()
        }
        self.new_tests = {
            key: [
                matcher(f"tests/test_hunt_{key.replace('-', '_')}__*.py"),
                matcher(f"web/src/**.hunt-{key}.test.ts"),
                matcher(f"web/src/**.hunt-{key}.test.tsx"),
            ]
            for key in self.all
        }

    def owners(self, path):
        # A new test file named after an area or flow belongs to it, whatever its folder.
        named = [k for k, rules in self.new_tests.items() if any(r.match(path) for r in rules)]
        if named:
            return named
        return [
            k
            for k, (yes, no) in self.rules.items()
            if any(r.match(path) for r in yes) and not any(r.match(path) for r in no)
        ]


def read_card(path):
    fields = dict(re.findall(r"^([A-Z][a-z]+): (.+)$", path.read_text(), re.M))
    missing = [k for k in ("Area", "Round", "Kind", "Branch", "Lens") if k not in fields]
    if missing:
        raise ValueError(f"{path.name}: missing {', '.join(missing)}")
    return {
        "name": path.stem,
        "area": fields["Area"],
        "round": int(fields["Round"]),
        "kind": fields["Kind"],
        "branch": fields["Branch"],
    }


def read_cards():
    return {p.stem: read_card(p) for p in sorted((HUNT / "cards").glob("*.md"))}


def read_ledger(key):
    """Return the items of each section. Raise ValueError on a line that does not parse."""
    path = HUNT / "ledger" / f"{key}.md"
    found, section = {s: [] for s in SECTIONS}, None
    for line in path.read_text().splitlines() if path.exists() else []:
        if line.startswith("## "):
            section = line[3:].strip()
            if section not in found:
                raise ValueError(f"{path.name}: unknown section '{section}'")
        elif section and line.startswith("- "):
            if section in ITEM and not ITEM[section].match(line):
                raise ValueError(f"{path.name}: cannot read '{line[:80]}' under {section}")
            found[section].append(line)
    return found


def ledger_text(key):
    path = HUNT / "ledger" / f"{key}.md"
    return path.read_text() if path.exists() else ""


def write_card(areas, key, number):
    entry = areas.all[key]
    flow = key in areas.flows
    lenses = FLOW_LENSES if flow else AREA_LENSES
    lines = [
        f"# {key}, round {number}",
        "",
        f"Area: {key}",
        f"Title: {entry['title']}",
        f"Round: {number}",
        f"Kind: {'flow' if flow else 'area'}",
        f"Branch: hunt/{key}-r{number}",
        f"Ledger: hunt/ledger/{key}.md",
        f"Docs: {', '.join(entry['docs'])}",
        f"Lens: {lenses[(number - 1) % len(lenses)]}",
    ]
    if flow:
        lines.append(f"Reserved: {', '.join(entry['areas'])}")
    lines += ["", "Files: see this id in hunt/areas.json. Rules: hunt/README.md.", ""]
    (HUNT / "cards" / f"{key}-r{number}.md").write_text("\n".join(lines))


def problems(root=ROOT):
    out, areas = [], Areas()
    listed = git("ls-files", "--cached", "--others", "--exclude-standard", cwd=root).splitlines()
    for path in listed:
        if path.startswith("hunt/") or not path.endswith(areas.extensions):
            continue
        owners = areas.owners(path)
        if len(owners) != 1:
            out.append(f"{path}: {'no owner' if not owners else 'owners ' + ', '.join(owners)}")
    for flow in areas.flows.values():
        out += [f"{flow['id']}: unknown area {a}" for a in flow["areas"] if a not in areas.areas]
    for entry in areas.all.values():
        out += [f"{entry['id']}: no document {d}" for d in entry["docs"] if not (root / d).exists()]
    for path in sorted((HUNT / "cards").glob("*.md")):
        try:
            card = read_card(path)
            if card["kind"] != "trial" and card["area"] not in areas.all:
                out.append(f"{path.name}: unknown area {card['area']}")
        except ValueError as error:
            out.append(str(error))
    for key in areas.all:
        try:
            for line in read_ledger(key)["For other areas"]:
                target = ITEM["For other areas"].match(line)[2]
                if target not in areas.all:
                    out.append(f"{key}.md: handed over to unknown area {target}")
        except ValueError as error:
            out.append(str(error))
    return out


def open_work(areas, key):
    """Gaps of this area, plus what others handed to it and its ledger does not mention."""
    mine = ledger_text(key)
    work = [line[2:] for line in read_ledger(key)["Remaining gaps"]]
    for other in areas.all:
        for line in read_ledger(other)["For other areas"]:
            number, target = ITEM["For other areas"].match(line).groups()
            if target == key and not re.search(rf"\b{re.escape(other)}/{number}\b", mine):
                work.append(f"{other}/{number}")
    return work


def finished(areas, key):
    rounds = [ITEM["Rounds"].match(line) for line in read_ledger(key)["Rounds"]]
    quiet = [m[2] == "0" and m[4] == "0" for m in rounds[-2:]]
    return len(quiet) == 2 and all(quiet) and not open_work(areas, key)


# ---- usage ----


def reading():
    """The newest usage reading. A window that has reset since then counts as empty."""
    data = load(USAGE, None)
    if not data:
        return None
    data["age"] = (now() - data["at"]) / 60
    for key in ("five_hour", "seven_day"):
        window = data.get(key)
        if window and window.get("resets_at") and window["resets_at"] <= now():
            data[key] = {"used_percentage": 0, "resets_at": None}
    return data


def learn(state, use, running):
    """Attribute the growth of both windows to the session minutes since the last reading."""
    book = state.setdefault("learn", {"minutes": 0, "last": None, "at": now()})
    book["minutes"] += running * max(0, now() - book["at"]) / 60
    book["at"] = now()
    if not use or (book["last"] and use["at"] <= book["last"]["at"]):
        return
    last = book["last"]
    for key in ("five_hour", "seven_day"):
        new, old = use.get(key), (last or {}).get(key)
        same = new and old and new.get("resets_at") and old.get("resets_at")
        if same and abs(new["resets_at"] - old["resets_at"]) < 300 and book["minutes"]:
            total = book.setdefault(key, {"percent": 0, "minutes": 0, "readings": 1})
            total["percent"] += max(0, new["used_percentage"] - old["used_percentage"])
            total["minutes"] += book["minutes"]
            total["readings"] += 1
    book["last"], book["minutes"] = {k: v for k, v in use.items() if k != "age"}, 0


def session_cost(state, key):
    """Percent of one window that one session costs, or None while unknown."""
    total = state.get("learn", {}).get(key)
    if not total or total["minutes"] < 30 or total["readings"] < 2:
        return None
    lengths = state.get("lengths", [])
    typical = statistics.median(lengths) if len(lengths) >= 3 else 75
    return max(0.1, total["percent"] / total["minutes"] * typical)


def exhausted(use):
    return any(
        ((use or {}).get(k) or {}).get("used_percentage", 0) >= 99
        for k in ("five_hour", "seven_day")
    )


def allowance(cfg, state, use):
    """How many sessions may run at once, and why."""
    if not use or use["age"] > STALE:
        return 0, "no usage reading younger than 45 minutes"
    if exhausted(use):
        return 0, "usage is at 99% or more"
    limit, why = min(cfg["max_sessions"], state.get("cap") or cfg["max_sessions"]), "maximum"
    for key, target, ignore in (
        ("five_hour", cfg["five_hour_target"], cfg["no_five_hour_limit"]),
        ("seven_day", cfg["weekly_target"], cfg["no_weekly_limit"]),
    ):
        if ignore:
            continue
        window = use.get(key)
        if not window or window.get("used_percentage") is None:
            return 0, f"the {key} reading is missing"
        left, cost = target - window["used_percentage"], session_cost(state, key)
        if left <= 0:
            return 0, f"{key} target reached"
        if cost is None:
            fits, reason = cfg["start_sessions"], "cost per session not known yet"
        else:
            if key == "five_hour" and window.get("resets_at"):
                cost *= min(1, max(0.2, (window["resets_at"] - now()) / 3600))
            fits, reason = int(left / cost), f"{key} usage"
        if fits < limit:
            limit, why = fits, reason
    return limit, why


# ---- cloud sessions ----


def brief(card, again=None):
    text = (
        f"Do the card hunt/cards/{card['name']}.md. Follow hunt/README.md exactly. "
        f"Push to the branch {card['branch']} and to no other branch. Push an empty commit to it "
        "in the first minutes. Never open a pull request. Never wait for an answer: nobody "
        "reads this session."
    )
    if again:
        text += (
            " This is a restart. Continue from the existing branch "
            f"{card['branch']}: check it out, merge the newest origin/bug-hunt into it, never "
            "rebase it, read the wip: notes first, and do not repeat finished checks. "
            f"Why it restarts: {again}"
        )
    return text


def start_session(cfg, text):
    """Start a cloud session in a pseudo-terminal. Return (session id, link, output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT)
        os.environ["TERM"] = "xterm-256color"
        try:
            os.execvp("claude", ["claude", "--model", cfg["hunting_model"], "--cloud", text])
        except OSError as error:
            print(error)
            os._exit(127)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 1000, 0, 0))
    raw, deadline, session = b"", time.time() + 180, None
    while time.time() < deadline:
        if select.select([fd], [], [], 1)[0]:
            try:
                piece = os.read(fd, 65536)
            except OSError:
                piece = b""
            if not piece:
                break
            raw += piece
        if not session:
            plain = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", raw.decode(errors="replace"))
            match = re.search(r"\b(?:session|cse)_[A-Za-z0-9]{6,}(?=[^A-Za-z0-9])", plain)
            if match:
                session = match[0]
                deadline = min(deadline, time.time() + 10)  # let the client finish its output
    os.close(fd)  # hangs up our own child if it is still open
    for _ in range(50):
        if os.waitpid(pid, os.WNOHANG)[0]:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 15)
        os.waitpid(pid, 0)
    plain = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", raw.decode(errors="replace"))
    link = f"https://claude.ai/code/{session}" if session else None
    return session, link, plain[-1500:]


def message_session(session, text):
    """Return 'sent', 'ended' (confirmed) or 'unknown'."""
    try:
        done = subprocess.run(
            ["claude", "-p", text, "--cloud", session],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if done.returncode == 0:
        return "sent"
    said = (done.stdout + done.stderr).lower()
    return "ended" if "session not found" in said or "is archived" in said else "unknown"


# ---- the tick ----


class Tick:
    def __init__(self):
        self.cfg, self.state = config(), load(STATE, {})
        self.state.setdefault("cards", {})
        self.state.setdefault("events", {})
        self.areas, self.cards = Areas(), read_cards()
        self.use, self.began, self.output = reading(), time.time(), []

    def save(self):
        save(STATE, self.state)

    def event(self, key, text, repeat_hours=None):
        last = self.state["events"].get(key)
        if last is None or (repeat_hours and now() - last >= repeat_hours * 3600):
            self.state["events"][key] = now()
            self.output.append(text)

    def of(self, *statuses):
        return [(n, c) for n, c in self.state["cards"].items() if c["status"] in statuses]

    def stopped(self):
        return now() >= self.cfg["stop"]

    # -- git --

    def fetch(self):
        hunt = self.cfg["hunt_branch"]
        git(
            "fetch",
            "-q",
            "origin",
            f"refs/heads/{hunt}:refs/remotes/origin/{hunt}",
            "+refs/heads/hunt/*:refs/remotes/origin/hunt/*",
        )

    def sync(self):
        """Commit the coordinator's own notes and bring this worktree level with origin."""
        hunt = self.cfg["hunt_branch"]
        if git("branch", "--show-current") != hunt:
            raise RuntimeError(f"this worktree is not on {hunt}")
        git("merge", "-q", "--ff-only", f"origin/{hunt}")
        own = [p for p in ("hunt/cards", "hunt/ledger", "hunt/DAILY.md") if (ROOT / p).exists()]
        git("add", "--", *own)
        if git("diff", "--cached", "--quiet", ok=True) is None:
            git("commit", "-q", "-m", "hunt: update cards and notes", "--", *own)
        if git("rev-parse", "HEAD") != git("rev-parse", f"origin/{hunt}"):
            git("push", "-q", "origin", f"HEAD:refs/heads/{hunt}")
            self.fetch()

    # -- watching --

    def observe(self):
        if exhausted(self.use):
            self.state["cutoff"] = now()
        for name, card in self.of("launching"):
            card["status"] = "aside"
            self.event(
                f"launch-{name}",
                f"ASIDE {name}: the last tick was cut off while starting "
                "it. Check claude.ai/code for a session, then `reopen` or `drop` it.",
            )
        for name, card in self.of("running", "aside", "cutoff"):
            tip = git("rev-parse", "-q", "--verify", f"origin/{card['branch']}", ok=True)
            if tip and tip != card.get("tip"):
                card.update(tip=tip, changed=now(), reminded=False, pushed=True)
                if card["status"] in ("aside", "cutoff") and tip != card.get("handled"):
                    card["status"] = "running"
            if tip and tip != card.get("handled"):
                body = git("log", "-1", "--format=%B", tip)
                verdict = re.search(r"^Hunt-Status: (done|failed)\s*$", body, re.M)
                if verdict:
                    card["handled"] = tip
                    if verdict[1] == "done":
                        card.update(status="waiting", done=now())
                        self.state.setdefault("lengths", []).append((now() - card["started"]) / 60)
                    else:
                        reason = re.search(r"^Reason: (.+)$", body, re.M)
                        self.retry(name, card, reason[1] if reason else "it reported failure")
                    continue
            if card["status"] == "running":
                self.silence(name, card)

    def silence(self, name, card):
        quiet = (now() - card["changed"]) / 60
        if quiet >= REMIND and self.state.get("cutoff", 0) > card["changed"]:
            card["status"] = "cutoff"
        elif quiet >= SILENT:
            answer = (
                "ended"
                if card.get("ended")
                else message_session(
                    card["session"],
                    "Status check: push your state now as a wip: commit, then go on.",
                )
            )
            if answer == "ended":
                self.retry(name, card, "the session ended without finishing")
            else:
                card["status"] = "aside"
                self.event(
                    f"aside-{name}-{card['session']}",
                    f"ASIDE {name}: silent for {quiet:.0f} minutes and not confirmed "
                    f"stopped. Look at {card['link']}, then `reopen` or `drop` it.",
                )
        elif quiet >= REMIND and not card.get("reminded"):
            card["reminded"] = True
            answer = message_session(
                card["session"],
                f"Reminder: push a wip: commit to {card['branch']} now, then go on. Finish with "
                "Hunt-Status: done or failed as hunt/README.md says. Never wait for an answer.",
            )
            card["ended"] = answer == "ended"

    def retry(self, name, card, why):
        card["retries"] = card.get("retries", 0) + 1
        card["ended"] = False
        if card["retries"] > MAX_RETRIES:
            card["status"] = "gave_up"
            self.event(f"gave-up-{name}-{now()}", f"GAVE UP {name}: {why}. {card.get('link')}")
        else:
            card.update(status="restart", why=why)

    def session_cap(self):
        """Sessions that never pushed next to sessions that did suggest a cap on parallel work."""
        old = [
            c
            for _, c in self.of("running", "aside")
            if c.get("session") and now() - c["started"] > SILENT * 60
        ]
        mute = [c for c in old if not c.get("pushed")]
        started = len(self.of("running")) - len([c for c in mute if c["status"] == "running"])
        if mute and started >= 1 and started < (self.state.get("cap") or self.cfg["max_sessions"]):
            self.state["cap"] = started
            self.event(
                f"cap-{started}",
                f"CAP {len(mute)} session(s) never pushed. The maximum is now {started}.",
            )

    # -- merging --

    def violations(self, card):
        base, tip = f"origin/{self.cfg['hunt_branch']}", f"origin/{card['branch']}"
        key = card["area"]
        allowed = {key, *(self.areas.flows.get(key, {}).get("areas", []))}
        out = []
        for line in git("diff", "--no-renames", "--name-status", f"{base}...{tip}").splitlines():
            kind, path = line.split("\t", 1)
            if path == f"hunt/ledger/{key}.md":
                continue
            owners = self.areas.owners(path)
            if len(owners) != 1 or owners[0] not in allowed:
                out.append(f"{path} is outside this card")
            is_test = path.startswith("tests/") or ".test." in path or "/e2e/" in path
            if is_test and kind == "D":
                out.append(f"{path}: a test file was deleted")
        diff = git("diff", "--no-renames", "-U0", f"{base}...{tip}", "--", ".", ":!hunt")
        for line in diff.splitlines():
            if line.startswith("+") and SKIPPED_TEST.search(line):
                out.append(f"a test may be skipped: {line[1:].strip()[:100]}")
        dropped = len(re.findall(r"^-(?!--).*paper=True", diff, re.M))
        if dropped > len(re.findall(r"^\+(?!\+\+).*paper=True", diff, re.M)):
            out.append("paper=True was removed")
        return out

    def merge_line(self):
        for name, card in sorted(self.of("waiting"), key=lambda item: item[1]["done"]):
            if time.time() - self.began > MERGE_BUDGET:
                return
            error = self.merge(name, card)
            if not error:
                card.update(status="merged", merged=now())
            else:
                card["repairs"] = card.get("repairs", 0) + 1
                if card["repairs"] > MAX_REPAIRS:
                    card["status"] = "gave_up"
                    self.event(
                        f"repair-{name}-{now()}",
                        f"GAVE UP {name}: still red after "
                        f"{MAX_REPAIRS} repairs. Branch {card['branch']}. "
                        f"{error.strip().splitlines()[0][:200]}",
                    )
                else:
                    card.update(
                        status="restart",
                        why="It could not be merged. Repair it, then "
                        f"finish again with Hunt-Status: done.\n{error[-3000:]}",
                    )
            self.save()

    def merge(self, name, card):
        hunt, tip = f"origin/{self.cfg['hunt_branch']}", f"origin/{card['branch']}"
        if git("merge-base", "--is-ancestor", tip, hunt, ok=True) is not None:
            return None  # an earlier tick pushed it but was cut off before saving
        found = self.violations(card)
        if found:
            return "Changes that are not allowed:\n" + "\n".join(found[:40])
        if (MERGE / ".git").exists():
            git("merge", "--abort", cwd=MERGE, ok=True)
            git("reset", "-q", "--hard", cwd=MERGE)
            git("clean", "-fdq", cwd=MERGE)
            git("checkout", "-q", "--detach", hunt, cwd=MERGE)
        else:
            git("worktree", "prune")
            git("worktree", "add", "-q", "--detach", str(MERGE), hunt)
        merged = subprocess.run(
            ["git", "merge", "--no-ff", "-m", f"hunt: merge {name}", tip],
            cwd=MERGE,
            capture_output=True,
            text=True,
        )
        if merged.returncode:
            return f"Merge conflict with {hunt}:\n{merged.stdout}{merged.stderr}"
        for step in ("setup_command", "test_command"):
            try:
                done = subprocess.run(
                    shlex.split(self.cfg[step]),
                    cwd=MERGE,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=400,
                )
            except subprocess.TimeoutExpired:
                return f"{self.cfg[step]} took longer than 400 seconds after the merge"
            if done.returncode and step == "setup_command":
                raise RuntimeError(f"setup failed in .hunt/merge: {done.stdout[-600:]}")
            if done.returncode:
                return f"{self.cfg[step]} is red after the merge:\n{done.stdout}"
        git("push", "-q", "origin", f"HEAD:refs/heads/{self.cfg['hunt_branch']}", cwd=MERGE)
        self.fetch()
        return None

    # -- starting --

    def reserved(self, area):
        return {area, *(self.areas.flows.get(area, {}).get("areas", []))}

    def queue(self):
        """Cards to start now, in order: resumes and restarts, then the lowest open round."""
        restarts = self.of("cutoff") + self.of("restart")
        fresh = [
            c
            for n, c in self.cards.items()
            if n not in self.state["cards"] and c["kind"] != "trial"
        ]
        order = list(self.areas.all)
        lowest = min((c["round"] for c in fresh), default=0)
        fresh = sorted(
            (c for c in fresh if c["round"] == lowest), key=lambda c: order.index(c["area"])
        )
        busy = set()
        for _, card in self.of("running", "waiting", "aside", "launching", "cutoff", "restart"):
            busy |= self.reserved(card["area"])
        ready = []
        for card in fresh:
            wanted = self.reserved(card["area"])
            if not wanted & busy:
                ready.append((card["name"], dict(card)))
            busy |= wanted  # a blocked card keeps its place: later cards cannot take its areas
        return restarts + ready

    def launch(self):
        if self.state.get("trial") != "passed":
            self.event("trial", "TRIAL has not passed. See hunt/START.md.", 24)
            return
        allowed, why = allowance(self.cfg, self.state, self.use)
        if not self.use or self.use["age"] > STALE:
            self.event("usage", f"USAGE launches are paused: {why}.", 6)
        room = allowed - len(self.of("running", "launching"))
        failures = 0
        for name, card in self.queue():
            if room <= 0 or failures:
                break
            if card.get("status") == "cutoff":
                answer = message_session(
                    card["session"],
                    "Usage has reset. Check the state of "
                    "your branch and continue where you stopped.",
                )
                if answer == "sent":
                    card.update(status="running", changed=now(), reminded=False)
                    room -= 1
                    self.save()
                    continue
                if answer == "unknown":
                    card["status"] = "aside"
                    self.event(
                        f"cutoff-{name}-{now()}",
                        f"ASIDE {name}: could not reach the "
                        f"session after the reset. {card['link']}",
                    )
                    continue
                card["why"] = "usage ran out and the session ended"
            again = card.pop("why", None)
            if not again and git(
                "rev-parse", "-q", "--verify", f"origin/{card['branch']}", ok=True
            ):
                self.state["cards"][name] = {**card, "status": "gave_up"}
                self.event(
                    f"exists-{name}",
                    f"GAVE UP {name}: the branch {card['branch']} already "
                    "exists and this coordinator did not start it.",
                )
                continue
            ok = self.start(name, card, again)
            failures += not ok
            room -= ok

    def start(self, name, card, again=None):
        previous = "restart" if again else None
        self.state["cards"][name] = card
        card.update(status="launching")
        self.save()
        session, link, output = start_session(self.cfg, brief(card, again))
        if session:
            card.update(
                status="running",
                session=session,
                link=link,
                started=now(),
                changed=now(),
                reminded=False,
                ended=False,
                pushed=False,
            )
        else:
            if previous:
                card.update(status=previous, why=again)
            else:
                del self.state["cards"][name]
            self.event(
                "start-failed",
                f"START FAILED {name}: no session id in the output: "
                f"{' '.join(output.split())[-400:]}",
                6,
            )
        self.save()
        return bool(session)

    # -- planning and reporting --

    def next_rounds(self):
        wrote = False
        for key in self.areas.all:
            mine = [c for c in self.cards.values() if c["area"] == key]
            last = max((c["round"] for c in mine), default=0)
            status = self.state["cards"].get(f"{key}-r{last}", {}).get("status")
            if last and status in ("merged", "gave_up") and not finished(self.areas, key):
                write_card(self.areas, key, last + 1)
                wrote = True
        if wrote:
            self.sync()
            self.cards = read_cards()

    def questions(self):
        seen = self.state.setdefault("questions", [])
        fresh = [
            f"{key}/{line[2:]}"
            for key in self.areas.all
            for line in read_ledger(key)["Decisions for the owner"]
            if "ANSWER:" not in line
            and f"{key}/{ITEM['Decisions for the owner'].match(line)[1]}" not in seen
        ]
        if fresh and now() - self.state.get("asked", 0) >= 86400:
            self.state["asked"] = now()
            seen += [q.split(" ")[0] for q in fresh]
            self.output.append("QUESTIONS\n" + "\n".join(f"  {q}" for q in fresh))

    def run(self):
        self.fetch()
        self.sync()
        broken = problems()
        if broken:
            self.event(f"check-{broken[0]}", "CHECK " + "; ".join(broken[:5]))
            if any(".md: " in line for line in broken):
                return  # ledgers and cards must parse before anything is decided from them
        learn(self.state, self.use, len(self.of("running")))
        self.observe()
        self.session_cap()
        self.save()
        self.merge_line()
        self.sync()
        self.questions()
        if self.stopped():
            over = now() >= self.cfg["stop"] + self.cfg["finish_minutes"] * 60
            self.event("stop", "STOP time reached. Nothing new starts.")
            if not self.of("waiting") and (over or not self.of("running")):
                self.event("finish", "FINISH the hunt now. See 'The end' in hunt/WATCH.md.")
            return
        self.next_rounds()
        self.launch()
        if not self.queue() and not self.of("running", "waiting", "aside", "launching"):
            self.event("empty", "EMPTY nothing is running and nothing is left to start.", 24)


@contextlib.contextmanager
def lock():
    LOCAL.mkdir(exist_ok=True)
    with open(LOCAL / "lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(0)  # another tick is at work
        yield


# ---- commands ----


def cmd_check():
    found = problems()
    print("\n".join(found) or "check: ok")
    return bool(found)


def cmd_tick():
    with lock():
        tick = Tick()
        try:
            tick.run()
        except (RuntimeError, ValueError) as error:
            tick.event(f"error-{str(error)[:80]}", f"ERROR {error}", 6)
        tick.save()
        if tick.output:
            print("\n".join(tick.output))


def cmd_usage():
    use = reading()
    if not use:
        print("No usage reading yet. Is the status line installed and a local session active?")
        return 1
    for key, title in (("five_hour", "five-hour"), ("seven_day", "weekly   ")):
        window = use.get(key)
        text = (
            f"{window['used_percentage']:.0f}%  resets {when(window.get('resets_at'))}"
            if window
            else "missing"
        )
        print(f"{title}  {text}")
    print(f"reading    {use['age']:.0f} minutes old{'  STALE' if use['age'] > STALE else ''}")


def cmd_status():
    tick = Tick()
    cmd_usage()
    allowed, why = allowance(tick.cfg, tick.state, tick.use)
    costs = [session_cost(tick.state, k) for k in ("five_hour", "seven_day")]
    shown = ", ".join("unknown" if c is None else f"{c:.1f}%" for c in costs)
    print(f"allowed    {allowed} session(s) ({why}); cost per session {shown}")
    print(f"trial      {tick.state.get('trial', 'not run')}; stop {when(tick.cfg['stop'])}")
    for name, card in tick.of(
        "running", "launching", "cutoff", "aside", "restart", "waiting", "gave_up"
    ):
        quiet = (
            f"{(now() - card['changed']) / 60:.0f} min since a push" if "changed" in card else ""
        )
        print(f"  {card['status']:<9} {name:<20} {quiet:<24} {card.get('link') or ''}")
    fixed = sum(
        int(ITEM["Rounds"].match(line)[2])
        for key in tick.areas.all
        for line in read_ledger(key)["Rounds"]
    )
    work = sum(len(open_work(tick.areas, key)) for key in tick.areas.all)
    ready = [
        n for n, c in tick.cards.items() if c["kind"] != "trial" and n not in tick.state["cards"]
    ]
    print(
        f"merged {len(tick.of('merged'))}, ready {len(ready)}, bugs fixed {fixed}, open work {work}"
    )


def cmd_install():
    """Record usage through this worktree's own local settings. User settings stay as they are."""
    path = ROOT / ".claude" / "settings.local.json"
    settings = {}
    if path.exists():
        settings = json.loads(path.read_text())
        backup = path.with_name(f"settings.local.json.{int(time.time())}-backup")
        backup.write_text(path.read_text())
        print(f"backup: {backup}")
    script = shlex.quote(str(HUNT / "statusline.py"))
    settings["statusLine"] = {"type": "command", "command": f"python3 {script}"}
    path.write_text(json.dumps(settings, indent=2) + "\n")
    print(f"status line set in {path}")


def cmd_trial():
    with lock():
        tick = Tick()
        tick.fetch()
        tick.sync()
        broken = problems()
        if broken:
            print("\n".join(broken))
            return 1
        number = 1
        while f"trial-r{number}" in tick.state["cards"] or git(
            "rev-parse", "-q", "--verify", f"origin/hunt/trial-r{number}", ok=True
        ):
            number += 1
        card = {**tick.cards["trial-r1"], "branch": f"hunt/trial-r{number}"}
        # The card file stays trial-r1; only the branch and the state entry get a new number.
        ok = tick.start(f"trial-r{number}", card)
        started = tick.state["cards"].get(f"trial-r{number}", {})
        if ok:
            started["status"] = "trial"
            tick.state.update(trial="running", trial_branch=card["branch"])
            tick.save()
            print(
                f"trial started at {git('rev-parse', 'HEAD')}: {started['link']}\n"
                f"It pushes to {card['branch']}."
            )
            return 0
        print("\n".join(tick.output))
        return 1


def cmd_trial_passed():
    with lock():
        tick = Tick()
        tick.fetch()
        branch = tick.state.get("trial_branch")
        body = branch and git("log", "-1", "--format=%B", f"origin/{branch}", ok=True)
        if not body or not re.search(r"^Hunt-Status: done\s*$", body, re.M):
            print("The trial branch does not end in Hunt-Status: done.")
            return 1
        tick.state["trial"] = "passed"
        tick.save()
        print("trial: passed. The next tick may start real cards.")


def set_card(name, reopen):
    with lock():
        tick = Tick()
        card = tick.state["cards"].get(name)
        if not card or card["status"] not in ("aside", "gave_up"):
            print(f"{name} is not set aside and has not given up.")
            return 1
        if reopen and card.get("reopened"):
            print(f"{name} was already reopened once.")
            return 1
        if reopen:
            card.update(
                status="restart",
                why="the coordinator reopened it",
                reopened=True,
                retries=0,
                repairs=0,
            )
        else:
            card["status"] = "gave_up"
        tick.save()
        print(f"{name}: {card['status']}")


def cmd_report():
    """Print the raw material for hunt/REPORT.md."""
    tick = Tick()
    print("# Bug hunt report\n")
    for section in ("Settled", "Decisions for the owner", "Parked", "Remaining gaps", "Rejected"):
        print(f"## {section}\n")
        for key in tick.areas.all:
            for line in read_ledger(key)[section]:
                print(f"- **{key}** {line[2:]}")
        print()
    print("## Handed over and still open\n")
    for key in tick.areas.all:
        for work in open_work(tick.areas, key):
            if re.match(r"[a-z-]+/H\d+$", work):
                print(f"- {work} -> {key}")
    print("\n## Not finished\n")
    for name, card in tick.of("gave_up", "aside", "restart", "running", "cutoff", "waiting"):
        print(f"- {name}: {card['status']}, branch {card['branch']}")
    for name, card in tick.cards.items():
        if card["kind"] != "trial" and name not in tick.state["cards"]:
            print(f"- {name}: never started")
    base = tick.cfg["base_commit"]
    print("\n## Commits\n")
    print(git("log", "--no-merges", "--format=- %h %s", f"{base}..HEAD", "--", ".", ":!hunt"))


if __name__ == "__main__":
    name, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    commands = {
        "check": cmd_check,
        "tick": cmd_tick,
        "usage": cmd_usage,
        "status": cmd_status,
        "install": cmd_install,
        "trial": cmd_trial,
        "trial-passed": cmd_trial_passed,
        "report": cmd_report,
    }
    if name in ("reopen", "drop") and len(args) == 1:
        sys.exit(set_card(args[0], name == "reopen") or 0)
    if name not in commands or args:
        sys.exit(__doc__)
    sys.exit(commands[name]() or 0)
