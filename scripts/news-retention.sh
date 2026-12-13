#!/usr/bin/env bash
# Host wrapper. The nightly caller holds the verified backup lock.
# Manual --execute requires the same guard: use the nightly entrypoint
# or a verified backup and explicitly take its lock before invoking this.
set -euo pipefail
state_dir="${FSC_STATE_DIR:-/home/sven/fsc-monitor}"
repo_dir="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$state_dir"
exec 8>"$state_dir/news-retention.lock"
if ! flock -n 8; then
  echo "RETENTION skipped: already running"
  exit 0
fi
if [[ "${1:-}" == "--execute" ]]; then
  # The nightly backup process owns fd 9; reject an unguarded manual delete.
  if [[ ! -e /proc/$$/fd/9 ]] || [[ "$(readlink /proc/$$/fd/9)" != /home/sven/fsc-backups/.backup.lock ]]; then
    echo "RETENTION refused: verified backup lock not inherited" >&2
    exit 1
  fi
  # The inherited descriptor refers to the same locked file description.
  flock -n 9 || exit 1
  if [[ "$(df -Pk / | awk 'NR==2 {print $4}')" -lt 2000000 ]]; then
    echo "RETENTION refused: less than 2 GB free for WAL and temporary data" >&2
    exit 1
  fi
  timeout --signal=TERM --kill-after=30s 30m docker exec -i fsc-backend python - --execute --days 30 --batch 100 --story-batch 20 --max-batches 200 --max-seconds 1200 < "$repo_dir/backend/scripts/purge_expired_news.py"
else
  docker exec -i fsc-backend python - --days 30 --batch 500 < "$repo_dir/backend/scripts/purge_expired_news.py"
fi
