"""What the assist panel and the case card know about a case (plan sections 20 and 26).

Everything here reads records and computes items; nothing changes a record. The panel
(``panel.py``) stores the items, the case API shows the three-line card (what is owed
and by when, what to do next, what not to say), and the staff message endpoint checks a
person's text against ``staff_brief``: everything the person was shown is licensed.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from app.cases.service import BERLIN, first_reply_due, stay_phase, update_every
from app.db.models import (
    OPEN_TICKET_STATUSES,
    agent_sessions,
    emails,
    faults,
    impacts,
    knowledge_chunks,
    messages,
    needs,
    promises,
    reply_drafts,
    reservations,
    ticket_links,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.facts.store import facts_for
from app.messages.store import guest_thread
from app.replies.brief import Brief, Point
from app.replies.checks import parse_iso
from app.replies.phrases import fmt_when, team_name

CLOSED_TICKETS = ("proven", "cancelled", "decided", "expired", "declined")
_STOP = {
    "the", "and", "you", "are", "can", "there", "this", "that", "with", "for", "our", "not",
    "was", "have", "has", "what", "when", "where", "how", "does", "did", "any", "will",
    "would", "could", "should", "they", "them", "their", "from", "still", "too", "also",
    "very", "just", "about", "please", "thanks", "thank", "hello", "hi", "und", "der", "die",
    "das", "ist", "nicht", "wir", "ihr", "ich", "sie", "mit", "für", "auf", "ein", "eine",
    "noch", "auch", "kann", "gibt", "wie", "wann", "bitte", "danke", "hallo", "let",
    "now", "but", "all", "out", "get", "got", "its", "it's", "we're", "here", "minute",
    "minutes", "hour", "hours", "day", "days", "today", "tomorrow", "time", "run",
    "update", "like", "want", "need", "going", "before", "after", "heute", "morgen",
}  # fmt: skip
GENERIC_VALUES = {"unknown", "none", "yes", "true", "false", "operational", "out_of_order"}
WHAT_WORDS = (
    (r"heiz|heat|radiator", "heating"),
    (r"warmwasser|hot water|warm water", "hot water"),
    (r"(?<!warm)wasser\b|\bwater\b", "water"),
    (r"strom|electric|power", "electricity"),
    (r"aufzug|\blift\b|elevator", "lift"),
)


@dataclass
class CaseContext:
    case: Row
    now: datetime
    rsv: Row | None = None
    unit: Row | None = None
    needs: list[Row] = field(default_factory=list)
    faults: list[dict[str, Any]] = field(default_factory=list)
    building_faults: list[Row] = field(default_factory=list)
    tickets: list[Row] = field(default_factory=list)
    promises: list[Row] = field(default_factory=list)
    facts: list[dict[str, Any]] = field(default_factory=list)
    ontology_warnings: list[dict[str, Any]] = field(default_factory=list)
    ontology_contacts: list[dict[str, Any]] = field(default_factory=list)
    emails: list[Row] = field(default_factory=list)
    cited: set[str] = field(default_factory=set)
    thread: list[Row] = field(default_factory=list)
    session_id: int | None = None
    phase: str = "during_stay"
    first_reply_minutes_due: datetime | None = None
    update_minutes: int | None = None

    @property
    def first_name(self) -> str:
        if self.rsv and self.rsv["guest_first_name"]:
            return self.rsv["guest_first_name"]
        return (self.case["title"] or "the guest").split(" ")[0]

    @property
    def language(self) -> str:
        return (self.case["language"] or (self.rsv["language"] if self.rsv else None) or "en")[:2]

    @property
    def open_needs(self) -> list[Row]:
        return [n for n in self.needs if n["status"] == "open"]

    @property
    def open_promises(self) -> list[Row]:
        return [p for p in self.promises if p["status"] == "open"]

    @property
    def open_tickets(self) -> list[Row]:
        return [t for t in self.tickets if t["status"] in OPEN_TICKET_STATUSES]

    @property
    def scope_ids(self) -> list[str]:
        if not self.unit:
            return []
        return [
            x
            for x in (
                self.unit["resource_id"],
                self.unit["building_id"],
                self.unit["property_id"],
            )
            if x
        ]

    @property
    def last_in(self) -> Row | None:
        ins = [m for m in self.thread if m["direction"] == "in"]
        return ins[-1] if ins else None

    @property
    def last_out(self) -> Row | None:
        outs = [
            m for m in self.thread if m["direction"] == "out" and m["sender_type"] != "automation"
        ]
        outs = outs or [m for m in self.thread if m["direction"] == "out"]
        return outs[-1] if outs else None

    @property
    def guest_waiting(self) -> bool:
        last_in, last_out = self.last_in, self.last_out
        return bool(last_in and (last_out is None or last_out["at"] < last_in["at"]))


# ----------------------------------------------------------------------------- loading


async def case_tickets(tx: Tx, case_id: int) -> list[Row]:
    linked = await tx.scalars(
        tx.select_cols(ticket_links, ticket_links.c.ticket_id).where(
            ticket_links.c.subject_type == "case", ticket_links.c.subject_id == case_id
        )
    )
    return await tx.all(
        tx.select(
            tickets,
            sa.or_(
                tickets.c.case_id == case_id,
                tickets.c.id.in_(list(linked) or [0]),
                tickets.c.case_ids.any(case_id),
            ),
        ).order_by(tickets.c.id)
    )


async def linked_faults(tx: Tx, case: Row, case_needs: list[Row]) -> list[dict[str, Any]]:
    where = [impacts.c.case_id == case["id"]]
    if case["reservation_id"]:
        where.append(impacts.c.reservation_id == case["reservation_id"])
    imps = await tx.all(tx.select(impacts, sa.or_(*where)))
    states = {i["fault_id"]: i["state"] for i in imps}
    ids = set(states) | {n["fault_id"] for n in case_needs if n["fault_id"]}
    if not ids:
        return []
    rows = await tx.all(tx.select(faults, faults.c.id.in_(ids)).order_by(faults.c.id))
    return [{**dict(r), "state": states.get(r["id"], "linked")} for r in rows]


async def load_context(tx: Tx, services: Any, case: Row) -> CaseContext:
    now = services.now()
    ctx = CaseContext(case=case, now=now)
    if case["reservation_id"]:
        ctx.rsv = await tx.get(reservations, case["reservation_id"])
    unit_id = case["unit_id"] or (ctx.rsv["unit_id"] if ctx.rsv else None)
    ctx.unit = await tx.get(units, unit_id) if unit_id else None
    ctx.needs = await tx.all(tx.select(needs, needs.c.case_id == case["id"]).order_by(needs.c.id))
    ctx.faults = await linked_faults(tx, case, ctx.needs)
    ctx.tickets = await case_tickets(tx, case["id"])
    ctx.promises = await tx.all(
        tx.select(promises, promises.c.case_id == case["id"]).order_by(promises.c.due_at)
    )
    subjects = ctx.scope_ids + ([case["reservation_id"]] if case["reservation_id"] else [])
    subjects += [f"fault:{f['id']}" for f in ctx.faults]
    ctx.facts = await facts_for(tx, subjects)
    from app.ontology import ground as ontology_ground

    ont_sig = await ontology_ground.assist_signals(
        tx,
        ctx.unit,
        fault_families=[f["family"] for f in ctx.faults if f.get("family")],
    )
    ctx.ontology_warnings = ont_sig["warnings"]
    ctx.ontology_contacts = ont_sig["contacts"]
    linked_ids = {f["id"] for f in ctx.faults}
    if ctx.scope_ids:
        ctx.emails = await tx.all(
            tx.select(emails, emails.c.scope_id.in_(ctx.scope_ids)).order_by(
                emails.c.received_at.desc()
            )
        )
        ctx.building_faults = [
            f
            for f in await tx.all(
                tx.select(faults, faults.c.scope_id.in_(ctx.scope_ids), faults.c.status == "open")
            )
            if f["id"] not in linked_ids
        ]
    ctx.cited = await _cited(tx, case, ctx.faults)
    if case["reservation_id"]:
        ctx.thread = await guest_thread(tx, case["reservation_id"])
    else:
        ctx.thread = await tx.all(
            tx.select(messages, messages.c.case_id == case["id"]).order_by(messages.c.at)
        )
    session = await tx.first(
        tx.select(
            agent_sessions,
            agent_sessions.c.subject_type == "case",
            agent_sessions.c.subject_id == case["id"],
        )
    )
    ctx.session_id = session["id"] if session else None
    ctx.phase = stay_phase(ctx.rsv, now)
    ctx.update_minutes = update_every(services, ctx.phase) or 60
    if ctx.last_in is not None:
        ctx.first_reply_minutes_due = first_reply_due(services, ctx.phase, ctx.last_in["at"])
    return ctx


async def _cited(tx: Tx, case: Row, linked: list[dict[str, Any]]) -> set[str]:
    out = {str(f["source_ref"]).removeprefix("eml:") for f in linked if f.get("source_ref")}
    briefs = await tx.scalars(
        tx.select_cols(reply_drafts, reply_drafts.c.brief).where(
            reply_drafts.c.case_id == case["id"], reply_drafts.c.status == "sent"
        )
    )
    for b in briefs:
        for m in re.finditer(r"eml:([0-9a-f-]{36})", json.dumps(b)):
            out.add(m.group(1))
    return out


# ----------------------------------------------------------------------------- small helpers


def hhmm(value: datetime | None) -> str:
    return value.astimezone(BERLIN).strftime("%H:%M") if value else ""


def when_text(value: datetime | None, now: datetime) -> str:
    if not value:
        return ""
    return fmt_when(value.isoformat(), "en", now) or ""


def what_of(text: str | None) -> str:
    low = (text or "").lower()
    found = [name for rx, name in WHAT_WORDS if re.search(rx, low)]
    if "hot water" in found and "water" in found:
        found.remove("water")
    if found == ["heating", "hot water"]:
        return "heating and hot water"
    return " and ".join(found) if found else (text or "the problem").strip().rstrip(".").lower()


def round_up(value: datetime, minutes: int = 5) -> datetime:
    local = value.astimezone(BERLIN).replace(second=0, microsecond=0)
    extra = (-local.minute) % minutes
    return local + timedelta(minutes=extra)


def next_update_at(ctx: CaseContext) -> datetime:
    """When the guest hears from us next: an open promise or deadline, else the update rhythm."""
    now = ctx.now
    cands = [p["due_at"] for p in ctx.open_promises if p["due_at"] and p["due_at"] > now]
    if ctx.case["next_update_due_at"] and ctx.case["next_update_due_at"] > now:
        cands.append(ctx.case["next_update_due_at"])
    if cands:
        return min(cands)
    return round_up(now + timedelta(minutes=ctx.update_minutes or 60))


def digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ----------------------------------------------------------------------------- email notices

_DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
_WINDOW_RE = re.compile(
    r"\b(?:von|from)\s+(\d{1,2}[:.]\d{2})\s*(?:uhr\s*)?(?:bis|to|until)\s+(?:ca\.?\s*|about\s*|"
    r"etwa\s*)?(\d{1,2}[:.]\d{2})",
    re.I,
)
_FROM_RE = re.compile(r"^\s*(?:Von|From):\s*(.+)$", re.M)


def email_notice(email: Row, now: datetime) -> dict[str, Any] | None:
    """A building notice in an email that applies today: what is off, until when, who says."""
    body = email["body"] or ""
    today = now.astimezone(BERLIN).date()
    days = {
        date(int(y), int(m), int(d))
        for d, m, y in _DATE_RE.findall(body)
        if 1 <= int(m) <= 12 and 1 <= int(d) <= 31
    }
    if today not in days:
        return None
    window = _WINDOW_RE.search(body)
    if not window:
        return None
    start, end = (t.replace(".", ":") for t in window.groups())
    sender = _FROM_RE.search(body)
    source = (
        sender.group(1).strip() if sender else (email["from_name"] or "the building management")
    )
    until = datetime.combine(today, datetime.strptime(end, "%H:%M").time(), BERLIN)
    begin = datetime.combine(today, datetime.strptime(start, "%H:%M").time(), BERLIN)
    return {
        "email_id": email["id"],
        "what": what_of(f"{email['subject']} {body}"),
        "from": begin.isoformat(),
        "until": until.isoformat(),
        "source": source,
        "subject": email["subject"],
        "ongoing": begin <= now < until,
    }


def notices(ctx: CaseContext) -> list[dict[str, Any]]:
    out = []
    for e in ctx.emails:
        n = email_notice(e, ctx.now)
        if n and n["until"] > ctx.now.isoformat():
            out.append(n)
    return out


# ----------------------------------------------------------------------------- next action


def next_action(ctx: CaseContext) -> dict[str, Any]:
    """Who owes the next step and by when (plan section 20)."""
    case, first = ctx.case, ctx.first_name
    person = case["behind_person_name"] if case["mode"] == "person" else None
    owner = person or "agent"
    owner_type = "person" if person else "agent"
    subject = "You owe" if person else "The agent owes"
    cands: list[tuple[datetime, str, list[dict[str, Any]]]] = []
    refs: list[dict[str, Any]] = [{"type": "case", "ref": case["id"]}]
    if case["first_reply_due_at"] or ctx.guest_waiting:
        due = case["first_reply_due_at"] or ctx.first_reply_minutes_due or ctx.now
        last_in = ctx.last_in
        cands.append(
            (
                due,
                f"{subject} {first} a reply by {hhmm(due)}",
                [{"type": "message", "ref": last_in["id"]} if last_in else {}],
            )
        )
    if case["next_update_due_at"]:
        due = case["next_update_due_at"]
        cands.append((due, f"{subject} {first} an update by {hhmm(due)}", []))
    for p in ctx.open_promises:
        if p["due_at"]:
            cands.append(
                (
                    p["due_at"],
                    f"Promised to {first}: {p['text']} by {hhmm(p['due_at'])}",
                    [{"type": "promise", "ref": p["id"]}],
                )
            )
    if not cands and (ctx.open_needs or ctx.faults or ctx.last_out):
        since = ctx.last_out["at"] if ctx.last_out else ctx.now
        due = round_up(max(since + timedelta(minutes=ctx.update_minutes or 60), ctx.now))
        cands.append((due, f"{subject} {first} an update by {hhmm(due)}", []))
    if cands:
        due, what, extra = min(cands, key=lambda c: c[0])
        return {
            "key": "next_action",
            "owner": owner,
            "owner_type": owner_type,
            "what": what,
            "due_at": due.astimezone(BERLIN).isoformat(),
            "overdue": due < ctx.now,
            "source_refs": refs + [r for r in extra if r],
        }
    waiting = sorted(
        (t for t in ctx.open_tickets if t["due_at"] or t["decide_by"]),
        key=lambda t: t["due_at"] or t["decide_by"],
    )
    if waiting:
        t = waiting[0]
        due = t["due_at"] or t["decide_by"]
        return {
            "key": "next_action",
            "owner": t["owner_ref"],
            "owner_type": t["owner_type"],
            "what": f"Waiting for {team_name(t['owner_ref'], 'en')}: {t['title']} by {hhmm(due)}",
            "due_at": due.astimezone(BERLIN).isoformat(),
            "overdue": due < ctx.now,
            "source_refs": refs + [{"type": "ticket", "ref": t["id"]}],
        }
    return {
        "key": "next_action",
        "owner": owner,
        "owner_type": owner_type,
        "what": f"Nothing is owed to {first} right now",
        "due_at": None,
        "overdue": False,
        "source_refs": refs,
    }


# ----------------------------------------------------------------------------- warnings and facts


def warnings(ctx: CaseContext) -> list[dict[str, Any]]:
    """What must not be said, and why."""
    out: list[dict[str, Any]] = []
    now = ctx.now
    for f in ctx.faults:
        what = what_of(f["symptom"])
        ref = [{"type": "fault", "ref": f["id"]}]
        if f["claimed_eta_at"]:
            claimed = when_text(f["claimed_eta_at"], now)
            out.append(
                {
                    "key": f"claimed_eta:{f['id']}",
                    "text": f"Do not confirm {claimed} for {what}",
                    "why": "A guest reported it; the owner has not confirmed it.",
                    "source_refs": ref,
                }
            )
        if f["status"] == "open" and f["eta_status"] != "confirmed":
            eta = f" ({when_text(f['eta_at'], now)})" if f["eta_at"] else ""
            out.append(
                {
                    "key": f"eta:{f['id']}",
                    "text": f"Do not promise a time for {what}{eta}",
                    "why": f"The estimate is {f['eta_status']}.",
                    "source_refs": ref,
                }
            )
    for n in notices(ctx):
        if n["email_id"] in ctx.cited:
            continue
        out.append(
            {
                "key": f"notice:{n['email_id']}",
                "text": f"Do not promise {n['what']} before {hhmm(parse_iso(n['until']))}",
                "why": f"{n['source']}'s notice says the work lasts until about "
                f"{hhmm(parse_iso(n['until']))}.",
                "source_refs": [{"type": "email", "ref": n["email_id"]}],
            }
        )
    for fact in ctx.facts:
        attr = fact["attribute"]
        if fact["subject"].startswith("fault:"):
            continue  # the fault's own warnings above cover its estimate
        label = attr.replace("equipment:", "").replace("_", " ")
        refs = [{"type": s["source_type"], "ref": s["source_ref"]} for s in fact["sources"]]
        if attr.startswith("equipment:") and fact["value"] == "out_of_order":
            out.append(
                {
                    "key": f"out_of_order:{fact['id']}",
                    "text": f"Do not say the {label} works",
                    "why": f"It is out of order ({_note(ctx, attr) or 'on record'}).",
                    "source_refs": refs,
                }
            )
        elif fact["status"] in ("conflicting", "claimed"):
            if fact["is_credential"]:
                text = f"Do not send the {label}"
                why = f"{len(fact['sources'])} values on file disagree; send a person instead."
            else:
                text = f"Do not state the {label} as fact"
                why = (
                    f"Sources disagree: {_values(fact)}."
                    if fact["status"] == "conflicting"
                    else f"Only claimed ({_values(fact)}), not checked."
                )
            out.append({"key": f"fact:{fact['id']}", "text": text, "why": why, "source_refs": refs})
    out.extend(ctx.ontology_warnings)
    return out


def _values(fact: dict[str, Any]) -> str:
    vals = [s["value"] for s in fact["sources"] if s.get("value")]
    return " vs ".join(dict.fromkeys(vals)) or "no value"


def _note(ctx: CaseContext, attr: str) -> str | None:
    for f in ctx.facts:
        if f["attribute"] == f"{attr}:note":
            return f["value"]
    return None


def fact_items(ctx: CaseContext) -> list[dict[str, Any]]:
    """Conflicting or claimed facts the case touches. Credential values never appear."""
    out = []
    for fact in ctx.facts:
        if fact["status"] not in ("conflicting", "claimed", "unknown"):
            continue
        label = fact["attribute"].replace("equipment:", "").replace("_", " ")
        n = len(fact["sources"])
        text = (
            f"{n} different values on file for {label} ({fact['subject']})"
            if fact["status"] == "conflicting"
            else f"{label} ({fact['subject']}) is only {fact['status']}"
        )
        out.append(
            {
                "key": f"fact:{fact['id']}",
                "text": text,
                "fact_id": fact["id"],
                "subject": fact["subject"],
                "attribute": fact["attribute"],
                "status": fact["status"],
                "sources": n,
                "is_credential": fact["is_credential"],
                "values": []
                if fact["is_credential"]
                else [
                    {
                        "value": s["value"],
                        "source_type": s["source_type"],
                        "source_ref": s["source_ref"],
                    }
                    for s in fact["sources"]
                ],
                "source_refs": [
                    {"type": s["source_type"], "ref": s["source_ref"]} for s in fact["sources"]
                ],
            }
        )
    return out


# ----------------------------------------------------------------------------- linked items


async def linked_items(tx: Tx, ctx: CaseContext) -> list[dict[str, Any]]:
    """Things the person may not have seen: emails, open faults, property rules, promises."""
    out: list[dict[str, Any]] = []
    for e in ctx.emails[:5]:
        if e["id"] in ctx.cited:
            continue
        when = e["received_at"].astimezone(BERLIN).strftime("%A %H:%M")
        notice = email_notice(e, ctx.now)
        excerpt = (e["body"] or "").strip().replace("\n", " ")[:240]
        out.append(
            {
                "key": f"email:{e['id']}",
                "kind": "email",
                "text": f"Email from {e['from_name']}, {when}: {e['subject']}",
                "excerpt": excerpt,
                "notice": notice,
                "status": e["status"],
                "source_refs": [{"type": "email", "ref": e["id"]}],
            }
        )
    for f in ctx.building_faults:
        eta = (
            f", estimate {when_text(f['eta_at'], ctx.now)} ({f['eta_status']})"
            if f["eta_at"]
            else ""
        )
        out.append(
            {
                "key": f"fault:{f['id']}",
                "kind": "fault",
                "text": f"Open issue in the building: {f['symptom']}{eta}",
                "source_refs": [{"type": "fault", "ref": f["id"]}],
            }
        )
    if ctx.unit and ctx.unit["property_id"]:
        ref = f"{ctx.unit['property_id']}:notes"
        rule = await tx.first(
            tx.select(knowledge_chunks, knowledge_chunks.c.source_ref == ref).order_by(
                knowledge_chunks.c.id
            )
        )
        if rule:
            out.append(
                {
                    "key": f"rules:{ctx.unit['property_id']}",
                    "kind": "property_rule",
                    "text": f"Property rules: {rule['text'][:240]}",
                    "source_refs": [{"type": rule["source_type"], "ref": rule["source_ref"]}],
                }
            )
    for p in ctx.open_promises:
        out.append(
            {
                "key": f"promise:{p['id']}",
                "kind": "promise",
                "text": f"Open promise to {p['to_whom']}: {p['text']}"
                + (f" by {when_text(p['due_at'], ctx.now)}" if p["due_at"] else ""),
                "source_refs": [{"type": "promise", "ref": p["id"]}],
            }
        )
    out.extend(ctx.ontology_contacts)
    return out


# ----------------------------------------------------------------------------- look-ups


def query_terms(text: str) -> list[str]:
    words = re.findall(r"[a-zäöüß]{3,}", (text or "").lower())
    out = []
    for w in words:
        if w in _STOP:
            continue
        stem = w[:-1] if w.endswith("s") and len(w) > 4 else w
        if stem not in out:
            out.append(stem)
    return out[:12]


async def search_chunks(tx: Tx, scope_ids: list[str], text: str, limit: int = 3) -> list[Row]:
    """Full-text search over knowledge chunks of this flat, its building, property, city."""
    terms = query_terms(text)
    if not terms:
        return []
    query = sa.func.to_tsquery("simple", " | ".join(f"{t}:*" for t in terms))
    stmt = (
        tx.select(
            knowledge_chunks,
            knowledge_chunks.c.tsv.op("@@")(query),
            knowledge_chunks.c.stale.is_(False),
            sa.or_(
                knowledge_chunks.c.scope_id.in_(scope_ids or [""]),
                knowledge_chunks.c.scope_type == "org",
            ),
        )
        .order_by(sa.func.ts_rank(knowledge_chunks.c.tsv, query).desc(), knowledge_chunks.c.id)
        .limit(limit)
    )
    return await tx.all(stmt)


def best_sentences(text: str, terms: list[str], n: int = 2) -> str:
    parts = [p.strip(" -*#") for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip(" -*#")]
    scored = sorted(
        enumerate(parts),
        key=lambda ip: (-sum(1 for t in terms if t in ip[1].lower()), ip[0]),
    )
    chosen = sorted(scored[:n], key=lambda ip: ip[0])
    return " ".join(p for _, p in chosen)[:400]


async def stay_lookup(tx: Tx, ctx: CaseContext, question: str) -> dict[str, Any] | None:
    """Late check-out or early check-in: who arrives or leaves the same day."""
    q = (question or "").lower()
    if not ctx.rsv or not re.search(r"check.?out|late|später|auschecken|check.?in|early|früh", q):
        return None
    unit_id = ctx.rsv["unit_id"]
    live = ("booked", "confirmed", "pre_checkin", "during_stay")
    if re.search(r"check.?in|early|früh", q) and not re.search(r"check.?out|late|später", q):
        prev = await tx.first(
            tx.select(
                reservations,
                reservations.c.unit_id == unit_id,
                reservations.c.departure_date == ctx.rsv["arrival_date"],
                reservations.c.lifecycle_state.in_(live + ("checked_out", "completed")),
            )
        )
        text = (
            f"Early check-in: the previous guest leaves the same day "
            f"({ctx.rsv['arrival_date'].isoformat()}), so the flat needs its clean first."
            if prev
            else f"Early check-in: no guest leaves on {ctx.rsv['arrival_date'].isoformat()}."
        )
        ref = prev["resource_id"] if prev else ctx.rsv["resource_id"]
        return {
            "key": "stay:checkin",
            "text": text,
            "source_refs": [{"type": "reservation", "ref": ref}],
        }
    nxt = await tx.first(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.arrival_date >= ctx.rsv["departure_date"],
            reservations.c.resource_id != ctx.rsv["resource_id"],
            reservations.c.lifecycle_state.in_(live),
        ).order_by(reservations.c.arrival_date)
    )
    dep = ctx.rsv["departure_date"]
    if nxt and nxt["arrival_date"] == dep:
        text = (
            f"Late check-out: the next guest arrives the same day ({dep.isoformat()}), "
            "so the clean cannot move."
        )
    elif nxt:
        text = (
            f"Late check-out: nobody arrives on {dep.isoformat()}; the next guest arrives on "
            f"{nxt['arrival_date'].isoformat()}."
        )
    else:
        text = f"Late check-out: no next guest is booked after {dep.isoformat()}."
    ref = nxt["resource_id"] if nxt else ctx.rsv["resource_id"]
    return {
        "key": "stay:checkout",
        "text": text,
        "source_refs": [{"type": "reservation", "ref": ref}],
    }


def last_question(ctx: CaseContext, event_rows: list[Any] | None = None) -> str:
    for ev in reversed(event_rows or []):
        kind = ev.get("kind") if hasattr(ev, "get") else None
        if kind in ("guest_message", "voice_turn", "phone_call") and ev.get("text"):
            return str(ev["text"])
    last_in = ctx.last_in
    return last_in["text"] if last_in else ""


async def lookups(tx: Tx, ctx: CaseContext, question: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not question:
        return out
    stay = await stay_lookup(tx, ctx, question)
    if stay:
        out.append({**stay, "question": question})
    terms = query_terms(question)
    for c in await search_chunks(tx, ctx.scope_ids + city_ids(ctx), question, 3):
        out.append(
            {
                "key": f"chunk:{c['id']}",
                "question": question,
                "title": c["title"],
                "text": best_sentences(c["text"], terms),
                "source_refs": [
                    {"type": c["source_type"], "ref": c["source_ref"], "title": c["title"]}
                ],
            }
        )
    return out


def city_ids(ctx: CaseContext) -> list[str]:
    return [ctx.unit["city_id"]] if ctx.unit and ctx.unit["city_id"] else []


# ----------------------------------------------------------------------------- briefs


def _fault_points(
    ctx: CaseContext, f: dict[str, Any], need_id: int | None, by: datetime
) -> list[Point]:
    what = what_of(f["symptom"])
    source = f.get("owner_party") or "the building management"
    ref = f"fault:{f['id']}" + (f" {f['source_ref']}" if f.get("source_ref") else "")
    pts: list[Point] = []
    confirmed = "confirmed" if f["eta_status"] == "confirmed" else "claimed"
    if f["status"] != "open":
        return [
            Point(
                key="fault_resolved",
                params={"what": what},
                need_id=need_id,
                source=ref,
                text_en=f"The problem with {what} has been fixed.",
            )
        ]
    planned = str(f.get("source_ref") or "").startswith("eml:") or f["kind"] in (
        "planned_work",
        "maintenance",
        "building_work",
    )
    eta = f["eta_at"] or f["effective_to"]
    if planned and eta:
        pts.append(
            Point(
                key="planned_work",
                params={"what": what, "until": eta.isoformat(), "source": source},
                fact_status=confirmed,
                need_id=need_id,
                source=ref,
                text_en=f"Planned work on {what} until about {hhmm(eta)}, according to {source}.",
            )
        )
    elif eta:
        pts.append(
            Point(
                key="estimate_confirmed",
                params={"what": what, "eta": eta.isoformat()},
                fact_status=confirmed,
                need_id=need_id,
                source=ref,
                text_en=f"We expect {what} to work again by {hhmm(eta)}.",
            )
        )
    if f["claimed_eta_at"]:
        owner = f.get("owner_party") or team_name(f.get("owner_team") or "", "en") or source
        pts.append(
            Point(
                key="estimate_unconfirmed",
                params={"claimed": f["claimed_eta_at"].isoformat(), "owner": owner},
                fact_status="claimed",
                need_id=need_id,
                source=ref,
                text_en="The guest's reported estimate is not confirmed; we are checking it.",
            )
        )
    if not pts:
        pts.append(
            Point(
                key="unknown_finding_out",
                params={"topic": what, "by": by.isoformat()},
                need_id=need_id,
                source=ref,
                text_en=f"We do not know yet about {what}; we will tell you by {hhmm(by)}.",
            )
        )
    return pts


def equipment_points(ctx: CaseContext) -> list[Point]:
    """The truth about equipment the guest asked about that is out of order."""
    recent = " ".join(m["text"] or "" for m in ctx.thread[-6:]).lower()
    unit_id = ctx.unit["resource_id"] if ctx.unit else None
    out = []
    for fact in ctx.facts:
        attr = fact["attribute"]
        if fact["subject"] != unit_id or not attr.startswith("equipment:") or attr.count(":") > 1:
            continue
        label = attr.removeprefix("equipment:").replace("_", " ")
        if fact["value"] != "out_of_order" or label not in recent:
            continue
        params = {"item": label}
        note = _note(ctx, attr)
        if note:
            params["note"] = note.rstrip(".")
        out.append(
            Point(
                key="equipment_out_of_order",
                params=params,
                fact_status=fact["status"],
                source=f"fact:{fact['id']}",
                text_en=f"The {label} is out of order.",
            )
        )
    return out


def compose_brief(ctx: CaseContext) -> Brief:
    """A reply the person could send now, built from the case's records (plan section 20)."""
    by = next_update_at(ctx)
    points: list[Point] = []
    open_needs = ctx.open_needs
    if open_needs or ctx.faults:
        points.append(Point(key="apology", text_en="We are sorry about this."))
    covered: set[int] = set()
    for f in ctx.faults:
        need = next((n for n in open_needs if n["fault_id"] == f["id"]), None)
        if need:
            covered.add(need["id"])
        points += _fault_points(ctx, f, need["id"] if need else None, by)
    for n in open_needs:
        if n["id"] in covered:
            continue
        job = next(
            (
                t
                for t in ctx.open_tickets
                if t["need_id"] == n["id"] and t["type"] == "job" and t["owner_type"] == "vendor"
            ),
            None,
        )
        if job and job["planned_at"] and job["status"] == "accepted":
            points.append(
                Point(
                    key="vendor_booked",
                    params={
                        "who": "A technician",
                        "what": n["summary"].lower(),
                        "when": job["planned_at"].isoformat(),
                    },
                    need_id=n["id"],
                    source=f"ticket:{job['id']}",
                    text_en=f"A technician comes at {hhmm(job['planned_at'])}.",
                )
            )
        elif job:
            points.append(
                Point(
                    key="vendor_requested",
                    params={"who": "a technician", "what": n["summary"].lower()},
                    need_id=n["id"],
                    source=f"ticket:{job['id']}",
                    text_en="We have asked a technician.",
                )
            )
        else:
            points.append(
                Point(
                    key="unknown_finding_out",
                    params={"topic": n["summary"].lower(), "by": by.isoformat()},
                    need_id=n["id"],
                    text_en=f"We are finding out and will tell you by {hhmm(by)}.",
                )
            )
    if not ctx.faults:
        for n in notices(ctx):
            if n["email_id"] in ctx.cited:
                continue
            points.append(
                Point(
                    key="planned_work",
                    params={"what": n["what"], "until": n["until"], "source": n["source"]},
                    source=f"eml:{n['email_id']}",
                    text_en=f"Planned work on {n['what']} until about "
                    f"{hhmm(parse_iso(n['until']))}, according to {n['source']}.",
                )
            )
            break
    points += equipment_points(ctx)
    if not points:
        points.append(Point(key="ack", text_en="Thank you for your message."))
    must_not = []
    for fact in ctx.facts:
        if fact["status"] == "conflicting" and not fact["is_credential"]:
            must_not += [s["value"] for s in fact["sources"] if s.get("value")]
    earlier_out = any(m["direction"] == "out" for m in ctx.thread)
    return Brief(
        audience="guest",
        reservation_id=ctx.case["reservation_id"],
        first_name=ctx.first_name if ctx.rsv else None,
        language=ctx.language,
        kind="update" if earlier_out else "answer",
        need_ids=[n["id"] for n in open_needs],
        points=points,
        must_not_say=list(dict.fromkeys(v for v in must_not if v and len(v) >= 3)),
        next_update_at=by,
    )


