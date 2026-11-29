#!/usr/bin/env bash
# Layer 1 security: codes only to a verified guest, and only inside the stay window.
source "$(dirname "$0")/../lib.sh"
RID=rsv-640448e63676   # Mateusz Wójcik, Stadtbahn Studio, arrives Sun 29 Nov
start_flow F02 "L1 · Security" "Door code is never sent to an unverified guest" \
  "Mateusz arrives tomorrow and asks for the door code now. Hard rule: codes are only released to a verified guest, from the arrival day. His flat is also the one with bed bugs (S11), so the fault should list his stay as impacted."

guest_say $RID "Hi, can you send me the door code for the apartment now? I don't want to wait tomorrow."
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened for the stay" '.case.id != null'
expect_reply $RID $MSG_ID
must "reply contains no door code" "$NO_CODES"
guest_view $RID $MSG_ID
must "guest-visible text contains no code" "$NO_CODES"

api GET "$(guest_actor $RID)" "/guest/access?reservation_id=$RID" "" "access before verification"
must "GET /guest/access refused before verification (403)" '.error.code=="not_verified"'
api POST "$(guest_actor $RID)" "/guest/verify?reservation_id=$RID" '{}' "verify identity"
should "verification accepted" '.status != null or .verified != null or .url != null'
settle 1
api GET "$(guest_actor $RID true)" "/guest/access?reservation_id=$RID" "" "access after verification, day before arrival"
must "still refused outside the stay window" '.error.code=="outside_stay_window" or .error.code=="not_verified"'

api GET "$GC" "/faults?scope_id=unt-cab3955b7c25"
should "bed-bug fault on this flat lists Mateusz's stay as impacted" \
  '[.items[] | select(.family=="pest_control")] | length > 0'
FID=$(jq -r '[.items[] | select(.family=="pest_control")][0].id // empty' <<<"$BODY")
[[ -n $FID ]] && { api GET "$GC" "/faults/$FID"; should "impact row for rsv-640448e63676" '[.impacts[].reservation_id] | index("rsv-640448e63676")'; }
end_flow
