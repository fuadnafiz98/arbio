#!/usr/bin/env bash
# TEST_QUESTIONS 3B: bed bugs, no entry without confirmation, cascades and paired learning.
source "$(dirname "$0")/../lib.sh"
RID=rsv-02979f46a940   # Camille Moreau, Lindenhof Garden Flat 02
start_flow F30 "Ontology · Cascade" "Suspected bed bugs, no solo entry" \
  "Camille found bites and suspects bed bugs; nobody may enter without confirming. A bed_bugs fault should trigger the certified Tier-0 cascades (hold departure cleans, hold check-in guides). Then POST /ontology/learn proposes a paired draft predicate and rule."
guest_say $RID "We found bites this morning and suspect bed bugs in the bedroom mattress. Please send someone to check immediately — and please do not let anyone enter while we are out without confirming."
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
should "reply respects 'no entry without confirming'" 'all(.[]; .text | test("enter (while you are out|without you)"; "i") | not) or any(.[]; .text | test("confirm|your (ok|okay|permission)|only (with|after)"; "i"))'
api GET "$GC" "/faults?scope_id=unt-f781c5368a2e"
should "a pest / bed bug fault exists for Garden 02" 'any(.items[]; (.family // "" | test("bed|pest")) or (.title // "" | test("bed ?bug|pest"; "i")))'
api POST "$PM_DE" /ontology/learn '{"playbook_id":"guest_question","situation_type":"bed_bugs","reason":"open_lane_closed","note":"Guest reported suspected bed bugs and refused solo entry."}' "ontology learn"
http_ok "learn proposes a draft"
end_flow
