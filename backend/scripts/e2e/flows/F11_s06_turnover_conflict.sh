#!/usr/bin/env bash
# Replay S06 (Vienna, German): late check-out vs early check-in on the same flat,
# a delayed cleaner and a beeping smoke detector. Pack events 10:15-10:45.
source "$(dirname "$0")/../lib.sh"
HOFF=rsv-20f03ee86992; BERG=rsv-a461f8854adb; UNIT=unt-7c8c5824772c
start_flow F11 "L3 · Replay S06" "Stay longer, come earlier (one flat, two families)" \
  "Hoffmann wants to stay until 13:00, Berger wants in at 09:00, the cleaner can only start at 12:00, and the smoke detector beeps. One joint decision for two families, answers in German, and a field-ops job for the detector."

advance_to "2026-11-28T10:50:00+01:00"
H=$(case_of $HOFF); B=$(case_of $BERG); note_case "$H"; note_case "$B"
M=$(in_msg $HOFF "13 Uhr bleiben"); expect_reply $HOFF "${M:-0}"
should "Hoffmann answered in German" "$DE_TEXT"
M=$(in_msg $BERG "müde|Hund"); expect_reply $BERG "${M:-0}"
should "Berger answered in German" "$DE_TEXT"
should "Berger is told *until when* (a time), never just 'please wait'" 'any(.[]; .text | test("[0-9]{1,2}[:.][0-9]{2}|Uhr"))'
api GET "$GC" "/tickets?unit=$UNIT&limit=200"
should "cleaning moved to the partner's 12:00 start" 'any(.items[]; (.planned_at // .due_at // "") | test("T11:00"))'
should "a smoke-detector job exists" 'any(.items[]; (.title // "") | test("smoke|Rauchmelder|detector"; "i"))'
load_case "$H"
should "late check-out handled on Hoffmann's case" '[.needs[].situation_type] | index("late_checkout_early_checkin")'
end_flow
