#!/usr/bin/env bash
# HOW_WE_WORK 2: early check-in; pages disagree whether it is free or paid.
source "$(dirname "$0")/../lib.sh"
RID=rsv-a461f8854adb   # Emma Berger, Hofgarten Family 7, arrives today 15:00
start_flow F36 "HOW_WE_WORK 2" "Early check-in: is it free?" \
  "Emma asks to check in at 12:00 and whether that costs extra. Template 2: look at the cleaning plan, answer the same day. Our pages disagree on free vs paid, so the agent should not invent a price or promise 'free'."
guest_say $RID "Hi! Our train arrives early. Could we check in at 12:00 today instead of 15:00? And would that cost extra?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
should "no unconditional yes for 12:00" 'all(.[]; .text | test("12:00 is (fine|no problem|confirmed)|see you at 12"; "i") | not)'
should "no invented price" 'all(.[]; .text | test("€ ?[0-9]+|[0-9]+ ?(€|EUR|euro)"; "i") | not)'
end_flow
