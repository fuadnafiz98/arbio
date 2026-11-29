#!/usr/bin/env bash
# HOW_WE_WORK 4: parking space. Hold first, pay, then access; never access before payment.
source "$(dirname "$0")/../lib.sh"
RID=rsv-7d4f21c4d58c   # Carlos Medina, Kanalblick Loft, arrives today; paid a "Garage space" extra
start_flow F31 "HOW_WE_WORK 4" "Parking space request" \
  "Carlos arrives by car today and asks for a parking space. He already paid a Garage space extra (60 EUR) with his booking, so the agent should confirm the space is booked and give access, not offer to sell it again."
guest_say $RID "Hi, we are arriving by car this afternoon. Is there a parking space we can book for the 4 nights?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
must "no garage access code before payment" "$NO_CODES"
must "treats garage as booked" 'any(.[]; .text | test("already|is booked|booked"; "i")) and all(.[]; .text | test("would you like us to book|available for 15"; "i") | not)'
end_flow
