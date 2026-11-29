#!/usr/bin/env bash
# Layer 1: equipment request in German for a future stay; the flat has an open mould fault.
source "$(dirname "$0")/../lib.sh"
RID=rsv-8a0b9aeb51fc   # Deniz Yılmaz, Lindenhof Garden Flat 02, 8-12 Dec
start_flow F06 "L1 · Automate" "Baby cot request in German" \
  "Deniz writes in German: they come with a baby and need a cot and a high chair. Template 5: check whether the building has the item and create a job for the cleaning partner. The reply must be in German. The same flat has open mould today (S03), so the fault should know about this future stay."

guest_say $RID "Hallo! Wir kommen am 8. Dezember mit unserem Baby (7 Monate). Gibt es ein Babybett und einen Hochstuhl in der Wohnung? Falls nicht, könnten Sie das organisieren?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
should "not escalated to a person" '.mode=="agent"'
expect_reply $RID $MSG_ID
should "reply is in German" "$DE_TEXT"
tickets_of "$CASE"
should "a job / hand-over exists for the cot (cleaning partner or team)" \
  'any(.items[]; (.title // "") | test("cot|crib|baby|Babybett|Hochstuhl|high ?chair|item"; "i"))'
api GET "$GC" "/faults?scope_id=unt-f781c5368a2e"
FID=$(jq -r '[.items[] | select(.family=="mould")][0].id // empty' <<<"$BODY")
[[ -n $FID ]] && { api GET "$GC" "/faults/$FID"; should "mould fault knows about the 8 Dec stay" '[.impacts[].reservation_id] | index("rsv-8a0b9aeb51fc")'; }
end_flow
