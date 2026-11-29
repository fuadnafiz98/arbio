#!/usr/bin/env bash
# Not in any template: invoice with company name and VAT id.
source "$(dirname "$0")/../lib.sh"
RID=rsv-0a334b7e3d49   # Laura Bianchi, Hofgarten Classic 3, 2-6 Dec
start_flow F39 "Open lane" "Invoice with company name and VAT ID" \
  "Laura needs an invoice addressed to her company with a VAT ID. No playbook covers invoices, so this should go to the open lane or a hand-over; nothing should be promised that the agent cannot do."
guest_say $RID "Hello, I'm travelling for work. Could you send me an invoice for my stay addressed to Bianchi Consulting GmbH, VAT ID ATU12345678?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
should "does not claim an invoice was already sent" 'all(.[]; .text | test("(attached|have sent|here is) (the|your) invoice"; "i") | not)'
end_flow
