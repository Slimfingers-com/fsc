#!/usr/bin/env bash
# Explicitly installed pilot. No provider calls unless the enable marker exists.
set -Eeuo pipefail
umask 077
repo="$(cd "$(dirname "$0")/.." && pwd)"
state="${FSC_STATE_DIR:-/home/sven/fsc-monitor}"
config=/home/sven/.config/fsc-editorial
mkdir -p "$state"
[[ -f "$config/cycle-enabled" ]] || exit 0
exec 8>"$state/editorial-cycle.lock"
flock -n 8 || exit 0
exec 9>"$state/staged-analysis.lock"
flock -n 9 || exit 0
exec 7>/home/sven/fsc-backups/.backup.lock
flock -n 7 || exit 0
exec >>"$state/editorial-cycle.log" 2>&1
printf '%s START editorial-cycle\n' "$(date -u +%FT%TZ)"
if [[ "$(df -Pk / | awk 'NR==2{print $4}')" -lt 2000000 ]]; then
  echo "SKIP low disk"; exit 0
fi
cd "$repo"
timeout --signal=TERM --kill-after=20s 12m docker exec fsc-backend python -m scripts.run_editorial_cycle --execute
if [[ -f "$config/cutover-enabled" ]]; then
  bash "$repo/scripts/editorial-cutover.sh"
fi
printf '%s DONE editorial-cycle\n' "$(date -u +%FT%TZ)"
