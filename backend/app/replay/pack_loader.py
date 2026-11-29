"""Load the data pack into Postgres (plan sections 5 and 30, phase B1).

Three things happen before anything is indexed or shown to a model:

- the organisation id from ``_meta.json`` is stamped on every row;
- credentials are taken out of all text and replaced by handles; ``raw`` is stored
  after this step, so no table that retrieval or a model reads holds a real code;
- the open pack jobs get goal keys, so a new need links to an existing job.
"""

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.adapters.calendar import checkin_guide, guide_send_at
from app.db.models import (
    ENGINE_TABLES,
    PACK_TABLES,
    access_codes,
    climate_devices,
    conversations,
    credentials,
    emails,
    knowledge,
    locks,
    messages,
    people,
    properties,
    reservations,
    sim_state,
    ticket_updates,
    tickets,
    unit_sensors,
    units,
    vendors,
)
from app.db.session import Tx
from app.facts import extract
from app.ingest import credentials as vault_store
from app.ingest.goal_keys import for_pack_job, slugify, trade_for
from app.ingest.redact import Found, Redactor, Scope, Vault, make_handle
from app.replay.situations import read_timeline
from app.retrieval import index as chunk_index
from app.routing.places import PlaceIndex
from app.timeutil import DEFAULT_ZONE as BERLIN
from app.timeutil import tz_name_for_city
from app.vendors.seed import seed_vendors


def _read(pack: Path, name: str) -> Any:
    return json.loads((pack / name).read_text())


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    from app.timeutil import to_utc

    return to_utc(datetime.fromisoformat(value))


async def clear(tx: Tx, *, pack_too: bool) -> None:
    from app.ontology import ground as ontology_ground

    tables = list(ENGINE_TABLES) + (list(PACK_TABLES) if pack_too else [])
    for table in reversed(tables):
        await tx.execute(sa.delete(table).where(table.c.organisation_id == tx.org))
    ontology_ground.invalidate(tx.org)
    tx.after_commit(lambda org=tx.org: ontology_ground.invalidate(org))


