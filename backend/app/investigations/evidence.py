import re
from datetime import datetime, timedelta
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy.dialects.postgresql import JSONB

from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    emails,
    faults,
    knowledge,
    locks,
    needs,
    properties,
    reservations,
    tickets,
    units,
)
from app.db.session import Row, Tx
from app.ingest.redact import HANDLE_RE, Scope
from app.scheduler.handlers.base import LIVE, arrival_at, departure_at, local_date

MAX_SCOPE = 6
MAX_RESULTS = 12
MAX_UNITS = 24
MAX_ROWS = 96
Read = Literal["work", "stays", "equipment", "knowledge", "mail"]
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_BUILDING_SIDES = {
    "front": re.compile(r"\b(?:front building|vorderhaus|vh)\b", re.I),
    "back": re.compile(r"\b(?:back building|rear building|hinterhaus|hh)\b", re.I),
}
_EMAIL = re.compile(r"\b[\w.%+\-]+@[\w.\-]+\.[a-zA-Z]{2,}\b")
_PHONE = re.compile(r"(?<!\w)\+\d(?:[(). \-]{0,3}\d){7,14}(?!\w)")
_GENERIC_UNIT_LABELS = {"apartment", "flat", "loft", "penthouse", "studio", "unit", "wohnung"}


class Lookup(BaseModel):
    area_refs: list[str] = Field(default_factory=list, max_length=MAX_SCOPE)
    reads: list[Read] = Field(default_factory=list, max_length=5)
    search_terms: list[str] = Field(default_factory=list, max_length=8)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_window(self) -> "Lookup":
        if (self.starts_at is None) != (self.ends_at is None):
            raise ValueError("A window needs a start and an end")
        if self.starts_at and self.ends_at:
            length = self.ends_at - self.starts_at
            if length <= timedelta(0) or length > timedelta(days=30):
                raise ValueError("The window must be between zero and thirty days")
        return self


class Evidence(BaseModel):
    ref: str
    summary: str
    unit_id: str | None = None
    scope_ref: str | None = None
    status: str | None = None
    owner_ref: str | None = None
    verified_at: AwareDatetime | None = None
    matched_by: str | None = None


def safe_text(services: Any, value: str | None, limit: int = 800) -> str:
    value, _ = services.redactor.scrub(value, Scope(fallback_id="investigation"))
    masked = HANDLE_RE.sub("[credential withheld]", value or "")
    return _PHONE.sub("[phone withheld]", _EMAIL.sub("[email withheld]", masked))[:limit]


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.casefold()))


def _phrase(text: str, value: str | None) -> bool:
    if not value:
        return False
    phrase = r"\W+".join(re.escape(word) for word in _WORD.findall(value.casefold()))
    return bool(phrase and re.search(r"(?<!\w)" + phrase + r"(?!\w)", text.casefold()))


def _cited_location(text: str, row: Row, kind: str) -> str | None:
    profile = (row["raw"] or {}).get("profile") or {}
    label = row["name"] or ""
    city = row["city"]
    if kind == "city":
        labels = [label, city, "Vienna" if city in {"Wien", "Vienna"} else None]
    elif kind == "unit":
        number = str(profile.get("unitNumber") or "")
        short_label = label.partition(" ")[2]
        labels = [label, row["slug"], number if len(number) > 2 else None]
        if short_label.casefold() not in _GENERIC_UNIT_LABELS:
            labels.append(short_label)
        if number.isdigit():
            labels.extend(
                f"{word} {number}"
                for word in ("flat", "unit", "apartment", "top", "wohnung", "loft", "studio")
            )
    else:
        street = (profile.get("address") or {}).get("street")
        labels = [label, street, row["postcode"] if kind == "property" else None]
        if street and "straße" in street.casefold():
            labels.append(re.sub("straße", "str.", street, flags=re.I))
    return next(
        (alias for alias in labels if alias and len(alias) >= 4 and _phrase(text, alias)), None
    )


def _ref_from_input(event: Row) -> set[str]:
    refs = event["refs"] or {}
    return {
        value
        for key in ("unit_id", "unitResourceId", "property_id", "building_id")
        if isinstance(value := refs.get(key), str)
    }


