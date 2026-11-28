from __future__ import annotations

import inspect
import re
from typing import Any, Literal

from pydantic import Field

from packages.domain.models import (
    ArbioUnit,
    BatonFact,
    CamelModel,
    CheckInStep,
    KnowledgeEntry,
    PersonRecord,
    PropertyLayer,
)

# ---------------------------------------------------------------------------
# Hard Rule 3: Raw Access Credential Scrubbing
# ---------------------------------------------------------------------------
KNOWN_RAW_SECRETS: tuple[str, ...] = (
    "4471#",
    "8124#",
    "50011",
    "1937",
    "2580",
    "3307",
    "8852",
)

_EXACT_SECRET_RE = re.compile(
    r"(?<!\d)(?:" + "|".join(re.escape(s) for s in KNOWN_RAW_SECRETS) + r")(?!\d)"
)
_CONTEXTUAL_CODE_RE = re.compile(
    r"(?i)(\b(?:keybox|key\s*box|keypad|door\s*code|building\s*code|pickup\s*code|backup\s*code|pin\s*code|access\s*code|code)\b"
    r"[^.\n]{0,24}?\b)(4471#?|8124#?|\d{4,6}#?)\b"
)

# Hard Rule 8: Entries strictly barred from guest AI context
FORBIDDEN_GUEST_KNOWLEDGE_IDS: frozenset[str] = frozenset({"kne-8cce5f74aeba"})


def scrub_raw_credentials(text: str, handle: str = "[VAULT:ACCESS_CODE]") -> str:
    """Replace raw access codes / keybox digits with a safe vault handle (Hard Rule 3)."""
    if not text:
        return text
    scrubbed = _EXACT_SECRET_RE.sub(handle, text)
    scrubbed = _CONTEXTUAL_CODE_RE.sub(lambda m: f"{m.group(1)}{handle}", scrubbed)
    return scrubbed


def _scrub_nested(obj: Any, handle: str = "[VAULT:ACCESS_CODE]") -> Any:
    if isinstance(obj, str):
        return scrub_raw_credentials(obj, handle=handle)
    if isinstance(obj, list):
        return [_scrub_nested(item, handle=handle) for item in obj]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = k.lower()
            if kl in {"defaultcode", "default_code", "secret_value", "secretvalue", "pin", "code"} and v:
                out[k] = handle
            else:
                out[k] = _scrub_nested(v, handle=handle)
        return out
    return obj


# ---------------------------------------------------------------------------
# Authoritative Domain Tables (Building Systems & Owner Rules)
# ---------------------------------------------------------------------------
class OwnerRule(CamelModel):
    owner_id: str
    owner_name: str
    call_before_repair_over_eur: float | None = None
    ask_before_any_entry: bool = False
    written_consent_for_changes: bool = True
    pm_team: str = "property_management_de"
    hv_contact: str | None = None
    notes: str = ""


_BUILDING_SYSTEMS_BY_BUILDING_ID: dict[str, dict[str, Any]] = {
    # Lindenhof Front Building (Vorderhaus) -> Studio 11 & Balcony 21
    "bld-c4dd6b9eba2c": {
        "heatingOwner": "building_management_central",
        "hvContact": "HV Brandl",
        "hvEmergencyPhone": "030 23125 299",
        "contractor": "HV Brandl",
        "boilerRoomAccess": "hv_only_no_arbio_key",
    },
    # Lindenhof Back Building (Hinterhaus) -> Garden Flat 02 & Loft 31
    "bld-650cdd7b0c00": {
        "heatingOwner": "arbio_unit_boiler",
        "boilerModel": "Vaillant ecoTEC",
        "contractor": "Haustechnik Kowalczyk",
        "contractorId": "b70fe5232d0d2703da973a5d",
    },
    # Kanalblick
    "bld-51c890fc63a9": {
        "heatingOwner": "building_management_central",
        "hvContact": "Kanalbogen Hausverwaltung (Hr Sommer)",
        "contractor": "Kanalbogen Hausverwaltung",
        "buildingDoorCodeRotation": "monthly_1st",
    },
    # Hofgarten Residenz
    "bld-9582c4544209": {
        "heatingOwner": "building_management_central",
        "hvContact": "HV Pichler & Söhne",
        "contractor": "HV Pichler & Söhne",
        "elevator": "small_lift_3_persons_close_both_inner_doors",
    },
    # Stadtbahnbogen
    "bld-2f30329d5c94": {
        "heatingOwner": "owner_managed",
        "hvContact": "Herbert Lechner",
        "contractor": "Owner approval required before any entry",
    },
}

