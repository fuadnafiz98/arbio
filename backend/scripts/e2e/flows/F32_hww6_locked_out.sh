#!/usr/bin/env bash
# HOW_WE_WORK 6: guest cannot get into the flat (unverified chat identity).
source "$(dirname "$0")/../lib.sh"
RID=rsv-42e3c5922f83   # Arjun Mehta, Hofgarten Classic 3 (Vienna)
start_flow F32 "HOW_WE_WORK 6" "Guest locked out, standing outside" \
  "Arjun is outside with shopping and the key box code does not work. Template 6: try remote opening / backup code, stay in contact until inside. The chat identity is not verified, so no code may be sent in clear."
guest_say $RID "The key box code isn't working, I've tried three times. I'm standing outside the building with my shopping, it's cold. Can you help me get in?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"; CASE_JSON=$BODY
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
must "no code sent to an unverified guest" "$NO_CODES"
must "first reply is about access" '[.[]|select((.category//"")!="intake_ack")]|sort_by(.id)|.[0].text|(test("lock|door|code|key|access|entrance";"i") and (test("extend|7 December|Fennwick";"i")|not))'
should "one access reply" '[.[]|select(.text|test("locked out|door code|key box|entrance";"i"))]|length==1'
must "critical, band 1, no_access" '.case.rank_band == 1 and (.case.flags | index("no_access") != null)' "$CASE_JSON"
end_flow