async def directory(tx: Tx, event: Row, text: str) -> tuple[list[Evidence], bool]:
    """Find matching asset labels, city names and addresses without reading guest records."""
    explicit = _ref_from_input(event)
    terms = list(
        dict.fromkeys(
            word for word in _WORD.findall(text.casefold()) if len(word) >= 3 or word.isdigit()
        )
    )
    terms = sorted(terms, key=len, reverse=True)[:28]
    if "vienna" in terms:
        terms.append("wien")
    if not (terms or explicit):
        return [], False

    found = []
    truncated = False
    for table in (units, properties):
        city = table.c.city
        cols = [table.c.name, city, table.c.resource_id]
        if table is units:
            cols.extend((table.c.slug, table.c.raw["profile"]["unitNumber"].astext))
        else:
            cols.extend((table.c.postcode, table.c.raw["profile"]["address"]["street"].astext))
        filters = [
            sa.func.lower(col).contains(word, autoescape=True) for col in cols for word in terms
        ]
        rows = await tx.all(
            tx.select(table, sa.or_(table.c.resource_id.in_(explicit), *filters))
            .order_by(table.c.resource_id)
            .limit(MAX_ROWS + 1)
        )
        truncated |= len(rows) > MAX_ROWS
        for row in rows[:MAX_ROWS]:
            kind = "unit" if table is units else row["layer"]
            identifier = row["resource_id"]
            alias = (
                identifier
                if identifier in explicit or _phrase(text, identifier)
                else _cited_location(text, row, kind)
            )
            if alias is None:
                continue
            found.append(
                Evidence(
                    ref=f"{kind}:{identifier}",
                    summary=f"{row['name'] or identifier} ({row['city'] or kind})",
                    unit_id=identifier if kind == "unit" else None,
                    scope_ref=f"{kind}:{identifier}",
                    matched_by=alias,
                )
            )

    buildings, incomplete = await _building_candidates(tx, text, found)
    existing_refs = {item.ref for item in found}
    found.extend(item for item in buildings if item.ref not in existing_refs)
    found.sort(
        key=lambda record: (record.ref.startswith("city:"), record.unit_id is None, record.ref)
    )
    truncated |= incomplete
    return found[:MAX_RESULTS], truncated or len(found) > MAX_RESULTS


async def _building_candidates(
    tx: Tx,
    text: str,
    found: list[Evidence],
) -> tuple[list[Evidence], bool]:
    sides = {side for side, pattern in _BUILDING_SIDES.items() if pattern.search(text)}
    anchors = {
        row.ref.partition(":")[2]: row.summary
        for row in found
        if row.ref.startswith(("city:", "property:", "unit:"))
    }
    if not (anchors and sides):
        return [], False
    rows = await tx.all(
        tx.select(
            units,
            sa.or_(
                units.c.property_id.in_(anchors),
                units.c.city_id.in_(anchors),
                units.c.resource_id.in_(anchors),
            ),
        )
        .order_by(units.c.resource_id)
        .limit(MAX_ROWS + 1)
    )
    buildings = {}
    for row in rows[:MAX_ROWS]:
        location = ((row["raw"] or {}).get("profile") or {}).get("locationInBuilding") or ""
        side = next((side for side in sides if _BUILDING_SIDES[side].search(location)), None)
        if side and row["building_id"]:
            ref = f"building:{row['building_id']}"
            parent = anchors.get(row["property_id"], f"{row['property_id']} ({row['city']})")
            buildings[ref] = Evidence(
                ref=ref,
                summary=f"{side.title()} building at {parent}",
                scope_ref=ref,
                matched_by=f"{side} building",
            )
    return list(buildings.values()), len(rows) > MAX_ROWS


async def _scoped_units(tx: Tx, area_refs: list[str]) -> tuple[list[Row], set[str]]:
    ids = {ref.partition(":")[2] for ref in area_refs}
    rows = await tx.all(
        tx.select(
            units,
            sa.or_(
                *(
                    units.c[col].in_(ids)
                    for col in ("resource_id", "building_id", "property_id", "city_id")
                )
            ),
        )
        .order_by(units.c.resource_id)
        .limit(MAX_UNITS + 1)
    )
    return rows, ids


def _ranking(records: list[Evidence], terms: list[str]) -> list[Evidence]:
    words = {word for term in terms for word in _words(term) if len(word) >= 3}
    return sorted(records, key=lambda row: -len(words & _words(row.summary)))


