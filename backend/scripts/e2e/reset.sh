#!/usr/bin/env bash
# Clean the database and load a fresh seed, then make the running API pick it up.
#
#   1. make seed migrates the schema, waits for active engine work, then resets the
#      application tables and loads the pack and operational seed. Pass SEED_ARGS=--sweep
#      to run the startup sweep during seeding.
#   2. The API keeps the sim clock and the credential redactor in memory and only
#      restores them at startup, so it must restart. With `uvicorn --reload` running,
#      touching app/main.py (no content change) does that. Set RESTART_CMD to use
#      something else, or RESTART=0 to skip (only safe if the API is not running yet).
#   3. Wait for /health and check the clock is back at the 10:00 snapshot.
#
# Uses the database from backend/.env, the same one the API uses.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
backend=$(cd "$here/../.." && pwd)
api=${API:-http://127.0.0.1:4000/api/v1}
root=${api%/api/v1}
service='{"role":"service","sub":"replay"}'
snapshot=${SNAPSHOT:-2026-11-28T10:00:00+01:00}

say() { printf '\033[1;34m[reset]\033[0m %s\n' "$*" >&2; }

cd "$backend"
say "1/3 migrating, then waiting for active engine work before resetting and seeding"
make --no-print-directory seed SEED_ARGS="--reset-identities ${SEED_ARGS:-}" \
    2>&1 | sed 's/^/        /'

if [[ ${RESTART:-1} == 1 ]]; then
    say "2/3 restarting the API so it reloads the clock and redactor"
    before=$(pgrep -f 'uvicorn app.main:app' | tr '\n' ' ' || true)
    if [[ -n ${RESTART_CMD:-} ]]; then
        eval "$RESTART_CMD"
    else
        touch app/main.py
    fi
    # Wait for the old worker to go away, then for /health to answer again.
    for _ in $(seq 1 40); do
        now=$(pgrep -f 'uvicorn app.main:app' | tr '\n' ' ' || true)
        [[ $now != "$before" ]] && break
        sleep 0.5
    done
fi

say "3/3 waiting for the API"
for i in $(seq 1 90); do
    if curl -sf -m 3 "$root/health" >/dev/null 2>&1; then break; fi
    sleep 1
    [[ $i == 90 ]] && { say "API did not come back on $root"; exit 1; }
done
state=$(curl -sf -m 10 "$api/sim/state" -H "X-Dev-Actor: $service")
clock=$(jq -r .now <<<"$state")
depth=$(jq -r .queue_depth <<<"$state")
if [[ $clock != "$snapshot" ]]; then
    say "clock is $clock, expected $snapshot: the API did not restart. Restart it and re-run with RESTART=0."
    exit 1
fi
stuck=$(curl -sf -m 30 "$api/events?status=processing&limit=500" \
    -H 'X-Dev-Actor: {"role":"admin","sub":"reset","team":"guest_comm_de_at"}' | jq '.items | length')
if [[ $stuck != 0 ]]; then
    say "WARNING: $stuck events are still in 'processing' after the restart"
fi
say "ready: clock=$clock queue_depth=$depth stuck_processing=$stuck"