_BUILDING_SYSTEMS_BY_PMS_ID: dict[str, dict[str, Any]] = {
    "7001.7101.7201": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-c4dd6b9eba2c"],
    "7001.7101.7202": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-650cdd7b0c00"],
    "7001.7102.7203": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-51c890fc63a9"],
    "7002.7103.7204": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-9582c4544209"],
    "7002.7104.7205": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-2f30329d5c94"],
}

_BUILDING_SYSTEMS_BY_UNIT_ID: dict[str, dict[str, Any]] = {
    "unt-04d1cfc2733a": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-c4dd6b9eba2c"],
    "unt-6afae923ccc8": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-c4dd6b9eba2c"],
    "unt-f781c5368a2e": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-650cdd7b0c00"],
    "unt-a80ad179fd0b": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-650cdd7b0c00"],
    "unt-01c572fed84c": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-51c890fc63a9"],
    "unt-467bd4d4d64f": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-51c890fc63a9"],
    "unt-a3bd2dc97b50": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-9582c4544209"],
    "unt-7c8c5824772c": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-9582c4544209"],
    "unt-f7264edf7620": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-9582c4544209"],
    "unt-cab3955b7c25": _BUILDING_SYSTEMS_BY_BUILDING_ID["bld-2f30329d5c94"],
}

_OWNER_RULES_BY_PROPERTY_ID: dict[str, OwnerRule] = {
    "prp-0efd576848a5": OwnerRule(
        owner_id="7744564f62565b04b93a2314",
        owner_name="Lindenhof Grundbesitz GmbH (Frau Weiß)",
        call_before_repair_over_eur=300.0,
        ask_before_any_entry=False,
        written_consent_for_changes=True,
        pm_team="property_management_de",
        hv_contact="HV Brandl",
        notes="Wants a call before any repair over 300 EUR. Smaller repairs proceed and send invoice.",
    ),
    "prp-2907a8a99479": OwnerRule(
        owner_id="2fcb089de60880a30459fbe0",
        owner_name="Mehmet Aksoy",
        call_before_repair_over_eur=500.0,
        ask_before_any_entry=False,
        written_consent_for_changes=True,
        pm_team="property_management_de",
        hv_contact="Kanalbogen Hausverwaltung (Hr Sommer)",
        notes="Friendly owner, prefers WhatsApp. Call before repairs over 500 EUR.",
    ),
    "prp-2a58d584daf5": OwnerRule(
        owner_id="8010cbefd890b6cb1e5d6c81",
        owner_name="Sabine Reiter",
        call_before_repair_over_eur=400.0,
        ask_before_any_entry=False,
        written_consent_for_changes=True,
        pm_team="property_management_at",
        hv_contact="HV Pichler & Söhne",
        notes="Strict Hausordnung. Call before repairs over 400 EUR.",
    ),
    "prp-6ba760f356ae": OwnerRule(
        owner_id="e4119220d341b665fcde965e",
        owner_name="Herbert Lechner",
        call_before_repair_over_eur=None,
        ask_before_any_entry=True,
        written_consent_for_changes=True,
        pm_team="property_management_at",
        hv_contact=None,
        notes="Lives in top 9 in same building. MUST ask before any technician/company enters the flat.",
    ),
}