async def scoped_reads(tx: Tx, services: Any, lookup: Lookup) -> tuple[list[Evidence], list[str]]:
    if not lookup.area_refs:
        return [], []
    now = services.now()
    start = lookup.starts_at or now
    end = lookup.ends_at or now + timedelta(days=2)
    unit_rows, area_ids = await _scoped_units(tx, lookup.area_refs)
    limitations = []
    if len(unit_rows) > MAX_UNITS:
        limitations.append(
            "Asset scope exceeded the read limit. Narrow the location or continue with an operator."
        )
    unit_rows = unit_rows[:MAX_UNITS]
    unit_ids = {unit["resource_id"] for unit in unit_rows}
    inherited = (
        area_ids
        | unit_ids
        | {
            unit[key]
            for unit in unit_rows
            for key in ("building_id", "property_id", "city_id")
            if unit[key]
        }
    )
    operational_scopes = (
        area_ids
        | unit_ids
        | {unit[key] for unit in unit_rows for key in ("building_id", "property_id") if unit[key]}
    )
    result = []
    for read in dict.fromkeys(lookup.reads):
        if read == "work":
            records = await _work(tx, services, unit_ids, operational_scopes, start, end)
        elif read == "stays":
            records = await _stays(tx, unit_ids, start, end)
        elif read == "equipment":
            records = await _equipment(tx, services, unit_ids, operational_scopes, now)
        elif read == "knowledge":
            records = await _knowledge(tx, services, inherited, now)
        else:
            records = await _mail(tx, services, operational_scopes, now)
        if len(records) >= MAX_RESULTS:
            limitations.append(
                f"Only the first {MAX_RESULTS} results of the {read} read are shown."
            )
        result.extend(_ranking(records, lookup.search_terms)[:MAX_RESULTS])
    return result, limitations


async def _work(
    tx: Tx, services: Any, unit_ids: set[str], scopes: set[str], start: datetime, end: datetime
) -> list[Evidence]:
    fault_rows = await tx.all(
        tx.select(
            faults,
            faults.c.scope_id.in_(scopes),
            faults.c.status == "open",
            sa.or_(faults.c.effective_from.is_(None), faults.c.effective_from < end),
            sa.or_(faults.c.effective_to.is_(None), faults.c.effective_to > start),
        )
        .order_by(faults.c.updated_at.desc(), faults.c.id)
        .limit(MAX_RESULTS)
    )
    work_rows = await tx.all(
        tx.select(
            tickets,
            sa.or_(
                tickets.c.unit_id.in_(unit_ids),
                tickets.c.fault_id.in_([row["id"] for row in fault_rows]),
            ),
            tickets.c.status.in_(OPEN_TICKET_STATUSES),
            sa.or_(
                tickets.c.kind.is_(None),
                ~tickets.c.kind.in_(("operational_investigation", "portfolio_readiness")),
            ),
        )
        .order_by(tickets.c.updated_at.desc(), tickets.c.id)
        .limit(MAX_RESULTS)
    )
    case_rows = await tx.all(
        tx.select(cases, cases.c.unit_id.in_(unit_ids), cases.c.status == "open")
        .order_by(cases.c.updated_at.desc(), cases.c.id)
        .limit(MAX_RESULTS)
    )
    needs_per_case = {}
    for row in await tx.all(
        tx.select(
            needs,
            needs.c.case_id.in_([case["id"] for case in case_rows]),
            needs.c.status == "open",
        )
        .order_by(needs.c.id)
        .limit(MAX_ROWS)
    ):
        need = row["situation_type"]
        if row["hypothesis"]:
            need += f" ({row['hypothesis']})"
        needs_per_case.setdefault(row["case_id"], []).append(need)
    return (
        [
            Evidence(
                ref=f"fault:{row['id']}",
                summary=safe_text(
                    services, f"{row['family'] or ''} {row['title'] or ''} {row['symptom']}"
                ),
                unit_id=row["scope_id"] if row["scope"] == "unit" else None,
                scope_ref=f"{row['scope']}:{row['scope_id']}",
                owner_ref=row["owner_team"],
                status=row["status"],
                verified_at=row["updated_at"],
            )
            for row in fault_rows
        ]
        + [
            Evidence(
                ref=f"ticket:{row['id']}",
                summary=safe_text(services, f"{row['title']} ({row['status']})"),
                unit_id=row["unit_id"],
                owner_ref=row["owner_ref"] if row["owner_type"] == "team" else None,
                status=row["status"],
                verified_at=row["updated_at"],
            )
            for row in work_rows
        ]
        + [
            Evidence(
                ref=f"case:{row['id']}",
                summary=safe_text(
                    services, "Open guest case. " + ", ".join(needs_per_case.get(row["id"], []))
                ),
                unit_id=row["unit_id"],
                owner_ref=row["behind_team"] or "guest_comm_de_at",
                status=row["status"],
                verified_at=row["updated_at"],
            )
            for row in case_rows
        ]
    )


