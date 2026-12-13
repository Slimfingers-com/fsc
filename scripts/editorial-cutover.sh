#!/usr/bin/env bash
# Called under the editorial/staged/backup locks by editorial-cycle-cron.sh.
# Enable once on sufficient current releases; never fallback to raw news
# after a successful cutover, even if future releases become stale.
set -Eeuo pipefail
umask 077
repo="$(cd "$(dirname "$0")/.." && pwd)"
config="${FSC_EDITORIAL_CONFIG_DIR:-/home/sven/.config/fsc-editorial}"
[[ -f "$config/cutover-enabled" ]] || exit 0
cd "$repo"
compose=(docker compose --env-file .env -f infrastructure/docker/docker-compose.yml)
# Ensure this is not invoked without the coordinating host locks.
for fd in 7 8 9; do
  [[ -e "/proc/$$/fd/$fd" ]] || { echo "CUTOVER refused: missing lock"; exit 1; }
  flock -n "$fd" || exit 1
done
readiness="$(timeout 90 docker exec fsc-backend python -m scripts.run_editorial_cycle --readiness-only)"
count="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["current_releases"])' <<<"$readiness")"
echo "CUTOVER current releases: $count"
[[ "$count" -ge 3 ]] || exit 0
if grep -Eiq '^EDITORIAL_PUBLICATION_ENABLED=(true|1|yes|on|t|y)$' .env; then
  echo "CUTOVER already enabled"
  mv "$config/cutover-enabled" "$config/cutover-complete"
  exit 0
fi
# Preserve the old secret-containing env file with restrictive permissions.
backup="$(mktemp "$config/env-before-cutover.XXXXXX")"
install -m 600 .env "$backup"
rollback() {
  result=$?
  trap - EXIT
  if [[ "$result" -ne 0 ]]; then
    echo "CUTOVER failed; restoring prior environment"
    install -m 600 "$backup" .env
    timeout 150 "${compose[@]}" up -d --no-deps --no-build backend frontend || true
    mv "$config/cutover-enabled" "$config/cutover-failed" || true
  fi
  exit "$result"
}
trap rollback EXIT
python3 - <<'PY'
from pathlib import Path
import os, re, tempfile
p = Path(".env")
data = p.read_text()
data = re.sub(r"(?m)^\s*(?:export\s+)?EDITORIAL_PUBLICATION_ENABLED\s*=.*\n?", "", data)
fd, name = tempfile.mkstemp(prefix=".env.cutover.", dir=".")
try:
    with os.fdopen(fd, "w") as f:
        f.write(data.rstrip("\n") + "\nEDITORIAL_PUBLICATION_ENABLED=true\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(name, p)
finally:
    if os.path.exists(name):
        os.unlink(name)
PY
timeout 150 "${compose[@]}" up -d --no-deps --no-build backend frontend
ready=0
for attempt in $(seq 1 8); do
  if curl -fsS --max-time 10 http://127.0.0.1:8000/editorial/generations | python3 -c 'import sys,json; d=json.load(sys.stdin); assert not d["incomplete"] and len(d["items"]) >= 3' \
    && curl -fsS --max-time 12 https://fsc.eu/ | python3 -c 'import sys; assert '\''id="editorial-public-home"'\'' in sys.stdin.read()'; then
    ready=1
    break
  fi
  sleep 3
done
test "$ready" = 1
python3 scripts/check_public_uptime.py
mv "$config/cutover-enabled" "$config/cutover-complete"
trap - EXIT
echo "CUTOVER complete"
