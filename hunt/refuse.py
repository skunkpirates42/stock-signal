"""PermissionRequest hook. In a cloud session, refuse every prompt. It never approves."""

import json
import os
import sys

HINT = "Nobody can answer here. Rewrite the command in a safe form, or skip the step and note it."

if __name__ == "__main__":
    sys.stdin.read()
    if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PermissionRequest",
                    "decision": {"behavior": "deny", "message": HINT},
                }
            },
            sys.stdout,
        )
