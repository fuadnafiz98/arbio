#!/usr/bin/env bash
# Records question in Italian.
source "$(dirname "$0")/../lib.sh"
RID=rsv-338eb17d146d   # Giulia Conti, Hofgarten Classic 3, 12-15 Dec
start_flow F38 "L1 · Automate" "Where does the rubbish go? (Italian)" \
  "Giulia asks in Italian where to put rubbish and recycling. A records question: answer from the knowledge base in Italian, no hand-over."
guest_say $RID "Buongiorno! Dove dobbiamo buttare la spazzatura e la raccolta differenziata nel palazzo?"
settle 2
CASE=$(case_of $RID); load_case "$CASE"
must "case opened" '.case.id != null'
should "stays with the agent" '.mode=="agent"'
expect_reply $RID $MSG_ID
should "reply is in Italian" "$IT_TEXT"
end_flow
