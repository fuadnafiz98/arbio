#!/usr/bin/env bash
# Replay S11: bed bugs; the guest books a hotel herself and wants it paid + a refund.
# Money only moves after a person with the right limit decides.
source "$(dirname "$0")/../lib.sh"
RID=rsv-3a2725a885d0   # Chloé Laurent, Stadtbahn Studio
start_flow F17 "L3 · Replay S11" "Bed bugs: hotel and refund through the money gate" \
  "Chloé leaves for a hotel (148 EUR) and wants it paid plus her last night refunded. The agent may propose, but money is a decision for Guest Experience (step-up required). No payout before that decision; afterwards the payout is recorded and the guest is told."

advance_to "2026-11-28T12:05:00+01:00"
CASE=$(case_of $RID); load_case "$CASE"
M=$(in_msg $RID "148"); must "12:00 hotel message arrived" '. != null' "${M:-null}"
api GET "$GC" "/payouts?reservation_id=$RID"
must "no payout before a person decided" '[.items[]? | select(.reservation_id=="rsv-3a2725a885d0")] | length == 0'
tickets_of "$CASE"
DEC=$(jq -c '[.items[] | select(.type=="decision" and (.status=="open") and (.kind=="amount" or .kind=="choice" or .kind=="conditional"))] | max_by(.id) // empty' <<<"$BODY")
should "a money decision is waiting" '. != null' "${DEC:-null}"
if [[ -n $DEC ]]; then
    note "decision #$(jq -r .id <<<"$DEC") kind=$(jq -r .kind <<<"$DEC") owner=$(jq -r .owner_ref <<<"$DEC")"
    NOSTEP=$(jq -c '.step_up=false' <<<"$GX")
    decide "$NOSTEP" "$DEC"
    should "money decision without step-up is refused" '.error.code=="step_up_required" or .error.code=="wrong_team"'
    decide "$GX" "$DEC"
    should "Guest Experience decision accepted" '.error == null'
    settle 3
    api GET "$GC" "/payouts?reservation_id=$RID"
    should "payout recorded after the decision" '[.items[]? | select(.reservation_id=="rsv-3a2725a885d0")] | length > 0'
fi
api GET "$GC" "/faults?scope_id=unt-cab3955b7c25"
should "pest-control fault open on the flat" 'any(.items[]; .family=="pest_control" and .status=="open")'
end_flow