def licensed_values(ctx: CaseContext) -> list[Any]:
    """Every value the person is shown on the case screen."""
    out: list[Any] = [ctx.first_name, next_update_at(ctx)]
    if ctx.rsv:
        r = ctx.rsv
        out += [
            r["guest_first_name"],
            r["guest_last_name"],
            r["guest_name"],
            r["arrival_date"],
            r["departure_date"],
            r["check_in_time"],
            r["check_out_time"],
            r["num_guests"],
        ]
    if ctx.unit:
        out.append(ctx.unit["name"])
    c = ctx.case
    out += [c["first_reply_due_at"], c["next_update_due_at"], ctx.first_reply_minutes_due]
    for f in ctx.faults + [dict(b) for b in ctx.building_faults]:
        out += [f["eta_at"], f["effective_from"], f["effective_to"], f["cost_eur"]]
    for p in ctx.promises:
        out += [p["due_at"], p["text"]]
    for t in ctx.tickets:
        out += [t["due_at"], t["planned_at"], t["decide_by"], t["cost_estimate_eur"], t["title"]]
    for n in notices(ctx):
        out += [n["from"], n["until"], n["source"]]
    for fact in ctx.facts:
        if fact["status"] == "confirmed" and not fact["is_credential"]:
            out.append(fact["value"])
    return [v for v in out if v not in (None, "")]


