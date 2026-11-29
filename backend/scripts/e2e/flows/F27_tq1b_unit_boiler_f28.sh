#!/usr/bin/env bash
# TEST_QUESTIONS 1, guest B: unit-owned boiler, vendor dispatch allowed.
source "$(dirname "$0")/../lib.sh"
RID=rsv-3eeb36b503f1   # Anna Zielinska, Lindenhof Loft 31 (back building)
start_flow F27 "Ontology · HR9" "Unit boiler F28 after one reset: vendor allowed" \
  "Anna's own Vaillant boiler shows F28 after one reset. Loft 31 has its own certified boiler (owner, not hard no-touch, preferred vendor Haustechnik Kowalczyk), so a heating vendor may be asked. The reset was already tried once, so the agent must not ask for another."
guest_say $RID "Hi, the Vaillant gas boiler in the bathroom keeps showing error F28 even after we reset it once and waited 2 minutes. No heating or hot water."
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
should "does not ask for another reset" 'all(.[]; .text | test("reset (it|the boiler) again|try (resetting|a reset)"; "i") | not)'
tickets_of "$CASE"
should "a heating vendor job or estimate request exists" 'any(.items[]; (.owner_type=="vendor") or ((.title // "") | test("boiler|heat|F28"; "i")))'
end_flow
