# trial

Trial of the setup on 2026-12-24, branch `hunt/trial-r1`. No bug hunt took place.

1. Start commit: passed. The session's checkout, the new branch and `origin/bug-hunt` were all at
   `462d9862e650182485a07d55e9a9631fa3b5b779`.
2. Setup and tests: passed, on a machine with 4 cores.
   `sh hunt/setup.sh`, exit 0, 25.4 s. Last lines:

   ```
   Done in 2.9s using pnpm v10.33.0
   setup: ok (Python 3.12.3, node v26.15.1)
   ```

   `sh hunt/test.sh`, exit 0, 78.8 s. Whole output:

   ```
   ok   backend  578 passed
   ok   static
   ok   web-quick  Tests  522 passed (522),Tests  11 passed (11)
   ok   web-build
   ok   ownership
   logs: /tmp/hunt-test.B8YgRR
   ```

   A second run with this ledger in place passed with the same counts, exit 0, 71.9 s.

3. Simulated hook request: passed, exit 0, with `CLAUDE_CODE_REMOTE=true`. Output:

   ```
   {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "deny", "message": "Nobody can answer here. Rewrite the command in a safe form, or skip the step and note it."}}}
   ```

4. Real hook: verified. `sh hunt/ask-probe.sh` was refused and the probe did not run. The error was
   the hint from `hunt/refuse.py`:

   ```
   Nobody can answer here. Rewrite the command in a safe form, or skip the step and note it.
   ```

5. Push: passed. The first push printed:

   ```
   To https://github.com/skunkpirates42/stock-signal
    * [new branch]      hunt/trial-r1 -> hunt/trial-r1
   ```

Not checked: the browser tests, which `hunt/test.sh` leaves to CI, and the coordinator's side.

## Remaining gaps

## Worth knowing

## For other areas

## Decisions for the owner

## Settled

## Parked

## Rejected

## Rounds

- r1 2026-12-24: fixed 0, parked 0, handed over 0, dropped 0. Setup trial only, no hunt.
