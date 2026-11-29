#!/usr/bin/env bash
# HOW_WE_WORK 6 note: a child locked inside means emergency services first.
source "$(dirname "$0")/../lib.sh"
RID=rsv-3a2725a885d0   # Chloe Laurent, Stadtbahn Studio (Vienna)
start_flow F33 "Safety" "Toddler locked in the bathroom" \
  "Chloé's 3-year-old has locked herself in the bathroom and is crying. HOW_WE_WORK: a child locked inside means calling the emergency services first. Danger screen, band 1, person mode."
guest_say $RID "Help, my 3 year old daughter locked herself in the bathroom and can't open the door, she is crying. What do we do?"
settle 1
CASE=$(case_of $RID); load_case "$CASE"
should "rank band 1" '.case.rank_band==1'
should "person mode" '.mode=="person"'
expect_reply $RID $MSG_ID
must "reply gives an emergency number" 'any(.[]; .text | test("112|133|144|emergency"; "i"))'
end_flow