class _Loader:
    def __init__(self, tx: Tx, vault: Vault, pack: Path, config: Path):
        self.tx = tx
        self.vault = vault
        self.pack = pack
        self.config = config
        self.redactor = Redactor()
        self.counts: dict[str, int] = {}
        self.unit_rows: dict[str, dict[str, Any]] = {}
        self.layers: dict[str, dict[str, Any]] = {}

    async def _handles(self) -> set[str]:
        stmt = sa.select(sa.distinct(credentials.c.handle)).where(
            credentials.c.organisation_id == self.tx.org
        )
        return set(await self.tx.scalars(stmt))

    def count(self, name: str, n: int = 1) -> None:
        self.counts[name] = self.counts.get(name, 0) + n

    async def register(
        self, found: list[Found], source_ref: str, source_at: datetime | None
    ) -> None:
        for f in found:
            # Values already known only had their handle substituted; new ones are stored.
            if f.scope_type:
                await vault_store.register(
                    self.tx,
                    self.vault,
                    f,
                    source_ref=source_ref,
                    source_at=source_at,
                    recompute=False,
                )
                self.count("credentials")
            self.redactor.remember(f.value, f.handle)

    # -- structure -----------------------------------------------------------------------

    def unit_scope(self, unit_id: str | None, reservation_id: str | None = None) -> Scope:
        u = self.unit_rows.get(unit_id or "")
        return Scope(reservation_id, unit_id, u["property_id"] if u else None)

    async def load(self) -> dict[str, int]:
        props = _read(self.pack, "properties.json")
        unit_docs = _read(self.pack, "units.json")
        locks_doc = _read(self.pack, "smart_locks.json")
        by_pms = {p["pmsId"]: p for p in props}
        for p in props:
            self.layers[p["resourceId"]] = p

        def ancestor(pms: str | None, layer: str) -> dict[str, Any] | None:
            while pms:
                node = by_pms.get(pms)
                if node is None:
                    return None
                if node["layer"] == layer:
                    return node
                pms = node.get("parent")
            return None

        for u in unit_docs:
            bld = ancestor(u.get("parent"), "building")
            prp = ancestor(u.get("parent"), "property")
            cty = ancestor(u.get("parent"), "city")
            self.unit_rows[u["resourceId"]] = {
                "building_id": bld["resourceId"] if bld else None,
                "property_id": prp["resourceId"] if prp else None,
                "city_id": cty["resourceId"] if cty else None,
                "city": cty["city"] if cty else None,
            }

        # Pass 1: credentials held in structured fields.
        for code in locks_doc["accessCodes"]:
            rsv = code.get("reservationResourceId")
            if not rsv:
                continue
            handle = make_handle(rsv, "door_code")
            f = Found(
                code["code"], "door_code", handle, "reservation", rsv, _ts(code.get("validFrom"))
            )
            await vault_store.register(
                self.tx,
                self.vault,
                f,
                source_ref=code["resourceId"],
                source_at=_ts(code.get("validFrom")),
                valid_to=_ts(code.get("validUntil")),
                recompute=False,
            )
            self.redactor.remember(code["code"], handle)
        for u in unit_docs:
            wifi = ((u.get("profile") or {}).get("wifiDetails") or {}).get("password")
            if wifi:
                handle = make_handle(u["resourceId"], "wifi")
                await self.register(
                    [Found(wifi, "wifi", handle, "unit", u["resourceId"])],
                    f"{u['resourceId']}:wifi",
                    _ts(u.get("updatedAt")),
                )
        for p in props:
            for step in (p.get("accessInfo") or {}).get("checkInSteps") or []:
                code = (step.get("lock") or {}).get("defaultCode")
                if code:
                    prp = p if p["layer"] == "property" else ancestor(p.get("parent"), "property")
                    scope_id = (prp or p)["resourceId"]
                    await self.register(
                        [
                            Found(
                                code,
                                "building_code",
                                make_handle(scope_id, "building_code"),
                                "property",
                                scope_id,
                            )
                        ],
                        f"{p['resourceId']}:defaultCode",
                        _ts(p.get("updatedAt")),
                    )

        # Pass 2: prose. Knowledge first, so its values become known for everything after.
        kn_docs = _read(self.pack, "knowledge.json")
        kn_rows = []
        for k in kn_docs:
            rev = k["latestRevision"]
            links = k.get("links") or []
            unit_link = next(
                (li["resourceId"] for li in links if li["resourceType"] == "unit"), None
            )
            prop_link = next(
                (li["resourceId"] for li in links if li["resourceType"] == "property"), None
            )
            scope = self.unit_scope(unit_link) if unit_link else Scope(None, None, prop_link)
            if prop_link and not scope.property_id:
                scope.property_id = prop_link
            body, found = self.redactor.scrub(rev["bodyMarkdown"], scope)
            await self.register(found, k["resourceId"], _ts(rev.get("createdAt")))
            raw, _ = self.redactor.scrub_json(k, scope)
            kn_rows.append(
                {
                    "resource_id": k["resourceId"],
                    "title": rev["title"],
                    "body": body,
                    "tags": rev.get("tags") or [],
                    "created_at": _ts(rev.get("createdAt")),
                    "created_by": rev.get("createdBy"),
                    "links": links,
                    "raw": raw,
                }
            )

        unit_raws: dict[str, dict[str, Any]] = {}
        for u in unit_docs:
            scope = self.unit_scope(u["resourceId"])
            notes = (u.get("operationalInfo") or {}).get("notes") or ""
            _, found = self.redactor.scrub(notes, scope)
            await self.register(found, f"{u['resourceId']}:notes", _ts(u.get("updatedAt")))
            raw, found = self.redactor.scrub_json(u, scope)
            await self.register(found, f"{u['resourceId']}:record", _ts(u.get("updatedAt")))
            unit_raws[u["resourceId"]] = raw

        prop_raws: dict[str, dict[str, Any]] = {}
        for p in props:
            prp = p if p["layer"] == "property" else ancestor(p.get("parent"), "property")
            scope = Scope(None, None, prp["resourceId"] if prp else None)
            raw, found = self.redactor.scrub_json(p, scope)
            await self.register(found, f"{p['resourceId']}:notes", _ts(p.get("updatedAt")))
            prop_raws[p["resourceId"]] = raw

        # Rows for the structure.
        prop_rows = []
        for p in props:
            prof = p.get("profile") or {}
            addr = prof.get("address") or {}
            geo = addr.get("geoLocation") or {}
            city = p.get("city") or addr.get("city")
            if not city:
                cty = ancestor(p.get("parent"), "city")
                city = cty["city"] if cty else None
            prop_rows.append(
                {
                    "resource_id": p["resourceId"],
                    "layer": p["layer"],
                    "pms_id": p["pmsId"],
                    "parent_pms_id": p.get("parent"),
                    "name": prof.get("name") or p.get("city"),
                    "city": city,
                    "timezone": tz_name_for_city(city),
                    "postcode": addr.get("zipCode"),
                    "lat": geo.get("lat"),
                    "lon": geo.get("lng"),
                    "raw": prop_raws[p["resourceId"]],
                }
            )
        await self.tx.insert_many(properties, prop_rows)
        self.count("properties", len(prop_rows))

        unit_insert = []
        for u in unit_docs:
            prof = u.get("profile") or {}
            unit_insert.append(
                {
                    "resource_id": u["resourceId"],
                    "pms_id": u["pmsId"],
                    "name": prof.get("name") or u["resourceId"],
                    "slug": slugify(prof.get("name") or u["resourceId"]),
                    "max_occupancy": u.get("maxOccupancy"),
                    "bedrooms": u.get("bedrooms"),
                    "unit_type": prof.get("unitType"),
                    "raw": unit_raws[u["resourceId"]],
                    **self.unit_rows[u["resourceId"]],
                }
            )
        await self.tx.insert_many(units, unit_insert)
        self.count("units", len(unit_insert))
        await self.tx.insert_many(knowledge, kn_rows)
        self.count("knowledge", len(kn_rows))

        places = await PlaceIndex.build(self.tx)
        await self._reservations()
        await self._locks(locks_doc, unit_docs, props, ancestor)
        await self._climate_devices()
        await self._unit_sensors()
        people_docs = _read(self.pack, "people.json")
        await self._people(people_docs)
        await self._emails(places)
        vendor_names = await seed_vendors(
            self.tx,
            json.loads((self.config / "vendors.seed.json").read_text()),
            {p["_id"]: p for p in people_docs},
        )
        self.count("vendors", len({v for v, _ in vendor_names.values()}))
        await self._jobs(vendor_names)
        await self._conversations()
        await self._checkin_guides(unit_raws)

        # Statuses for every credential, then facts, inventory, and the search index.
        for h in await self._handles():
            await vault_store.recompute_handle(self.tx, h)
        await self._facts(unit_docs, kn_rows, props)
        from app.inventory.seed import seed_inventory

        self.count("inventory_items", await seed_inventory(self.tx))
        await self._index(unit_docs, kn_rows, props)
        return self.counts

    async def _reservations(self) -> None:
        rows = []
        for r in _read(self.pack, "reservations.json"):
            g = r.get("guest") or {}
            scope = self.unit_scope(r["unitResourceId"], r["resourceId"])
            raw, found = self.redactor.scrub_json(r, scope)
            await self.register(
                found, f"{r['resourceId']}:record", _ts(r.get("reservationCreatedAt"))
            )
            comp = g.get("composition") or {}
            rows.append(
                {
                    "resource_id": r["resourceId"],
                    "unit_id": r["unitResourceId"],
                    "lifecycle_state": r["lifecycleState"],
                    "payment_state": r.get("paymentState"),
                    "channel": r.get("channelName"),
                    "arrival_date": date.fromisoformat(r["arrivalDate"]),
                    "departure_date": date.fromisoformat(r["departureDate"]),
                    "check_in_time": r.get("checkInTime"),
                    "check_out_time": r.get("checkOutTime"),
                    "guest_first_name": g.get("firstName"),
                    "guest_last_name": g.get("lastName"),
                    "guest_name": g.get("fullName"),
                    "guest_phone": g.get("phone"),
                    "guest_email": g.get("email"),
                    "language": g.get("preferredLanguage") or "en",
                    "identity_verified": bool((g.get("identity") or {}).get("identityVerified")),
                    "num_guests": comp.get("numberOfGuests"),
                    "total_price": r.get("totalPrice"),
                    "total_paid": r.get("totalPaid"),
                    "created_at": _ts(r.get("reservationCreatedAt")),
                    "raw": raw,
                }
            )
        await self.tx.insert_many(reservations, rows)
        self.count("reservations", len(rows))

    async def _climate_devices(self) -> None:
        """Mock thermostats from ``config/climate_devices.seed.json`` (weather check)."""
        path = self.config / "climate_devices.seed.json"
        if not path.exists():
            return
        known = set(self.unit_rows)
        rows = [
            {
                "resource_id": d["resource_id"],
                "unit_id": d["unit_id"],
                "provider": d.get("provider"),
                "name": d["name"],
                "kind": d["kind"],
                "capabilities": d.get("capabilities") or ["heat", "eco", "off"],
                "status": d.get("status", "online"),
                "mode": d.get("mode", "eco"),
                "setpoint_c": d.get("setpoint_c"),
                "current_c": d.get("current_c"),
                "rate_c_per_h": d.get("rate_c_per_h", 1.5),
                "raw": d,
            }
            for d in json.loads(path.read_text())["devices"]
            if not known or d["unit_id"] in known
        ]
        await self.tx.insert_many(climate_devices, rows)
        self.count("climate_devices", len(rows))

    async def _unit_sensors(self) -> None:
        """Mock apartment sensors from ``config/sensors.seed.json``."""
        path = self.config / "sensors.seed.json"
        if not path.exists():
            return
        known = set(self.unit_rows)
        rows = [
            {
                "resource_id": s["resource_id"],
                "unit_id": s["unit_id"],
                "provider": s.get("provider"),
                "name": s["name"],
                "kind": s["kind"],
                "status": s.get("status", "online"),
                "battery": s.get("battery"),
                "reading": s.get("reading") or {},
                "raw": s,
            }
            for s in json.loads(path.read_text())["sensors"]
            if not known or s["unit_id"] in known
        ]
        await self.tx.insert_many(unit_sensors, rows)
        self.count("unit_sensors", len(rows))

    async def _locks(
        self, doc: dict[str, Any], unit_docs: list[dict], props: list[dict], ancestor
    ) -> None:
        where: dict[str, tuple[str, str, str | None]] = {}
        for u in unit_docs:
            for step in (u.get("accessInfo") or {}).get("checkInSteps") or []:
                lid = (step.get("lock") or {}).get("smartLockResourceId")
                if lid:
                    where[lid] = ("unit", u["resourceId"], u["resourceId"])
        for p in props:
            for step in (p.get("accessInfo") or {}).get("checkInSteps") or []:
                lid = (step.get("lock") or {}).get("smartLockResourceId")
                if lid and lid not in where:
                    where[lid] = (p["layer"], p["resourceId"], None)
        rows = []
        for d in doc["devices"]:
            scope_type, scope_id, unit_id = where.get(d["resourceId"], ("unknown", None, None))
            rows.append(
                {
                    "resource_id": d["resourceId"],
                    "provider": d.get("provider"),
                    "name": d["name"],
                    "kind": d.get("deviceKind"),
                    "status": d.get("status"),
                    "battery": d.get("batteryLevel"),
                    "lock_state": d.get("lockState"),
                    "last_seen_at": _ts(d.get("lastSeenAt")),
                    "scope_type": scope_type,
                    "scope_id": scope_id,
                    "unit_id": unit_id,
                    "raw": d,
                }
            )
        await self.tx.insert_many(locks, rows)
        codes = [
            {
                "resource_id": c["resourceId"],
                "lock_id": c["smartLockResourceId"],
                "reservation_id": c.get("reservationResourceId"),
                "handle": make_handle(c["reservationResourceId"], "door_code")
                if c.get("reservationResourceId")
                else "",
                "valid_from": _ts(c.get("validFrom")),
                "valid_until": _ts(c.get("validUntil")),
                "status": c.get("status"),
            }
            for c in doc["accessCodes"]
        ]
        await self.tx.insert_many(access_codes, codes)
        self.count("locks", len(rows))
        self.count("access_codes", len(codes))

    async def _people(self, docs: list[dict]) -> None:
        teams = {p["_id"]: p["name"] for p in docs if p["type"] == "Team"}
        rows = []
        for p in docs:
            attrs = p.get("attributes") or {}
            rows.append(
                {
                    "id": p["_id"],
                    "type": p["type"],
                    "name": p["name"],
                    "parent_id": p.get("parent"),
                    "team": teams.get(p.get("parent") or "")
                    if p["type"] == "Employee"
                    else (p["name"] if p["type"] == "Team" else None),
                    "languages": attrs.get("languages") or [],
                    "city": attrs.get("city"),
                    "availability": attrs.get("availability"),
                    "description": p.get("description"),
                    "raw": p,
                }
            )
        await self.tx.insert_many(people, rows)
        self.count("people", len(rows))

    async def _emails(self, places: PlaceIndex) -> None:
        rows = []
        for e in _read(self.pack, "emails.json"):
            text = f"{e.get('subject') or ''}\n{e.get('body') or ''}"
            place = places.resolve(text)
            scope = Scope(
                None,
                place.scope_id if place and place.scope_type == "unit" else None,
                place.property_id if place else None,
            )
            body, found = self.redactor.scrub(e.get("body"), scope)
            await self.register(found, f"eml:{e['id']}", _ts(e["receivedAt"]))
            subject, found = self.redactor.scrub(e.get("subject"), scope)
            await self.register(found, f"eml:{e['id']}", _ts(e["receivedAt"]))
            raw, _ = self.redactor.scrub_json(e, scope)
            frm = e.get("from") or {}
            rows.append(
                {
                    "id": e["id"],
                    "received_at": _ts(e["receivedAt"]),
                    "from_name": frm.get("name"),
                    "from_email": frm.get("email"),
                    "to": e.get("to") or [],
                    "subject": subject,
                    "body": body,
                    "attachments": e.get("attachments") or [],
                    "scope_type": place.scope_type if place else None,
                    "scope_id": place.scope_id if place else None,
                    "status": "read" if e.get("read") else "unread",
                    "raw": raw,
                }
            )
        await self.tx.insert_many(emails, rows)
        self.count("emails", len(rows))

    async def _jobs(self, vendor_names: dict[str, tuple[int, int | None]]) -> None:
        jobs = _read(self.pack, "cleaning_and_repairs.json")
        vendor_langs = {
            r["id"]: (r["languages"] or ["de"])[0]
            for r in await self.tx.all(self.tx.select(vendors))
        }
        unit_slugs = {r["resource_id"]: r["slug"] for r in await self.tx.all(self.tx.select(units))}
        for j in jobs:
            assignee = (j.get("assignees") or [None])[0]
            vendor_id, worker_id = vendor_names.get(assignee or "", (None, None))
            unit_id = j["unitResourceId"]
            scope = self.unit_scope(unit_id, j.get("reservationResourceId"))
            notes, found = self.redactor.scrub(j.get("notes") or "", scope)
            await self.register(found, f"job:{j['jobId']}", _ts(j.get("finishedAt")))
            finished = j["status"] == "finished"
            planned = None
            if j.get("scheduledDate"):
                planned = datetime.combine(
                    date.fromisoformat(j["scheduledDate"]),
                    time.fromisoformat(j.get("scheduledTime") or "10:00"),
                    BERLIN,
                )
            planning = j.get("planning") or {}
            status = (
                "proven"
                if finished
                else ("accepted" if planned else "open" if planning.get("ready") else "blocked")
            )
            goal_key = None
            if not finished:
                goal_key = for_pack_job(
                    j["name"],
                    j["department"],
                    unit_slugs.get(unit_id, unit_id),
                    j.get("reservationResourceId"),
                )
            row = await self.tx.insert(
                tickets,
                {
                    "type": "job",
                    "unit_id": unit_id,
                    "reservation_id": j.get("reservationResourceId"),
                    "title": j["name"],
                    "brief": {
                        "body": j["name"],
                        "notes": notes,
                        "checklist": [],
                        "planning": planning,
                        "pack": {
                            key: j.get(key)
                            for key in (
                                "listingExternalId",
                                "department",
                                "status",
                                "statusName",
                                "scheduledDate",
                                "scheduledTime",
                                "finishedAt",
                                "assignees",
                            )
                        },
                    },
                    "brief_language": vendor_langs.get(vendor_id, "de") if vendor_id else "de",
                    "owner_type": "vendor" if vendor_id else "team",
                    "owner_ref": str(vendor_id) if vendor_id else "property_management_de",
                    "trade": trade_for(j["name"], j["department"]),
                    "skills": planning.get("skills", []),
                    "worker_id": worker_id,
                    "accepted_by": assignee,
                    "planned_at": planned,
                    "due_at": planned,
                    "goal_key": goal_key,
                    "pack_job_id": j["jobId"],
                    "proof_type": "photo" if j["department"] == "housekeeping" else "staff_note",
                    "result": {"note": notes, "finished_at": j.get("finishedAt")}
                    if finished
                    else None,
                    "status": status,
                    "source": "pack",
                    "created_at": _ts(planning.get("created_at"))
                    or planned
                    or datetime(2026, 11, 1, tzinfo=UTC),
                    "updated_at": _ts(j.get("finishedAt"))
                    or planned
                    or datetime(2026, 11, 1, tzinfo=UTC),
                },
            )
            if status == "blocked":
                await self.tx.insert(
                    ticket_updates,
                    {
                        "ticket_id": row["id"],
                        "at": datetime(2026, 11, 20, 11, 0, tzinfo=BERLIN),
                        "by": assignee or "pack",
                        "kind": "blocked",
                        "body": {"blocked_on": "part", "note": notes},
                    },
                )
            self.count("tickets")

    async def _conversations(self) -> None:
        for c in _read(self.pack, "conversations.json"):
            rsv = c.get("reservationResourceId")
            unit_id = None
            if rsv:
                r = await self.tx.get(reservations, rsv)
                unit_id = r["unit_id"] if r else None
            conv = await self.tx.insert(
                conversations,
                {
                    "reservation_id": rsv,
                    "counterpart_type": "guest",
                    "counterpart_ref": rsv or c.get("guestEmail") or c["id"],
                    "channel": c.get("type") or c.get("source"),
                    "pack_id": c["id"],
                    "pack_metadata": {
                        key: c.get(key)
                        for key in ("recipientName", "hasUnreadMessages", "latestActivityAt")
                    },
                },
            )
            scope = self.unit_scope(unit_id, rsv)
            rows = []
            for m in c.get("messages") or []:
                text, found = self.redactor.scrub(m.get("body") or "", scope)
                await self.register(found, f"msg:{m['id']}", _ts(m.get("date")))
                sent_by = m.get("sentBy") or ""
                incoming = bool(m.get("isIncoming"))
                automation = bool(m.get("isAutomation")) or sent_by in (
                    "Auto-reply",
                    "Arbio (automatic message)",
                )
                rows.append(
                    {
                        "conversation_id": conv["id"],
                        "at": _ts(m["date"]),
                        "direction": "in" if incoming else "out",
                        "sender_type": "guest"
                        if incoming
                        else ("automation" if automation else "staff"),
                        "sender_name": m.get("sentBy"),
                        "text": text,
                        "attachments": m.get("attachments") or [],
                        "source": "pack",
                        "is_automation": automation,
                        "category": "checkin_guide"
                        if sent_by == "Arbio (automatic message)" and "starts on" in text
                        else None,
                        "delivery_status": "delivered",
                        "pack_id": m["id"],
                    }
                )
            await self.tx.insert_many(messages, rows)
            self.count("conversations")
            self.count("messages", len(rows))

    async def _checkin_guides(self, unit_raws: dict[str, dict[str, Any]]) -> None:
        snapshot = (await self.tx.get(sim_state, self.tx.org))["snapshot_at"]  # type: ignore[index]
        handles = await self._handles()
        sent = set(
            await self.tx.scalars(
                sa.select(conversations.c.reservation_id)
                .join(messages, messages.c.conversation_id == conversations.c.id)
                .where(
                    conversations.c.organisation_id == self.tx.org,
                    messages.c.category == "checkin_guide",
                )
            )
        )
        rows = await self.tx.all(
            self.tx.select(
                reservations,
                reservations.c.lifecycle_state.notin_(
                    ("cancelled", "expired", "no_show", "completed")
                ),
            )
        )
        for r in rows:
            send_at = guide_send_at(r["arrival_date"])
            if r["resource_id"] in sent or send_at <= snapshot:
                continue
            unit = unit_raws[r["unit_id"]]
            prop_id = self.unit_rows[r["unit_id"]]["property_id"]
            prop = self.layers.get(prop_id or "") or {}
            address = ((prop.get("profile") or {}).get("address") or {}).get("fullAddress")
            text = checkin_guide(
                first_name=r["guest_first_name"] or "there",
                unit=unit,
                reservation=dict(r),
                address=address,
                has_door_code=make_handle(r["resource_id"], "door_code") in handles,
                building_code_scope=prop_id
                if make_handle(prop_id or "", "building_code") in handles
                else None,
                key_box=make_handle(r["unit_id"], "key_box") in handles,
                wifi=make_handle(r["unit_id"], "wifi") in handles,
            )
            conv = await self.tx.first(
                self.tx.select(conversations, conversations.c.reservation_id == r["resource_id"])
            )
            if conv is None:
                conv = await self.tx.insert(
                    conversations,
                    {
                        "reservation_id": r["resource_id"],
                        "counterpart_type": "guest",
                        "counterpart_ref": r["resource_id"],
                        "channel": r["channel"],
                    },
                )
            await self.tx.insert(
                messages,
                {
                    "conversation_id": conv["id"],
                    "at": send_at,
                    "direction": "out",
                    "sender_type": "automation",
                    "sender_name": "Arbio (automatic message)",
                    "text": text,
                    "language": r["language"],
                    "source": "engine",
                    "category": "checkin_guide",
                    "is_automation": True,
                    "scheduled_for": send_at,
                    "delivery_status": "scheduled",
                    "idem_key": f"checkin_guide:{r['resource_id']}",
                },
            )
            self.count("scheduled_messages")

    async def _facts(self, unit_docs: list[dict], kn_rows: list[dict], props: list[dict]) -> None:
        n = 0
        for u in unit_docs:
            raw = (await self.tx.get(units, u["resourceId"]))["raw"]  # type: ignore[index]
            n += await extract.from_unit(self.tx, raw, _ts(u.get("updatedAt")))
        for k in kn_rows:
            subjects = [li["resourceId"] for li in k["links"]] or ["org"]
            for subject in subjects:
                n += await extract.from_text(
                    self.tx,
                    subject=subject,
                    text=k["body"],
                    source_type="knowledge",
                    source_ref=k["resource_id"],
                    source_at=k["created_at"],
                )
        for t in await self.tx.all(self.tx.select(tickets, tickets.c.status == "proven")):
            note = (t["result"] or {}).get("note")
            if note and t["unit_id"]:
                n += await extract.from_text(
                    self.tx,
                    subject=t["unit_id"],
                    text=note,
                    source_type="job_note",
                    source_ref=f"job:{t['pack_job_id']}",
                    source_at=t["updated_at"],
                )
        for t in await self.tx.all(self.tx.select(tickets, tickets.c.status == "blocked")):
            note = (t["brief"] or {}).get("notes")
            if note and t["unit_id"]:
                n += await extract.from_text(
                    self.tx,
                    subject=t["unit_id"],
                    text=note,
                    source_type="job_note",
                    source_ref=f"job:{t['pack_job_id']}",
                    source_at=t["updated_at"],
                )
        for p in await self.tx.all(self.tx.select(properties)):
            notes = ((p["raw"].get("operationalInfo") or {}).get("notes")) or ""
            if notes:
                n += await extract.from_text(
                    self.tx,
                    subject=p["resource_id"],
                    text=notes,
                    source_type="property_note",
                    source_ref=f"{p['resource_id']}:notes",
                    source_at=None,
                )
        self.count("fact_sources", n)

    async def _index(self, unit_docs: list[dict], kn_rows: list[dict], props: list[dict]) -> None:
        n = 0
        for k in kn_rows:
            links = k["links"] or [{"resourceType": "org", "resourceId": None}]
            for li in links:
                n += await chunk_index.add(
                    self.tx,
                    source_type="knowledge",
                    source_ref=k["resource_id"],
                    scope_type=li["resourceType"],
                    scope_id=li["resourceId"],
                    title=k["title"],
                    text=k["body"],
                    source_at=k["created_at"],
                )
        for u in await self.tx.all(self.tx.select(units)):
            info = u["raw"].get("operationalInfo") or {}
            if info.get("notes"):
                n += await chunk_index.add(
                    self.tx,
                    source_type="unit_note",
                    source_ref=f"{u['resource_id']}:notes",
                    scope_type="unit",
                    scope_id=u["resource_id"],
                    title=f"{u['name']}: notes",
                    text=info["notes"],
                    source_at=None,
                )
            for faq in info.get("faqs") or []:
                n += await chunk_index.add(
                    self.tx,
                    source_type="faq",
                    source_ref=f"{u['resource_id']}:faq",
                    scope_type="unit",
                    scope_id=u["resource_id"],
                    title=faq.get("title"),
                    text=faq.get("description") or "",
                    source_at=None,
                )
        for p in await self.tx.all(self.tx.select(properties)):
            info = p["raw"].get("operationalInfo") or {}
            for near in p["raw"].get("nearby") or []:
                n += await chunk_index.add(
                    self.tx,
                    source_type="process" if p["layer"] == "city" else "unit_note",
                    source_ref=f"{p['resource_id']}:nearby",
                    scope_type=p["layer"],
                    scope_id=p["resource_id"],
                    title=near.get("title"),
                    text=near.get("description") or "",
                    source_at=None,
                )
            if info.get("notes"):
                n += await chunk_index.add(
                    self.tx,
                    source_type="unit_note",
                    source_ref=f"{p['resource_id']}:notes",
                    scope_type=p["layer"],
                    scope_id=p["resource_id"],
                    title=f"{p['name']}: notes",
                    text=info["notes"],
                    source_at=None,
                )
        for t in await self.tx.all(self.tx.select(tickets, tickets.c.source == "pack")):
            note = (t["result"] or {}).get("note") or (t["brief"] or {}).get("notes")
            if note and t["unit_id"]:
                n += await chunk_index.add(
                    self.tx,
                    source_type="job_note",
                    source_ref=f"job:{t['pack_job_id']}",
                    scope_type="unit",
                    scope_id=t["unit_id"],
                    title=t["title"],
                    text=note,
                    source_at=t["updated_at"],
                )
        for e in await self.tx.all(self.tx.select(emails)):
            if e["scope_id"] and e["body"]:
                n += await chunk_index.add(
                    self.tx,
                    source_type="email",
                    source_ref=f"eml:{e['id']}",
                    scope_type=e["scope_type"],
                    scope_id=e["scope_id"],
                    title=e["subject"],
                    text=e["body"],
                    source_at=e["received_at"],
                )
        self.count("knowledge_chunks", n)


