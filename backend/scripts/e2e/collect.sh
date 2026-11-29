#!/usr/bin/env bash
# Snapshot everything the decision-tree report needs, via the API only.
#
#   collect.sh            all cases + global lists
#   collect.sh 3 7 12     only these cases + global lists (used between flows)
#
# Writes $OUT/cases/<id>/{case,messages,session,tickets}.json, $OUT/decisions/<id>.json,
# $OUT/faults/<id>.json and $OUT/global/*.json.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
FLOW=""   # collection calls are not logged into any flow
mkdir -p "$OUT/cases" "$OUT/decisions" "$OUT/faults" "$OUT/global"

get() { curl -sS -m 120 "$API$1" -H "X-Dev-Actor: $GC"; }

# Global lists first: they are cheap and tell us which cases exist.
get "/cases?limit=500" >"$OUT/global/cases.json"
get "/events?limit=1000" >"$OUT/global/events.json"
get "/faults?limit=200" >"$OUT/global/faults.json"
get "/admin" >"$OUT/global/admin.json"
get "/tickets?limit=1000" >"$OUT/global/tickets.json"
curl -sS -m 30 "$API/sim/state" -H "X-Dev-Actor: $SERVICE" >"$OUT/global/sim_state.json"

if (($#)); then ids=("$@"); else mapfile -t ids < <(jq -r '.items[].id' "$OUT/global/cases.json"); fi

for id in "${ids[@]}"; do
    d="$OUT/cases/$id"; mkdir -p "$d"
    get "/cases/$id" >"$d/case.json"
    get "/cases/$id/messages?limit=500" >"$d/messages.json"
    get "/tickets?case_id=$id&limit=300" >"$d/tickets.json"
    sid=$(jq -r '.session_id // empty' "$d/case.json")
    if [[ -n $sid ]]; then
        # Page through the transcript with after_seq.
        after=0; echo '[]' >"$d/session.json"
        while :; do
            page=$(get "/sessions/$sid/messages?limit=500&raw=true&after_seq=$after")
            jq -s '.[0] + (.[1].items // [])' "$d/session.json" - <<<"$page" >"$d/session.tmp" && mv "$d/session.tmp" "$d/session.json"
            next=$(jq -r '.next_after_seq // empty' <<<"$page")
            [[ -z $next || $next == "$after" ]] && break
            after=$next
        done
        # Every decision referenced by the transcript or the case head.
        for did in $(jq -r '[.[].decision_id] + [] | map(select(. != null)) | unique | .[]' "$d/session.json") \
                   $(jq -r '.latest_decisions[]?.id' "$d/case.json"); do
            [[ -s $OUT/decisions/$did.json ]] || get "/decisions/$did" >"$OUT/decisions/$did.json"
        done
    fi
done

for fid in $(jq -r '.items[]?.id' "$OUT/global/faults.json"); do
    get "/faults/$fid" >"$OUT/faults/$fid.json"
    fsid=$(jq -r '.session_id // empty' "$OUT/faults/$fid.json")
    [[ -n $fsid ]] && get "/sessions/$fsid/messages?limit=500&raw=true" | jq '.items' >"$OUT/faults/$fid.session.json"
done

if ((!$#)); then
    get "/rules?limit=500" >"$OUT/global/rules.json"
    get "/playbooks" >"$OUT/global/playbooks.json"
    get "/knowledge-fixes?limit=500" >"$OUT/global/knowledge_fixes.json"
    get "/payouts?limit=500" >"$OUT/global/payouts.json"
    get "/stay-changes?limit=500" >"$OUT/global/stay_changes.json"
    get "/metrics/summary" >"$OUT/global/metrics.json"
    get "/findings?limit=500" >"$OUT/global/findings.json"
fi
printf '%s    collected %d case(s)%s\n' "$c_dim" "${#ids[@]}" "$c_off" >&2
