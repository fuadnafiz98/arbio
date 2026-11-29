#!/usr/bin/env bash
# Layer 2: a person takes over the mould case (S03), uses the assist panel, answers
# the guest, then hands back to the agent.
source "$(dirname "$0")/../lib.sh"
RID=rsv-02979f46a940   # Camille Moreau, Lindenhof Garden Flat 02, child with asthma
start_flow F14 "L2 · Assist" "Takeover with the live assist panel" \
  "Lena takes over the Moreau case. While she holds it the agent must stay silent; new guest messages update the assist panel instead. Lena asks the panel a question, writes to the guest herself, then hands the case back."

CASE=$(case_of $RID)
api POST "$GC" "/cases/$CASE/takeover" '{"reason":"child with asthma, relocation needed"}' "Lena takes over"
http_ok "takeover accepted"
load_case "$CASE"
must "case is in person mode" '.mode=="person"'
must "Lena is behind the case" '(.case.behind_person // "" | test("80204b2637f39f058f9823c3|Lena")) or (.case.behind_person_name // "" | test("Lena"))'
api GET "$GC" "/cases/$CASE/assist"
must "assist panel answers" '. != null'
A0=$(jq '[.items[]?] | length' <<<"$BODY")
should "assist panel has suggestions" '([.items[]?] | length) > 0'
api POST "$GC" "/cases/$CASE/assist/ask" '{"question":"Which Berlin flats are free tonight until 2 Dec for 2 adults and 2 children?"}' "ask the panel"
http_ok "assist question answered"
should "the answer names at least one flat" 'tostring | test("Loft|Studio|Balcony|Kanalblick|Lindenhof"; "i")'

advance_to "2026-11-28T11:32:00+01:00"   # S03:1 "Any news? ... tell us before 18:00"
M=$(in_msg $RID "Any news")
must "S03 11:30 guest message arrived" '. != null' "${M:-null}"
replies $RID "${M:-0}"
must "agent sends nothing while a person holds the case" '[.[] | select(.sender_type=="agent")] | length == 0'
api GET "$GC" "/cases/$CASE/assist"
should "assist panel updated by the new message" "([.items[]?] | length) > $A0"

api POST "$GC" "/cases/$CASE/messages" '{"text":"Hello Camille, I am Lena from Arbio. I am sorry about the mould and your daughter. I am holding another apartment for you and will confirm before 15:00 today.","acknowledge_warnings":true}' "Lena writes to the guest"
http_ok "staff message accepted"
settle 1
guest_view $RID "${M:-0}"
must "guest sees Lena's message" 'any(.[]; .text | test("Lena"))'
api POST "$GC" "/cases/$CASE/notes" '{"text":"Asthma: do not suggest airing only. Relocation within Lindenhof first."}' "internal note"
http_ok "note saved"
api POST "$GC" "/cases/$CASE/release" '{"note":"Handing back: relocation offer promised before 15:00."}' "hand back to agent"
http_ok "release accepted"
load_case "$CASE"
must "case back in agent mode" '.mode=="agent"'
should "Lena's 15:00 promise is tracked" 'any(.promises[]; .text | test("15"))'
end_flow
