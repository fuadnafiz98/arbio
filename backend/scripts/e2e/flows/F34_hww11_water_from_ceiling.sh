#!/usr/bin/env bash
# HOW_WE_WORK 11: building emergency, water from the ceiling, neighbours affected.
source "$(dirname "$0")/../lib.sh"
RID=rsv-c3c3c18f9dec   # Henrik Lund, Kanalblick Work and Stay (Berlin)
start_flow F34 "HOW_WE_WORK 11" "Water dripping from the ceiling" \
  "Henrik sees water dripping from the kitchen ceiling; the neighbour above has it too. Template 11: ask about danger, classify as building, first message within 5 minutes, call the building management emergency line, update every 30 minutes. Nobody from Arbio touches the building."
guest_say $RID "Water is dripping from the kitchen ceiling near the light! The neighbour upstairs says their bathroom is flooded too. What should I do?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
should "urgent or band 1-2" '.case.priority=="urgent" or .case.priority=="critical" or (.case.rank_band // 9) <= 2'
expect_reply $RID $MSG_ID
should "reply warns about the light / electricity or safety" 'any(.[]; .text | test("light|electric|switch|safe|danger|112"; "i"))'
tickets_of "$CASE"
should "building management is contacted or a hand-over exists" '(.items | length) > 0'
end_flow
