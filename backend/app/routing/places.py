"""Resolve unit, building and property names in plain text (plan section 7, step 1).

Emails and vendor notes name addresses, flats and buildings in prose ("Lindenhofer
Str. 38, HH 3. OG", "Vorderhaus", "Top 12"). The most specific match wins: unit, then
building, then property.
"""

import re
from dataclasses import dataclass, field

from app.db.models import properties, units
from app.db.session import Tx


@dataclass
class Place:
    scope_type: str  # unit | building | property
    scope_id: str
    property_id: str | None
    unit_ids: list[str] = field(default_factory=list)
    label: str = ""


@dataclass
class _Unit:
    id: str
    name: str
    building_id: str | None
    property_id: str | None
    floor: int | None
    aliases: list[str]


@dataclass
class PlaceIndex:
    units: list[_Unit]
    property_aliases: dict[str, list[str]]  # property id -> aliases
    building_kind: dict[str, str]  # building id -> front | back
    property_of_building: dict[str, str]

    @classmethod
    async def build(cls, tx: Tx) -> "PlaceIndex":
        props = await tx.all(tx.select(properties))
        rows = await tx.all(tx.select(units))
        prop_aliases: dict[str, list[str]] = {}
        prop_of_bld: dict[str, str] = {}
        by_pms = {p["pms_id"]: p for p in props}
        for p in props:
            if p["layer"] == "property":
                addr = (p["raw"].get("profile") or {}).get("address") or {}
                street = (addr.get("street") or "").lower()
                aliases = [p["name"].lower()] if p["name"] else []
                if street:
                    aliases.append(street)
                    aliases.append(street.replace("straße", "str."))
                    aliases.append(street.replace("straße", "str"))
                    aliases.append(street.replace("gasse", "g."))
                prop_aliases[p["resource_id"]] = [a for a in aliases if a]
            if p["layer"] == "building" and p["parent_pms_id"] in by_pms:
                prop_of_bld[p["resource_id"]] = by_pms[p["parent_pms_id"]]["resource_id"]
        idx: list[_Unit] = []
        kind: dict[str, str] = {}
        for u in rows:
            prof = u["raw"].get("profile") or {}
            loc = (prof.get("locationInBuilding") or "").lower()
            if u["building_id"] and loc:
                if loc.startswith("front"):
                    kind[u["building_id"]] = "front"
                elif loc.startswith("back"):
                    kind[u["building_id"]] = "back"
            # Vienna flats carry "Top 12" as their number already.
            number = re.sub(r"(?i)^top\s*", "", str(prof.get("unitNumber") or ""))
            name = u["name"].lower()
            words = name.split()
            aliases = {name, " ".join(words[1:])} if len(words) > 1 else {name}
            if number:
                aliases |= {
                    f"flat {number}",
                    f"top {number}",
                    f"apartment {number}",
                    f"wohnung {number}",
                }
                aliases.add(f"{words[0]} {number}")
                aliases.add(f"{words[0]} top {number}")
            idx.append(
                _Unit(
                    id=u["resource_id"],
                    name=u["name"],
                    building_id=u["building_id"],
                    property_id=u["property_id"],
                    floor=prof.get("floor"),
                    aliases=sorted((a for a in aliases if len(a) > 3), key=len, reverse=True),
                )
            )
        return cls(idx, prop_aliases, kind, prop_of_bld)

    def resolve(self, text: str) -> Place | None:
        low = " " + re.sub(r"\s+", " ", text.lower()) + " "
        props = [
            pid for pid, aliases in self.property_aliases.items() if any(a in low for a in aliases)
        ]
        candidates = [u for u in self.units if not props or u.property_id in props]
        # A unit named explicitly.
        named = [
            u
            for u in candidates
            if any(re.search(r"(?<![\w.])" + re.escape(a) + r"(?![\w.])", low) for a in u.aliases)
        ]
        if len(named) == 1:
            u = named[0]
            return Place("unit", u.id, u.property_id, [u.id], u.name)
        # A building by front/back words, optionally with a floor.
        side = None
        if re.search(r"vorderhaus|front building|\bvh\b", low):
            side = "front"
        elif re.search(r"hinterhaus|back building|\bhh\b", low):
            side = "back"
        if side:
            blds = [b for b, k in self.building_kind.items() if k == side]
            blds = [b for b in blds if not props or self.property_of_building.get(b) in props]
            if len(blds) == 1:
                bld = blds[0]
                in_bld = [u for u in self.units if u.building_id == bld]
                floor = re.search(r"(\d)\.\s*(?:og|floor|stock)", low)
                if floor:
                    on_floor = [u for u in in_bld if u.floor == int(floor.group(1))]
                    if len(on_floor) == 1:
                        u = on_floor[0]
                        return Place("unit", u.id, u.property_id, [u.id], u.name)
                return Place(
                    "building",
                    bld,
                    self.property_of_building.get(bld),
                    [u.id for u in in_bld],
                    f"{side} building",
                )
        if len(props) == 1:
            pid = props[0]
            return Place(
                "property", pid, pid, [u.id for u in self.units if u.property_id == pid], pid
            )
        return None