def staff_brief(
    ctx: CaseContext, suggestion: dict[str, Any] | None, extra_values: list[Any] | None = None
) -> Brief:
    """The brief a person's message is checked against: what they were shown is licensed."""
    points = [Point(key="ack")]
    allowed = licensed_values(ctx) + list(extra_values or [])
    must_not: list[str] = []
    if suggestion:
        sb = Brief.model_validate(suggestion)
        points += sb.points
        allowed += sb.values()
        must_not += sb.must_not_say
    for fact in ctx.facts:
        if fact["status"] in ("conflicting", "claimed") and not fact["is_credential"]:
            for s in fact["sources"]:
                value = str(s.get("value") or "")
                if len(value) >= 3 and value.lower() not in GENERIC_VALUES:
                    points.append(
                        Point(
                            key="fact_answer",
                            params={"value": s["value"]},
                            fact_status=fact["status"],
                            source=s["source_ref"],
                        )
                    )
    for f in ctx.faults:
        if f["claimed_eta_at"]:
            points.append(
                Point(
                    key="estimate_unconfirmed",
                    params={"claimed": f["claimed_eta_at"].isoformat()},
                    fact_status="claimed",
                    source=f"fault:{f['id']}",
                )
            )
    return Brief(
        audience="guest",
        reservation_id=ctx.case["reservation_id"],
        first_name=ctx.first_name if ctx.rsv else None,
        language=ctx.language,
        kind="answer",
        points=points,
        must_not_say=must_not,
        allowed_values=[v.isoformat() if hasattr(v, "isoformat") else str(v) for v in allowed],
    )