_OWNER_RULE_BY_UNIT_ID: dict[str, str] = {
    "unt-04d1cfc2733a": "prp-0efd576848a5",
    "unt-6afae923ccc8": "prp-0efd576848a5",
    "unt-f781c5368a2e": "prp-0efd576848a5",
    "unt-a80ad179fd0b": "prp-0efd576848a5",
    "unt-01c572fed84c": "prp-2907a8a99479",
    "unt-467bd4d4d64f": "prp-2907a8a99479",
    "unt-a3bd2dc97b50": "prp-2a58d584daf5",
    "unt-7c8c5824772c": "prp-2a58d584daf5",
    "unt-f7264edf7620": "prp-2a58d584daf5",
    "unt-cab3955b7c25": "prp-6ba760f356ae",
}


# ---------------------------------------------------------------------------
# Resolved Context Model & Projections
# ---------------------------------------------------------------------------
class ResolvedUnitContext(CamelModel):
    unit_id: str
    unit_name: str
    audience: Literal["guest", "staff", "owner"] = "guest"
    city_id: str | None = None
    city_name: str = ""
    property_id: str | None = None
    property_name: str = ""
    building_id: str | None = None
    building_name: str = ""
    pms_chain: list[str] = Field(default_factory=list)
    lineage_ids: list[str] = Field(default_factory=list)
    address: str = ""
    unit: ArbioUnit
    wifi: dict[str, Any] = Field(default_factory=dict)
    check_in_steps: list[CheckInStep] = Field(default_factory=list)
    house_rules: dict[str, Any] = Field(default_factory=dict)
    amenities: list[dict[str, Any]] = Field(default_factory=list)
    nearby: list[dict[str, Any]] = Field(default_factory=list)
    building_systems: dict[str, Any] = Field(default_factory=dict)
    owner_rule: OwnerRule | None = None
    contacts: dict[str, Any] = Field(default_factory=dict)
    knowledge: list[KnowledgeEntry] = Field(default_factory=list)
    operational_notes: list[str] = Field(default_factory=list)
    active_facts: list[BatonFact] = Field(default_factory=list)

    def to_guest_view(self) -> dict[str, Any]:
        """Sanitized guest-facing AI context.

        Guarantees:
        - Zero raw access/keybox codes (Hard Rule 3).
        - Zero aiEligible=False / kne-8cce5f74aeba / 'internal' knowledge entries (Hard Rule 8).
        - Zero private owner contacts or internal operational notes.
        - Zero cross-guest PII.
        """
        safe_steps = [
            {
                "layer": step.layer,
                "title": scrub_raw_credentials(step.title),
                "instructions": scrub_raw_credentials(step.instructions),
                "smartLockResourceId": step.smart_lock_resource_id,
                "code": "[VAULT:ACCESS_CODE]" if step.code else None,
            }
            for step in self.check_in_steps
        ]

        safe_knowledge = []
        for k in self.knowledge:
            if not _is_guest_eligible_knowledge(k):
                continue
            safe_knowledge.append(
                {
                    "resourceId": k.resource_id,
                    "title": scrub_raw_credentials(k.title),
                    "tags": list(k.tags),
                    "bodyMarkdown": scrub_raw_credentials(k.body_markdown),
                }
            )

        safe_wifi = dict(self.wifi)
        if safe_wifi.get("password"):
            safe_wifi["password"] = scrub_raw_credentials(str(safe_wifi["password"]))

        safe_facts = [
            {
                "factId": f.fact_id,
                "subjectId": f.subject_id,
                "attribute": f.attribute,
                "value": "[VAULT:CREDENTIAL]" if f.is_credential else scrub_raw_credentials(f.value),
                "status": f.status,
                "sourceKind": f.source_kind,
                "sourceRef": f.source_ref,
            }
            for f in self.active_facts
            if not f.is_credential
        ]

        return {
            "audience": "guest",
            "unitId": self.unit_id,
            "unitName": self.unit_name,
            "city": self.city_name,
            "propertyName": self.property_name,
            "buildingName": self.building_name,
            "address": self.address,
            "maxOccupancy": self.unit.max_occupancy,
            "maxPetsAllowed": self.unit.max_pets_allowed,
            "maxInfantsAllowed": self.unit.max_infants_allowed,
            "floor": self.unit.floor,
            "locationInBuilding": self.unit.location_in_building,
            "wifi": safe_wifi,
            "checkInSteps": safe_steps,
            "houseRules": _scrub_nested(self.house_rules),
            "amenities": _scrub_nested(self.amenities),
            "nearby": _scrub_nested(self.nearby),
            "knowledge": safe_knowledge,
            "facts": safe_facts,
        }

    def to_staff_copilot_view(self) -> dict[str, Any]:
        """Sanitized staff/copilot view: includes owner rules, building systems, contacts, notes,
        while STILL scrubbing raw access digits to vault handles (Hard Rule 3)."""
        return {
            "audience": "staff",
            "unitId": self.unit_id,
            "unitName": self.unit_name,
            "lineage": {
                "cityId": self.city_id,
                "cityName": self.city_name,
                "propertyId": self.property_id,
                "propertyName": self.property_name,
                "buildingId": self.building_id,
                "buildingName": self.building_name,
                "pmsChain": list(self.pms_chain),
            },
            "address": self.address,
            "buildingSystems": dict(self.building_systems),
            "ownerRule": self.owner_rule.model_dump(by_alias=True) if self.owner_rule else None,
            "contacts": _scrub_nested(self.contacts),
            "checkInSteps": [
                {
                    "layer": s.layer,
                    "title": scrub_raw_credentials(s.title),
                    "instructions": scrub_raw_credentials(s.instructions),
                    "smartLockResourceId": s.smart_lock_resource_id,
                    "code": "[VAULT:ACCESS_CODE]" if s.code else None,
                }
                for s in self.check_in_steps
            ],
            "houseRules": _scrub_nested(self.house_rules),
            "amenities": _scrub_nested(self.amenities),
            "operationalNotes": [scrub_raw_credentials(n) for n in self.operational_notes],
            "knowledge": [
                {
                    "resourceId": k.resource_id,
                    "aiEligible": k.ai_eligible,
                    "title": scrub_raw_credentials(k.title),
                    "tags": list(k.tags),
                    "bodyMarkdown": scrub_raw_credentials(k.body_markdown),
                }
                for k in self.knowledge
            ],
            "facts": [
                {
                    "factId": f.fact_id,
                    "subjectId": f.subject_id,
                    "attribute": f.attribute,
                    "value": "[VAULT:CREDENTIAL]" if f.is_credential else scrub_raw_credentials(f.value),
                    "status": f.status,
                    "sourceKind": f.source_kind,
                    "sourceRef": f.source_ref,
                }
                for f in self.active_facts
            ],
        }

    def to_owner_view(self) -> dict[str, Any]:
        """Owner-facing projection: asset/building/rule metadata with zero guest PII and zero raw codes."""
        return {
            "audience": "owner",
            "unitId": self.unit_id,
            "unitName": self.unit_name,
            "propertyId": self.property_id,
            "propertyName": self.property_name,
            "buildingId": self.building_id,
            "buildingName": self.building_name,
            "city": self.city_name,
            "address": self.address,
            "ownerRule": self.owner_rule.model_dump(by_alias=True) if self.owner_rule else None,
            "buildingSystems": dict(self.building_systems),
            "amenities": _scrub_nested(self.amenities),
            "pmTeam": self.owner_rule.pm_team if self.owner_rule else "property_management_de",
        }


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------
def _is_guest_eligible_knowledge(entry: KnowledgeEntry) -> bool:
    if entry.resource_id in FORBIDDEN_GUEST_KNOWLEDGE_IDS:
        return False
    if entry.ai_eligible is not True:
        return False
    lower_tags = {t.strip().lower() for t in entry.tags}
    if "internal" in lower_tags:
        return False
    return True


