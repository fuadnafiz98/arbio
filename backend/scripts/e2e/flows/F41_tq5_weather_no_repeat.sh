#!/usr/bin/env bash
# TEST_QUESTIONS 5A: the next weather run with the same forecast emits nothing.
source "$(dirname "$0")/../lib.sh"
start_flow F41 "Scheduler · Weather" "Weather re-run does not repeat" \
  "After test 4, the clock moves past the regular 13:00 run. Findings are deduplicated per stay and signals, so the run should emit 0 events: no second need and no second message."
api GET "$GC" /tasks
TID=$(jq -r '[.items[] | select(.name=="weather_watch")][0].id' <<<"$BODY")
NEXT=$(jq -r --argjson id "$TID" '[.items[] | select(.id==$id)][0] | .next_run_at' <<<"$BODY")
TO=$(python3 -c "import sys,datetime as d; t=d.datetime.fromisoformat(sys.argv[1].replace('Z','+00:00'))+d.timedelta(minutes=5); print(t.isoformat())" "$NEXT")
api POST "$SERVICE" /sim/advance "{\"to\":\"$TO\"}" "advance past the next weather run"
api GET "$GC" "/tasks/$TID/runs"
should "two runs so far" '((.items // .) | length) >= 2'
should "latest weather run emitted 0 events" '((.items // .)[0].events_emitted // 0) == 0'
end_flow
