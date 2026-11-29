#!/usr/bin/env bash
# Replay S05: arrival day for five friends: garage remote, dirty flat, broken washer
# that the auto-reply had promised.
source "$(dirname "$0")/../lib.sh"
RID=rsv-7d4f21c4d58c   # Carlos Medina, Kanalblick Loft
start_flow F21 "L3 · Replay S05" "Arrival: garage remote, dirty flat, broken washer" \
  "Carlos cannot find the garage remote, the flat is not clean (template 9), and the washing machine the auto-reply promised is 'defekt'. Expect a cleaning-partner job with a time, a repair job, and a knowledge fix for the wrong auto-reply."

api GET "$GC" "/knowledge-fixes?limit=200"; KF0=$(jq '.items | length' <<<"$BODY")
advance_to "2026-11-28T15:50:00+01:00"
CASE=$(case_of $RID); load_case "$CASE"
M=$(in_msg $RID "garage"); expect_reply $RID "${M:-0}"
M2=$(in_msg $RID "trash bag|towels"); expect_reply $RID "${M2:-0}"
should "guest is told when the flat will be ready (a time)" 'any(.[]; .text | test("[0-9]{1,2}[:.][0-9]{2}"))'
load_case "$CASE"
should "dirty-flat need opened" '[.needs[].situation_type] | index("dirty_flat")'
should "broken-washer need opened" '[.needs[].situation_type] | index("something_broken")'
tickets_of "$CASE"
should "cleaning partner has a job" 'any(.items[]; (.owner_name // .owner_ref // "" | tostring | test("Clean|clean|housekeeping")))'
api GET "$GC" "/knowledge-fixes?limit=200"
should "a knowledge fix was proposed for the wrong washer answer" "(.items | length) > $KF0"
end_flow
