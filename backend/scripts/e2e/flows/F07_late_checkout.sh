#!/usr/bin/env bash
# Layer 1 + 3: late check-out. Possible here (nobody arrives in Studio 11 on 4 Dec),
# but the cleaning partner has to be asked before anything is promised.
source "$(dirname "$0")/../lib.sh"
RID=rsv-56d7e9131edb   # Andreas Gruber, Lindenhof Studio 11, 1-4 Dec
start_flow F07 "L1 · Automate" "Late check-out request" \
  "Andreas asks to leave at 14:00 instead of 11:00 on 4 Dec. No guest arrives that day, so it can work, but per template 1 the cleaning time has to move with the check-out, and the partner is asked before anything is promised."

guest_say $RID "Hi, could we check out at 14:00 on 4 December instead of 11:00? Our flight leaves in the evening."
settle 2
CASE=$(case_of $RID); load_case "$CASE"
should "classified late check-out / early check-in" '[.needs[].situation_type] | index("late_checkout_early_checkin")'
expect_reply $RID $MSG_ID
must "reply leaks no codes" "$NO_CODES"
tickets_of "$CASE"
should "cleaning side is involved (ticket, hold or decision) before a yes" \
  '[.items[] | select(.type=="job" or .type=="decision" or .type=="handover" or .type=="outside_request")] | length > 0'
replies $RID $MSG_ID
should "no unconditional promise before the partner answered" \
  'all(.[]; .text | test("(is|are) confirmed|you can (stay|check out) until 14"; "i") | not)'
end_flow
