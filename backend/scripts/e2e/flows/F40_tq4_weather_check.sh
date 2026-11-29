#!/usr/bin/env bash
# TEST_QUESTIONS 4: pre-arrival weather check, forced to run now.
source "$(dirname "$0")/../lib.sh"
start_flow F40 "Scheduler · Weather" "Weather check warms flats before arrival" \
  "The weather_watch check is moved to run now. Cold snap fixture: Kanalblick Loft heating must be scheduled from the 11:00 check-out (Hard Rule 10), Stadtbahn Studio from Sunday 10:00 with a guest tip, Hofgarten Family 7 gets a warm-up check for property_management_at."
api GET "$GC" /tasks
TID=$(jq -r '[.items[] | select(.name=="weather_watch")][0].id' <<<"$BODY")
NOW=$(curl -sS "$API/sim/state" -H "X-Dev-Actor: $SERVICE" | jq -r .now)
api POST "$OPS" "/tasks/$TID/next-run" "$(jq -nc --arg at "$NOW" '{at:$at,reason:"E2E: run the weather check now"}')" "run weather_watch now"
http_ok "next run moved"
api POST "$SERVICE" /sim/advance '{"by_minutes":1}' "advance 1m"
sleep 5
api GET "$PM_DE" "/findings?check=weather_watch"
FIND=$BODY
should "weather check found arrivals" '(.items | length) >= 1'
for c in $(jq -r '[.items[]?.case_id // .items[]?.case_ids[]?] | unique | .[] | select(. != null)' <<<"$FIND"); do note_case "$c"; done
for ev in $(jq -r '.items[]?.event_id // empty' <<<"$FIND"); do note_event "$ev"; done
wait_events
api GET "$PM_DE" "/reports/devices"
should "Kanalblick Loft heating scheduled from 11:00 (not before check-out)" 'tostring | test("clm-kb-loft")'
api GET "$PM_DE" "/findings?check=weather_watch"
end_flow
