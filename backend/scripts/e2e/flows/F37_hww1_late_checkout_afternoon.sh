#!/usr/bin/env bash
# HOW_WE_WORK 1: late check-out into the afternoon (no new guest that day).
source "$(dirname "$0")/../lib.sh"
RID=rsv-03585cf0370c   # Sarah Whitfield, Lindenhof Balcony 21, leaves 29 Nov; next guest 3 Dec
start_flow F37 "HOW_WE_WORK 1" "Late check-out until 16:00" \
  "Sarah asks to leave at 16:00 tomorrow. Template 1: an afternoon late check-out works only when nobody arrives that day; then the day is blocked, the cleaning moved and the guest pays by link. Ask the cleaning partner before promising."
guest_say $RID "Hi, our flight tomorrow is in the evening. Could we stay in the apartment until 16:00 tomorrow?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case is agent-led" '.mode=="agent"'
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
should "no unconditional yes before the cleaning side" 'all(.[]; .text | test("16:00 is (fine|confirmed|no problem)"; "i") | not)'
end_flow
