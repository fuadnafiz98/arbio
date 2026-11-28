"""``mailbox``: an email nobody handled, resolved to a unit, building or property, and
scored for whether it needs action before a date (plan section 21).

Offline rules cover what the ops mailbox gets: planned building work (no heating or
hot water on a date), a new access code from a date, a quote for the owner to decide,
a neighbour's complaint, and invoices or newsletters, which need nothing.
"""

import re
from datetime import date, datetime, time
from typing import Any

from app.db.models import emails, properties, reservations
from app.routing.places import PlaceIndex
from app.scheduler.handlers.base import (
    BERLIN,
    LIVE,
    add_finding,
    departure_at,
    emit_finding,
    iso,
    result,
    unit_rows,
)

_DATE = r"(\d{1,2})\.(\d{1,2})\.(\d{4})"
PLANNED = re.compile(
    r"wartungsarbeit|bauarbeit|instandhaltung|sanierung|planned (?:work|maintenance)|"
    r"maintenance work|wird .{0,80}getauscht|abgestellt",
    re.IGNORECASE,
)
OUTAGES = (
    (re.compile(r"kein(?:e|en)? warmwasser|no hot water", re.IGNORECASE), "no hot water"),
    (re.compile(r"kein(?:e|en)? heizung|no heating", re.IGNORECASE), "no heating"),
    (re.compile(r"kein(?:en)? strom|no (?:power|electricity)", re.IGNORECASE), "no electricity"),
    (re.compile(r"kein(?:e|en)? wasser\b|no water", re.IGNORECASE), "no water"),
    (re.compile(r"aufzug|lift|elevator", re.IGNORECASE), "lift out of service"),
)
ACCESS = re.compile(
    r"(neue[rn]?|geänderte[rn]?) (tür|haustür|zugangs)?code|türcode|new (door|access|entry) code|"
    r"code .{0,40}(ändert|gilt)",
    re.IGNORECASE,
)
QUOTE = re.compile(r"\bangebot\b|kostenvoranschlag|\bquote\b|\bestimate\b", re.IGNORECASE)
AMOUNT = re.compile(r"(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)\s*(?:EUR|€)", re.IGNORECASE)
COMPLAINT = re.compile(r"beschwerde|lärm|laute musik|polizei|complaint|noise|police", re.IGNORECASE)
IGNORE = re.compile(r"invoice|rechnung|newsletter|commission|provision", re.IGNORECASE)
FORWARDED_FROM = re.compile(r"^\s*(?:Von|From):\s*(.+)$", re.IGNORECASE | re.MULTILINE)
FORWARDED_DATE = re.compile(r"^\s*(?:Datum|Date):\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def _date(text: str, after: str = "") -> date | None:
    m = re.search((after + r"\s*" if after else "") + _DATE, text, re.IGNORECASE)
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _at(day: date, clock: str | None, default: time) -> datetime:
    t = time.fromisoformat(clock.zfill(5)) if clock else default
    return datetime.combine(day, t, BERLIN)


def classify(subject: str, body: str) -> dict[str, Any] | None:
    """Kind, situation, window and amount of an email, or None when it needs nothing."""
    text = f"{subject}\n{body}"
    outages = [label for rx, label in OUTAGES if rx.search(text)]
    if PLANNED.search(text) and (outages or re.search(r"\bvon\b|\bfrom\b", text)):
        day = _date(text, r"am (?:\w+,\s*)?") or _date(text)
        window = re.search(
            r"(?:von|from)\s*(\d{1,2}:\d{2})\s*(?:uhr)?\s*(?:bis|to|until)\s*(?:ca\.\s*|about\s*)?"
            r"(\d{1,2}:\d{2})",
            text,
            re.IGNORECASE,
        )
        start = _at(day, window.group(1) if window else None, time(0, 0)) if day else None
        end = _at(day, window.group(2) if window else None, time(23, 59)) if day else None
        return {
            "kind": "planned_work",
            "situation_type": "building_outage",
            "effective_from": start,
            "effective_to": end,
            "outages": outages,
            "approximate_end": bool(window and re.search(r"ca\.|about", window.group(0))),
        }
    if ACCESS.search(text):
        m = re.search(r"ab (?:dem )?" + _DATE + r"(?:,?\s*(\d{1,2}:\d{2}))?", text, re.IGNORECASE)
        start = None
        if m:
            day = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            start = _at(day, m.group(4), time(0, 0))
        return {
            "kind": "access_change",
            "situation_type": "planned_change",
            "effective_from": start,
            "effective_to": None,
        }
    if QUOTE.search(text):
        m = AMOUNT.search(text)
        amount = float(m.group(1).replace(".", "").replace(",", ".")) if m else None
        return {
            "kind": "info",
            "situation_type": None,
            "effective_from": None,
            "effective_to": None,
            "amount_eur": amount,
        }
    if COMPLAINT.search(text):
        return {
            "kind": "complaint",
            "situation_type": "default_unknown",
            "effective_from": None,
            "effective_to": None,
        }
    if IGNORE.search(text):
        return None
    return None


def source_line(email: Any) -> str:
    received = email["received_at"].astimezone(BERLIN).strftime("%d.%m.%Y")
    body = email["body"] or ""
    orig = FORWARDED_FROM.search(body)
    if orig and re.search(r"weitergeleitet|forwarded", body, re.IGNORECASE):
        when = FORWARDED_DATE.search(body)
        orig_when = when.group(1).strip() if when else received
        return (
            f"email from {orig.group(1).strip()}, {orig_when} "
            f"(forwarded by {email['from_name']} on {received})"
        )
    return f"email from {email['from_name'] or email['from_email']}, {received}"


def _summary(c: dict[str, Any], email: Any, label: str) -> str:
    subject = email["subject"] or ""
    if c["kind"] == "planned_work":
        what = " and ".join(c["outages"]) or "planned work"
        lo, hi = c["effective_from"], c["effective_to"]
        when = ""
        if lo and hi:
            about = "about " if c.get("approximate_end") else ""
            when = f" on {lo:%a %d %b} from {lo:%H:%M} to {about}{hi:%H:%M}"
        elif lo:
            when = f" on {lo:%a %d %b}"
        return f"Planned building work in {label}: {what}{when} ({subject})"
    if c["kind"] == "access_change":
        lo = c["effective_from"]
        when = f" from {lo:%a %d %b %H:%M}" if lo else ""
        return f"New access code for {label}{when}; guests in the flat then need the new code"
    if c["kind"] == "info":
        amount = f" for {c['amount_eur']:,.2f} EUR" if c.get("amount_eur") else ""
        return f"Quote from {email['from_name']} for {label}{amount}: {subject}. Owner decision"
    return f"Complaint about {label}: {subject}"


async def run(services: Any, task: Any) -> dict[str, Any]:
    now = services.now()
    events = found = 0
    async with services.db.tx() as tx:
        pending = await tx.all(
            tx.select(emails, emails.c.status != "handled").order_by(emails.c.received_at)
        )
        if not pending:
            return result()
        units = await unit_rows(tx)
        places: PlaceIndex | None = None
        for email in pending:
            c = classify(email["subject"] or "", email["body"] or "")
            if c is None:
                continue
            scope_type, scope_id = email["scope_type"], email["scope_id"]
            if scope_type != "unit":
                # The subject alone often names the flat ("Top 12") that the body blurs.
                places = places or await PlaceIndex.build(tx)
                sharper = places.resolve(email["subject"] or "")
                if sharper and (scope_type is None or sharper.scope_type == "unit"):
                    scope_type, scope_id = sharper.scope_type, sharper.scope_id
                numbered = _unit_by_number(units, scope_type, scope_id, email["subject"] or "")
                if scope_type != "unit" and numbered:
                    scope_type, scope_id = "unit", numbered
            if not scope_id:
                continue  # stays on the admin board's unlinked list
            in_scope = _units_in(units, scope_type, scope_id)
            property_id = await _property_of(tx, units, scope_type, scope_id)
            city = next((units[u]["city"] for u in in_scope), None)
            label = await _label(tx, units, scope_type, scope_id, in_scope, property_id)
            stay = None
            if c["kind"] == "complaint" and scope_type == "unit":
                stay = await _current_stay(tx, scope_id, now)
            summary = _summary(c, email, label)
            source = source_line(email)
            finding = await add_finding(
                tx,
                services,
                task,
                check="mailbox",
                dedupe_key=f"mailbox:{email['id']}",
                summary=summary,
                situation_type=c["situation_type"],
                subject_ref=scope_id,
                proof=[f"eml:{email['id']}"],
                affected_stays=[stay["resource_id"]] if stay else [],
                deadline_at=c["effective_from"],
                city=city,
                property_id=property_id,
                severity={"planned_work": 80, "access_change": 70, "complaint": 60}.get(
                    c["kind"], 30
                ),
            )
            await tx.set(emails, email["id"], status="handled")
            if finding is None:
                continue
            found += 1
            if c["kind"] == "info":
                continue  # an owner decision later; nothing for a session now
            refs = {
                "email_id": email["id"],
                "scope_type": scope_type,
                "scope_id": scope_id,
                "property_id": property_id,
                "kind": c["kind"],
                "situation_type": c["situation_type"],
                "effective_from": iso(c["effective_from"]),
                "effective_to": iso(c["effective_to"]),
                "source": source,
                "summary": summary,
                "reservation_id": stay["resource_id"] if stay else None,
            }
            text = f"{summary}. Source: {source}"
            events += await emit_finding(tx, services, finding, refs, text)
    return result(events, found)


def _units_in(units: dict[str, Any], scope_type: str | None, scope_id: str) -> list[str]:
    col = {"unit": "resource_id", "building": "building_id", "property": "property_id"}.get(
        scope_type or ""
    )
    return [uid for uid, u in units.items() if col and u[col] == scope_id]


_NUMBERED = re.compile(r"\b(?:top|wohnung|flat|apartment|apt\.?)\s*(\d+(?:\.\d+)?)\b", re.I)


def _unit_by_number(
    units: dict[str, Any], scope_type: str | None, scope_id: str | None, subject: str
) -> str | None:
    """A flat named by its number ("Top 12") inside the resolved property or building."""
    m = _NUMBERED.search(subject)
    if not m or scope_type not in ("property", "building"):
        return None
    col = "property_id" if scope_type == "property" else "building_id"
    hits = [
        uid
        for uid, u in units.items()
        if u[col] == scope_id
        and re.sub(
            r"^(top|wohnung|flat|apartment)\s*",
            "",
            str((u["raw"].get("profile") or {}).get("unitNumber") or ""),
            flags=re.I,
        )
        == m.group(1)
    ]
    return hits[0] if len(hits) == 1 else None


async def _property_of(
    tx: Any, units: dict[str, Any], scope_type: str | None, scope_id: str
) -> str | None:
    if scope_type == "property":
        return scope_id
    if scope_type == "unit" and scope_id in units:
        return units[scope_id]["property_id"]
    if scope_type == "building":
        for u in units.values():
            if u["building_id"] == scope_id and u["property_id"]:
                return u["property_id"]
        bld = await tx.get(properties, scope_id)
        if bld and bld["parent_pms_id"]:
            parent = await tx.first(
                tx.select(properties, properties.c.pms_id == bld["parent_pms_id"])
            )
            return parent["resource_id"] if parent else None
    return None


async def _label(
    tx: Any,
    units: dict[str, Any],
    scope_type: str | None,
    scope_id: str,
    in_scope: list[str],
    property_id: str | None,
) -> str:
    if scope_type == "unit" and scope_id in units:
        return units[scope_id]["name"]
    prop = await tx.get(properties, property_id) if property_id else None
    prop_name = (prop["name"] if prop else None) or property_id or scope_id
    names = ", ".join(sorted(units[u]["name"] for u in in_scope))
    if scope_type == "building":
        sides = {
            ((units[u]["raw"].get("profile") or {}).get("locationInBuilding") or "").split(" ")[0]
            for u in in_scope
        }
        side = sides.pop().lower() if len(sides) == 1 else ""
        where = f"the {side} building of {prop_name}" if side else f"a building of {prop_name}"
        return f"{where} ({names})" if names else where
    return f"{prop_name} ({names})" if names else prop_name


async def _current_stay(tx: Any, unit_id: str, now: datetime) -> Any:
    """The stay in the flat now, else the one that just left (a complaint about last night)."""
    rows = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id == unit_id,
            reservations.c.lifecycle_state.in_((*LIVE, "completed")),
            reservations.c.arrival_date <= now.astimezone(BERLIN).date(),
        ).order_by(reservations.c.arrival_date.desc())
    )
    for r in rows:
        if departure_at(r) >= now:
            return r
    return rows[0] if rows else None
