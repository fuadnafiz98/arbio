#!/usr/bin/env bash
# Layer 1: a plain question the unit records answer. No person should be needed.
source "$(dirname "$0")/../lib.sh"
RID=rsv-ab1caa1e96cf   # Hannah Fischer, Lindenhof Loft 31, arrives Tue 1 Dec
start_flow F01 "L1 · Automate" "A question the records answer" \
  "Hannah arrives at Lindenhof Loft 31 on 1 Dec and asks about check-in time and whether there is a lift. The unit data has both answers, so the agent should reply on its own, in rule or constrained lane, with no hand-over."

guest_say $RID "Hi! What time can we check in on 1 December, and is there a lift in the building? We have two heavy suitcases."
settle 2
event_status $EVENT_ID
must "event processed" '.status=="done"'
CASE=$(jq -r '.case_ids[0] // empty' <<<"$BODY")
must "event attached to a case" '(.case_ids|length)>0'
load_case "$CASE"
should "classified as a guest question" '[.needs[].situation_type] | index("guest_question")'
must "agent keeps the case (no takeover)" '.mode=="agent"'
should "not urgent" '.case.priority != "urgent"'
expect_reply $RID $MSG_ID
should "reply states the 15:00 check-in" 'any(.[]; .text | test("15[:.]?00|3 ?pm"; "i"))'
must "reply leaks no codes" "$NO_CODES"
tickets_of "$CASE"
should "no hand-over ticket was needed" '[.items[] | select(.type=="handover")] | length == 0'
end_flow
