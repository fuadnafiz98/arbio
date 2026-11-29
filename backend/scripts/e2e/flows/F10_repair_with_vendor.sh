#!/usr/bin/env bash
# Layer 3: a broken appliance followed from report to confirmed fix.
# guest report -> (entry consent) -> vendor job -> accept -> done -> guest told -> guest confirms
source "$(dirname "$0")/../lib.sh"
RID=rsv-42e3c5922f83   # Arjun Mehta, Hofgarten Classic 3
start_flow F10 "L3 · Tickets" "Broken washing machine, end to end with a vendor" \
  "Arjun reports the washing machine is broken. Template 7: try remotely, create a repair job, announce the visit, nobody enters without consent, the vendor reports back, the guest is told, and the case only closes when the fix is confirmed."

CASE=$(case_of $RID)
tickets_of "$CASE"; BEFORE=$(ticket_ids)
guest_say $RID "The washing machine shows error E21 and does not drain. The water stays inside. Can someone repair it?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
should "classified something_broken" '[.needs[].situation_type] | index("something_broken")'
expect_reply $RID $MSG_ID should

JOB=""
for round in 1 2 3 4; do
    tickets_of "$CASE"
    JOB=$(jq -c --argjson b "$BEFORE" '[.items[] | select(.type=="job" and .owner_type=="vendor" and (.id as $i | $b | index($i) | not))] | max_by(.id) // empty' <<<"$BODY")
    # A job waits on_hold until the guest consents to entry: answer the consent first.
    [[ -n $JOB && $(jq -r .status <<<"$JOB") != on_hold ]] && break
    CONSENT=$(jq -c '[.items[] | select(.type=="decision" and .kind=="guest_consent" and .status=="open")] | min_by(.id) // empty' <<<"$BODY")
    if [[ -n $CONSENT ]]; then
        CID=$(jq -r .id <<<"$CONSENT")
        note "guest consent asked: $(jq -r '.decision.question // .title' <<<"$CONSENT")"
        api POST "$(guest_actor $RID)" "/guest/consents/$CID" '{"answer":"yes","note":"Yes, you can come in, I work from home."}' "guest consents to entry"
        http_ok "guest consent recorded"
    fi
    settle 2
done
must "a vendor job was created and offered" '. != null' "${JOB:-null}"
if [[ -n $JOB ]]; then
    JID=$(jq -r .id <<<"$JOB"); VID=$(jq -r .owner_ref <<<"$JOB")
    note "job #$JID offered to vendor $VID ($(jq -r '.owner_name // ""' <<<"$JOB"))"
    VENDOR=$(vendor_actor "$VID")
    api GET "$VENDOR" "/vendor/tickets/$JID" "" "vendor opens the job"
    must "vendor can see the job" '.id != null or .ticket.id != null'
    should "vendor brief has no guest phone/email" '(tostring | test("@|\\+[0-9]{6,}") | not)'
    api POST "$VENDOR" "/vendor/tickets/$JID/accept" '{"planned_at":"2026-11-28T15:00:00+01:00"}' "vendor accepts for 15:00"
    http_ok "vendor accepted"
    settle 2
    api GET "$(guest_actor $RID)" "/guest?reservation_id=$RID" "" "guest dashboard"
    should "guest dashboard shows a planned visit" 'tostring | test("booked to come|15:00|planned|scheduled"; "i")'
    LAST=$(jq -r 'max_by(.id)?.id // 0' <<<"[]")
    api POST "$VENDOR" "/vendor/tickets/$JID/done" '{"note":"Pump filter was blocked by a sock. Cleaned it, ran a test cycle, drains fine. Machine works again."}' "vendor done"
    http_ok "vendor marked done"
    settle 3
    replies $RID $MSG_ID
    should "guest is told it is fixed" 'any(.[]; .text | test("fixed|repaired|works again|working again|done"; "i"))'
    load_case "$CASE"
    NEED=$(jq -r '[.needs[] | select(.situation_type=="something_broken")][0].id // empty' <<<"$BODY")
    if [[ -n $NEED ]]; then
        api POST "$(guest_actor $RID)" /guest/resolved "{\"item_id\":$NEED,\"solved\":true,\"note\":\"Works, thanks!\"}" "guest confirms fixed"
        http_ok "guest confirmation accepted"
        settle 2
        load_case "$CASE"
        should "need resolved after guest confirms" "[.needs[] | select(.id==$NEED) | .status] | .[0] | test(\"done|resolved|met|closed\")"
        api GET "$GC" "/tickets/$JID"
        should "job ticket closed" '(.status // .ticket.status) | test("done|closed|verified")'
    fi
fi
end_flow