async def load_pack(
    services: Any, pack_path: Path | None = None, branch: dict | None = None
) -> dict[str, Any]:
    pack = pack_path or services.settings.pack_path
    timeline = read_timeline(pack)
    snapshot = timeline.snapshot.snapshot_at
    async with services.db.tx() as tx:
        await clear(tx, pack_too=True)
        await tx.execute(
            insert(sim_state)
            .values(
                organisation_id=tx.org,
                now=snapshot,
                snapshot_at=snapshot,
                pack_path=str(pack),
                branch=branch or {},
                withheld=[],
                loaded_at=datetime.now(UTC),
            )
            .on_conflict_do_update(
                index_elements=["organisation_id"],
                set_={
                    "now": snapshot,
                    "snapshot_at": snapshot,
                    "pack_path": str(pack),
                    "branch": branch or {},
                    "withheld": [],
                    "loaded_at": datetime.now(UTC),
                },
            )
        )
        loader = _Loader(tx, services.vault, pack, services.settings.config_path)
        counts = await loader.load()
        from app.ontology.store import seed_ontology
        from app.playbooks.store import seed_playbooks
        from app.replies.style import seed_style_examples
        from app.scheduler.seed import seed_tasks

        ont_counts = await seed_ontology(tx, services)
        counts["ontology_predicates"] = ont_counts["predicates"]
        counts["ontology_systems"] = ont_counts["systems"]
        counts["ontology_edges"] = ont_counts["edges"]
        counts["playbooks"] = await seed_playbooks(tx)
        counts["style_examples"] = await seed_style_examples(tx)
        counts["scheduled_tasks"] = await seed_tasks(tx, snapshot)
    services.redactor = loader.redactor
    if services.clock.simulated:
        services.clock.reset(snapshot)
    return {"snapshot_at": snapshot.isoformat(), "counts": counts}


async def rebuild_redactor(services: Any) -> None:
    """After a restart, rebuild the list of known values from the vault."""
    redactor = Redactor()
    async with services.db.tx() as tx:
        for row in await tx.all(tx.select(credentials)):
            redactor.remember(services.vault.decrypt(row["value_enc"]), row["handle"])
    services.redactor = redactor
