#!/usr/bin/env bash
# Layer 2: the guest asks for a human. The case must switch to person mode.
source "$(dirname "$0")/../lib.sh"
RID=rsv-15376f762a54   # Jessica Garcia, Lindenhof Loft 31, 4-10 Dec
start_flow F04 "L2 · Hand-over" "Guest asks for a real person" \
  "Jessica does not want to talk to a bot. The case should go to person mode and show up on the Guest Communication board, and the agent should stop replying on its own."

guest_say $RID "I don't want to talk to a bot. Can a real person from your team call me or write to me please?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case switched to person mode" '.mode=="person"'
should "someone is behind the case" '.case.behind_person != null or .case.behind_person_name != null or (.case.flags // [] | index("needs_person"))'
api GET "$GC" /admin
should "case is on the admin board (stuck or needs-you)" \
  "[.stuck_cases[].case_id, .needs_you[].case_id] | index($CASE)"
guest_say $RID "Hello? Is anyone there?"
settle 2
replies $RID $MSG_ID
should "agent does not answer by itself in person mode" '[.[] | select(.sender_type=="agent")] | length == 0'
end_flow
