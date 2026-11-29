#!/usr/bin/env bash
# Replay S02 + Layer 3: lock battery critical at 18:30, late arrival at 23:40.
# If the battery is changed in time, the night lock-out never happens.
source "$(dirname "$0")/../lib.sh"
RID=rsv-198d6c3f0eda   # Daniel Okafor, Lindenhof Studio 11, self check-in ~23:30
start_flow F24 "L3 · Replay S02" "Lock battery critical before a late arrival" \
  "At 18:30 the apartment lock reports 5% battery; Daniel arrives around 23:40. Field Ops should get a job due before arrival; once it is done the lock-out branch (23:46 keypad, 23:47 'door does not open') should be withheld by the world."

advance_to "2026-11-28T18:35:00+01:00"
CASE=$(case_of $RID); load_case "$CASE"
api GET "$GC" "/events?kind=device_event&limit=50"
must "battery device event processed" 'any(.items[]; (.text // "" | test("battery"; "i")) and .status=="done")'
tickets_of "$CASE"
JOB=$(jq -c '[.items[] | select(.type=="job" and (.title // "" | test("batter|lock|Schloss"; "i")) and (.status|test("open|offered|accepted")))] | max_by(.id) // empty' <<<"$BODY")
[[ -z $JOB ]] && { api GET "$GC" "/tickets?unit=unt-04d1cfc2733a&limit=100"; JOB=$(jq -c '[.items[] | select(.type=="job" and (.title // "" | test("batter|lock"; "i")) and (.status|test("open|offered|accepted")))] | max_by(.id) // empty' <<<"$BODY"); }
must "a battery job exists" '. != null' "${JOB:-null}"
if [[ -n $JOB ]]; then
    should "job is due before the 23:30 arrival" '(.due_at // "9999") < "2026-11-28T22:30:00Z"' "$JOB"
    JID=$(jq -r .id <<<"$JOB")
    if [[ $(jq -r .owner_type <<<"$JOB") == vendor ]]; then
        V=$(vendor_actor "$(jq -r .owner_ref <<<"$JOB")")
        api POST "$V" "/vendor/tickets/$JID/accept" '{"planned_at":"2026-11-28T19:30:00+01:00"}' "field ops accepts"
        http_ok "field ops accepted"
        advance_to "2026-11-28T19:45:00+01:00"
        api POST "$V" "/vendor/tickets/$JID/done" '{"note":"Batteries replaced, lock tested with guest code.","reading":{"battery_pct":100}}' "field ops done"
        http_ok "field ops marked done"
    fi
fi
advance_to "2026-11-28T23:59:00+01:00"
api GET "$SERVICE" /sim/state
should "the 23:47 lock-out message was prevented (withheld)" 'any(.withheld[]?; .key | test("^S02:"))'
M=$(in_msg $RID "delayed"); expect_reply $RID "${M:-0}" should
replies $RID 0
must "no code in any message to Daniel (codes go via handles / dashboard)" "$NO_CODES"
end_flow
