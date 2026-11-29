"""Property manager dashboard (plan section 24.5, hard rules 5 and 8).

Role ``property_manager``. Everything is limited to the flats behind ``property_ids``
(properties, buildings or single flats); another property's issue is a 404. An issue is
the property manager's view of a fault or a repair job: what is wrong, what was done and
what it cost. No payload ever carries a guest's name, contact details, messages or health
details: guest records are never read into it, and every response is passed through a
scrubber that removes any guest name, email or phone that reached a note by accident.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field

from app.adapters import locks as lock_adapter
from app.api.deps import ApiError, get_services, jsonable, page, require_permission
from app.db.models import (
    OPEN_TICKET_STATUSES,
    emails,
    faults,
    locks,
    properties,
    reply_drafts,
    reports,
    reservations,
    ticket_links,
    ticket_updates,
    tickets,
    units,
    vendors,
)
from app.db.session import Row, Tx
from app.identity.claims import PROPERTY, Claims
from app.identity.scope import not_found, property_units
from app.ingest.goal_keys import thing_of
from app.services import Services
from app.tickets.decisions import decide
from app.tickets.service import TicketError
from app.timeutil import DEFAULT_ZONE as BERLIN

router = APIRouter(prefix="/property", tags=["property"])

PMClaims = Annotated[Claims, Depends(PROPERTY)]
Svc = Annotated[Services, Depends(get_services)]
Limit = Annotated[int, Query(ge=1, le=500)]

HEALTH = re.compile(
    r"asthma|allerg|pregnan|diabet|epilep|hospital|doctor|medic|illness|\bsick\b|injur"
    r"|wheelchair|disab|krank|arzt|schwanger|verletz",
    re.IGNORECASE,
)
_AMOUNT = re.compile(r"(\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+(?:[.,]\d{2})?)\s*(?:EUR|€)", re.I)


# --------------------------------------------------------------------------- scope and privacy


@dataclass
class PMScope:
    units: dict[str, Row]
    building_ids: set[str]
    property_ids: set[str]
    props: dict[str, Row] = field(default_factory=dict)

    @property
    def unit_ids(self) -> list[str]:
        return list(self.units)

    def has_fault(self, f: Row) -> bool:
        return (
            (f["scope"] == "unit" and f["scope_id"] in self.units)
            or (f["scope"] == "building" and f["scope_id"] in self.building_ids)
            or (f["scope"] == "property" and f["scope_id"] in self.property_ids)
        )


async def pm_scope(tx: Tx, claims: Claims) -> PMScope:
    ids = await property_units(tx, claims)
    rows = await tx.all(
        tx.select(units, units.c.resource_id.in_(ids or [""])).order_by(units.c.name)
    )
    unit_map = {r["resource_id"]: r for r in rows}
    bids = {r["building_id"] for r in rows if r["building_id"]}
    pids = {r["property_id"] for r in rows if r["property_id"]}
    props = {
        p["resource_id"]: p
        for p in await tx.all(
            tx.select(properties, properties.c.resource_id.in_(list(pids | bids) or [""]))
        )
    }
    return PMScope(unit_map, bids, pids, props)


class Scrubber:
    """Removes guest names, emails and phones, and sentences about health, from any text."""

    def __init__(self, terms: set[str]):
        names = sorted((t for t in terms if t and len(t) >= 2), key=len, reverse=True)
        self.pattern = (
            re.compile(
                r"(?<![\w@.])(" + "|".join(re.escape(t) for t in names) + r")(?![\w@])",
                re.IGNORECASE,
            )
            if names
            else None
        )

    def text(self, value: str) -> str:
        if self.pattern:
            value = self.pattern.sub("[guest]", value)
        if HEALTH.search(value):
            parts = re.split(r"(?<=[.!?\n])\s+", value)
            value = " ".join("[removed]" if HEALTH.search(p) else p for p in parts)
        return value

    def __call__(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, dict):
            return {k: self(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self(v) for v in obj]
        return obj


async def scrubber(tx: Tx) -> Scrubber:
    rows = await tx.all(
        tx.select_cols(
            reservations,
            reservations.c.guest_first_name,
            reservations.c.guest_last_name,
            reservations.c.guest_name,
            reservations.c.guest_email,
            reservations.c.guest_phone,
        )
    )
    terms: set[str] = set()
    for r in rows:
        for v in r.values():
            if v:
                terms.add(str(v).strip())
    return Scrubber(terms)


async def respond(tx: Tx, payload: Any) -> Any:
    return (await scrubber(tx))(jsonable(payload))


# --------------------------------------------------------------------------- issues


def _when(at: datetime | None) -> str | None:
    return at.astimezone(BERLIN).strftime("%d %b %Y, %H:%M") if at else None


def _family(*texts: str | None) -> str | None:
    return thing_of(" ".join(t for t in texts if t))


def _place_name(scope: PMScope, kind: str, scope_id: str) -> str:
    if kind == "unit":
        u = scope.units.get(scope_id)
        return u["name"] if u else scope_id
    unit = next(
        (u for u in scope.units.values() if scope_id in (u["building_id"], u["property_id"])),
        None,
    )
    prop = scope.props.get(unit["property_id"]) if unit else scope.props.get(scope_id)
    pname = (prop["name"] if prop else None) or scope_id
    return f"{pname} (whole building)" if kind == "building" else f"{pname} (whole property)"


async def _vendor_names(tx: Tx) -> dict[str, str]:
    return {str(v["id"]): v["name"] for v in await tx.all(tx.select(vendors))}


def _ticket_status(t: Row) -> str:
    if t["status"] in OPEN_TICKET_STATUSES:
        return "open"
    return "cancelled" if t["status"] in ("cancelled", "declined", "expired") else "closed"


def _done_note(t: Row) -> str | None:
    result = t["result"] or {}
    return result.get("note") or result.get("report") or None


async def _fault_tickets(tx: Tx, fault_id: int) -> list[Row]:
    linked = await tx.scalars(
        tx.select_cols(ticket_links, ticket_links.c.ticket_id).where(
            ticket_links.c.subject_type == "fault", ticket_links.c.subject_id == fault_id
        )
    )
    return await tx.all(
        tx.select(
            tickets,
            tickets.c.type == "job",
            sa.or_(tickets.c.fault_id == fault_id, tickets.c.id.in_(list(linked) or [0])),
        ).order_by(tickets.c.planned_at.nulls_last(), tickets.c.id)
    )


async def _repair_history(tx: Tx, unit_ids: list[str]) -> list[Row]:
    """Every repair job on these flats (not cleans), oldest first."""
    return await tx.all(
        tx.select(
            tickets,
            tickets.c.type == "job",
            tickets.c.unit_id.in_(unit_ids or [""]),
            sa.or_(tickets.c.trade.is_(None), tickets.c.trade != "cleaning"),
        ).order_by(sa.func.coalesce(tickets.c.planned_at, tickets.c.created_at), tickets.c.id)
    )


def _when_of(t: Row) -> datetime:
    return t["planned_at"] or t["created_at"]


@dataclass
class Issue:
    id: str
    kind: Literal["fault", "job"]
    row: Row
    unit_id: str | None
    unit_name: str
    summary: str
    since: datetime
    status: str
    family: str | None
    jobs: list[Row]


async def load_issues(tx: Tx, scope: PMScope) -> list[Issue]:
    out: list[Issue] = []
    fault_rows = [
        f for f in await tx.all(tx.select(faults).order_by(faults.c.id)) if scope.has_fault(f)
    ]
    in_fault: set[int] = set()
    for f in fault_rows:
        jobs = await _fault_tickets(tx, f["id"])
        in_fault |= {j["id"] for j in jobs}
        out.append(
            Issue(
                id=f"f-{f['id']}",
                kind="fault",
                row=f,
                unit_id=f["scope_id"] if f["scope"] == "unit" else None,
                unit_name=_place_name(scope, f["scope"], f["scope_id"]),
                summary=f["title"] or f["symptom"],
                since=f["effective_from"] or f["created_at"],
                status="open" if f["status"] == "open" else "closed",
                family=f["family"] or _family(f["title"], f["symptom"]),
                jobs=jobs,
            )
        )
    for t in await _repair_history(tx, scope.unit_ids):
        if t["id"] in in_fault or t["fault_id"]:
            continue
        out.append(
            Issue(
                id=f"t-{t['id']}",
                kind="job",
                row=t,
                unit_id=t["unit_id"],
                unit_name=_place_name(scope, "unit", t["unit_id"]),
                summary=t["title"],
                since=_when_of(t),
                status=_ticket_status(t),
                family=_family(t["title"]),
                jobs=[t],
            )
        )
    return out


def times_before(issue: Issue, issues: list[Issue], history: list[Row]) -> int:
    """How often the same fault family hit the same place before this issue."""
    if not issue.family:
        return 0
    own = {j["id"] for j in issue.jobs}
    n = 0
    for t in history:
        if t["id"] in own or t["unit_id"] != issue.unit_id or issue.unit_id is None:
            continue
        if _family(t["title"]) == issue.family and _when_of(t) < issue.since:
            n += 1
    for other in issues:
        if other.kind != "fault" or other.id == issue.id or other.family != issue.family:
            continue
        same_place = other.row["scope_id"] == (
            issue.row["scope_id"] if issue.kind == "fault" else issue.unit_id
        )
        if same_place and other.since < issue.since:
            n += 1
    return n


async def _consents_for(tx: Tx, scope: PMScope, *, status: str | None = None) -> list[Row]:
    where: list[Any] = [tickets.c.type == "decision", tickets.c.owner_type == "property_manager"]
    if status == "open":
        where.append(tickets.c.status.in_(OPEN_TICKET_STATUSES))
    elif status:
        where.append(tickets.c.status == status)
    rows = await tx.all(tx.select(tickets, *where).order_by(tickets.c.id))
    return [t for t in rows if _consent_in_scope(t, scope)]


def _consent_in_scope(t: Row, scope: PMScope) -> bool:
    props = set((t["decision"] or {}).get("property_ids") or [])
    if t["unit_id"]:
        return t["unit_id"] in scope.units
    return bool(props) and props <= (scope.property_ids | scope.building_ids | set(scope.units))


def next_step(issue: Issue, consents: list[Row]) -> str | None:
    if issue.status != "open":
        return None
    waiting = [
        c
        for c in consents
        if c["status"] in OPEN_TICKET_STATUSES
        and (
            (issue.kind == "fault" and c["fault_id"] == issue.row["id"])
            or (issue.unit_id and c["unit_id"] == issue.unit_id)
        )
    ]
    if waiting:
        return "Waiting for your consent"
    open_jobs = [j for j in issue.jobs if j["status"] in OPEN_TICKET_STATUSES]
    planned = sorted((j for j in open_jobs if j["planned_at"]), key=lambda j: j["planned_at"])
    if planned:
        return f"Visit planned on {_when(planned[0]['planned_at'])}"
    if any(j["status"] == "blocked" for j in open_jobs):
        return "Waiting for a spare part or a date from the technician"
    if issue.kind == "fault" and issue.row["eta_at"] and issue.row["eta_status"] == "confirmed":
        return f"Expected to be fixed by {_when(issue.row['eta_at'])}"
    if open_jobs:
        return "A technician is being arranged"
    return "Being looked into"


def cost_of(issue: Issue) -> float | None:
    if issue.kind == "fault" and issue.row["cost_eur"] is not None:
        return float(issue.row["cost_eur"])
    costs = [
        float(j["cost_estimate_eur"])
        for j in issue.jobs
        if j["cost_estimate_eur"] is not None and j["status"] not in ("cancelled", "declined")
    ]
    costs += [
        float((j["result"] or {})["cost_eur"])
        for j in issue.jobs
        if (j["result"] or {}).get("cost_eur") is not None
    ]
    return round(sum(costs), 2) if costs else None


async def what_was_done(tx: Tx, issue: Issue, names: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for j in issue.jobs:
        by = names.get(j["owner_ref"], j["owner_ref"]) if j["owner_type"] == "vendor" else "Arbio"
        note = _done_note(j)
        if note and j["status"] in ("proven", "done_claimed"):
            out.append(
                {
                    "at": (j["result"] or {}).get("finished_at") or j["updated_at"],
                    "by": by,
                    "text": note,
                }
            )
        ups = await tx.all(
            tx.select(
                ticket_updates,
                ticket_updates.c.ticket_id == j["id"],
                ticket_updates.c.kind.in_(("note", "estimate", "blocked")),
            ).order_by(ticket_updates.c.at)
        )
        for u in ups:
            text = (u["body"] or {}).get("note") or (u["body"] or {}).get("text")
            if text:
                out.append({"at": u["at"], "by": by, "text": text})
    return out


def issue_summary(
    issue: Issue, issues: list[Issue], history: list[Row], consents: list[Row]
) -> dict[str, Any]:
    return {
        "id": issue.id,
        "kind": issue.kind,
        "unit_id": issue.unit_id,
        "unit_name": issue.unit_name,
        "summary": issue.summary,
        "since": issue.since,
        "status": issue.status,
        "cost_eur": cost_of(issue),
        "next_step": next_step(issue, consents),
        "times_before": times_before(issue, issues, history),
    }


def _amount(text: str) -> float | None:
    m = _AMOUNT.search(text or "")
    if not m:
        return None
    raw = m.group(1)
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
        raw = raw.replace(".", "")
    try:
        return float(raw)
    except ValueError:
        return None


async def quotes_for(tx: Tx, scope: PMScope, issue: Issue) -> list[dict[str, Any]]:
    if issue.unit_id:
        u = scope.units[issue.unit_id]
        places = {issue.unit_id, u["building_id"], u["property_id"]}
    else:
        places = {issue.row["scope_id"]}
    rows = await tx.all(
        tx.select(
            emails,
            emails.c.scope_id.in_([p for p in places if p]),
            sa.or_(emails.c.subject.ilike("%angebot%"), emails.c.body.ilike("%angebot%")),
        ).order_by(emails.c.received_at)
    )
    out = []
    for e in rows:
        fam = _family(e["subject"], e["body"])
        if issue.family and fam and fam != issue.family:
            continue
        out.append(
            {
                "ref": f"eml:{e['id']}",
                "from": e["from_name"],
                "received_at": e["received_at"],
                "subject": e["subject"],
                "amount_eur": _amount(f"{e['subject'] or ''}\n{e['body'] or ''}"),
                "attachments": e["attachments"],
            }
        )
    return out


async def issue_detail(
    tx: Tx, scope: PMScope, issue: Issue, issues: list[Issue], consents: list[Row]
) -> dict[str, Any]:
    history = await _repair_history(tx, scope.unit_ids)
    names = await _vendor_names(tx)
    updates = []
    if issue.kind == "fault":
        rows = await tx.all(
            tx.select(
                reply_drafts,
                reply_drafts.c.fault_id == issue.row["id"],
                reply_drafts.c.audience == "property_manager",
                sa.or_(reply_drafts.c.status == "sent", reply_drafts.c.sent_at.isnot(None)),
            ).order_by(sa.func.coalesce(reply_drafts.c.sent_at, reply_drafts.c.at))
        )
        updates = [{"at": r["sent_at"] or r["at"], "text": r["final"] or r["draft"]} for r in rows]
    visit_rows = list(issue.jobs)
    if issue.unit_id and issue.family:
        seen = {j["id"] for j in visit_rows}
        visit_rows += [
            t
            for t in history
            if t["unit_id"] == issue.unit_id
            and t["id"] not in seen
            and _family(t["title"]) == issue.family
            and _when_of(t) <= issue.since
        ]
    visits = []
    photos: list[dict[str, Any]] = []
    for j in sorted(visit_rows, key=_when_of):
        if j["owner_type"] != "vendor":
            continue
        visits.append(
            {
                "ticket_id": j["id"],
                "title": j["title"],
                "vendor": names.get(j["owner_ref"], "Vendor"),
                "planned_at": j["planned_at"],
                "status": _ticket_status(j),
                "reported": _done_note(j),
            }
        )
        for p in j["proof"] or []:
            if isinstance(p, dict):
                for url in p.get("urls") or [p.get("url")]:
                    if url:
                        photos.append({"ticket_id": j["id"], "url": url, "at": p.get("at")})
        for u in await tx.all(
            tx.select(
                ticket_updates,
                ticket_updates.c.ticket_id == j["id"],
                ticket_updates.c.kind == "photo",
            )
        ):
            body = u["body"] or {}
            for url in [body.get("url"), *(body.get("urls") or body.get("photos") or [])]:
                if url:
                    photos.append({"ticket_id": j["id"], "url": url, "at": u["at"]})
    return {
        **issue_summary(issue, issues, history, consents),
        "what_was_done": await what_was_done(tx, issue, names),
        "updates": updates,
        "visits": visits,
        "photos": photos,
        "quotes": await quotes_for(tx, scope, issue),
    }


# --------------------------------------------------------------------------- endpoints


def _consent_view(t: Row, scope: PMScope) -> dict[str, Any]:
    dec = t["decision"] or {}
    unit = scope.units.get(t["unit_id"] or "")
    props = dec.get("property_ids") or []
    options = [] if t["kind"] == "owner_consent" and dec.get("repair") else dec.get("options") or []
    return {
        "id": t["id"],
        "unit_name": unit["name"]
        if unit
        else (_place_name(scope, "property", props[0]) if props else None),
        "question": dec.get("question") or t["title"],
        "why": dec.get("why"),
        "options": [
            {k: o[k] for k in ("id", "label", "text", "amount_eur", "description") if k in o}
            for o in options
        ],
        "amount_eur": dec.get("amount_eur"),
        "quote_ref": dec.get("quote_ref"),
        "quote_scope": dec.get("quote_scope"),
        "job_id": dec.get("for_ticket_id"),
        "vendor": dec.get("vendor"),
        "decide_by": t["decide_by"],
        "status": t["status"],
        "answer": (t["result"] or {}).get("answer"),
    }


async def _devices(tx: Tx, scope: PMScope) -> list[dict[str, Any]]:
    rows = await tx.all(
        tx.select(
            locks,
            sa.or_(
                locks.c.unit_id.in_(scope.unit_ids or [""]),
                sa.and_(
                    locks.c.scope_type == "building",
                    locks.c.scope_id.in_(list(scope.building_ids) or [""]),
                ),
                sa.and_(
                    locks.c.scope_type == "property",
                    locks.c.scope_id.in_(list(scope.property_ids) or [""]),
                ),
            ),
        ).order_by(locks.c.name)
    )
    return [
        {
            "lock_id": r["resource_id"],
            "name": r["name"],
            "unit_name": _place_name(scope, "unit", r["unit_id"])
            if r["unit_id"]
            else _place_name(scope, r["scope_type"], r["scope_id"]),
            "kind": r["kind"],
            "status": r["status"],
            "battery": r["battery"],
            "last_seen_at": r["last_seen_at"],
            "flag": lock_adapter.flag(r),
        }
        for r in rows
    ]


@router.get("")
async def home(claims: PMClaims, services: Svc) -> dict:
    now = services.now()
    month_start = now.astimezone(BERLIN).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
        issues = await load_issues(tx, scope)
        history = await _repair_history(tx, scope.unit_ids)
        consents = await _consents_for(tx, scope)
        names = await _vendor_names(tx)
        summaries = [issue_summary(i, issues, history, consents) for i in issues]
        devices = await _devices(tx, scope)
        visits = [
            {
                "ticket_id": t["id"],
                "unit_name": _place_name(scope, "unit", t["unit_id"]),
                "title": t["title"],
                "planned_at": t["planned_at"],
                "vendor": names.get(t["owner_ref"], "Vendor"),
            }
            for t in history
            if t["owner_type"] == "vendor"
            and t["status"] in OPEN_TICKET_STATUSES
            and t["planned_at"]
            and t["planned_at"] >= now
        ]
        spend = sum(
            s["cost_eur"] or 0 for s in summaries if s["since"] and s["since"] >= month_start
        )
        props = []
        for pid in sorted(scope.property_ids):
            p = scope.props.get(pid)
            props.append(
                {
                    "property_id": pid,
                    "name": p["name"] if p else pid,
                    "city": p["city"] if p else None,
                    "flats": [
                        {
                            "unit_id": u["resource_id"],
                            "name": u["name"],
                            "unit_type": u["unit_type"],
                            "max_occupancy": u["max_occupancy"],
                            "bedrooms": u["bedrooms"],
                        }
                        for u in scope.units.values()
                        if u["property_id"] == pid
                    ],
                }
            )
        payload = {
            "properties": props,
            "open_issues": [s for s in summaries if s["status"] == "open"],
            "pending_consents": [
                _consent_view(c, scope) for c in consents if c["status"] in OPEN_TICKET_STATUSES
            ],
            "device_flags": [d for d in devices if d["flag"] != "ok"],
            "upcoming_visits": visits,
            "spend_this_month_eur": round(spend, 2),
        }
        return await respond(tx, payload)


@router.get("/issues")
async def list_issues(
    claims: PMClaims,
    services: Svc,
    unit: str | None = None,
    status: str | None = None,
    since: AwareDatetime | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict:
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
        issues = await load_issues(tx, scope)
        history = await _repair_history(tx, scope.unit_ids)
        consents = await _consents_for(tx, scope)
        names = await _vendor_names(tx)
        selected = [
            i
            for i in issues
            if (not unit or unit in (i.unit_id, i.unit_name))
            and (not status or i.status == status)
            and (not since or i.since >= since)
        ]
        selected.sort(key=lambda i: (i.status != "open", -i.since.timestamp()))
        chunk = page(selected, limit, cursor)
        items = []
        for i in chunk["items"]:
            items.append(
                {
                    **issue_summary(i, issues, history, consents),
                    "what_was_done": await what_was_done(tx, i, names),
                }
            )
        return await respond(tx, {"items": items, "next_cursor": chunk["next_cursor"]})


@router.get("/issues/{issue_id}")
async def get_issue(issue_id: str, claims: PMClaims, services: Svc) -> dict:
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
        issues = await load_issues(tx, scope)
        issue = next((i for i in issues if i.id == issue_id), None)
        if issue is None:
            raise not_found("issue")
        consents = await _consents_for(tx, scope)
        return await respond(tx, await issue_detail(tx, scope, issue, issues, consents))


@router.get("/consents")
async def list_consents(
    claims: PMClaims,
    services: Svc,
    status: str | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict:
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
        rows = await _consents_for(tx, scope, status=status)
        items = [_consent_view(t, scope) for t in rows]
        return await respond(tx, page(items, limit, cursor))


class ConsentAnswer(BaseModel):
    answer: Literal["yes", "no", "call_me"]
    option_id: str | None = None
    approved_quantity: int | None = Field(default=None, ge=1, le=20)
    note: str | None = Field(default=None, max_length=2000)


@router.post("/consents/{ticket_id}")
async def answer_consent(
    ticket_id: int, body: ConsentAnswer, claims: PMClaims, services: Svc
) -> dict:
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
        t = await tx.get(tickets, ticket_id)
        if (
            t is None
            or t["type"] != "decision"
            or t["owner_type"] != "property_manager"
            or not _consent_in_scope(t, scope)
            or ("quote_update_id" in (t["decision"] or {}) and t["owner_ref"] != claims.sub)
        ):
            raise not_found("consent request")
        if t["status"] == "decided":
            raise ApiError(409, "already_decided", "This request was already answered")
        amount = (t["decision"] or {}).get("amount_eur")
        if amount and body.answer != "call_me" and not claims.step_up:
            raise ApiError(
                403, "step_up_required", "A request with an amount needs a second factor"
            )
        await require_permission(
            services, claims, "ticket:decide", {"ticket_id": ticket_id}, {"kind": t["kind"]}
        )
        # Only a "yes" given here is consent in writing; "call_me" leaves the request open.
        try:
            result = await decide(
                tx,
                services,
                ticket_id,
                claims,
                {**body.model_dump(), "how": "dashboard"},
            )
        except TicketError as exc:
            raise ApiError(exc.status, exc.code, str(exc), getattr(exc, "details", None)) from exc
    return {"id": ticket_id, **result}


@router.get("/devices")
async def list_devices(claims: PMClaims, services: Svc) -> dict:
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
        return await respond(tx, {"items": await _devices(tx, scope)})


@router.get("/reports")
async def list_reports(
    claims: PMClaims,
    services: Svc,
    kind: str | None = None,
    period: str | None = None,
    limit: Limit = 50,
    cursor: str | None = None,
) -> dict:
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
        where = [reports.c.property_id.in_(list(scope.property_ids | scope.building_ids) or [""])]
        if kind:
            where.append(reports.c.kind == kind)
        if period:
            where.append(reports.c.period == period)
        rows = await tx.all(tx.select(reports, *where).order_by(reports.c.at.desc()))
        items = [
            {
                "id": r["id"],
                "kind": r["kind"],
                "period": r["period"],
                "property_id": r["property_id"],
                "summary": r["summary"],
                "items": r["items"],
                "at": r["at"],
            }
            for r in rows
        ]
        return await respond(tx, page(items, limit, cursor))


@router.get("/rules")
async def rules(claims: PMClaims, services: Svc) -> dict:
    async with services.db.tx() as tx:
        scope = await pm_scope(tx, claims)
    out = []
    for pid in sorted(scope.property_ids):
        r = await services.permission.property_rules(pid)
        p = scope.props.get(pid)
        out.append(
            {
                "property_id": pid,
                "property_name": p["name"] if p else pid,
                "consent_threshold_eur": r.consent_threshold_eur,
                "entry_rule": r.entry_rule,
                "preferred_contact": r.preferred_contact,
            }
        )
    return {"items": out}
