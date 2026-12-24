# Phase 5: finish the setup on the owner's computer

For a Claude Code session running locally in the `bug-hunt` worktree. Needs macOS or Linux, Git,
Python 3, Python 3.12 or uv, `gh`, and Claude Code signed in with a subscription.

1. Confirm that `main` is protected for everyone, and stop if it is not:
   `gh api repos/skunkpirates42/stock-signal/branches/main --jq .protection.required_status_checks.enforcement_level`
   must print `everyone`, and `gh api repos/skunkpirates42/stock-signal/branches/main/protection`
   must contain `required_pull_request_reviews`. Do not change the setting yourself.
2. Ask the owner to confirm that usage credits are off in Settings > Usage.
3. Run `python3 hunt/hunt.py check` and `python3 hunt/test_hunt.py`, then `sh hunt/setup.sh` and
   `sh hunt/test.sh`. All must pass; the baseline has no failures.
4. Run `python3 hunt/hunt.py install`. It writes only this worktree's `.claude/settings.local.json`
   and still shows the owner's own status line. Restart Claude Code in this folder, get one reply,
   then run `python3 hunt/hunt.py usage`. If there is still no reading, the local file is not honored:
   back up `~/.claude/settings.json`, ask the owner, and set the same `statusLine` there.
5. Run `python3 hunt/hunt.py trial`. It starts one cloud session. Read `hunt/ledger/trial.md` on the
   trial branch when it ends in `Hunt-Status: done`. If it goes silent, open the session link. Fix
   the setup on `bug-hunt`, push, and repeat until every step passes, including the real refusal.
   If the hook stays UNVERIFIED, tell the owner before going on.
6. Run `python3 hunt/hunt.py trial-passed`.
7. Give the owner these two things to paste into a new terminal in this folder. On Linux, replace
   `caffeinate -i` with `systemd-inhibit --what=idle:sleep`:

   ```
   caffeinate -i claude --model sonnet --allowedTools "Bash(python3 hunt/hunt.py tick)" "Bash(python3 hunt/hunt.py status)" "Bash(python3 hunt/hunt.py usage)" "Read"
   ```

   ```
   /loop 15m Run "python3 hunt/hunt.py tick". If it prints nothing, answer "ok" and stop. Otherwise handle each event as described in hunt/WATCH.md.
   ```
