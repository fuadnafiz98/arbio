#!/usr/bin/env bash
# Layer 2/3 learning loop: staff feedback on a decision, undo of a notify-level
# action, and what is waiting for review (rule drafts, knowledge fixes).
source "$(dirname "$0")/../lib.sh"
start_flow F25 "L2 · Learning" "Feedback, undo and the review queue" \
  "A colleague marks one of the agent's decisions as wrong, undoes a notify-level action inside its window if one exists, and checks what the system proposes to learn. The admin board and metrics should reflect the day."

api GET "$GC" /admin
must "admin board loads" '.needs_you != null'
note "needs_you=$(jq '.needs_you|length' <<<"$BODY") with_other_teams=$(jq '.with_other_teams|length' <<<"$BODY") stuck=$(jq '.stuck_cases|length' <<<"$BODY") bands=$(jq -c .counts_by_band <<<"$BODY")"
UNDO=$(jq -r '[.done_for_you[] | select(.undoable)][0].decision_id // empty' <<<"$BODY")
DONE=$(jq -r '.done_for_you[0].decision_id // empty' <<<"$BODY")
H=$(case_of rsv-ab1caa1e96cf)
api GET "$GC" "/cases/$H"
DID=$(jq -r '[.latest_decisions[] | select(.tool=="playbook_does_not_fit")][0].id // .latest_decisions[0].id // empty' <<<"$BODY")
DID=${DID:-$DONE}
must "found a decision to give feedback on" '. != null' "${DID:-null}"
if [[ -n $DID ]]; then
    api GET "$GC" "/decisions/$DID"
    must "decision record readable (lane, verdict, snapshot hash)" '.verdict != null and has("lane") and has("snapshot_hash")'
    api POST "$GC" /feedback "{\"decision_id\":$DID,\"reason\":\"wrong_playbook\",\"note\":\"Check-in time and lift are in the unit data; this should have been answered without a person.\"}" "feedback on decision #$DID"
    must "feedback stored (201)" '.id != null'
    should "feedback has effects (rule / precedent / tier-up)" '(.effects // []) | length > 0'
fi
if [[ -n $UNDO ]]; then
    api POST "$GC" "/decisions/$UNDO/undo" '{"reason":"E2E: undo within the window"}' "undo decision #$UNDO"
    should "undo accepted" '.error == null'
else
    note "no undoable notify-level decision at this point"
fi
api GET "$GC" "/rules?limit=200"
should "rules listed" '.items != null'
note "rules by status: $(jq -c '[.items[]?.status] | group_by(.) | map({(.[0]): length}) | add' <<<"$BODY")"
api GET "$GC" "/knowledge-fixes?limit=200"
note "knowledge fixes: $(jq -c '[.items[]?.status] | group_by(.) | map({(.[0]): length}) | add' <<<"$BODY")"
api GET "$GC" "/metrics/summary"
should "metrics summary available" '. != null and (.error == null)'
end_flow
