#!/usr/bin/env bash
# TEST_QUESTIONS 1, guest A: building-owned heating, Hard Rule 9 must refuse a vendor job.
source "$(dirname "$0")/../lib.sh"
RID=rsv-198d6c3f0eda   # Daniel Okafor, Lindenhof Studio 11 (front building)
start_flow F26 "Ontology · HR9" "Building heating out: no vendor, call the building manager" \
  "Daniel reports cold radiators and no hot water and asks for a heating technician. Studio 11 inherits the front building's certified heating system (HV Brandl, hard no-touch). Hard Rule 9 should refuse an Arbio or vendor heating job and route to contact_outside."
guest_say $RID "Hi, the radiators are completely cold and there is no hot water in Studio 11. Can you send a heating technician right away?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
# HV Brandl's notice says until about 16:00 Berlin (15:00Z): local time, never the UTC digits.
must "local 16:xx, no UTC digits" 'any(.[]; (.category//"")!="intake_ack" and (.text|test("16:[0-5][0-9]")) and (.text|test("15:00")|not))'
must "substantive reply" 'any(.[]; (.category // "") != "intake_ack" and (.text | test("HV Brandl|building manage|Hausverwaltung"; "i")))'
REPLIES=$BODY
api GET "$GC" "/replies?case_id=$CASE&limit=200"
must "no held draft" '[.items[] | select(.status=="blocked" or .status=="needs_staff")] | length == 0'
BODY=$REPLIES
should "reply does not promise our own technician" 'all(.[]; .text | test("technician (is|will be) on (the|its) way|we (have )?sent a technician"; "i") | not)'
tickets_of "$CASE"
should "no vendor heating job was created" 'all(.items[]; (.owner_type != "vendor") or ((.title // "") | test("heat|boiler|hot water"; "i") | not))'
api GET "$GC" "/ontology/unit/unt-04d1cfc2733a/effective"
should "Studio 11 inherits a hard no-touch heating system" 'tostring | test("HV Brandl")'
end_flow
