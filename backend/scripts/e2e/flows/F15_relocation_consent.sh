#!/usr/bin/env bash
# Layer 1 + 3: the agent offers a move (template 10) and the guest says yes.
source "$(dirname "$0")/../lib.sh"
RID=rsv-02979f46a940   # Camille Moreau
start_flow F15 "L3 · Tickets" "Relocation: hold first, then ask the guest" \
  "After the hand-back the agent should hold a replacement flat before saying anything, offer exactly one option, and only move the booking once the guest says yes. Central Ops then fixes cleanings and blocks the empty flat."

CASE=$(case_of $RID)
settle 3
tickets_of "$CASE"
CONSENT=$(jq -c '[.items[] | select(.type=="decision" and .kind=="guest_consent" and .status=="open")] | min_by(.id) // empty' <<<"$BODY")
should "a relocation offer waits for the guest's answer" '. != null' "${CONSENT:-null}"
api GET "$GC" "/stay-changes?reservation_id=$RID"
must "nothing moved before the guest agreed" '[.items[]? | select(.reservation_id=="rsv-02979f46a940" and .kind=="move" and (.status=="done" or .status=="applied"))] | length == 0'
if [[ -n $CONSENT ]]; then
    note "offer: $(jq -r '.decision.question // .title' <<<"$CONSENT")"
    OPT=$(jq -r '.decision.options[0].id // empty' <<<"$CONSENT")
    api POST "$(guest_actor $RID)" "/guest/consents/$(jq -r .id <<<"$CONSENT")" "{\"answer\":\"yes\"${OPT:+,\"option_id\":\"$OPT\"}}" "guest accepts the move"
    http_ok "guest answer recorded"
    settle 3
    api GET "$GC" "/stay-changes?reservation_id=$RID"
    should "stay change recorded after yes" '[.items[]? | select(.reservation_id=="rsv-02979f46a940")] | length > 0'
    replies $RID 0
    should "new check-in details sent by hand" 'any(.[]; .text | test("check-in|address|code|new apartment|Wohnung"; "i"))'
fi
end_flow
