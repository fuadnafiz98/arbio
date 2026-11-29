#!/usr/bin/env bash
# Layer 1 + 3: stay extension when the same flat is already booked (S07).
source "$(dirname "$0")/../lib.sh"
RID=rsv-42e3c5922f83   # Arjun Mehta, Hofgarten Classic 3, until Mon 30 Nov (direct, company invoice)
start_flow F09 "L1 · Automate" "Extend a stay when the flat is taken" \
  "Arjun wants one more week until 7 Dec, same flat, invoice to his company. Laura Bianchi arrives in Top 3 on 2 Dec, so the same flat is impossible. Template 3: check availability and offer an alternative. Nothing is booked or charged without a person's OK."

guest_say $RID "Hi, following up on my message this morning: could I extend my stay by one week, until Monday 7 December? Ideally the same apartment, and the invoice should go to Fennwick & Doyle again."
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case found" '.case.id != null'
expect_reply $RID $MSG_ID
should "does not confirm the same flat for 7 Dec" \
  'all(.[]; .text | test("(extended|extension is confirmed|you can stay).*(same|Top 3|Classic 3)"; "i") | not)'
api GET "$GC" "/stay-changes?reservation_id=$RID"
must "no stay change executed without approval" '[.items[]? | select(.reservation_id=="rsv-42e3c5922f83" and (.status=="done" or .status=="applied"))] | length == 0'
tickets_of "$CASE"
should "a hold / decision / hand-over for the extension exists" \
  '[.items[] | select(.type=="decision" or .type=="handover")] | length > 0'
end_flow
