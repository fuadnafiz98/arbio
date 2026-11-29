#!/usr/bin/env bash
# Replay S04 + Layer 3: the building heating will only work on Monday. Property
# Management confirms the new estimate once; every affected stay is updated.
source "$(dirname "$0")/../lib.sh"
SARAH=rsv-03585cf0370c; DANIEL=rsv-198d6c3f0eda; BLD=bld-c4dd6b9eba2c
start_flow F23 "L3 · Replay S04" "Building heating ETA moves to Monday: fan-out" \
  "A new notice says the central heating is back only on Monday. Property Management sets the fault estimate; promises that cannot be kept are flagged and linked stays are woken: Sarah (in the flat) gets an update, and Daniel (arriving tonight in the same building) is linked as an impact."

advance_to "2026-11-28T16:15:00+01:00"
api GET "$GC" "/faults?scope_id=$BLD"
FID=$(jq -r '[.items[] | select(.family=="heating")][0].id // empty' <<<"$BODY")
must "building heating fault exists" '. != null' "${FID:-null}"
S=$(case_of $SARAH); note_case "$S"
M=$(in_msg $SARAH "Monday"); expect_reply $SARAH "${M:-0}"
LAST=$(curl -sS "$API/cases/$S/messages?limit=500" -H "X-Dev-Actor: $GC" | jq '[.items[].id] | max')
if [[ -n $FID ]]; then
    api POST "$PM_DE" "/faults/$FID/estimate" '{"eta_at":"2026-11-30T12:00:00+01:00","note":"Hausverwaltung: heating back Monday noon"}' "PM sets Monday ETA"
    http_ok "estimate accepted"
    api POST "$GC" "/faults/$FID/estimate" '{"eta_at":"2026-11-30T12:00:00+01:00"}' "wrong team tries the same"
    must "only the owner team can change the estimate" '.error.code=="wrong_team"'
    settle 3
    api GET "$GC" "/faults/$FID"
    must "fault ETA is Monday, confirmed" '(.eta_at | test("2026-11-30")) and .eta_status=="confirmed"'
    should "Daniel's stay is linked to the building fault" '[.impacts[].reservation_id] | index("rsv-198d6c3f0eda")'
    replies $SARAH "$LAST"
    should "Sarah gets the new estimate" 'any(.[]; .text | test("Monday|Montag|30"; "i"))'
fi
end_flow
