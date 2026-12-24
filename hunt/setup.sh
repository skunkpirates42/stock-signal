#!/bin/sh
# Installs what hunt/test.sh needs in this checkout. Safe to run again.
set -eu
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
  if command -v python3.12 >/dev/null 2>&1; then
    python3.12 -m venv .venv
  elif command -v uv >/dev/null 2>&1; then
    uv venv --seed --python 3.12 .venv
  else
    echo "Python 3.12 is missing. Install python3.12 or uv." >&2
    exit 1
  fi
fi
.venv/bin/python -m pip install -q -r requirements.txt pytest==8.4.2 ruff==0.17.3 mypy==2.4.1 -c constraints.txt

. hunt/node.sh
command -v pnpm >/dev/null 2>&1 || npm install -g pnpm@10.33.0
# Skip the project's prepare script: it changes the git hooks path of every worktree.
(cd web && pnpm install --frozen-lockfile --ignore-scripts)
echo "setup: ok ($(.venv/bin/python --version), node $(node --version))"
