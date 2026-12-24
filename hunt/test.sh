#!/bin/sh
# The agreed test command. Independent checks run side by side.
# Exit 0 only if every check passed. Browser tests run in CI on the draft pull request.
cd "$(dirname "$0")/.." || exit 1
unset ALPACA_API_KEY ALPACA_SECRET_KEY ANTHROPIC_API_KEY GROQ_API_KEY
. hunt/node.sh
logs=$(mktemp -d "${TMPDIR:-/tmp}/hunt-test.XXXXXX") || exit 1

run() { # name, command...
  name=$1; shift
  "$@" > "$logs/$name.log" 2>&1
  echo $? > "$logs/$name.exit"
}
backend() { # one file at a time in five lanes, largest first, each with its own log
  ls -S tests/test_*.py | xargs -n 1 -P 5 sh -c '
    .venv/bin/python -m pytest "$@" -q --tb=short -p no:cacheprovider > "$0/batch-$$.txt" 2>&1
    code=$?
    [ $code = 0 ] || { echo "exit $code: $*"; tail -40 "$0/batch-$$.txt"; }
    [ $code = 0 ]' "$logs"
  code=$?
  cat "$logs"/batch-*.txt | awk '/^[0-9]+ passed/ { n += $1 } END { print n " passed" }'
  return $code
}
static() { .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy; }
web_quick() ( cd web && pnpm test && pnpm lint && pnpm format:check )
web_build() ( cd web && pnpm typecheck && pnpm build )

checks="backend static web-quick web-build ownership"
(run backend backend) &
(run static static; run web-quick web_quick; run web-build web_build) &
(run ownership python3 hunt/hunt.py check) &
wait

failed=0
for name in $checks; do
  code=$(cat "$logs/$name.exit" 2>/dev/null || echo missing)
  if [ "$code" = 0 ]; then
    echo "ok   $name  $(grep -E '^[0-9]+ passed|Tests +[0-9]+ passed' "$logs/$name.log" | sed 's/^ *//' | paste -sd, -)"
  else
    failed=1
    echo "FAIL $name (exit $code)"
    tail -40 "$logs/$name.log"
  fi
done
echo "logs: $logs"
exit $failed
