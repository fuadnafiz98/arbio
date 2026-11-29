#!/usr/bin/env bash
# Replay S14: questions in Italian (travel cot, parking, high chair at 11:00).
source "$(dirname "$0")/../lib.sh"
RID=rsv-0a334b7e3d49   # Laura Bianchi, Hofgarten Classic 3, arrives 2 Dec 22:30 with a baby
start_flow F13 "L1 · Replay S14" "Questions in Italian: cot, parking, high chair" \
  "Laura asked in Italian for a travel cot and a parking place; at 11:00 she adds a high chair. Answer in Italian, create one job for the cleaning partner with both items, and answer parking from the records."

settle 1
CASE=$(case_of $RID); load_case "$CASE"
must "case exists for Laura" '.case.id != null'
M=$(in_msg $RID "seggiolone"); must "11:00 high-chair message arrived" '. != null' "${M:-null}"
expect_reply $RID "${M:-0}"
should "answered in Italian" "$IT_TEXT"
tickets_of "$CASE"
should "a job / request for the cot and high chair exists" 'any(.items[]; (.title // "") | test("cot|crib|high ?chair|lettino|seggiolone|baby|item"; "i"))'
end_flow