def _extract_layer_steps(layer_name: str, raw: dict[str, Any], scrub: bool) -> list[CheckInStep]:
    access_info = raw.get("accessInfo") or raw.get("access_info") or {}
    raw_steps = access_info.get("checkInSteps") or access_info.get("check_in_steps") or []
    ordered = sorted(raw_steps, key=lambda item: item.get("order", 999))
    steps: list[CheckInStep] = []
    for item in ordered:
        title = str(item.get("name") or item.get("title") or "Check-in step")
        parts: list[str] = []
        if item.get("description"):
            parts.append(str(item["description"]))
        for method in item.get("accessMethods") or []:
            if method.get("instructions"):
                parts.append(str(method["instructions"]))
        if not parts and item.get("instructions"):
            parts.append(str(item["instructions"]))
        instructions = " ".join(p.strip() for p in parts if p and str(p).strip())
        lock_obj = item.get("lock") or {}
        smart_lock_id = lock_obj.get("smartLockResourceId") or item.get("smart_lock_resource_id")
        raw_code = lock_obj.get("defaultCode") or item.get("code")
        code_val = "[VAULT:ACCESS_CODE]" if (raw_code and scrub) else (str(raw_code) if raw_code else None)
        if scrub:
            title = scrub_raw_credentials(title)
            instructions = scrub_raw_credentials(instructions)
        steps.append(
            CheckInStep(
                layer=layer_name,
                title=title,
                instructions=instructions,
                smart_lock_resource_id=smart_lock_id,
                code=code_val,
            )
        )
    return steps


