"""Turn an E2E run directory into decision-tree data and an HTML report.

    python3 build_report.py OUT_DIR

Reads what run_all.sh / collect.sh wrote (flows/*.jsonl, cases/*, decisions/*,
faults/*, global/*, stream.sse) and writes:

    OUT_DIR/data.json      everything the page needs
    OUT_DIR/report.html    the page with data.json embedded (open it from disk)
    OUT_DIR/publish/       page + data.json side by side, for hosting

Each flow becomes a tree: flow -> case -> turn (one per triggering event) ->
route / rule gap / rules fired / model calls -> tool calls -> gate verdicts -> replies.
Only standard library; safe to run while the suite is still going.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "report_template.html"


def load(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def short(value, n: int = 240) -> str:
    if value is None:
        return ""
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def trim(obj, depth: int = 0, max_str: int = 400, max_list: int = 12):
    """Keep structure, cut long strings and lists; enough to read, small enough to ship."""
    if depth > 5:
        return short(obj, 120)
    if isinstance(obj, dict):
        return {k: trim(v, depth + 1, max_str, max_list) for k, v in list(obj.items())[:40]}
    if isinstance(obj, list):
        out = [trim(v, depth + 1, max_str, max_list) for v in obj[:max_list]]
        if len(obj) > max_list:
            out.append(f"… {len(obj) - max_list} more")
        return out
    if isinstance(obj, str) and len(obj) > max_str:
        return obj[: max_str - 1] + "…"
    return obj


# ------------------------------------------------------------------ flows


def read_flow(path: Path) -> dict:
    flow = {"checks": [], "http": [], "notes": [], "cases": [], "events": []}
    for line in path.read_text().splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        t = rec.get("type")
        if t == "meta":
            flow.update(
                id=rec["id"], layer=rec["layer"], title=rec["title"], story=rec["story"],
                sim_from=rec["sim_from"], wall_from=rec.get("wall_from"),
            )
        elif t == "end":
            flow.update(sim_to=rec["sim_to"], wall_to=rec.get("wall_to"))
        elif t == "check":
            flow["checks"].append({k: rec.get(k) for k in ("name", "level", "ok", "got")})
        elif t == "http":
            flow["http"].append(
                {k: rec.get(k) for k in ("label", "method", "path", "status", "ms", "actor")}
                | {"response": short(rec.get("response"), 900), "request": trim(rec.get("request"))}
            )
        elif t == "note":
            flow["notes"].append(rec["text"])
        elif t == "case" and rec["id"] not in flow["cases"]:
            flow["cases"].append(rec["id"])
        elif t == "event":
            flow["events"].append(rec["id"])
    musts = [c for c in flow["checks"] if c["level"] == "must"]
    shoulds = [c for c in flow["checks"] if c["level"] == "should"]
    if "sim_to" not in flow:
        flow["status"] = "running"
    elif any(not c["ok"] for c in musts):
        flow["status"] = "fail"
    elif any(not c["ok"] for c in shoulds):
        flow["status"] = "warn"
    else:
        flow["status"] = "pass"
    flow["counts"] = {
        "must_fail": sum(1 for c in musts if not c["ok"]),
        "should_warn": sum(1 for c in shoulds if not c["ok"]),
        "passed": sum(1 for c in flow["checks"] if c["ok"]),
        "total": len(flow["checks"]),
    }
    return flow


# ------------------------------------------------------------------ trees

WRITE_VERDICT = {"done": "done", "pending_approval": "pending", "refused": "refused"}


def decision_detail(out: Path, did) -> dict | None:
    if did is None:
        return None
    d = load(out / "decisions" / f"{did}.json")
    if not d or "error" in d:
        return {"id": did}
    perm = d.get("permission") or {}
    return {
        "id": did,
        "decided": d.get("decided"),
        "lane": d.get("lane"),
        "rule_ids": d.get("rule_ids") or [],
        "level": d.get("level"),
        "verdict": d.get("verdict"),
        "situation_type": d.get("situation_type"),
        "policy_version": d.get("policy_version"),
        "snapshot_hash": (d.get("snapshot_hash") or "")[:12],
        "permission": trim(perm, max_str=200),
        "rejected": trim(d.get("rejected") or [], max_str=200),
        "facts": trim(d.get("facts") or [], max_str=160, max_list=8),
        "args": trim(d.get("args"), max_str=300),
        "result": trim(d.get("result"), max_str=300),
        "undo_until": d.get("undo_until"),
        "undone_at": d.get("undone_at"),
    }


def tool_node(item: dict) -> dict:
    return {
        "name": item.get("tool") or "tool",
        "kind": "tool",
        "sub": short(item.get("args"), 90),
        "at": item.get("at"),
        "detail": {"args": trim(item.get("args"))},
        "children": [],
    }


def settle_tool(node: dict, result: dict, out: Path, stats: Counter) -> None:
    verdict = result.get("verdict") or "done"
    raw = result.get("raw") or {}
    node["verdict"] = verdict
    stats[f"verdict:{verdict}"] += 1
    if verdict == "read":
        node["kind"] = "read"
        node["detail"]["result"] = trim(raw, max_str=220, max_list=6)
        return
    dec = decision_detail(out, result.get("decision_id"))
    if node["kind"] != "nofit":
        node["kind"] = "write"
    node["detail"]["result"] = trim(raw, max_str=260)
    if dec:
        node["detail"]["decision"] = dec
        if dec.get("level"):
            stats[f"level:{dec['level']}"] += 1
        if dec.get("lane"):
            stats[f"lane:{dec['lane']}"] += 1
    level = (dec or {}).get("level") or raw.get("level")
    gate = {
        "name": {"done": "gate: done", "pending_approval": "gate: waits for a person",
                 "refused": "gate: refused"}.get(verdict, f"gate: {verdict}"),
        "kind": "gate-" + WRITE_VERDICT.get(verdict, "done"),
        "sub": " · ".join(
            x for x in (
                f"level {level}" if level else "",
                f"decision #{result.get('decision_id')}" if result.get("decision_id") else "",
                f"ticket #{raw.get('decision_ticket_id')}" if raw.get("decision_ticket_id") else "",
                short(raw.get("reason"), 80) if raw.get("reason") else "",
            ) if x
        ),
        "detail": {"decision": dec, "result": trim(raw, max_str=260)},
        "children": [],
    }
    node["children"].append(gate)


def build_turns(items: list[dict], out: Path, stats: Counter, flow_events: set[int],
                messages: list[dict]) -> list[dict]:
    turns: list[dict] = []
    cur = None
    for it in sorted(items, key=lambda x: x.get("seq") or 0):
        role = it.get("role")
        if role == "event":
            if cur and not cur["_body"]:
                cur["_events"].append(it)  # a burst: several events, one turn
                continue
            cur = {"_events": [it], "_body": []}
            turns.append(cur)
        else:
            if cur is None:
                cur = {"_events": [], "_body": []}
                turns.append(cur)
            cur["_body"].append(it)

    out_turns = []
    for idx, t in enumerate(turns):
        evs = t["_events"]
        first = evs[0] if evs else (t["_body"][0] if t["_body"] else {})
        text = " / ".join(short(e.get("text"), 160) for e in evs) or "(continued work)"
        m = re.match(r"\[(\w+)\]\s*(.*)", text)
        kind, body = (m.group(1), m.group(2)) if m else ("work", text)
        ev_ids = [e.get("event_id") for e in evs if e.get("event_id")]
        ours = any(e in flow_events for e in ev_ids)
        stats[f"event:{kind}"] += 1
        turn = {
            "name": body[:90] or kind,
            "kind": "turn",
            "event_kind": kind,
            "ours": ours,
            "at": first.get("at"),
            "sub": kind.replace("_", " "),
            "detail": {"event_ids": ev_ids, "text": text,
                       "by": [((e.get("raw") or {}).get("by")) for e in evs]},
            "children": [],
        }
        open_calls: list[dict] = []
        model_node = None
        rules_node = None
        lanes = set()
        for it in t["_body"]:
            role = it.get("role")
            if role == "summary":
                raw = it.get("raw") or {}
                if raw.get("rule_gap"):
                    lanes.add("constrained")
                    stats["rule_gap"] += 1
                    turn["children"].append({
                        "name": "rule gap",
                        "kind": "gap",
                        "sub": f"{raw.get('playbook_id')} · step {raw.get('step')}",
                        "detail": {"meaning": "No active rule matched this step, so the step "
                                   "drops to the constrained lane: the model picks among the "
                                   "step's tools. Logged so a rule can be proposed later.",
                                   **trim(raw)},
                        "children": [],
                    })
                else:
                    turn["children"].append({"name": "summary", "kind": "note",
                                             "sub": short(it.get("text"), 90),
                                             "detail": {"text": it.get("text")}, "children": []})
            elif role == "model":
                tier = it.get("tier")
                label = "offline policy" if tier == 0 else (it.get("model") or f"tier {tier}")
                stats[f"model:{label}"] += 1
                model_node = {
                    "name": label,
                    "kind": "model",
                    "sub": f"tier {tier} · {it.get('tokens_in') or 0}→{it.get('tokens_out') or 0} tok"
                    if tier else "deterministic, no LLM",
                    "detail": {"text": short(it.get("text"), 600),
                               "tool_calls": trim(((it.get("raw") or {}).get("tool_calls")))},
                    "children": [],
                }
                turn["children"].append(model_node)
            elif role == "tool_call":
                node = tool_node(it)
                stats[f"tool:{node['name']}"] += 1
                if node["name"] == "playbook_does_not_fit":
                    lanes.add("open")
                    node["kind"] = "nofit"
                (model_node["children"] if model_node else turn["children"]).append(node)
                open_calls.append(node)
            elif role == "tool_result":
                match = next((n for n in open_calls if n["name"] == it.get("tool")
                              and "verdict" not in n), None)
                if match is None:
                    # No model call before it: a rule fired and went straight to the gate.
                    match = tool_node(it)
                    stats[f"tool:{match['name']}"] += 1
                    if rules_node is None:
                        rules_node = {"name": "rules (code)", "kind": "rule",
                                      "sub": "rule lane: code acts, model only fills text",
                                      "detail": {}, "children": []}
                        turn["children"].append(rules_node)
                        lanes.add("rule")
                    rules_node["children"].append(match)
                settle_tool(match, it, out, stats)
                dec = (match["detail"].get("decision") or {})
                if dec.get("lane"):
                    lanes.add(dec["lane"])
                if dec.get("rule_ids") and rules_node is not None:
                    rules_node["detail"].setdefault("rule_ids", [])
                    rules_node["detail"]["rule_ids"] += dec["rule_ids"]
        # Calls the model chose that never got a result: the turn ended first.
        for n in open_calls:
            if "verdict" not in n:
                stats["call:never_ran"] += 1
                n["kind"] = "write"
                n["children"].append({
                    "name": "never executed", "kind": "gate-refused",
                    "sub": "no tool result: the turn ended (budget) before it ran",
                    "detail": {"meaning": "The model chose this call, but the transcript has no "
                               "result for it. The turn stopped first, usually because its "
                               "call/token budget was spent, which also hands the case to a person."},
                    "children": [],
                })
        # Outbound messages written between this turn and the next one.
        t0 = utc(turn["at"])
        nxt = next((x for x in turns[idx + 1:] if (x["_events"] or x["_body"])), None)
        t1 = utc(((nxt["_events"] or nxt["_body"])[0]).get("at")) if nxt else None
        for msg in messages:
            at = utc(msg.get("at"))
            if msg.get("direction") != "out" or not at or not t0 or at < t0 or (t1 and at >= t1):
                continue
            who = msg.get("sender_type") or "?"
            if who == "automation":
                continue
            turn["children"].append({
                "name": {"agent": "reply to guest", "staff": "staff wrote"}.get(who, f"{who} message"),
                "kind": "reply" if who == "agent" else "staffmsg",
                "sub": short(msg.get("text"), 110),
                "detail": {"text": msg.get("text"), "delivery": msg.get("delivery_status"),
                           "sender": msg.get("sender_name"), "at": msg.get("at")},
                "children": [],
            })
            stats[f"reply:{who}"] += 1
        turn["lanes"] = sorted(lanes) or (["none"] if not t["_body"] else ["constrained"])
        for ln in turn["lanes"]:
            stats[f"turnlane:{ln}"] += 1
        if not turn["children"]:
            turn["children"].append({"name": "no action", "kind": "note",
                                     "sub": "event recorded, nothing to do", "detail": {},
                                     "children": []})
        out_turns.append(turn)
    return out_turns


def in_window(item: dict, start: datetime | None, end: datetime | None) -> bool:
    at = utc(item.get("at"))
    if at is None or start is None:
        return True
    return start <= at and (end is None or at <= end)


def case_branch(out: Path, cid: int, flow: dict, stats: Counter) -> tuple[dict | None, list, dict]:
    base = out / "cases" / str(cid)
    case = load(base / "case.json", {}) or {}
    if not case or "case" not in case:
        return None, [], {}
    session = load(base / "session.json", []) or []
    msgs = (load(base / "messages.json", {}) or {}).get("items", [])
    start, end = utc(flow.get("sim_from")), utc(flow.get("sim_to"))
    items = [i for i in session if in_window(i, start, end)]
    turns = build_turns(items, out, stats, set(flow["events"]), msgs)
    head = case["case"]
    stay = case.get("stay") or {}
    needs = case.get("needs") or []
    node = {
        "name": f"case #{cid} · {stay.get('guest_name') or head.get('title')}",
        "kind": "case",
        "sub": f"{stay.get('unit_name') or ''} · {head.get('priority')} · band {head.get('rank_band')} · {case.get('mode')} mode",
        "detail": {
            "needs": [{k: n.get(k) for k in ("summary", "situation_type", "status", "lane",
                                             "step", "waiting_on", "flags")} for n in needs],
            "rank_reasons": head.get("rank_reasons"),
            "behind": head.get("behind_person_name") or head.get("behind_team"),
            "flags": head.get("flags"),
        },
        "children": turns,
    }
    convo = [
        {
            "at": m.get("at"), "dir": m.get("direction"), "who": m.get("sender_type"),
            "name": m.get("sender_name"), "text": m.get("text"),
            "status": m.get("delivery_status"), "in_window": in_window(m, start, end),
            "case": cid,
        }
        for m in msgs
    ]
    tks = (load(base / "tickets.json", {}) or {}).get("items", [])
    summary = {
        "id": cid,
        "guest": stay.get("guest_name") or head.get("title"),
        "unit": stay.get("unit_name"),
        "reservation": stay.get("reservation_id"),
        "language": stay.get("language"),
        "mode": case.get("mode"),
        "priority": head.get("priority"),
        "band": head.get("rank_band"),
        "rank_reasons": head.get("rank_reasons"),
        "needs": node["detail"]["needs"],
        "tickets": [
            {k: t.get(k) for k in ("id", "type", "kind", "title", "owner_type", "owner_ref",
                                   "owner_name", "status", "due_at", "planned_at")}
            for t in tks
        ],
        "promises": trim(case.get("promises") or [], max_str=200),
        "faults": [{k: f.get(k) for k in ("id", "title", "kind", "status", "eta_at", "eta_status",
                                          "owner_team")} for f in case.get("faults") or []],
    }
    return node, convo, summary


def fault_branches(out: Path, flow: dict, case_summaries: list[dict], stats: Counter) -> list:
    fids = {f["id"] for c in case_summaries for f in c.get("faults") or []}
    branches = []
    start, end = utc(flow.get("sim_from")), utc(flow.get("sim_to"))
    for fid in sorted(fids):
        session = load(out / "faults" / f"{fid}.session.json", []) or []
        items = [i for i in session if in_window(i, start, end)]
        if not items:
            continue
        f = load(out / "faults" / f"{fid}.json", {}) or {}
        branches.append({
            "name": f"fault #{fid} · {short(f.get('title') or f.get('symptom'), 50)}",
            "kind": "fault",
            "sub": f"{f.get('scope')} {f.get('scope_id')} · ETA {f.get('eta_at') or '?'} ({f.get('eta_status')})",
            "detail": {"impacts": trim(f.get("impacts")), "owner": f.get("owner_team")},
            "children": build_turns(items, out, stats, set(flow["events"]), []),
        })
    return branches


# ------------------------------------------------------------------ stream


def read_stream(path: Path) -> list[dict]:
    if not path.exists():
        return []
    items, cur = [], {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("event:"):
            cur["type"] = line[6:].strip()
        elif line.startswith("data:"):
            try:
                cur.update(json.loads(line[5:]))
            except ValueError:
                pass
        elif not line.strip() and cur:
            items.append({k: cur.get(k) for k in ("type", "at", "summary", "case_id", "id")})
            cur = {}
    return items


# ------------------------------------------------------------------ main


def main(out: Path) -> None:
    flows = [read_flow(p) for p in sorted((out / "flows").glob("F*.jsonl"))]
    flows = [f for f in flows if "id" in f]
    stats_all: Counter = Counter()
    for flow in flows:
        stats: Counter = Counter()
        branches, convo, cases = [], [], []
        for cid in flow["cases"]:
            node, c, summary = case_branch(out, cid, flow, stats)
            if node:
                branches.append(node)
                convo += c
                cases.append(summary)
        branches += fault_branches(out, flow, cases, stats)
        flow["tree"] = {
            "name": f"{flow['id']} · {flow['title']}",
            "kind": "flow",
            "sub": f"{flow['layer']} · sim {flow.get('sim_from', '')[11:16]}–{(flow.get('sim_to') or '…')[11:16]}",
            "detail": {"story": flow["story"]},
            "children": branches,
        }
        flow["conversation"] = sorted(convo, key=lambda m: m.get("at") or "")
        flow["case_summaries"] = cases
        flow["stats"] = dict(stats)
        stats_all.update(stats)

    sim_state = load(out / "global" / "sim_state.json", {}) or {}
    events = (load(out / "global" / "events.json", {}) or {}).get("items", [])
    notes = load(out / "notes.json", []) or []
    checks = [c for f in flows for c in f["checks"]]
    stream = read_stream(out / "stream.sse")
    data = {
        "run": {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "out": str(out),
            "sim_now": sim_state.get("now"),
            "wall_from": flows[0].get("wall_from") if flows else None,
            "wall_to": max((f.get("wall_to") or "" for f in flows), default=None),
            "complete": bool(flows) and all(f["status"] != "running" for f in flows)
            and len(flows) >= len(list((HERE / "flows").glob("F*.sh"))),
            "flows_planned": len(list((HERE / "flows").glob("F*.sh"))),
            "totals": {
                "flows": len(flows),
                "checks": len(checks),
                "passed": sum(1 for c in checks if c["ok"]),
                "must_fail": sum(1 for c in checks if c["level"] == "must" and not c["ok"]),
                "should_warn": sum(1 for c in checks if c["level"] == "should" and not c["ok"]),
                "by_status": dict(Counter(f["status"] for f in flows)),
            },
            "events": {
                "total": len(events),
                "by_status": dict(Counter(e.get("status") for e in events)),
                "by_kind": dict(Counter(e.get("kind") for e in events)),
                "stuck": [
                    {k: e.get(k) for k in ("id", "kind", "at", "case_ids")}
                    | {"text": short(e.get("text"), 90)}
                    for e in events if e.get("status") in ("processing", "failed")
                ],
            },
            "withheld": sim_state.get("withheld") or [],
            "notes": notes,
            "stream_count": len(stream),
            "stream_types": dict(Counter(s.get("type") for s in stream)),
        },
        "stats": dict(stats_all),
        "flows": flows,
    }
    blob = json.dumps(data, ensure_ascii=False, default=str)
    (out / "data.json").write_text(blob)
    if TEMPLATE.exists():
        page = TEMPLATE.read_text()
        embedded = page.replace(
            "/*__E2E_DATA__*/null", blob.replace("</", "<\\/")
        )
        (out / "report.html").write_text(embedded)
        pub = out / "publish"
        pub.mkdir(exist_ok=True)
        (pub / "report.html").write_text(page)
        shutil.copy(out / "data.json", pub / "data.json")
    t = data["run"]["totals"]
    print(
        f"flows {t['flows']}/{data['run']['flows_planned']}  checks {t['checks']}  "
        f"passed {t['passed']}  must-fail {t['must_fail']}  should-warn {t['should_warn']}  "
        f"data {len(blob) // 1024} KB -> {out / 'report.html'}"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "out" / "latest").resolve())
