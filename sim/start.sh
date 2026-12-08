#!/usr/bin/env bash
# Start the app for the test run, in the background, from this folder only.
# Nothing is installed: no systemd unit, no change outside this folder.
#   database  sim/sim.db (make it first: uv run python sim/setup.py)
#   address   http://127.0.0.1:8765 (this machine only)
#   log       sim/server.log, process id in sim/server.pid
# Stop it with sim/stop.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

# The file that holds ANTHROPIC_API_KEY=... (the parent fills this in by hand).
# Only that one line is read from it; nothing else in the file is used.
KEY_FILE=".env"

if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
  if [[ -z "$KEY_FILE" || ! -f "$KEY_FILE" ]]; then
    echo "Set KEY_FILE in sim/start.sh, or export ANTHROPIC_API_KEY, first." >&2
    exit 1
  fi
  ANTHROPIC_API_KEY="$(grep -m1 '^ANTHROPIC_API_KEY=' "$KEY_FILE" | cut -d= -f2-)"
  if [[ -z "$ANTHROPIC_API_KEY" ]]; then
    echo "No ANTHROPIC_API_KEY line in $KEY_FILE." >&2
    exit 1
  fi
fi
if [[ ! -f sim/sim.db ]]; then
  echo "No sim/sim.db. Run: uv run python sim/setup.py" >&2
  exit 1
fi
if [[ -f sim/server.pid ]] && kill -0 "$(cat sim/server.pid)" 2>/dev/null; then
  echo "Already running (pid $(cat sim/server.pid))."
  exit 0
fi

# A clean environment: no Telegram, no public address, no Cloudflare Access.
env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" \
  ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  TEACHER_DB=sim/sim.db \
  TEACHER_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" \
  TEACHER_PARENT_NAME=Dad \
  TEACHER_DAILY_LLM_CAP=40 \
  TEACHER_INSECURE_COOKIES=1 \
  nohup uv run teacher serve --host 127.0.0.1 --port 8765 >> sim/server.log 2>&1 &
echo $! > sim/server.pid
unset ANTHROPIC_API_KEY

for _ in $(seq 30); do
  if curl -s -o /dev/null http://127.0.0.1:8765/login; then
    echo "Running on http://127.0.0.1:8765 (pid $(cat sim/server.pid)). Log: sim/server.log"
    exit 0
  fi
  sleep 1
done
echo "Did not start; see sim/server.log" >&2
exit 1