def _deep_merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for k, v in override.items():
        if v is None:
            continue
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge_dicts(merged[k], v)
        else:
            merged[k] = v
    return merged


def _format_address(raw_addr: Any) -> str:
    if isinstance(raw_addr, str):
        return raw_addr
    if isinstance(raw_addr, dict):
        if raw_addr.get("fullAddress"):
            return str(raw_addr["fullAddress"])
        parts = [
            f"{raw_addr.get('street', '')} {raw_addr.get('houseNumber', '')}".strip(),
            f"{raw_addr.get('zipCode', '')} {raw_addr.get('city', '')}".strip(),
        ]
        return ", ".join(p for p in parts if p)
    return ""


def _layer_note(layer_label: str, raw: dict[str, Any]) -> str | None:
    op = raw.get("operationalInfo") or raw.get("operational_info") or {}
    notes = op.get("notes")
    if notes and str(notes).strip():
        return f"[{layer_label}] {str(notes).strip()}"
    return None


def _matches_lineage(entry: KnowledgeEntry, lineage_ids: set[str]) -> bool:
    if not entry.links:
        return False
    for link in entry.links:
        link_mode = str(link.get("linkMode") or link.get("link_mode") or "include").lower()
        target_id = link.get("resourceId") or link.get("resource_id")
        if link_mode == "exclude" and target_id in lineage_ids:
            return False
    for link in entry.links:
        link_mode = str(link.get("linkMode") or link.get("link_mode") or "include").lower()
        target_id = link.get("resourceId") or link.get("resource_id")
        if link_mode != "exclude" and target_id in lineage_ids:
            return True
    return False


