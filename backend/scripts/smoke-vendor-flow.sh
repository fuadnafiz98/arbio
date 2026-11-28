#!/usr/bin/env bash
set -euo pipefail

if [[ ${1:-} == --help ]]; then
    cat <<'HELP'
Usage: bash backend/scripts/smoke-vendor-flow.sh

Run make seed first, then start the backend with AUTH_MODE=dev,
SIM_MODE=true, and its background worker running. Use a fresh demo database.

The script sends a guest message, grants entry consent if the agent asks,
accepts the agent's vendor assignment, marks the job done with a vendor note,
and checks that the guest receives a new completion update.

Environment overrides
  API_URL            API base URL (default http://127.0.0.1:4000/api/v1)
  RESERVATION_ID     Seeded guest reservation (default rsv-42e3c5922f83)
  GUEST_MESSAGE      Guest message (default reports a broken washing machine)
  VENDOR_NOTE        Vendor's completion note
  VENDOR_PHOTO_URL   Optional photo URL if the ticket requires photo proof
  UPDATE_PATTERN     Case-insensitive jq regex for the final guest update
  WAIT_SECONDS       Timeout per stage (default 120)
  POLL_SECONDS       Poll interval (default 2)

Requires curl and jq. To save the log, append 2>&1 | tee vendor-flow.log.
HELP
    exit 0
fi
if (( $# )); then
    printf 'Unexpected arguments. Use --help for usage.\n' >&2
    exit 2
fi

api_url=${API_URL:-http://127.0.0.1:4000/api/v1}
reservation=${RESERVATION_ID:-rsv-42e3c5922f83}
guest_message=${GUEST_MESSAGE:-"Hi, the washing machine is broken and does not work. Please send a technician to repair it."}
vendor_note=${VENDOR_NOTE:-"I cleared the washing machine filter and ran a test cycle successfully. The washing machine is working again."}
update_pattern=${UPDATE_PATTERN:-'repair(ed| is complete)|fixed|completed|finished|resolved|\bdone\b|works? again|working (again|now)|now working|repariert|behoben|erledigt|funktioniert wieder'}
wait_seconds=${WAIT_SECONDS:-120}
poll_seconds=${POLL_SECONDS:-2}
run_id="vendor-smoke-$(date -u +%Y%m%dT%H%M%S)-$$"
admin='{"role":"admin","sub":"vendor-smoke-admin","team":"property_management_at"}'
case_id=
message_id=
event_id=

log() {
    local level=$1
    shift
    printf '[%s] [%-5s] %s\n' "$(date -u +%H:%M:%SZ)" "$level" "$*" >&2
}

api() {
    local method=$1 actor=$2 path=$3 response status body
    shift 3
    if ! response=$(curl -sS --connect-timeout 5 --max-time 20 \
        -X "$method" -H "X-Dev-Actor: $actor" -H 'Content-Type: application/json' \
        --write-out $'\n%{http_code}' "${api_url%/}$path" "$@"); then
        log ERROR "$method $path failed to connect or read the response"
        return 1
    fi
    status=${response##*$'\n'}
    body=${response%$'\n'*}
    if [[ $status != 2?? ]]; then
        log ERROR "$method $path returned HTTP $status"
        printf '%s\n' "$body" >&2
        return 1
    fi
    if [[ $method != GET ]]; then
        log HTTP "$method $path returned HTTP $status"
    fi
    printf '%s\n' "$body"
}

wait_for() {
    local description=$1 result started=$SECONDS
    local next_log=$(( started + 15 ))
    shift
    log WAIT "$description (up to ${wait_seconds}s)"
    while (( SECONDS - started < wait_seconds )); do
        result=$("$@") || return 1
        if [[ -n $result && $result != null ]]; then
            printf '%s\n' "$result"
            return 0
        fi
        if (( SECONDS >= next_log )); then
            log WAIT "Still waiting for $description ($(( SECONDS - started ))s elapsed)"
            next_log=$(( SECONDS + 15 ))
        fi
        sleep "$poll_seconds"
    done
    log ERROR "Timed out waiting for $description"
    return 1
}

fail() {
    log ERROR "$*"
    if [[ -n $event_id ]]; then
        api GET "$admin" '/events?kind=guest_message&limit=200' |
            jq --argjson id "$event_id" '.items[] | select(.id == $id) | {id, status, error, case_ids}' >&2 || true
    fi
    if [[ -n $case_id ]]; then
        log INFO "Case $case_id and latest agent decisions"
        api GET "$admin" "/cases/$case_id" | jq '{
            case: (.case | {id, status, mode}),
            needs: [.needs[] | {id, summary, status, lane, waiting_on}],
            pending, latest_decisions
        }' >&2 || true
        api GET "$admin" "/tickets?case_id=$case_id&limit=100" |
            jq '[.items[] | {id, title, owner_type, owner_name, status, source}]' >&2 || true
    fi
    if [[ -n $message_id ]]; then
        api GET "$guest" '/guest/messages?limit=500' |
            jq --argjson after "$message_id" \
                '[.items[] | select(.id > $after and .direction == "out") | {id, sender_type, text}]' >&2 || true
    fi
    exit 1
}

guest_reply() {
    local after=$1 pattern=$2
    api GET "$guest" '/guest/messages?limit=500' |
        jq -c --argjson after "$after" --arg pattern "$pattern" '
            [.items[] | select(.id > $after and .direction == "out" and .sender_type == "agent")
                      | select(.text | test($pattern; "i"))
                      | {id, at, text}] | min_by(.id)'
}

processed_event() {
    local kind=$1 id=$2 what=${3:-}
    api GET "$admin" "/events?kind=$kind&limit=200" |
        jq -c --arg kind "$kind" --argjson id "$id" --arg what "$what" --arg actor "$run_id" '
            first(.items[] |
                  select(if $kind == "guest_message" then .id == $id
                         else .refs.ticket_id == $id and .refs.what == $what and .refs.by == $actor end) |
                  select(.status == "done" or .status == "failed" or .status == "unlinked")) // null'
}

check_event() {
    local event=$1
    jq -e '.status == "done"' >/dev/null <<< "$event" || {
        jq '{id, status, error, case_ids}' >&2 <<< "$event"
        fail "Backend worker did not finish the event"
    }
    log INFO "$(jq -r '"Worker processed event \(.id) (\(.kind))"' <<< "$event")"
}

case_tickets() {
    api GET "$admin" "/tickets?case_id=$1&limit=100"
}

assignment_or_consent() {
    case_tickets "$case_id" |
        jq -c --arg reservation "$reservation" --argjson prior "$prior_tickets" --argjson consents "$answered_consents" '
            [.items[] | select(.source == "engine" and (.id as $id | $prior | index($id) | not)) |
             if .type == "job" and .owner_type == "vendor"
                 and (.status == "offered" or .status == "open") then {action: "job", ticket: .}
             elif .type == "decision" and .kind == "guest_consent" and .status == "open"
                 and .owner_type == "guest" and .owner_ref == $reservation
                 and .decision.consent_kind == "entry"
                 and (.decision.then.tool == "assign_vendor" or .decision.then.tool == "open_tickets")
                 and (.id as $id | $consents | index($id) | not)
                 then {action: "consent", ticket: .}
             else empty end] | min_by([.action != "job", .ticket.id])'
}

for command in curl jq; do
    command -v "$command" >/dev/null || fail "$command is required"
done
for value in "$wait_seconds" "$poll_seconds"; do
    [[ $value =~ ^[1-9][0-9]*$ ]] || fail "WAIT_SECONDS and POLL_SECONDS must be positive integers"
done
jq -en --arg pattern "$update_pattern" '("example" | test($pattern; "i")) | type == "boolean"' >/dev/null ||
    fail "UPDATE_PATTERN must be a valid jq regular expression"
guest=$(jq -cn --arg sub "${run_id}-guest" --arg id "$reservation" \
    '{role:"guest", sub:$sub, reservation_ids:[$id]}')

log INFO "Run $run_id against $api_url"
health=$(api GET "$guest" '/health') || fail "Backend health check failed"
log INFO "$(jq -r '"PostgreSQL=\(.db) ClickHouse=\(.clickhouse) clock=\(.clock_mode)"' <<< "$health")"
stay=$(api GET "$guest" '/guest') || fail "Seeded reservation $reservation is unavailable to the guest"
log INFO "$(jq -r '"Guest \(.guest_first_name) at \(.unit_name) (\(.reservation_id))"' <<< "$stay")"

# Exclude both seeded tickets and engine tickets from an earlier run.
previous_cases=$(api GET "$admin" "/cases?q=$reservation&limit=100") || fail "Could not list cases"
previous_case_ids=$(jq -r --arg rid "$reservation" '.items[] | select(.reservation_id == $rid) | .id' <<< "$previous_cases")
prior_tickets=$(
    for id in $previous_case_ids; do
        case_tickets "$id" | jq '.items[].id' || exit 1
    done | jq -sc .
) || fail "Could not take the ticket baseline"

log STEP "1/5 Guest sends a message"
log INFO "$guest_message"
body=$(jq -cn --arg text "$guest_message" --arg key "$run_id" '{text:$text, idem_key:$key}')
sent=$(api POST "$guest" '/guest/messages' --data "$body") || fail "Guest message submission failed"
message_id=$(jq -er '.message_id | numbers' <<< "$sent")
event_id=$(jq -er '.event_id | numbers' <<< "$sent")
log INFO "Guest message $message_id queued as event $event_id"
event=$(wait_for "guest event $event_id to finish" processed_event guest_message "$event_id") ||
    fail "Guest event was not processed. Check that the background worker is running"
case_id=$(jq -r '.case_ids[0] // empty' <<< "$event")
check_event "$event"
[[ -n $case_id ]] || fail "Guest event did not create or link a case"

log STEP "2/5 Agent replies to the guest on case $case_id"
reply=$(wait_for 'a new guest-visible agent reply' guest_reply "$message_id" '.') ||
    fail "The guest did not receive an agent reply"
log PASS "$(jq -r '"Agent message \(.id) at \(.at) — \(.text)"' <<< "$reply")"

log STEP "3/5 Agent assigns a new job to a vendor"
answered_consents='[]'
while :; do
    action=$(wait_for 'an offered vendor job or entry consent request' assignment_or_consent) ||
        fail "The agent did not offer a new vendor job"
    if [[ $(jq -r .action <<< "$action") == job ]]; then
        job=$(jq -c .ticket <<< "$action")
        break
    fi
    consent_id=$(jq -er '.ticket.id | numbers' <<< "$action")
    log INFO "$(jq -r '.ticket.decision.question' <<< "$action")"
    consent=$(api POST "$guest" "/guest/consents/$consent_id" --data '{"answer":"yes"}') ||
        fail "Guest entry consent failed"
    if ! jq -e '.status == "decided" and .stale != true' >/dev/null <<< "$consent"; then
        jq '{id, status, reason}' >&2 <<< "$consent"
        fail "Consent did not release the pending vendor action"
    fi
    log PASS "Guest granted entry consent on decision $consent_id"
    answered_consents=$(jq -c --argjson id "$consent_id" '. + [$id]' <<< "$answered_consents")
done
ticket_id=$(jq -er '.id | numbers' <<< "$job")
vendor_id=$(jq -er '.owner_ref | tonumber' <<< "$job")
log PASS "$(jq -r '"Job \(.id) offered to \(.owner_name // .owner_ref) — \(.title)"' <<< "$job")"
vendor=$(jq -cn --arg sub "$run_id" --argjson id "$vendor_id" '{role:"vendor", sub:$sub, vendor_id:$id}')
vendor_job=$(api GET "$vendor" "/vendor/tickets/$ticket_id") || fail "Vendor could not see the assigned job"
proof_type=$(jq -r '.proof_type // "none"' <<< "$vendor_job")
log INFO "Vendor can see job $ticket_id (proof type $proof_type)"
if [[ $proof_type == photo && -z ${VENDOR_PHOTO_URL:-} ]]; then
    fail "Job $ticket_id requires photo proof. Set VENDOR_PHOTO_URL for this scenario"
fi

log STEP "4/5 Vendor accepts the job and writes a completion note"
accepted=$(api POST "$vendor" "/vendor/tickets/$ticket_id/accept" --data '{}') ||
    fail "Vendor failed to accept job $ticket_id"
jq -e '.status == "accepted"' >/dev/null <<< "$accepted" || fail "Job was not accepted"
log PASS "Vendor accepted job $ticket_id"
event=$(wait_for "the worker to process acceptance of job $ticket_id" processed_event ticket_update "$ticket_id" accepted) ||
    fail "The vendor acceptance event was not processed"
check_event "$event"
thread=$(api GET "$guest" '/guest/messages?limit=500') || fail "Could not take the guest message baseline"
before_done=$(jq --argjson id "$message_id" '[.items[].id, $id] | max' <<< "$thread")
body=$(jq -cn --arg note "$vendor_note" --arg photo "${VENDOR_PHOTO_URL:-}" \
    '{note:$note, photos: (if $photo == "" then [] else [$photo] end)}')
log INFO "$vendor_note"
done_result=$(api POST "$vendor" "/vendor/tickets/$ticket_id/done" --data "$body") ||
    fail "Vendor failed to mark job $ticket_id done"
done_status=$(jq -er '.status | select(. == "proven" or . == "done_claimed")' <<< "$done_result")
detail=$(api GET "$admin" "/tickets/$ticket_id") || fail "Could not verify the completion note"
jq -e --arg note "$vendor_note" --arg actor "$run_id" \
    'any(.updates[]; .kind == "note" and .by == $actor and .body.note == $note)' >/dev/null <<< "$detail" ||
    fail "Vendor completion note was not found on job $ticket_id"
log PASS "Job $ticket_id is $done_status and the completion note was saved"
event=$(wait_for "the worker to process completion of job $ticket_id" processed_event ticket_update "$ticket_id" "$done_status") ||
    fail "The vendor completion event was not processed"
check_event "$event"

log STEP "5/5 Guest gets an agent update about the completed work"
update=$(wait_for 'a new guest-visible agent completion update' guest_reply "$before_done" "$update_pattern") ||
    fail "Job $ticket_id was marked done, but the guest did not receive an update matching UPDATE_PATTERN"
log PASS "$(jq -r '"Agent update \(.id) at \(.at) — \(.text)"' <<< "$update")"
log PASS "Vendor flow complete for case $case_id and job $ticket_id"
