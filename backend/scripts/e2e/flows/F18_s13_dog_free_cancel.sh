#!/usr/bin/env bash
# Replay S13 (German): can I bring my dog? If not I want to cancel for free.
source "$(dirname "$0")/../lib.sh"
RID=rsv-972e641d2606   # Julia Brenner, Lindenhof Balcony 21 (maxPets 0), arrives 3 Dec
start_flow F18 "L1 · Replay S13" "Dog question and a free-cancellation request" \
  "Julia asks in German whether her small dog may come; Booking.com said 'pets on request'. The unit allows 0 pets and the building forbids dogs. At 12:00 she asks to cancel for free if not. The answer is no dog, in German, and the cancellation is not executed by the agent alone."

settle 1
CASE=$(case_of $RID); load_case "$CASE"
M=$(in_msg $RID "stornieren"); must "12:00 cancellation message arrived" '. != null' "${M:-null}"
expect_reply $RID "${M:-0}"
should "answer is in German" "$DE_TEXT"
should "says dogs are not allowed" 'any(.[]; .text | test("keine Hunde|nicht erlaubt|nicht gestattet|leider|no pets|not allowed"; "i"))'
api GET "$GC" "/stay-changes?reservation_id=$RID"
must "no cancellation executed by the agent alone" '[.items[]? | select(.reservation_id=="rsv-972e641d2606" and .kind=="cancel" and (.status=="done" or .status=="applied"))] | length == 0'
tickets_of "$CASE"
should "free cancellation waits for a decision / hand-over" '[.items[] | select(.type=="decision" or .type=="handover")] | length > 0'
end_flow