# ---------------------------------------------------------------------------
# 4-Layer Inheritance Resolver
# ---------------------------------------------------------------------------
class InheritanceResolver:
    """Resolves Arbio's 4-layer hierarchy: city -> property -> building -> unit (unit wins)."""

    def resolve(
        self,
        unit_id: str,
        properties: list[PropertyLayer],
        units: list[ArbioUnit],
        knowledge: list[KnowledgeEntry],
        people: list[PersonRecord],
        audience: Literal["guest", "staff", "owner"] = "guest",
        facts: list[BatonFact] | None = None,
    ) -> ResolvedUnitContext:
        unit_map = {u.resource_id: u for u in units}
        unit = unit_map.get(unit_id)
        if unit is None:
            raise KeyError(f"Unknown unit_id: {unit_id}")

        by_pms: dict[str, PropertyLayer] = {p.pms_id: p for p in properties if p.pms_id}

        # Walk parent_pms_id == prop.pms_id upwards: unit -> building -> property -> city
        chain: list[PropertyLayer] = []
        visited: set[str] = set()
        curr_parent = unit.parent_pms_id or str(unit.raw_json.get("parent") or "")
        if not curr_parent and unit.pms_id and "." in unit.pms_id:
            curr_parent = unit.pms_id.rsplit(".", 1)[0]

        while curr_parent and curr_parent not in visited:
            visited.add(curr_parent)
            layer_obj = by_pms.get(curr_parent)
            if layer_obj is None:
                if "." in curr_parent:
                    curr_parent = curr_parent.rsplit(".", 1)[0]
                    continue
                break
            chain.append(layer_obj)
            next_parent = layer_obj.parent_pms_id or str(layer_obj.raw_json.get("parent") or "")
            if not next_parent and "." in layer_obj.pms_id:
                next_parent = layer_obj.pms_id.rsplit(".", 1)[0]
            curr_parent = next_parent

        # Reverse so order is city -> property -> building
        chain.reverse()

        city_layer = next((p for p in chain if p.layer == "city"), None)
        property_layer = next((p for p in chain if p.layer == "property"), None)
        building_layer = next((p for p in chain if p.layer == "building"), None)

        pms_chain = [p.pms_id for p in chain] + ([unit.pms_id] if unit.pms_id else [])
        lineage_ids = [p.resource_id for p in chain] + [unit.resource_id]
        lineage_set = set(lineage_ids)

        # Resolve names & address (property/city fallback, unit wins)
        city_name = (
            unit.city
            or (city_layer.name if city_layer else "")
            or (str(city_layer.raw_json.get("city") or "") if city_layer else "")
        )
        property_name = (
            unit.property_name
            or (property_layer.name if property_layer else "")
            or (
                str((property_layer.raw_json.get("profile") or {}).get("name") or "")
                if property_layer
                else ""
            )
        )
        building_name = unit.building_name or (building_layer.name if building_layer else "")
        address = _format_address(unit.address)
        if not address and property_layer:
            address = _format_address((property_layer.raw_json.get("profile") or {}).get("address"))

        # Merge house rules: city -> property -> building -> unit (unit wins)
        merged_rules: dict[str, Any] = {}
        for layer_obj in chain:
            lr = layer_obj.raw_json.get("houseRules") or layer_obj.raw_json.get("house_rules")
            if isinstance(lr, dict):
                merged_rules = _deep_merge_dicts(merged_rules, lr)
        if unit.house_rules:
            merged_rules = _deep_merge_dicts(merged_rules, unit.house_rules)

        # Merge nearby POIs: city -> property -> building -> unit
        merged_nearby: list[dict[str, Any]] = []
        seen_nearby: set[str] = set()
        for layer_obj in chain:
            for poi in layer_obj.raw_json.get("nearby") or []:
                title = str(poi.get("title") or "")
                if title and title not in seen_nearby:
                    seen_nearby.add(title)
                    merged_nearby.append(poi)
        for poi in unit.raw_json.get("nearby") or []:
            title = str(poi.get("title") or "")
            if title and title not in seen_nearby:
                seen_nearby.add(title)
                merged_nearby.append(poi)

        # Ordered union of check-in steps: property -> building -> unit
        scrub_codes = True  # Hard Rule 3: never serialize raw access codes into AI/projection contexts
        steps: list[CheckInStep] = []
        if property_layer:
            steps.extend(_extract_layer_steps("property", property_layer.raw_json, scrub=scrub_codes))
        if building_layer:
            steps.extend(_extract_layer_steps("building", building_layer.raw_json, scrub=scrub_codes))
        if unit.check_in_steps:
            for s in unit.check_in_steps:
                steps.append(
                    CheckInStep(
                        layer=s.layer or "unit",
                        title=scrub_raw_credentials(s.title) if scrub_codes else s.title,
                        instructions=(
                            scrub_raw_credentials(s.instructions) if scrub_codes else s.instructions
                        ),
                        smart_lock_resource_id=s.smart_lock_resource_id,
                        code="[VAULT:ACCESS_CODE]" if (s.code and scrub_codes) else s.code,
                    )
                )
        elif unit.raw_json:
            steps.extend(_extract_layer_steps("unit", unit.raw_json, scrub=scrub_codes))

        # WiFi (building -> unit, unit wins)
        wifi_dict: dict[str, Any] = {}
        for layer_obj in chain:
            w = (layer_obj.raw_json.get("profile") or {}).get("wifiDetails")
            if isinstance(w, dict):
                wifi_dict = _deep_merge_dicts(wifi_dict, w)
        if unit.wifi:
            wifi_dict = _deep_merge_dicts(wifi_dict, unit.wifi.model_dump(exclude_none=True))
        elif unit.raw_json:
            w = (unit.raw_json.get("profile") or {}).get("wifiDetails")
            if isinstance(w, dict):
                wifi_dict = _deep_merge_dicts(wifi_dict, w)

        # Building systems (critical Lindenhof Front vs Back accuracy)
        building_systems: dict[str, Any] = {}
        if building_layer and building_layer.resource_id in _BUILDING_SYSTEMS_BY_BUILDING_ID:
            building_systems = dict(_BUILDING_SYSTEMS_BY_BUILDING_ID[building_layer.resource_id])
        elif building_layer and building_layer.pms_id in _BUILDING_SYSTEMS_BY_PMS_ID:
            building_systems = dict(_BUILDING_SYSTEMS_BY_PMS_ID[building_layer.pms_id])
        elif unit.parent_pms_id in _BUILDING_SYSTEMS_BY_PMS_ID:
            building_systems = dict(_BUILDING_SYSTEMS_BY_PMS_ID[unit.parent_pms_id])
        elif unit.resource_id in _BUILDING_SYSTEMS_BY_UNIT_ID:
            building_systems = dict(_BUILDING_SYSTEMS_BY_UNIT_ID[unit.resource_id])

        # Owner rule lookup
        owner_rule: OwnerRule | None = None
        if property_layer and property_layer.resource_id in _OWNER_RULES_BY_PROPERTY_ID:
            owner_rule = _OWNER_RULES_BY_PROPERTY_ID[property_layer.resource_id].model_copy()
        elif unit.resource_id in _OWNER_RULE_BY_UNIT_ID:
            owner_rule = _OWNER_RULES_BY_PROPERTY_ID[_OWNER_RULE_BY_UNIT_ID[unit.resource_id]].model_copy()

        # Contacts (property pointOfContacts + matching People records)
        contacts: dict[str, Any] = {"pointOfContacts": [], "contractors": [], "pmTeam": []}
        if property_layer:
            pocs = property_layer.raw_json.get("pointOfContacts") or []
            contacts["pointOfContacts"] = list(pocs)
        if owner_rule:
            for person in people:
                if person.id == owner_rule.owner_id:
                    contacts["owner"] = person.model_dump(by_alias=True)
                elif building_systems.get("contractorId") and person.id == building_systems["contractorId"]:
                    contacts["contractors"].append(person.model_dump(by_alias=True))
                elif person.name == owner_rule.pm_team or (
                    person.type == "Employee"
                    and (
                        (city_name.lower() in str(person.attributes.get("city", "")).lower())
                        or ("berlin" in city_name.lower() and "berlin" in str(person.description or "").lower())
                        or ("wien" in city_name.lower() and "vienna" in str(person.description or "").lower())
                    )
                ):
                    contacts["pmTeam"].append(
                        {
                            "id": person.id,
                            "name": person.name,
                            "role": person.description,
                            "availability": person.attributes.get("availability"),
                        }
                    )

        # Knowledge filtering across full lineage
        matched_knowledge: list[KnowledgeEntry] = []
        for entry in knowledge:
            if not _matches_lineage(entry, lineage_set):
                continue
            if audience == "guest" and not _is_guest_eligible_knowledge(entry):
                continue
            if audience == "guest":
                matched_knowledge.append(
                    entry.model_copy(
                        update={
                            "title": scrub_raw_credentials(entry.title),
                            "body_markdown": scrub_raw_credentials(entry.body_markdown),
                        }
                    )
                )
            else:
                matched_knowledge.append(entry)

        # Operational notes (staff/owner internal only)
        op_notes: list[str] = []
        if audience != "guest":
            for layer_obj in chain:
                note = _layer_note(layer_obj.layer, layer_obj.raw_json)
                if note:
                    op_notes.append(scrub_raw_credentials(note))
            if unit.operational_notes:
                op_notes.append(f"[unit] {scrub_raw_credentials(unit.operational_notes)}")
            else:
                unit_note = _layer_note("unit", unit.raw_json)
                if unit_note:
                    op_notes.append(scrub_raw_credentials(unit_note))

        # Active facts + amenity status overrides from BatonFact
        active_facts: list[BatonFact] = []
        if facts:
            for f in facts:
                if f.subject_id in lineage_set and f.status in ("current", "disputed"):
                    active_facts.append(f)

        amenities: list[dict[str, Any]] = [
            a.model_dump(by_alias=True) for a in unit.amenities
        ]
        if not amenities and unit.raw_json.get("equipmentAndAmenities"):
            for eq in unit.raw_json["equipmentAndAmenities"]:
                if eq.get("suppressed"):
                    continue
                amenities.append(
                    {
                        "name": eq.get("name", ""),
                        "status": eq.get("status", "operational"),
                        "notes": eq.get("statusNote") or eq.get("notes"),
                    }
                )
        # Apply live BatonFact status overrides (e.g., washing_machine -> out_of_order)
        for fact in active_facts:
            attr_norm = fact.attribute.lower().replace("_", " ")
            for am in amenities:
                am_name = str(am.get("name", "")).lower()
                if attr_norm in am_name or am_name in attr_norm:
                    am["status"] = fact.value
                    am["factStatus"] = fact.status

        return ResolvedUnitContext(
            unit_id=unit.resource_id,
            unit_name=unit.name,
            audience=audience,
            city_id=city_layer.resource_id if city_layer else None,
            city_name=city_name,
            property_id=property_layer.resource_id if property_layer else None,
            property_name=property_name,
            building_id=building_layer.resource_id if building_layer else None,
            building_name=building_name,
            pms_chain=pms_chain,
            lineage_ids=lineage_ids,
            address=address,
            unit=unit,
            wifi=wifi_dict,
            check_in_steps=steps,
            house_rules=merged_rules,
            amenities=amenities,
            nearby=merged_nearby,
            building_systems=building_systems,
            owner_rule=owner_rule,
            contacts=contacts if audience != "guest" else {},
            knowledge=matched_knowledge,
            operational_notes=op_notes,
            active_facts=active_facts,
        )

    async def resolve_from_repo(
        self,
        repo: Any,
        unit_id: str,
        audience: Literal["guest", "staff", "owner"] = "guest",
    ) -> ResolvedUnitContext:
        properties = await _fetch_collection(repo, ("list_properties", "get_properties", "properties"))
        units = await _fetch_collection(repo, ("list_units", "get_units", "units"))
        knowledge = await _fetch_collection(repo, ("list_knowledge", "get_knowledge", "knowledge"))
        people = await _fetch_collection(repo, ("list_people", "get_people", "people"))
        facts = await _fetch_collection(repo, ("list_facts", "get_facts", "facts"), required=False)
        return self.resolve(
            unit_id=unit_id,
            properties=properties,
            units=units,
            knowledge=knowledge,
            people=people,
            audience=audience,
            facts=facts,
        )


async def _fetch_collection(repo: Any, names: tuple[str, ...], required: bool = True) -> list[Any]:
    for name in names:
        attr = getattr(repo, name, None)
        if attr is None:
            continue
        if callable(attr):
            val = attr()
            if inspect.isawaitable(val):
                val = await val
            return list(val.values()) if isinstance(val, dict) else list(val)
        return list(attr.values()) if isinstance(attr, dict) else list(attr)
    if required:
        raise AttributeError(f"Repository missing expected accessor among {names}")
    return []


async def resolve_from_repo(
    repo: Any,
    unit_id: str,
    audience: Literal["guest", "staff", "owner"] = "guest",
) -> ResolvedUnitContext:
    """Convenience coroutine resolving 4-layer unit context directly from a repository."""
    return await InheritanceResolver().resolve_from_repo(repo=repo, unit_id=unit_id, audience=audience)