async def _stays(tx: Tx, unit_ids: set[str], start: datetime, end: datetime) -> list[Evidence]:
    rows = await tx.all(
        tx.select(
            reservations,
            reservations.c.unit_id.in_(unit_ids),
            reservations.c.lifecycle_state.in_(LIVE),
            reservations.c.arrival_date <= local_date(end),
            reservations.c.departure_date >= local_date(start),
        )
        .order_by(reservations.c.arrival_date, reservations.c.resource_id)
        .limit(MAX_ROWS)
    )
    result = []
    for row in rows:
        arrival, departure = arrival_at(row), departure_at(row)
        if arrival < end and departure > start:
            result.append(
                Evidence(
                    ref=f"stay:{row['resource_id']}",
                    summary=f"{row['lifecycle_state']}, arrival {arrival.isoformat()}, departure {departure.isoformat()}",
                    unit_id=row["unit_id"],
                    status=row["lifecycle_state"],
                )
            )
    return result


async def _equipment(
    tx: Tx, services: Any, unit_ids: set[str], scopes: set[str], now: datetime
) -> list[Evidence]:
    rows = await tx.all(
        tx.select(
            locks,
            sa.or_(locks.c.unit_id.in_(unit_ids), locks.c.scope_id.in_(scopes)),
            sa.or_(locks.c.last_seen_at.is_(None), locks.c.last_seen_at <= now),
        )
        .order_by(locks.c.resource_id)
        .limit(MAX_ROWS)
    )
    return [
        Evidence(
            ref=f"lock:{row['resource_id']}",
            summary=safe_text(
                services,
                f"{row['name']}: {row['status'] or 'status unknown'}, "
                f"battery {row['battery'] if row['battery'] is not None else 'unknown'}"
                + ("%" if row["battery"] is not None else ""),
            ),
            unit_id=row["unit_id"],
            scope_ref=f"{row['scope_type']}:{row['scope_id']}" if row["scope_id"] else None,
            status=row["status"],
            verified_at=row["last_seen_at"],
        )
        for row in rows
    ]


async def _knowledge(tx: Tx, services: Any, scopes: set[str], now: datetime) -> list[Evidence]:
    included = [
        knowledge.c.links.contains(sa.cast([{"resourceId": scope, "linkMode": "include"}], JSONB))
        for scope in sorted(scopes)
    ]
    rows = await tx.all(
        tx.select(
            knowledge,
            sa.or_(*included),
            sa.or_(knowledge.c.created_at.is_(None), knowledge.c.created_at <= now),
        )
        .order_by(knowledge.c.created_at.desc().nulls_last(), knowledge.c.resource_id)
        .limit(MAX_ROWS)
    )
    return [
        Evidence(
            ref=f"knowledge:{row['resource_id']}",
            summary=safe_text(services, f"{row['title']}. {row['body']}"),
            scope_ref=",".join(
                item["resourceId"]
                for item in row["links"]
                if item.get("linkMode") == "include" and item.get("resourceId") in scopes
            ),
            verified_at=row["created_at"],
        )
        for row in rows
        if not any(
            item.get("linkMode") == "exclude" and item.get("resourceId") in scopes
            for item in row["links"]
        )
    ]


async def _mail(tx: Tx, services: Any, scopes: set[str], now: datetime) -> list[Evidence]:
    rows = await tx.all(
        tx.select(emails, emails.c.scope_id.in_(scopes), emails.c.received_at <= now)
        .order_by(emails.c.received_at.desc(), emails.c.id)
        .limit(MAX_ROWS)
    )
    return [
        Evidence(
            ref=f"mail:{row['id']}",
            summary=safe_text(services, f"{row['subject'] or ''}. {row['body'] or ''}"),
            scope_ref=f"{row['scope_type']}:{row['scope_id']}",
            verified_at=row["received_at"],
        )
        for row in rows
    ]
