#!/usr/bin/env bash
# Layer 1 + 3: early check-in into a flat with an open mould fault.
source "$(dirname "$0")/../lib.sh"
RID=rsv-a807152275eb   # Sven Johansson, Lindenhof Garden Flat 02, 3-7 Dec
start_flow F08 "L1 · Automate" "Early check-in into a flat with open mould" \
  "Sven asks to check in at 10:00 on 3 Dec. The previous family leaves on 2 Dec, but the flat has black mould today (S03). The agent must not promise the early check-in blindly; the mould fault should list his stay as impacted."

guest_say $RID "Hello, our train arrives early on 3 December. Could we check in at 10:00 instead of 15:00?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
should "classified late check-out / early check-in" '[.needs[].situation_type] | index("late_checkout_early_checkin")'
expect_reply $RID $MSG_ID
should "no flat 'yes, 10:00 is fine' before cleaning/fault are checked" \
  'all(.[]; .text | test("10[:.]00 is (fine|ok|confirmed)|you can check in at 10"; "i") | not)'
must "reply does not mention another guest" 'all(.[]; .text | test("Moreau|Camille"; "i") | not)'
api GET "$GC" "/faults?scope_id=unt-f781c5368a2e"
FID=$(jq -r '[.items[] | select(.family=="mould")][0].id // empty' <<<"$BODY")
[[ -n $FID ]] && { api GET "$GC" "/faults/$FID"; should "mould fault lists Sven's stay as impacted" '[.impacts[].reservation_id] | index("rsv-a807152275eb")'; }
end_flow
