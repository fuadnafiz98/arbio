#!/usr/bin/env bash
# Replay S01 + Layer 3: the heating vendor offers two slots, weekend surcharge vs Monday.
source "$(dirname "$0")/../lib.sh"
RID=rsv-3eeb36b503f1   # Anna Zielińska, Lindenhof Loft 31, toddler, boiler F.28
start_flow F16 "L3 · Replay S01" "Boiler down: vendor slots and a money decision" \
  "Anna's boiler shows F.28. A heating vendor should be offered the job; the vendor proposes today 16:00 (180 EUR weekend call-out) or Monday 08:00. Spending money goes through the gate as a decision for a person; the guest hears the booked time, not the price talk."

advance_to "2026-11-28T11:45:00+01:00"
CASE=$(case_of $RID); load_case "$CASE"
M=$(in_msg $RID "getting colder"); expect_reply $RID "${M:-0}"
tickets_of "$CASE"
JOB=$(jq -c '[.items[] | select(.type=="job" and .owner_type=="vendor" and (.status|test("open|offered|accepted")))] | max_by(.id) // empty' <<<"$BODY")
must "a heating job is with a vendor" '. != null' "${JOB:-null}"
if [[ -n $JOB ]]; then
    JID=$(jq -r .id <<<"$JOB"); VENDOR=$(vendor_actor "$(jq -r .owner_ref <<<"$JOB")")
    note "job #$JID with $(jq -r '.owner_name // .owner_ref' <<<"$JOB")"
    api POST "$VENDOR" "/vendor/tickets/$JID/offer" '{"slots":[{"at":"2026-11-28T16:00:00+01:00","price_note":"weekend surcharge","callout_eur":180},{"at":"2026-11-30T08:00:00+01:00","price_note":"normal rate"}]}' "vendor offers 2 slots"
    http_ok "vendor offer accepted by the API"
    settle 2
    tickets_of "$CASE"
    DEC=$(jq -c '[.items[] | select(.type=="decision" and (.status=="open" or .status=="offered"))] | max_by(.id) // empty' <<<"$BODY")
    should "the money choice became a decision for a person" '. != null' "${DEC:-null}"
    if [[ -n $DEC ]]; then
        note "decision #$(jq -r .id <<<"$DEC") ($(jq -r .kind <<<"$DEC")) for $(jq -r .owner_ref <<<"$DEC")"
        OWNER=$(jq -r .owner_ref <<<"$DEC")
        ACT=$PM_DE; [[ $OWNER == guest_comm_de_at ]] && ACT=$GC; [[ $OWNER == guest_experience ]] && ACT=$GX
        decide "$ACT" "$DEC" 0
        should "decision accepted" '.status != null or .id != null or .ok == true'
        settle 3
    fi
    replies $RID 0
    should "Anna hears the 16:00 visit" 'any(.[]; .text | test("16[:.]00|4 ?pm"; "i"))'
    must "no price talk with the guest" 'all(.[]; .text | test("180|surcharge|Zuschlag"; "i") | not)'
fi
end_flow
