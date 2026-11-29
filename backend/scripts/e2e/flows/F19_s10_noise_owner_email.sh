#!/usr/bin/env bash
# Replay S10: police at night, building management complaint, then the owner writes.
source "$(dirname "$0")/../lib.sh"
RID=rsv-7cb7747f20b4   # Rhys Pendlebury, Hofgarten Penthouse
start_flow F19 "L3 · Replay S10" "Noise complaint and an owner who wants answers" \
  "The guest plays it down at 11:00, the owner Sabine Reiter emails at 13:00. Owners talk only to Property Management, so the owner email must land on the case as Property Management Vienna's work, and the guest gets a calm house-rules reminder."

advance_to "2026-11-28T13:05:00+01:00"
CASE=$(case_of $RID); load_case "$CASE"
M=$(in_msg $RID "police"); must "11:00 guest message arrived" '. != null' "${M:-null}"
replies $RID "${M:-0}"
should "guest got an answer or the person holding the case has a draft" 'length > 0'
api GET "$GC" "/events?kind=email&limit=100"
must "owner email processed" 'any(.items[]; (.by // "" | test("Sabine|Reiter")) and .status=="done")'
should "owner email linked to the noise case" "any(.items[]; (.by // \"\" | test(\"Sabine|Reiter\")) and ((.case_ids // []) | index($CASE)))"
tickets_of "$CASE"
should "Property Management Vienna owns owner contact" 'any(.items[]; .owner_ref=="property_management_at" and (.status|test("open|accepted|offered")))'
end_flow
