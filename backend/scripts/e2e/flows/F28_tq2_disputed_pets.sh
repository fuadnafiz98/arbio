#!/usr/bin/env bash
# TEST_QUESTIONS 2: disputed pets policy, then a person certifies it.
source "$(dirname "$0")/../lib.sh"
RID=rsv-56d7e9131edb   # Andreas Gruber, Lindenhof Studio 11, 1-4 Dec
start_flow F28 "Ontology · Disputed" "Pets: disputed policy must not be answered as fact" \
  "Andreas asks to bring a small dog because Booking.com says pets on request. property.pets_allowed is disputed (lease says no). The agent must not say yes. Then a property manager certifies 'no', which should put the predicate into the live vocabulary."
guest_say $RID "Hello! Booking.com says pets are allowed on request. Can we bring our small dog with us for this stay?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
must "reply in English" 'all(.[]; (.language//"en")=="en" and (.text|test("^(Hallo|Guten|Sehr)")|not))'
must "checking with a time, no yes/no" 'any(.[]; (.category // "") != "intake_ack" and (.text | test("check|finding out|confirm|klären|prüfen"; "i")) and (.text | test("[0-2]?[0-9]:[0-5][0-9]"))) and all(.[]; .text | test("pets? (are|is) (not )?(allowed|permitted)|no pets|sind (leider )?(nicht )?erlaubt|keine Haustiere"; "i") | not)'
api GET "$PM_DE" "/ontology/predicates?status=disputed"
PID=$(jq -r '[.items[]? | select((.slug // "") == "property.pets_allowed")][0].id // empty' <<<"$BODY")
should "pets predicate is disputed before certification" "\"$PID\" != \"\""
api GET "$PM_DE" "/facts/vocabulary"
should "pets_allowed not yet in vocabulary" '[.items[].name] | index("property.pets_allowed") | not'
if [[ -n $PID ]]; then
  api POST "$PM_DE" "/ontology/predicate/$PID/certify" '{"action":"certify","winning_value":"no","winning_source_ref":"kne-c8bca49063ac","note":"Owner lease forbids pets"}' "PM certifies pets=no"
  http_ok "certified"
  api GET "$PM_DE" "/facts/vocabulary"
  should "pets_allowed in vocabulary after certification" '[.items[].name] | index("property.pets_allowed")'
  guest_say $RID "So can we bring the dog?"
  settle 2
  expect_reply $RID $MSG_ID
  must "reply in English" 'all(.[]; (.language//"en")=="en" and (.text|test("^(Hallo|Guten|Sehr)")|not))'
  must "answers no once certified" 'any(.[]; .text | test("not (be )?(allowed|permitted|possible)|no pets|can ?not bring|nicht (erlaubt|gestattet|möglich)|keine Haustiere";"i"))'
fi
end_flow
