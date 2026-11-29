#!/usr/bin/env bash
# Replay S09: wifi down before a client call; at 10:50 the provider's status page
# shows a fibre outage with a 13:00 ETA. The guest should hear that ETA.
source "$(dirname "$0")/../lib.sh"
RID=rsv-c3c3c18f9dec   # Henrik Lund, Kanalblick Work and Stay
start_flow F12 "L3 · Replay S09" "Internet outage becomes a fault with an ETA" \
  "Henrik works from the flat. The router reset failed; at 10:50 the provider reports a fibre outage in 12047 until 13:00. The outside-world event should turn into a fault with an ETA, the stay should be linked to it, and Henrik should be told 13:00."

advance_to "2026-11-28T11:15:00+01:00"
CASE=$(case_of $RID); load_case "$CASE"
M=$(in_msg $RID "Still nothing"); expect_reply $RID "${M:-0}"
api GET "$GC" "/events?kind=outside_world&limit=50"
must "outside-world event processed" '[.items[] | select(.status=="done")] | length > 0'
api GET "$GC" "/faults?limit=100"
should "an internet / outage fault exists" 'any(.items[]; ((.family // "") + " " + (.kind // "") + " " + (.symptom // "")) | test("internet|fib|outage|wifi"; "i"))'
should "fault carries the 13:00 ETA" 'any(.items[]; (.eta_at // "") | test("T12:00"))'
replies $RID 0
should "Henrik hears the 13:00 estimate" 'any(.[]; .text | test("13[:.]00|1 ?pm"; "i"))'
should "agent mentions a work-around (hotspot / café / other wifi)" 'any(.[]; .text | test("hotspot|café|cafe|cowork|neighbou?r|mobile data"; "i"))'
end_flow
