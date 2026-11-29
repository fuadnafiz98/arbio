#!/usr/bin/env bash
# Full E2E run: clean DB + fresh seed, then every user flow in order, recording the
# engine's decisions, then the decision-tree report.
#
#   bash backend/scripts/e2e/run_all.sh                 # everything
#   ONLY="F01 F05" bash backend/scripts/e2e/run_all.sh  # a subset (still resets)
#   RESET=0 bash backend/scripts/e2e/run_all.sh         # skip the reset (not clean!)
#
# Env: API (default http://127.0.0.1:4000/api/v1), OUT (default out/<timestamp>),
#      SEED_ARGS (passed to make seed), EVENT_WAIT (seconds per event, default 300).
#
# The flows share one simulated clock that only moves forward, so they run in file
# order: F01-F10 are scripted at 10:00, F11-F25 follow the pack's timeline to 23:59.
# Requires curl, jq, uv (for the reset) and python3 (for the report).
set -uo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export API=${API:-http://127.0.0.1:4000/api/v1}
export OUT=${OUT:-$here/out/$(date +%Y%m%d-%H%M%S)}
mkdir -p "$OUT/flows"
ln -sfn "$OUT" "$here/out/latest" 2>/dev/null || true
exec > >(tee -a "$OUT/run.log") 2>&1

banner() { printf '\n\033[1;35m== %s ==\033[0m\n' "$*"; }
started=$(date +%s)

if [[ ${RESET:-1} == 1 ]]; then
    banner "Reset: clean database and fresh seed"
    bash "$here/reset.sh" || { echo "reset failed"; exit 1; }
fi

banner "Recording the engine stream"
admin='{"role":"admin","sub":"e2e-recorder","team":"guest_comm_de_at"}'
curl -sS -N "$API/engine/stream" -H "X-Dev-Actor: $admin" >"$OUT/stream.sse" 2>/dev/null &
stream_pid=$!
trap 'kill $stream_pid 2>/dev/null' EXIT
curl -sS "$API/sim/personas" >"$OUT/personas.json"

banner "Flows"
for flow in "$here"/flows/F*.sh; do
    id=$(basename "$flow" | cut -d_ -f1)
    if [[ -n ${ONLY:-} && " $ONLY " != *" $id "* ]]; then continue; fi
    t0=$(date +%s)
    bash "$flow"
    echo "    ($(( $(date +%s) - t0 ))s)"
    # Collect the cases this flow touched, so the report can be built mid-run.
    mapfile -t touched < <(jq -r 'select(.type=="case") | .id' "$OUT/flows/$id.jsonl" 2>/dev/null | sort -u)
    bash "$here/collect.sh" "${touched[@]}" 2>/dev/null || true
    python3 "$here/build_report.py" "$OUT" >/dev/null 2>&1 || true
done

banner "Collecting everything"
# Background findings may still run after the last flow.
( source "$here/lib.sh"; wait_idle )
bash "$here/collect.sh"
python3 "$here/build_report.py" "$OUT"

banner "Summary"
jq -rs '
  [.[] | select(.type=="check")] as $c
  | "checks: \($c|length)   must-fail: \([$c[]|select(.level=="must" and (.ok|not))]|length)   should-warn: \([$c[]|select(.level=="should" and (.ok|not))]|length)   passed: \([$c[]|select(.ok)]|length)"' "$OUT"/flows/*.jsonl
echo "wall time: $(( ($(date +%s) - started) / 60 )) min"
echo "report:    $OUT/report.html"