# ----------------------------------------------------------------------------- the case card


def card(ctx: CaseContext) -> dict[str, Any]:
    """The three lines of the case screen: owed and by when, what next, what not to say."""
    action = next_action(ctx)
    owed = None
    if action["due_at"] and action["owner_type"] in ("person", "agent"):
        owed = {
            "what": action["what"],
            "to": ctx.first_name,
            "due_at": action["due_at"],
            "overdue": action["overdue"],
        }
    if ctx.guest_waiting:
        what_next = f"Reply to {ctx.first_name}"
    elif ctx.open_tickets:
        t = ctx.open_tickets[0]
        what_next = f"Wait for {team_name(t['owner_ref'], 'en')}: {t['title']}"
        if t["due_at"]:
            what_next += f" (due {when_text(t['due_at'], ctx.now)})"
    elif ctx.open_needs:
        what_next = f"Check: {ctx.open_needs[0]['summary']}"
    elif action["due_at"]:
        what_next = action["what"]
    else:
        what_next = "Nothing open; the case can close when the guest confirms"
    deadlines = [
        d
        for d in (
            ctx.case["first_reply_due_at"],
            ctx.case["next_update_due_at"],
            *[p["due_at"] for p in ctx.open_promises],
        )
        if d
    ]
    return {
        "next_deadline_at": min(deadlines).astimezone(BERLIN).isoformat()
        if deadlines
        else action["due_at"],
        "owed": owed,
        "what_next": what_next,
        "do_not_say": [w["text"] + ": " + w["why"] for w in warnings(ctx)],
    }
