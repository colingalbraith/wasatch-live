#!/usr/bin/env bash
# Collect locally every 10 minutes (production runs on GitHub Actions; see README).
# Usage: ./run.sh            (loop forever, local only)
#        ./run.sh once       (single run)
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] && set -a && . ./.env && set +a

collect() { python3 -m collector.collect; }

if [ "${1:-}" = "once" ]; then collect; exit 0; fi

while true; do
  collect || echo "collect failed $(date)"
  sleep "${INTERVAL_SECONDS:-600}"
done
