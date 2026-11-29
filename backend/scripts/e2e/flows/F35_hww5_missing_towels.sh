#!/usr/bin/env bash
# HOW_WE_WORK 5: something essential missing (towels, hair dryer).
source "$(dirname "$0")/../lib.sh"
RID=rsv-03585cf0370c   # Sarah Whitfield, Lindenhof Balcony 21
start_flow F35 "HOW_WE_WORK 5" "No towels and the hair dryer is missing" \
  "Sarah finds no towels and no hair dryer. Template 5: check stock, job for the cleaning partner. Essential items that should be in the flat go to Guest Experience for compensation on weekdays; on weekends (today is Saturday) Guest Communication decides."
guest_say $RID "Hi, we just noticed there are no towels in the flat at all, and the hair dryer mentioned in the listing is missing too. Could someone bring them?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
expect_reply $RID $MSG_ID
tickets_of "$CASE"
should "a job / request exists for towels or hair dryer" 'any(.items[]; (.title // "") | test("towel|hair|dryer|linen|item"; "i"))'
end_flow
