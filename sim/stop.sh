#!/usr/bin/env bash
# Stop the test-run app started by sim/start.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f sim/server.pid ]]; then
  pid="$(cat sim/server.pid)"
  # uv starts the server as a child: stop the whole group of processes.
  pkill -TERM -P "$pid" 2>/dev/null || true
  kill -TERM "$pid" 2>/dev/null || true
  rm -f sim/server.pid
fi
# The server needs a moment to shut down: ask again for up to 5 seconds.
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if ! curl -s -o /dev/null http://127.0.0.1:8765/login; then
    echo "Stopped. Port 8765 is free."
    exit 0
  fi
  sleep 0.5
done
echo "Something still answers on port 8765." >&2
exit 1
