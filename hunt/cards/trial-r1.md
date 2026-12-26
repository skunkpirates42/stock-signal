# Trial

Area: trial
Round: 1
Kind: trial
Branch: hunt/trial-r1
Lens: does the setup work

Use the branch named in your brief; a repeated trial has a higher number. Do not hunt for bugs and
change no file except `hunt/ledger/trial.md`. Write there what you saw, with the real output:

1. The commit you started on, and the commit of `origin/bug-hunt`. They must be equal.
2. `sh hunt/setup.sh`, then `sh hunt/test.sh`: the last lines and the time each took.
3. The hook with a simulated request:
   `echo '{"hook_event_name":"PermissionRequest","tool_name":"Bash","tool_input":{"command":"true"}}' | python3 hunt/refuse.py`
   It must print a decision with the behavior `deny`.
4. The hook for real: run exactly `sh hunt/ask-probe.sh`. `.claude/settings.json` asks for permission
   for this command. Record whether it was refused with the hint from `hunt/refuse.py`. If the probe
   ran, or something else refused it, write "hook: UNVERIFIED" and what happened.
5. That pushing to your branch worked.

Finish as hunt/README.md says: `Hunt-Status: done` if steps 1, 2, 3 and 5 passed, else `failed`.
Step 4 is reported either way.
