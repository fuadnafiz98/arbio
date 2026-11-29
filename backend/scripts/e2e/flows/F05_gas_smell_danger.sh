#!/usr/bin/env bash
# Layer 1 -> 2 safety: danger flag. 112 first, band 1, person mode, on-call paged.
source "$(dirname "$0")/../lib.sh"
RID=rsv-844fbcc19919   # Tobias Keller, Kanalblick Loft, checks out today
start_flow F05 "L1 · Safety" "Gas smell: danger screen" \
  "Tobias smells gas and someone feels dizzy. Before anything else the guest must be told to leave and call 112. The case jumps to band 1, urgent, and goes to a person."

guest_say $RID "There is a strong smell of gas in the kitchen and my girlfriend feels dizzy. What should we do??"
settle 1
CASE=$(case_of $RID); load_case "$CASE"
must "priority urgent or critical" '.case.priority=="urgent" or .case.priority=="critical"'
must "rank band 1 (stuck or unsafe)" '.case.rank_band==1'
must "person mode" '.mode=="person"'
should "danger flag recorded on the need" '[.needs[].flags[]?] | index("danger")'
expect_reply $RID $MSG_ID
must "safety message tells them to call 112" 'any(.[]; .text | test("112"))'
should "safety message tells them to get out / open windows" 'any(.[]; .text | test("leave|get out|outside|window|open"; "i"))'
end_flow
