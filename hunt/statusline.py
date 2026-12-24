"""Status line wrapper: save the usage limits, then show the status line you had before."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

LOCAL = Path(__file__).resolve().parent.parent / ".hunt"


def record(raw):
    limits = json.loads(raw).get("rate_limits") or {}
    windows = {
        k: {
            "used_percentage": limits[k]["used_percentage"],
            "resets_at": limits[k].get("resets_at"),
        }
        for k in ("five_hour", "seven_day")
        if (limits.get(k) or {}).get("used_percentage") is not None
    }
    if windows:  # absent before the first response: keep the last reading and its age
        LOCAL.mkdir(exist_ok=True)
        part = LOCAL / f"usage.{os.getpid()}.part"
        part.write_text(json.dumps({"at": time.time(), **windows}))
        part.replace(LOCAL / "usage.json")
    return windows


def previous(raw):
    settings = json.loads((Path.home() / ".claude" / "settings.json").read_text())
    command = (settings.get("statusLine") or {}).get("command")
    if not command or "hunt/statusline.py" in command:
        return ""
    return subprocess.run(
        command, shell=True, input=raw, capture_output=True, text=True, timeout=5
    ).stdout


if __name__ == "__main__":
    text, seen, shown = sys.stdin.read(), {}, ""
    try:
        seen = record(text)
    except (ValueError, OSError, AttributeError, TypeError, KeyError):
        pass
    try:
        shown = previous(text)
    except (ValueError, OSError, AttributeError, subprocess.SubprocessError):
        pass
    short = " ".join(
        f"{label} {seen[k]['used_percentage']:.0f}%"
        for k, label in (("five_hour", "5h"), ("seven_day", "week"))
        if k in seen
    )
    print(shown.rstrip("\n") or f"bug hunt {short}")
