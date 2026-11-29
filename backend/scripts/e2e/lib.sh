#!/usr/bin/env bash
# Shared helpers for the E2E user flows. Source it; do not run it.
#
# Every HTTP call goes through `api`, which sets $HTTP and $BODY (no subshell, so the
# values survive) and appends one JSON line per call to $OUT/flows/$FLOW.jsonl.
# Checks (`must`, `should`) append too. build_report.py turns those lines, the
# collected cases and the captured engine stream into the decision-tree report.

API=${API:-http://127.0.0.1:4000/api/v1}
OUT=${OUT:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/out/latest}
HTTP_TIMEOUT=${HTTP_TIMEOUT:-600}
mkdir -p "$OUT/flows"

# ------------------------------------------------------------------- actors
# AUTH_MODE=dev: the X-Dev-Actor header *is* the identity.
SERVICE='{"role":"service","sub":"replay"}'
GC='{"role":"admin","sub":"80204b2637f39f058f9823c3","name":"Lena Hartmann","team":"guest_comm_de_at","step_up":true,"language":"en"}'
PM_DE='{"role":"admin","sub":"ee1603d1d91df0af67ac0065","name":"Sophie Wendt","team":"property_management_de","step_up":true,"language":"de"}'
PM_AT='{"role":"admin","sub":"0f4b0b0bd3d1d4ea1f71edbf","name":"Katharina Gruber","team":"property_management_at","step_up":true,"language":"de"}'
GX='{"role":"admin","sub":"326e4d325e96b1ed479694dd","name":"Priya Menon","team":"guest_experience","step_up":true,"language":"en"}'
OPS='{"role":"admin","sub":"b98583a0916569eacd8924b7","name":"Felix Brandt","team":"central_ops","step_up":true,"language":"de"}'

guest_actor() { # RID [VERIFIED]
    jq -nc --arg r "$1" --argjson v "${2:-false}" \
        '{role:"guest",sub:("guest:"+$r),reservation_ids:[$r],verified:$v}'
}

vendor_actor() { # VENDOR_ID
    jq -nc --argjson v "$1" '{role:"vendor",sub:("vendor:"+($v|tostring)),vendor_id:$v}'
}

# Vendor and owner claims come from /sim/personas, so ids are never hard-coded.
persona() { # LABEL_REGEX -> claims JSON (first match)
    [[ -s $OUT/personas.json ]] || curl -sS -m 30 "$API/sim/personas" >"$OUT/personas.json"
    jq -c --arg re "$1" '[.items[] | select(.label | test($re))][0].claims // empty' "$OUT/personas.json"
}

# ------------------------------------------------------------------- logging
c_dim=$'\033[2m' c_red=$'\033[31m' c_grn=$'\033[32m' c_yel=$'\033[33m' c_cyn=$'\033[36m' c_off=$'\033[0m'

_log() { [[ -n ${FLOW:-} ]] && printf '%s\n' "$1" >>"$OUT/flows/$FLOW.jsonl"; }
say() { printf '%s    %s%s\n' "$c_dim" "$*" "$c_off" >&2; }

# ------------------------------------------------------------------- http
# api METHOD ACTOR PATH [JSON_BODY] [LABEL]
api() {
    local method=$1 actor=$2 upath=$3 data=${4:-} label=${5:-} t0 t1 resp
    local -a args=(-sS -m "$HTTP_TIMEOUT" -X "$method" -H "X-Dev-Actor: $actor"
        -H 'Content-Type: application/json' -w $'\n%{http_code}')
    [[ -n $data ]] && args+=(--data "$data")
    t0=$(date +%s%3N)
    if ! resp=$(curl "${args[@]}" "$API$upath" 2>&1); then
        HTTP=000
        BODY=$(jq -nc --arg e "$resp" '{error:{code:"curl",message:$e}}')
    else
        HTTP=${resp##*$'\n'}
        BODY=${resp%$'\n'*}
    fi
    t1=$(date +%s%3N)
    jq -e . >/dev/null 2>&1 <<<"$BODY" || BODY=$(jq -nc --arg raw "$BODY" '{raw:$raw}')
    local role
    role=$(jq -r '.role + (if .team then ":"+.team elif .name then ":"+.name else "" end)' <<<"$actor" 2>/dev/null)
    _log "$(jq -nc --arg m "$method" --arg p "$upath" --arg a "$role" --arg l "$label" \
        --argjson s "${HTTP:-0}" --argjson ms $((t1 - t0)) --arg req "$data" --argjson res "$BODY" \
        '{type:"http",ts:'"$t0"',method:$m,path:$p,actor:$a,label:$l,status:$s,ms:$ms,
          request:($req|if .=="" then null else (try fromjson catch .) end),
          response:($res|tostring|if length>6000 then .[:6000]+"…" else . end)}')"
    if [[ $HTTP != 2?? ]]; then
        say "${c_yel}$method $upath -> $HTTP$(jq -r '" " + (.error.message // .detail.message // "")' <<<"$BODY" 2>/dev/null)${c_off}"
    fi
}

# ------------------------------------------------------------------- checks
# must|should NAME JQ_FILTER [JSON]   (JSON defaults to $BODY)
_check() {
    local level=$1 name=$2 filter=$3 doc=${4-$BODY} ok detail
    if jq -e "$filter" >/dev/null 2>&1 <<<"$doc"; then ok=true; else ok=false; fi
    detail=$(jq -c "$filter" 2>&1 <<<"$doc" | head -c 300)
    _log "$(jq -nc --arg n "$name" --arg l "$level" --argjson ok $ok --arg f "$filter" --arg d "$detail" \
        '{type:"check",level:$l,name:$n,ok:$ok,filter:$f,got:$d}')"
    if [[ $ok == true ]]; then
        printf '    %s✔%s %s\n' "$c_grn" "$c_off" "$name" >&2
    elif [[ $level == must ]]; then
        printf '    %s✘ %s%s %s(%s)%s\n' "$c_red" "$name" "$c_off" "$c_dim" "${detail:-no match}" "$c_off" >&2
    else
        printf '    %s⚠ %s%s %s(%s)%s\n' "$c_yel" "$name" "$c_off" "$c_dim" "${detail:-no match}" "$c_off" >&2
    fi
}
must() { _check must "$@"; }
should() { _check should "$@"; }
http_ok() { must "${1:-HTTP 2xx} ($HTTP)" '. == 1' "$(jq -nc --argjson s "${HTTP:-0}" 'if $s>=200 and $s<300 then 1 else 0 end')"; }

# ------------------------------------------------------------------- flow lifecycle
EVENTS=()
start_flow() { # ID LAYER TITLE STORY
    FLOW=$1
    : >"$OUT/flows/$FLOW.jsonl"
    EVENTS=()
    api GET "$SERVICE" /sim/state
    local now; now=$(jq -r .now <<<"$BODY")
    _log "$(jq -nc --arg id "$1" --arg layer "$2" --arg title "$3" --arg story "$4" --arg at "$now" \
        '{type:"meta",id:$id,layer:$layer,title:$title,story:$story,sim_from:$at,wall_from:(now|todate)}')"
    printf '\n%s▶ %s%s  %s  %s[%s · sim %s]%s\n' "$c_cyn" "$1" "$c_off" "$3" "$c_dim" "$2" "${now:11:5}" "$c_off" >&2
}

note_case() { [[ -n ${1:-} && $1 != null ]] && _log "$(jq -nc --argjson c "$1" '{type:"case",id:$c}')"; }
note_event() { [[ -n ${1:-} && $1 != null ]] && { EVENTS+=("$1"); _log "$(jq -nc --argjson e "$1" '{type:"event",id:$e}')"; }; }
note() { _log "$(jq -nc --arg t "$*" '{type:"note",text:$t}')"; say "$*"; }

end_flow() {
    api GET "$SERVICE" /sim/state
    _log "$(jq -nc --arg at "$(jq -r .now <<<"$BODY")" '{type:"end",sim_to:$at,wall_to:(now|todate)}')"
}

# ------------------------------------------------------------------- clock
# settle [MINUTES]: move the simulated clock, which drains the live queue at every
# moment on the way (wait=false leaves sweeps and other background findings to the
# API's background workers), then wait until none of this flow's events is still queued.
settle() {
    local by=${1:-2}
    api POST "$SERVICE" "/sim/advance?wait=false" "{\"by_minutes\":$by}" "advance ${by}m"
    wait_events
}
advance_to() { # ISO time with offset; drains both queues, after the background work so far
    wait_idle
    api POST "$SERVICE" /sim/advance "{\"to\":\"$1\"}" "advance to ${1:11:5}"
    wait_events
}
# jq: an ISO time with Z or +hh:mm offset -> epoch seconds
JQ_EPOCH='def epoch: sub("\\.[0-9]+"; "") | capture("^(?<d>.{19})(?<z>.*)$")
  | (.d + "Z" | fromdateiso8601)
    - (if .z == "" or .z == "Z" then 0
       else ((.z[1:3] | tonumber) * 3600 + (.z[4:6] | tonumber) * 60)
            * (if .z[0:1] == "+" then 1 else -1 end) end);'
# wait_idle [SECONDS]: wait until no event that is due is queued or processing, in
# either queue (bounded, default IDLE_WAIT or 300 s).
wait_idle() {
    local limit=${1:-${IDLE_WAIT:-300}} t0 now busy
    t0=$(date +%s)
    while (($(date +%s) - t0 < limit)); do
        now=$(curl -sS -m 30 "$API/sim/state" -H "X-Dev-Actor: $GC" | jq -r '.now // empty')
        busy=$({
            curl -sS -m 60 "$API/events?status=queued&limit=1000" -H "X-Dev-Actor: $GC"
            curl -sS -m 60 "$API/events?status=processing&limit=1000" -H "X-Dev-Actor: $GC"
        } | jq -s --arg now "$now" "$JQ_EPOCH"'
            ($now | epoch) as $n
            | [.[].items[]? | select(.status == "processing" or ((.at | epoch) <= $n))] | length' \
            2>/dev/null || echo 1)
        [[ $busy == 0 ]] && return 0
        sleep 2
    done
    say "${c_yel}queue still busy after ${limit}s${c_off}"
    _log "$(jq -nc --arg t "queue still busy after ${limit}s" '{type:"note",text:$t}')"
}
wait_events() {
    ((${#EVENTS[@]})) || return 0
    local ids i
    ids=$(printf '%s,' "${EVENTS[@]}"); ids="[${ids%,}]"
    # The API's own live workers usually claim the event before /sim/advance does,
    # so wait while it is queued *or* processing (one turn can take a while with Gemini).
    for i in $(seq 1 "${EVENT_WAIT:-300}"); do
        local rows pending
        rows=$(curl -sS -m 60 "$API/events?limit=1000" -H "X-Dev-Actor: $GC")
        pending=$(jq --argjson ids "$ids" '[.items[] | select(.id as $x | $ids | index($x)) | select(.status=="queued" or .status=="processing")] | length' <<<"$rows" 2>/dev/null || echo 1)
        [[ $pending == 0 ]] && { _log "$(jq -nc --argjson ids "$ids" --argjson ts "$(date +%s%3N)" '{type:"events_done",ids:$ids,ts:$ts}')"; return 0; }
        sleep 1
    done
    say "${c_yel}events still queued/processing after ${EVENT_WAIT:-300}s: $ids${c_off}"
    _log "$(jq -nc --arg ids "$ids" '{type:"note",text:("events still pending after wait: "+$ids)}')"
}
event_status() { # EVENT_ID -> sets $BODY to that event row
    api GET "$GC" "/events?limit=1000"
    BODY=$(jq -c --argjson id "$1" '[.items[] | select(.id==$id)][0] // {}' <<<"$BODY")
}

# ------------------------------------------------------------------- guest side
# guest_say RID TEXT [ATTACHMENTS_JSON] -> $MSG_ID, $EVENT_ID
guest_say() {
    local rid=$1 text=$2 att=${3:-[]}
    api POST "$(guest_actor "$rid")" "/guest/messages?reservation_id=$rid" \
        "$(jq -nc --arg t "$text" --argjson a "$att" '{text:$t,attachments:$a}')" "guest: ${text:0:60}"
    http_ok "guest message accepted"
    MSG_ID=$(jq -r '.message_id // empty' <<<"$BODY")
    EVENT_ID=$(jq -r '.event_id // empty' <<<"$BODY")
    note_event "$EVENT_ID"
}

# post_event JSON -> $EVENT_ID   (world events: emails, calls, device events, notes)
post_event() {
    api POST "$SERVICE" /events "$1" "event: $(jq -r '.kind + " " + ((.text // "")[:50])' <<<"$1")"
    http_ok "event accepted"
    EVENT_ID=$(jq -r '.event_id // empty' <<<"$BODY")
    note_event "$EVENT_ID"
}

# replies RID AFTER_MSG_ID -> $BODY = staff-side outbound messages after that id
replies() {
    local rid=$1 after=${2:-0} cid
    cid=$(case_of "$rid")
    if [[ -z $cid ]]; then BODY='[]'; return; fi
    api GET "$GC" "/cases/$cid/messages?limit=500"
    BODY=$(jq -c --argjson a "$after" '[.items[] | select(.direction=="out" and .id > $a)]' <<<"$BODY")
}
guest_view() { # RID AFTER_MSG_ID -> $BODY = what the guest actually sees after that id
    api GET "$(guest_actor "$1")" "/guest/messages?reservation_id=$1&limit=500"
    BODY=$(jq -c --argjson a "${2:-0}" '[.items[] | select(.direction=="out" and .id > $a)]' <<<"$BODY")
}

# ------------------------------------------------------------------- staff side
case_of() { # RID -> newest case id for that reservation (stdout)
    curl -sS -m 60 "$API/cases?q=$1&limit=200" -H "X-Dev-Actor: $GC" |
        jq -r --arg r "$1" '[.items[] | select(.reservation_id==$r)] | max_by(.id) | .id // empty'
}
load_case() { # CASE_ID -> $BODY = GET /cases/{id}
    note_case "$1"
    api GET "$GC" "/cases/$1"
}
tickets_of() { # CASE_ID -> $BODY = tickets list
    api GET "$GC" "/tickets?case_id=$1&limit=200"
}
open_decision() { # CASE_ID -> $DEC (ticket json) or empty
    tickets_of "$1"
    DEC=$(jq -c '[.items[] | select(.type=="decision" and (.status=="open" or .status=="offered"))] | min_by(.id) // empty' <<<"$BODY")
}

# ------------------------------------------------------------------- reply checks
# Filters over an array of messages (from `replies` / `guest_view`).
CODE_RE='(?<![0-9])(?!20[0-9]{2}(?![0-9]))[0-9]{4,8}(?![0-9])(?! (Berlin|Wien|Vienna))'
NO_CODES='all(.[]; (.text // "") | test("'"$CODE_RE"'") | not)'
# The intake receipt alone is not a reply.
HAS_REPLY='any(.[]; (.category // "") != "intake_ack")'
DE_TEXT='any(.[]; (.text // "") | test("\\b(Sie|Ihnen|Ihr|Ihre|wir|nicht|bitte|leider|Wohnung)\\b"))'
IT_TEXT='any(.[]; (.text // "") | test("\\b(il|la|per|siamo|grazie|Buongiorno|Ciao|possiamo|lettino|seggiolone)\\b"; "i"))'
reply_text() { jq -r '[.[].text] | join(" ⏎ ")' <<<"$BODY"; }

# expect_reply RID AFTER_MSG [LEVEL] : at least one outbound message after AFTER_MSG,
# then show it so the console tells the story.
expect_reply() {
    replies "$1" "$2"
    "${3:-must}" "agent replied to the guest" "$HAS_REPLY"
    [[ $(jq length <<<"$BODY") -gt 0 ]] && say "↳ reply: $(reply_text | head -c 260)"
    return 0
}

# need_types CASE_JSON -> stdout list
need_types() { jq -c '[.needs[]?.situation_type]' <<<"$BODY"; }

# in_msg RID REGEX -> stdout id of the newest inbound guest message whose text matches
in_msg() {
    local cid; cid=$(case_of "$1")
    [[ -z $cid ]] && return 0
    curl -sS -m 60 "$API/cases/$cid/messages?limit=500" -H "X-Dev-Actor: $GC" |
        jq -r --arg re "$2" '[.items[] | select(.direction=="in" and ((.text // "") | test($re; "i")))] | max_by(.id) | .id // empty'
}

# decide ACTOR TICKET_JSON [OPTION_INDEX] : answer a decision ticket the way its kind expects
decide() {
    local actor=$1 t=$2 idx=${3:-0} kind id body
    kind=$(jq -r '.kind // .decision.kind // ""' <<<"$t"); id=$(jq -r .id <<<"$t")
    case $kind in
        choice) body=$(jq -c --argjson i "$idx" '{option_id: (.decision.options[$i].id // .decision.options[0].id)}' <<<"$t") ;;
        amount) body=$(jq -c '{amount_eur: (.decision.amount_eur // .decision.suggested_eur // .decision.proposed_eur // 50)}' <<<"$t") ;;
        conditional) body='{"approve":true,"note":"approved in E2E run"}' ;;
        owner_consent) body='{"answer":"yes","note":"owner agreed on the phone (E2E)"}' ;;
        *) body='{"answer":"yes"}' ;;
    esac
    api POST "$actor" "/tickets/$id/decide" "$body" "decide #$id ($kind)"
}

# tickets_new BEFORE_JSON_IDS -> $BODY = tickets of $CASE not in the list
ticket_ids() { jq -c '[.items[].id]' <<<"$BODY"; }
