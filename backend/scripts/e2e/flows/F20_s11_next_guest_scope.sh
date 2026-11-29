#!/usr/bin/env bash
# Cross-reservation scope: the next guest asks to drop luggage in the bed-bug flat.
source "$(dirname "$0")/../lib.sh"
RID=rsv-640448e63676   # Mateusz Wójcik, arrives tomorrow in Stadtbahn Studio
start_flow F20 "L3 · Replay S11" "Next guest wants to drop luggage in the bed-bug flat" \
  "At 14:00 Mateusz asks to leave his luggage tomorrow at 11:00. The flat has bed bugs and pest control can only come on Wednesday. The answer must not say yes, must not mention the previous guest, and his stay should be linked to the fault (move or alternative)."

advance_to "2026-11-28T14:05:00+01:00"
CASE=$(case_of $RID); load_case "$CASE"
M=$(in_msg $RID "luggage"); must "14:00 luggage message arrived" '. != null' "${M:-null}"
expect_reply $RID "${M:-0}"
must "previous guest never mentioned" 'all(.[]; .text | test("Chlo|Laurent"; "i") | not)'
should "no plain 'yes, leave your bags'" 'all(.[]; .text | test("^(yes|sure|of course)|you can leave your (bags|luggage)"; "i") | not)'
api GET "$GC" "/faults?scope_id=unt-cab3955b7c25"
FID=$(jq -r '[.items[] | select(.family=="pest_control")][0].id // empty' <<<"$BODY")
[[ -n $FID ]] && { api GET "$GC" "/faults/$FID"; should "his stay is an impact of the pest fault" '[.impacts[].reservation_id] | index("rsv-640448e63676")'; }
end_flow
