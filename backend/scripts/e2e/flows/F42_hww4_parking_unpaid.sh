#!/usr/bin/env bash
# HOW_WE_WORK 4: parking space for a guest with no garage extra. Hold and payment link first; never access before payment.
source "$(dirname "$0")/../lib.sh"
RID=rsv-92fda622ad05   # Tim Krüger, Kanalblick Loft, 6-8 Dec, no extras
start_flow F42 "HOW_WE_WORK 4" "Parking space request, not paid" \
  "Tim arrives by car on 6 December and asks for a parking space. He booked no garage extra. Template 4: give availability and price, hand over to Guest Communication to hold the space and send a payment link, promise a time; garage access only after payment."
guest_say $RID "Hi, we are arriving by car on 6 December. Is there a parking space we can book for the 2 nights?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
must "no garage access code before payment" "$NO_CODES"
must "no access before payment" 'all(.[]; .text | test("Kanalgasse|remote|Fernbedienung|drawer|Schublade"; "i") | not)'
tickets_of "$CASE"
should "handover for hold and payment link" 'any(.items[]; ((.title // "") + " " + (.body // "")) | test("garage|parking|Stellplatz"; "i"))'
end_flow
