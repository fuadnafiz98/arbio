from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from packages.domain.models import (
    AccessCode,
    AmenityItem,
    ArbioUnit,
    BatonFact,
    CaseRecord,
    CaseTask,
    CaseTimelineItem,
    ChatMessage,
    CheckInStep,
    Conversation,
    FieldJob,
    GuestComposition,
    GuestInfo,
    KnowledgeEntry,
    OcelEvent,
    OpsEmail,
    OwnerApproval,
    OwnerMessage,
    PersonRecord,
    PropertyLayer,
    Reservation,
    SituationEvent,
    SituationRecord,
    SmartLockDevice,
    VaultCredential,
    WifiInfo,
)

if TYPE_CHECKING:
    from packages.storage.repository import BatonRepository

logger = logging.getLogger(__name__)

BUILDING_NAMES_BY_PMS: dict[str, str] = {
    "7001.7101.7201": "Lindenhof Front Building",
    "7001.7101.7202": "Lindenhof Back Building",
    "7001.7102.7203": "Kanalblick Building",
    "7002.7103.7204": "Hofgarten Building",
    "7002.7104.7205": "Stadtbahnbogen Building",
}

COUNTRY_TO_LANG: dict[str, str] = {
    "DE": "de",
    "AT": "de",
    "CH": "de",
    "FR": "fr",
    "BE": "fr",
    "ES": "es",
    "MX": "es",
    "IT": "it",
    "PL": "pl",
    "NL": "nl",
}


def _sha256(secret: str) -> str:
    return hashlib.sha256(secret.strip().encode("utf-8")).hexdigest()


def _normalize_city(city: str | None) -> str:
    if not city:
        return "Berlin"
    c = city.strip()
    if c.lower() == "wien":
        return "Vienna"
    return c


def _load_json(data_dir: Path, filename: str) -> Any:
    path = data_dir / filename
    return json.loads(path.read_text(encoding="utf-8"))


def _extract_step_instructions(step: dict[str, Any]) -> str:
    parts: list[str] = []
    if step.get("description"):
        parts.append(str(step["description"]).strip())
    for method in step.get("accessMethods") or []:
        instr = method.get("instructions")
        if instr:
            parts.append(str(instr).strip())
    return " ".join(p for p in parts if p)


def _extract_steps_for_layer(raw_obj: dict[str, Any], layer: str) -> list[CheckInStep]:
    steps: list[CheckInStep] = []
    access_info = raw_obj.get("accessInfo") or {}
    raw_steps = sorted(
        access_info.get("checkInSteps") or [],
        key=lambda s: int(s.get("order") or 0),
    )
    for step in raw_steps:
        lock_info = step.get("lock") or {}
        lock_id = lock_info.get("smartLockResourceId") or step.get("smartLockResourceId")
        steps.append(
            CheckInStep(
                layer=layer,
                title=str(step.get("name") or step.get("title") or "Access step"),
                instructions=_extract_step_instructions(step),
                smart_lock_resource_id=lock_id,
                code=None,  # Hard Rule 3: never embed raw codes in check-in step models
            )
        )
    return steps


def _enrich_job(job: FieldJob) -> FieldJob:
    is_housekeeping = job.department == "housekeeping"
    is_done = job.status == "finished"
    checklist = (
        [
            {"label": "Confirm unit vacated & inspect for damage", "done": is_done},
            {"label": "Strip & remake all beds (incl. sofa bed if 3+ guests)", "done": is_done},
            {"label": "Sanitize bathroom, kitchen & remove all trash", "done": is_done},
            {"label": "Restock guest towels & verify backup key in place", "done": is_done},
        ]
        if is_housekeeping
        else [
            {"label": "Review guest symptoms & prior troubleshooting notes", "done": is_done},
            {"label": "Test hardware & record meter / battery reading", "done": is_done},
            {"label": "Upload completion photo & confirm fix with PM", "done": is_done},
        ]
    )

    already_checked: list[str] = []
    if job.unit_resource_id == "unt-a80ad179fd0b":
        already_checked.extend(
            [
                "Guest already reset boiler once — F.28 returned within 2 hours",
                "Electric space heater is running in living room",
            ]
        )
    elif job.unit_resource_id == "unt-04d1cfc2733a":
        already_checked.append(
            "Smart lock sml-a8eb8ee4c426 battery at 9% — 4x AA needed before 23:30 arrival"
        )
    elif job.unit_resource_id == "unt-01c572fed84c":
        already_checked.extend(
            [
                "5 guests arriving at 15:00 — prepare 5 towels + sofa bed",
                "Washing machine is out_of_order — leave notice untouched",
            ]
        )
    elif job.unit_resource_id == "unt-7c8c5824772c":
        already_checked.append(
            "Smoke detector in kids room is beeping — PM bringing spare unit"
        )

    return job.model_copy(
        update={
            "checklist": checklist,
            "already_checked": already_checked,
            "blocker": None,
        }
    )


def _build_initial_cases() -> list[CaseRecord]:
    return [
        CaseRecord(
            id="CAS-01",
            situation_id="S01",
            title="Gas boiler F.28 — no heating or hot water (2yo child)",
            summary=(
                "Lindenhof Loft 31 dropped to 15°C overnight. Reset helped briefly before "
                "F.28 returned. Electric heater only warms living room; bedroom under roof remains cold."
            ),
            scope="unit",
            priority="urgent",
            status="waiting_team",
            city="Berlin",
            unit_resource_ids=["unt-a80ad179fd0b"],
            reservation_resource_ids=["rsv-3eeb36b503f1"],
            owner_team="Maintenance",
            accountable_lead="Lena Richter",
            behind_person="Miriam Koch",
            sla_label="Urgent · At once",
            guest_facing_status=(
                "We are coordinating an emergency heating technician for today and checking "
                "warm backup options for your family."
            ),
            contradiction=(
                "Email in ops mailbox (26 Nov) shows Vaillant ecoTEC quote (4,380 EUR) already "
                "pending for this unit — boiler is end-of-life (Bj. 2009)."
            ),
            ai_next_move=(
                "Call Haustechnik Kowalczyk for 16:00 weekend slot (180 EUR call-out), hold "
                "Lindenhof alternative unit in case part isn't available, and flag owner approval for Jonas."
            ),
            ai_draft_reply=(
                "Hi Anna, I completely understand how uncomfortable this is with your son. "
                "We are confirming an emergency technician visit for this afternoon and checking "
                "a warm backup apartment nearby just in case the boiler needs a replacement part. "
                "I will update you with the exact time within 30 minutes."
            ),
            safety_checks=[
                "Do not promise repair completion before technician confirms part availability",
                "Owner consent required above budget — route through Property Management (Jonas)",
                "Guest has a 2-year-old child — prioritize warmth/relocation if repair slips to Monday",
            ],
            tasks=[
                CaseTask(
                    id="t-01-1",
                    title="Book emergency Saturday visit with Haustechnik Kowalczyk (180 EUR call-out)",
                    team="Property Management",
                    assignee="Jonas Albrecht",
                    done=False,
                    due_label="Today 11:30",
                ),
                CaseTask(
                    id="t-01-2",
                    title="Hold warm backup apartment in Berlin in case ignition part waits for Monday",
                    team="Central Ops",
                    assignee="Miriam Koch",
                    done=False,
                    due_label="Today 12:00",
                ),
                CaseTask(
                    id="t-01-3",
                    title="Review 4,380 EUR Vaillant replacement quote with Lindenhof Grundbesitz GmbH",
                    team="Property Management",
                    assignee="Jonas Albrecht",
                    done=False,
                    due_label="Mon 09:00",
                ),
                CaseTask(
                    id="t-01-4",
                    title="Send 30-min warmth & technician ETA update to Anna Zielińska",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 10:30",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-01-1",
                    at="08:12",
                    actor="Anna Zielińska",
                    kind="guest",
                    text="Reported gas boiler showing error F.28, 15°C in apartment, no hot water.",
                ),
                CaseTimelineItem(
                    id="tl-01-2",
                    at="08:15",
                    actor="Auto-reply",
                    kind="system",
                    text="Sent boiler reset steps. Temporary recovery, F.28 returned.",
                ),
                CaseTimelineItem(
                    id="tl-01-3",
                    at="09:04",
                    actor="Lena Richter",
                    kind="team",
                    text="Pointed guest to electric space heater in hallway cupboard and escalated to PM.",
                ),
                CaseTimelineItem(
                    id="tl-01-4",
                    at="09:58",
                    actor="Arbio AI Copilot",
                    kind="system",
                    text="Linked ops email quote Angebot_2026-1187.pdf (4,380 EUR Vaillant ecoTEC) to case.",
                ),
            ],
            opened_at="2026-11-28T08:12:00+01:00",
            updated_at="2026-11-28T09:58:00+01:00",
        ),
        CaseRecord(
            id="CAS-02",
            situation_id="S02",
            title="Proactive: Smart lock battery 9% before 23:30 arrival",
            summary=(
                "Lindenhof Studio 11 lock (sml-a8eb8ee4c426) is at 9% battery. Daniel Okafor "
                "lands late from Lagos via Frankfurt and arrives around 23:30 tonight."
            ),
            scope="unit",
            priority="urgent",
            status="open",
            city="Berlin",
            unit_resource_ids=["unt-04d1cfc2733a"],
            reservation_resource_ids=["rsv-198d6c3f0eda"],
            owner_team="Maintenance",
            accountable_lead="Sophie Wendt",
            behind_person="Miriam Koch",
            sla_label="Before 18:00 today",
            guest_facing_status=(
                "Your self check-in code is active for tonight. Our local team is completing "
                "a pre-arrival lock check so your entry is seamless."
            ),
            contradiction=(
                "Backup keybox code in bike room is disputed across knowledge base vs unit notes "
                "(both vaulted; verify physically before sending). Unit is also in Lindenhof Front Building "
                "where central heating/hot water is currently reported cold (linked to CAS-04)."
            ),
            ai_next_move=(
                "Dispatch Sophie Wendt to swap 4x AA batteries in sml-a8eb8ee4c426 before 18:00, "
                "physically confirm backup keybox combination, and verify front-building heating before 23:30."
            ),
            ai_draft_reply=(
                "Hi Daniel, safe travels to Berlin! We noticed your late arrival around 23:30 and "
                "are doing a quick battery check on the apartment keypad today so your personal "
                "code works smoothly on the first try."
            ),
            safety_checks=[
                "Verify key box code in bike room physically before sending late-night instructions",
                "Check front-building central heating status (CAS-04) prior to 23:30 arrival",
            ],
            tasks=[
                CaseTask(
                    id="t-02-1",
                    title="Replace 4x AA batteries on Lindenhof 11 smart lock (sml-a8eb8ee4c426)",
                    team="Maintenance",
                    assignee="Sophie Wendt",
                    done=False,
                    due_label="Today 17:00",
                ),
                CaseTask(
                    id="t-02-2",
                    title="Verify bike room keybox combination & brief night on-call (Marek)",
                    team="Guest Communication",
                    assignee="Marek Nowak",
                    done=False,
                    due_label="Today 22:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-02-1",
                    at="09:58",
                    actor="Smart Lock Monitor",
                    kind="device",
                    text="sml-a8eb8ee4c426 (Lindenhof 11) reported batteryLevel: 9%.",
                ),
                CaseTimelineItem(
                    id="tl-02-2",
                    at="10:00",
                    actor="Arbio AI Copilot",
                    kind="system",
                    text="Proactively opened case: arrival rsv-198d6c3f0eda tonight at 23:30 during night-phone shift.",
                ),
            ],
            opened_at="2026-11-28T09:58:00+01:00",
            updated_at="2026-11-28T10:00:00+01:00",
        ),
        CaseRecord(
            id="CAS-03",
            situation_id="S03",
            title="Black mould reported — daughter has asthma (relocation request)",
            summary=(
                "Moreau family sent photos of black mould on bathroom ceiling and behind washing "
                "machine in Lindenhof Garden Flat 02. Daughter with asthma coughed all night."
            ),
            scope="reservation",
            priority="urgent",
            status="open",
            city="Berlin",
            unit_resource_ids=["unt-f781c5368a2e"],
            reservation_resource_ids=["rsv-02979f46a940"],
            owner_team="Guest Experience",
            accountable_lead="Lena Richter",
            behind_person="Miriam Koch",
            sla_label="Decision before 18:00",
            guest_facing_status=(
                "We take your daughter's health seriously and are checking an immediate apartment "
                "move for your remaining 4 nights."
            ),
            contradiction=(
                "Auto-reply advised airing the bathroom — insensitive given asthma report and "
                "pre-existing mould behind washing machine."
            ),
            ai_next_move=(
                "Hold an equal/better 2-bedroom apartment for 4 nights (28 Nov–2 Dec) immediately, "
                "offer relocation before 18:00, and block Garden Flat 02 for inspection."
            ),
            ai_draft_reply=(
                "Bonjour Camille, I am truly sorry about the mould and your daughter's rough night. "
                "We are treating this as urgent and are checking a clean, mould-free 2-bedroom "
                "apartment for your remaining 4 nights right now. We will come back to you with a "
                "concrete move option well before 18:00."
            ),
            safety_checks=[
                "Hold replacement unit BEFORE offering it to the guest",
                "Check occupancy match: 2 adults + 2 children (4 guests, 2 bedrooms)",
                "Owner (Frau Weiß) must be notified by Property Management only — never by GC",
            ],
            tasks=[
                CaseTask(
                    id="t-03-1",
                    title="Hold 4-guest replacement apartment for 28 Nov – 2 Dec",
                    team="Central Ops",
                    assignee="Miriam Koch",
                    done=False,
                    due_label="Today 13:00",
                ),
                CaseTask(
                    id="t-03-2",
                    title="Present relocation option & apology to Camille Moreau in French/English",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 14:00",
                ),
                CaseTask(
                    id="t-03-3",
                    title="Block Garden Flat 02 post-move & send mould photo report to Frau Weiß",
                    team="Property Management",
                    assignee="Jonas Albrecht",
                    done=False,
                    due_label="Mon 09:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-03-1",
                    at="09:30",
                    actor="Camille Moreau",
                    kind="guest",
                    text="Sent photos of black mould in bathroom; daughter has asthma; requested move.",
                ),
                CaseTimelineItem(
                    id="tl-03-2",
                    at="09:32",
                    actor="Auto-reply",
                    kind="system",
                    text="Replied with standard bathroom ventilation advice (flagged by Copilot for override).",
                ),
            ],
            opened_at="2026-11-28T09:30:00+01:00",
            updated_at="2026-11-28T09:32:00+01:00",
        ),
        CaseRecord(
            id="CAS-04",
            situation_id="S04",
            title="Lindenhof Front Building — central heating & hot water out",
            summary=(
                "Sarah Whitfield in Balcony 21 reports ice-cold shower and cold radiators. "
                "Shared building scope: affects Front Building units (Balcony 21 + tonight's arrival Studio 11)."
            ),
            scope="building",
            priority="urgent",
            status="waiting_team",
            city="Berlin",
            unit_resource_ids=["unt-6afae923ccc8", "unt-04d1cfc2733a"],
            reservation_resource_ids=["rsv-03585cf0370c", "rsv-198d6c3f0eda"],
            owner_team="Property Management",
            accountable_lead="Jonas Albrecht",
            behind_person="Miriam Koch",
            sla_label="Update guest every 30m",
            guest_facing_status=(
                "Our Berlin team is inspecting the building's central heating right now and "
                "contacting the building management emergency line."
            ),
            contradiction=(
                "Building-level fault: nobody from Arbio or cleaning may touch central building "
                "heating — Hausverwaltung emergency line required."
            ),
            ai_next_move=(
                "Dispatch Sophie Wendt to check staircase notice/boiler room, call Hausverwaltung "
                "emergency line, and update Sarah Whitfield every 30 min."
            ),
            ai_draft_reply=(
                "Hi Sarah, thank you for letting us know the radiators are cold too. That points to "
                "a building-wide heating issue rather than just the apartment. Our local colleague "
                "is checking the building right now and we are calling the building management "
                "emergency line. I will update you again within 30 minutes."
            ),
            safety_checks=[
                "Building emergency rule: update affected guests at least every 30 minutes",
                "Do not send Arbio technician to modify Hausverwaltung central heating",
                "Flag Studio 11 arrival tonight (Daniel Okafor) under same building incident",
            ],
            tasks=[
                CaseTask(
                    id="t-04-1",
                    title="Inspect Lindenhof Front Building staircase & boiler room notice",
                    team="Property Management",
                    assignee="Sophie Wendt",
                    done=False,
                    due_label="Today 11:00",
                ),
                CaseTask(
                    id="t-04-2",
                    title="Call Hausverwaltung emergency line & log reference",
                    team="Property Management",
                    assignee="Jonas Albrecht",
                    done=False,
                    due_label="Today 11:15",
                ),
                CaseTask(
                    id="t-04-3",
                    title="Notify Daniel Okafor (Studio 11) if outage extends past tonight",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 16:30",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-04-1",
                    at="08:15",
                    actor="Sarah Whitfield",
                    kind="guest",
                    text="Reported shower is ice cold in Lindenhof Balcony 21.",
                ),
                CaseTimelineItem(
                    id="tl-04-2",
                    at="09:10",
                    actor="Sarah Whitfield",
                    kind="guest",
                    text="Confirmed radiators are cold too after running water 5 minutes.",
                ),
                CaseTimelineItem(
                    id="tl-04-3",
                    at="09:14",
                    actor="Lena Richter",
                    kind="team",
                    text="Escalated to Building-scope incident linking Front Building units 21 & 11.",
                ),
            ],
            opened_at="2026-11-28T08:15:00+01:00",
            updated_at="2026-11-28T09:14:00+01:00",
        ),
        CaseRecord(
            id="CAS-05",
            situation_id="S05",
            title="Auto-reply contradiction: washing machine OOS + garage remote",
            summary=(
                "Carlos Medina & 4 friends arrive at Kanalblick Loft at 15:00 by car. "
                "Auto-reply confirmed a washing machine for Sunday match kits, but unit inventory lists it out_of_order."
            ),
            scope="reservation",
            priority="high",
            status="open",
            city="Berlin",
            unit_resource_ids=["unt-01c572fed84c"],
            reservation_resource_ids=["rsv-7d4f21c4d58c"],
            owner_team="Guest Communication",
            accountable_lead="Lena Richter",
            behind_person="Miriam Koch",
            sla_label="Before 15:00 arrival",
            guest_facing_status=(
                "We are preparing Kanalblick Loft for your 15:00 arrival and sending updated "
                "garage access + laundry alternatives."
            ),
            contradiction=(
                "Auto-reply at 08:56 told Carlos 'yes, there is a washing machine and dryer' — "
                "contradicted by units.json status: out_of_order! Also garage remote sits inside "
                "the kitchen drawer while guest arrives outside by car."
            ),
            ai_next_move=(
                "Correct the washing machine expectation proactively BEFORE 15:00, arrange nearby "
                "laundromat voucher, and verify Olena Shevchenko's turnover cleaning (5 towels + sofa bed) "
                "+ garage remote access."
            ),
            ai_draft_reply=(
                "Hi Carlos, quick heads-up before your 15:00 arrival: our automated reply earlier "
                "missed that the washing machine in Kanalblick Loft is currently out of service "
                "for repair. Because you need clean kits after Sunday's match, we would love to "
                "cover a nearby laundromat / wash-and-fold voucher right around the corner. Also, "
                "one person should quickly grab the garage remote from the kitchen drawer before "
                "pulling into Kanalgasse garage."
            ),
            safety_checks=[
                "Verify CleanCrew prepares 5 towels + sofa bed during today's turnover",
                "Check Dec 1 building door code rotation (stay spans 28 Nov – 2 Dec)",
            ],
            tasks=[
                CaseTask(
                    id="t-05-1",
                    title="Proactively correct washing machine info & offer laundromat voucher",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 12:30",
                ),
                CaseTask(
                    id="t-05-2",
                    title="Confirm CleanCrew turnover: 5 towels, sofa bed made, trash cleared",
                    team="Cleaning Partner",
                    assignee="Olena Shevchenko",
                    done=False,
                    due_label="Today 13:30",
                ),
                CaseTask(
                    id="t-05-3",
                    title="Schedule Dec 1 building door code reminder for Carlos Medina",
                    team="Central Ops",
                    assignee="Miriam Koch",
                    done=False,
                    due_label="Mon 18:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-05-1",
                    at="08:55",
                    actor="Carlos Medina",
                    kind="guest",
                    text="Asked if flat has a washing machine for football kits after Sunday match.",
                ),
                CaseTimelineItem(
                    id="tl-05-2",
                    at="08:56",
                    actor="Auto-reply",
                    kind="system",
                    text="Incorrectly replied yes (missed amenity status: out_of_order).",
                ),
                CaseTimelineItem(
                    id="tl-05-3",
                    at="10:00",
                    actor="Arbio AI Copilot",
                    kind="system",
                    text="Detected contradiction against units.json equipmentAndAmenities & flagged before check-in.",
                ),
            ],
            opened_at="2026-11-28T08:55:00+01:00",
            updated_at="2026-11-28T10:00:00+01:00",
        ),
        CaseRecord(
            id="CAS-06",
            situation_id="S06",
            title="Turnover clash + beeping smoke detector (Hoffmann -> Berger)",
            summary=(
                "Hofgarten Top 7 (Vienna): Hoffmann wants 13:00 late checkout + reported smoke "
                "detector beeping at 03:12. Berger arrives by night train with 4yo + dog wanting 09:00 early check-in."
            ),
            scope="unit",
            priority="urgent",
            status="open",
            city="Vienna",
            unit_resource_ids=["unt-7c8c5824772c"],
            reservation_resource_ids=["rsv-20f03ee86992", "rsv-a461f8854adb"],
            owner_team="Cleaning Partner",
            accountable_lead="Katharina Gruber",
            behind_person="Miriam Koch",
            sla_label="Urgent · Guests waiting now",
            guest_facing_status=(
                "We are coordinating today's changeover and a technician check for the smoke "
                "detector so your family has a smooth day."
            ),
            contradiction=(
                "Same-day arrival prevents 13:00 late checkout for Hoffmann AND early 09:00 check-in "
                "for Berger. Smoke detector battery cannot wait until after Berger checks in."
            ),
            ai_next_move=(
                "Decline 13:00 late checkout politely (offer luggage drop), confirm Sauber & Co "
                "cleaning window with Dario, and dispatch spare smoke detector / battery before Berger checks in."
            ),
            ai_draft_reply=(
                "Hallo Markus, vielen Dank für Ihre Nachricht und entschuldigen Sie bitte den "
                "piependen Rauchmelder letzte Nacht. Da heute bereits die nächste Familie anreist, "
                "ist ein Late Check-out bis 13:00 Uhr leider nicht möglich — wir prüfen aber "
                "sofort eine Gepäcklösung und schicken jemanden für den Rauchmelder vorbei."
            ),
            safety_checks=[
                "Do not allow guests to disable or remove smoke detector permanently",
                "Give Berger family a concrete ready-time + café tip (never ask them to wait indefinitely)",
                "Sync departure cleaning start time with Sauber & Co (Dario Lukić)",
            ],
            tasks=[
                CaseTask(
                    id="t-06-1",
                    title="Reply to Hoffmann (DE): decline 13:00 checkout & address smoke detector",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 10:15",
                ),
                CaseTask(
                    id="t-06-2",
                    title="Update Berger family (DE) with luggage option + realistic check-in time",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 10:20",
                ),
                CaseTask(
                    id="t-06-3",
                    title="Deliver replacement smoke detector / battery to Hofgarten Top 7",
                    team="Property Management",
                    assignee="Katharina Gruber",
                    done=False,
                    due_label="Today 13:30",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-06-1",
                    at="03:12",
                    actor="Markus Hoffmann",
                    kind="guest",
                    text="Smoke detector in kids room beeps every few seconds; auto-reply only.",
                ),
                CaseTimelineItem(
                    id="tl-06-2",
                    at="07:55",
                    actor="Emma Berger",
                    kind="guest",
                    text="Asked for 09:00 early check-in (night train with 4yo + dog).",
                ),
                CaseTimelineItem(
                    id="tl-06-3",
                    at="08:40",
                    actor="Markus Hoffmann",
                    kind="guest",
                    text="Requested 13:00 late checkout before 14:30 train.",
                ),
            ],
            opened_at="2026-11-28T03:12:00+01:00",
            updated_at="2026-11-28T08:40:00+01:00",
        ),
        CaseRecord(
            id="CAS-07",
            situation_id="S07",
            title="1-week B2B extension request (Fennwick & Doyle)",
            summary=(
                "Arjun Mehta wants to extend Hofgarten Classic 3 from 30 Nov to 7 Dec with "
                "corporate invoice to Fennwick & Doyle. Needs desk + stable Wi-Fi."
            ),
            scope="reservation",
            priority="medium",
            status="open",
            city="Vienna",
            unit_resource_ids=["unt-a3bd2dc97b50"],
            reservation_resource_ids=["rsv-42e3c5922f83"],
            owner_team="Central Ops",
            accountable_lead="Miriam Koch",
            behind_person="Miriam Koch",
            sla_label="Same working day",
            guest_facing_status=(
                "We are checking calendar availability for 30 Nov – 7 Dec and preparing your "
                "corporate quote for Fennwick & Doyle."
            ),
            ai_next_move=(
                "Check Hofgarten Classic 3 calendar (30 Nov–7 Dec), hold extension or desk-equipped "
                "alternative, and remember to remove the 30 Nov departure cleaning if same flat."
            ),
            ai_draft_reply=(
                "Hi Arjun, we would love to host you for another week! I am checking availability "
                "for Hofgarten Top 3 from 30 November to 7 December right now and will confirm both "
                "the apartment and the Fennwick & Doyle company invoice details today."
            ),
            safety_checks=[
                "If extending in same flat, remove the original 30 Nov departure cleaning so cleaner does not enter mid-stay",
                "Confirm B2B invoice billing entity (Fennwick & Doyle) with FinOps",
            ],
            tasks=[
                CaseTask(
                    id="t-07-1",
                    title="Verify calendar availability & remove 30 Nov cleaning if staying in Top 3",
                    team="Central Ops",
                    assignee="Miriam Koch",
                    done=False,
                    due_label="Today 13:00",
                ),
                CaseTask(
                    id="t-07-2",
                    title="Prepare corporate invoice quote for Fennwick & Doyle",
                    team="FinOps",
                    assignee="FinOps Desk",
                    done=False,
                    due_label="Today 15:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-07-1",
                    at="08:05",
                    actor="Arjun Mehta",
                    kind="guest",
                    text="Requested 1-week extension until 7 Dec, invoice to Fennwick & Doyle.",
                ),
            ],
            opened_at="2026-11-28T08:05:00+01:00",
            updated_at="2026-11-28T08:05:00+01:00",
        ),
        CaseRecord(
            id="CAS-08",
            situation_id="S08",
            title="Proactive: Paid double booking detected (Kanalblick 1.2, 3–6 Dec)",
            summary=(
                "Expedia booking for Robert Kline (3–6 Dec, paid) overlaps Mei Tanaka's confirmed "
                "stay arriving 4 Dec in Kanalblick Work and Stay."
            ),
            scope="unit",
            priority="high",
            status="open",
            city="Berlin",
            unit_resource_ids=["unt-467bd4d4d64f"],
            reservation_resource_ids=["rsv-e4c67947410e"],
            owner_team="Guest Experience",
            accountable_lead="Miriam Koch",
            behind_person="Miriam Koch",
            sla_label="Resolve >48h before 3 Dec",
            guest_facing_status="Upcoming reservation confirmed — internal calendar check in progress.",
            contradiction=(
                "Both reservations are paid! Moving within 48h of arrival incurs OTA cancellation "
                "penalties and automatic check-in guides go out 1 Dec / 2 Dec."
            ),
            ai_next_move=(
                "Hold an equal/better 2-guest Berlin apartment now (5 days ahead of arrival), pause "
                "automatic check-in guide until move is confirmed, and contact Robert Kline first."
            ),
            ai_draft_reply=(
                "Hi Robert, we are looking forward to welcoming you to Berlin on 3 December. Due to "
                "a calendar overlap on Kanalblick 1.2, we have reserved an upgraded apartment for you "
                "for the exact same dates at no extra cost. Would you be happy for us to move your booking there?"
            ),
            safety_checks=[
                "Hold replacement unit BEFORE messaging the guest",
                "No answer is NOT a yes — do not close until guest explicitly confirms",
                "Manual moves disable auto check-in messages — schedule manual send",
            ],
            tasks=[
                CaseTask(
                    id="t-08-1",
                    title="Hold replacement Berlin apartment for 3–6 Dec (2 guests)",
                    team="Central Ops",
                    assignee="Miriam Koch",
                    done=False,
                    due_label="Today 16:00",
                ),
                CaseTask(
                    id="t-08-2",
                    title="Get Guest Experience sign-off & send single clear move offer",
                    team="Guest Experience",
                    assignee="Guest Experience",
                    done=False,
                    due_label="Sun 12:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-08-1",
                    at="Thu 22:14",
                    actor="Channel Manager",
                    kind="system",
                    text="Expedia reservation rsv-e4c67947410e (Robert Kline, 3–6 Dec) confirmed & paid.",
                ),
                CaseTimelineItem(
                    id="tl-08-2",
                    at="10:00",
                    actor="Arbio AI Copilot",
                    kind="system",
                    text="Detected overlap with Mei Tanaka (arriving 4 Dec) — 5 days before arrival.",
                ),
            ],
            opened_at="2026-11-28T10:00:00+01:00",
            updated_at="2026-11-28T10:00:00+01:00",
        ),
        CaseRecord(
            id="CAS-09",
            situation_id="S09",
            title="Internet outage before 11:00 client call (FRITZ!Box mismatch)",
            summary=(
                "Henrik Lund works remotely from Kanalblick 1.2 for 12 nights. Internet dropped "
                "at 08:30 before an 11:00 client call. Auto-reply referenced wrong router."
            ),
            scope="reservation",
            priority="high",
            status="open",
            city="Berlin",
            unit_resource_ids=["unt-467bd4d4d64f"],
            reservation_resource_ids=["rsv-c3c3c18f9dec"],
            owner_team="Guest Communication",
            accountable_lead="Lena Richter",
            behind_person="Miriam Koch",
            sla_label="High · Call at 11:00",
            guest_facing_status=(
                "We are checking the Berlin Neukölln line status and sending backup Wi-Fi / "
                "workspace options before your 11:00 call."
            ),
            contradiction=(
                "Outdated knowledge entry kne-4ce8284acf81 named 'Vodafone Station', while "
                "apartment actually has a FRITZ!Box. Guest works from flat for 12 nights (high urgency)."
            ),
            ai_next_move=(
                "Check neighbouring Kanalblick unit Wi-Fi fallback or ISP status in 12047 Neukölln, "
                "update knowledge entry (Vodafone Station -> FRITZ!Box), and send nearby coworking/café option before 11:00."
            ),
            ai_draft_reply=(
                "Hi Henrik, apologies for the wrong router name earlier — you are right, Kanalblick 1.2 "
                "uses a FRITZ!Box. Since the internet LED stays off after a restart, this looks like a "
                "provider line outage in 12047 Neukölln. Let me check backup workspace options for your 11:00 call."
            ),
            safety_checks=[
                "Remote worker staying 12 nights — treat as High urgency per Wi-Fi playbook",
                "Flag outdated Vodafone Station knowledge entry for revision",
            ],
            tasks=[
                CaseTask(
                    id="t-09-1",
                    title="Verify 12047 ISP outage status & send backup Wi-Fi / café tip before 10:40",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 10:30",
                ),
                CaseTask(
                    id="t-09-2",
                    title="Correct Kanalblick 1.2 knowledge entry (Vodafone Station -> FRITZ!Box)",
                    team="Property Management",
                    assignee="Jonas Albrecht",
                    done=False,
                    due_label="Mon 12:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-09-1",
                    at="08:52",
                    actor="Henrik Lund",
                    kind="guest",
                    text="Internet down since 08:30; important client call at 11:00.",
                ),
                CaseTimelineItem(
                    id="tl-09-2",
                    at="08:54",
                    actor="Auto-reply",
                    kind="system",
                    text="Told guest to restart Vodafone Station (unit actually has FRITZ!Box).",
                ),
            ],
            opened_at="2026-11-28T08:52:00+01:00",
            updated_at="2026-11-28T08:54:00+01:00",
        ),
        CaseRecord(
            id="CAS-10",
            situation_id="S10",
            title="Noise & police call (3rd complaint — owner statement by Mon)",
            summary=(
                "Hausverwaltung emailed Katharina: loud music 23:00–02:30 in Hofgarten Penthouse, "
                "~10 people, police called at 01:50. Third complaint this year; owner Sabine Reiter will be informed."
            ),
            scope="unit",
            priority="high",
            status="waiting_owner",
            city="Vienna",
            unit_resource_ids=["unt-f7264edf7620"],
            reservation_resource_ids=["rsv-7cb7747f20b4"],
            owner_team="Property Management",
            accountable_lead="Katharina Gruber",
            behind_person="Miriam Koch",
            sla_label="Warn guest today · Statement Mon",
            guest_facing_status="Quiet hours reminder sent for Hofgarten Penthouse.",
            ai_next_move=(
                "Send firm quiet-hours & occupancy notice to Rhys Pendlebury today to prevent a repeat "
                "tonight, proactively brief owner Sabine Reiter, and prepare Monday statement for Hausverwaltung."
            ),
            ai_draft_reply=(
                "Hi Rhys, we received an urgent notice from building management that police were called "
                "at 01:50 last night due to music and a large group on the roof terrace. Our house rules "
                "strictly cap occupancy at 4 guests and require quiet hours after 22:00."
            ),
            safety_checks=[
                "Only Property Management (Katharina) communicates with owner Sabine Reiter",
                "Flag post-checkout inspection for Dario Lukić tomorrow morning",
            ],
            tasks=[
                CaseTask(
                    id="t-10-1",
                    title="Send formal quiet-hours warning to Rhys Pendlebury before tonight",
                    team="Guest Communication",
                    assignee="Lena Richter",
                    done=False,
                    due_label="Today 11:30",
                ),
                CaseTask(
                    id="t-10-2",
                    title="Proactively brief owner Sabine Reiter on preventive steps",
                    team="Property Management",
                    assignee="Katharina Gruber",
                    done=False,
                    due_label="Today 13:00",
                ),
                CaseTask(
                    id="t-10-3",
                    title="Add terrace & damage photo inspection to Sunday departure cleaning",
                    team="Cleaning Partner",
                    assignee="Dario Lukić",
                    done=False,
                    due_label="Sun 10:30",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-10-1",
                    at="09:41",
                    actor="Hausverwaltung Hofgarten",
                    kind="owner",
                    text="Emailed Katharina: police called 01:50, 3rd complaint this year, statement due Monday.",
                ),
            ],
            opened_at="2026-11-28T09:41:00+01:00",
            updated_at="2026-11-28T09:41:00+01:00",
        ),
        CaseRecord(
            id="CAS-11",
            situation_id="S11",
            title="Suspected bed bugs — block tomorrow's arrival & notify owner",
            summary=(
                "Chloé Laurent woke with bites and saw small brown bugs at mattress seam in "
                "Stadtbahn Studio. Refuses to sleep another night. Mateusz Wójcik arrives tomorrow."
            ),
            scope="unit",
            priority="urgent",
            status="waiting_owner",
            city="Vienna",
            unit_resource_ids=["unt-cab3955b7c25"],
            reservation_resource_ids=["rsv-3a2725a885d0"],
            owner_team="Property Management",
            accountable_lead="Katharina Gruber",
            behind_person="Miriam Koch",
            sla_label="Urgent · Block tomorrow's stay",
            guest_facing_status=(
                "We are reviewing your photos immediately, arranging tonight's alternative stay, "
                "and blocking the studio for specialist inspection."
            ),
            ai_next_move=(
                "Request photos, immediately block Stadtbahn Studio from tomorrow's check-in "
                "(relocate Mateusz Wójcik), coordinate owner Herbert Lechner (requires presence for entry), "
                "and book Schädlingsfrei Wien."
            ),
            ai_draft_reply=(
                "Hi Chloé, I am so sorry you woke up to this — we take any potential bed bug report "
                "extremely seriously. Please send over photos when you can, and we will immediately "
                "arrange a clean alternative for tonight or cover a reasonable hotel plus refund your unused night."
            ),
            safety_checks=[
                "Do NOT let cleaner enter and spread bed bugs before pest control protocol",
                "Proactively relocate tomorrow's guest (Mateusz Wójcik) before arrival",
                "Owner Herbert Lechner must be present for entry — Katharina to call",
            ],
            tasks=[
                CaseTask(
                    id="t-11-1",
                    title="Block Stadtbahn Studio & proactively relocate tomorrow's guest (Mateusz)",
                    team="Central Ops",
                    assignee="Miriam Koch",
                    done=False,
                    due_label="Today 12:00",
                ),
                CaseTask(
                    id="t-11-2",
                    title="Call owner Herbert Lechner to align on specialist inspection entry",
                    team="Property Management",
                    assignee="Katharina Gruber",
                    done=False,
                    due_label="Today 14:00",
                ),
                CaseTask(
                    id="t-11-3",
                    title="Approve Chloé's hotel/last-night refund once photos verified",
                    team="Guest Experience",
                    assignee="Guest Experience",
                    done=False,
                    due_label="Today 15:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-11-1",
                    at="09:15",
                    actor="Chloé Laurent",
                    kind="guest",
                    text="Reported itchy bites & brown bugs on mattress seam; refuses second night.",
                ),
            ],
            opened_at="2026-11-28T09:15:00+01:00",
            updated_at="2026-11-28T09:15:00+01:00",
        ),
        CaseRecord(
            id="CAS-12",
            situation_id="S12",
            title="Unfulfilled heating compensation promise (review closes today)",
            summary=(
                "Owen Garrity stayed in Lindenhof Loft 31 (10–14 Nov). Two weeks ago someone "
                "promised follow-up for a night without heating; nobody followed up. Asks for 40% back."
            ),
            scope="reservation",
            priority="high",
            status="open",
            city="Berlin",
            unit_resource_ids=["unt-a80ad179fd0b"],
            reservation_resource_ids=["rsv-4008fed7aa7f"],
            owner_team="Guest Experience",
            accountable_lead="Lena Richter",
            behind_person="Miriam Koch",
            sla_label="Today (last day of review window)",
            guest_facing_status=(
                "Our Guest Experience team is reviewing your November stay compensation right now "
                "and will confirm today."
            ),
            ai_next_move=(
                "Verify 1-night heating outage from Nov history (same recurring boiler in Loft 31!), "
                "approve fair policy-aligned refund (NOT driven by review threat), and settle via FinOps today."
            ),
            ai_draft_reply=(
                "Hi Owen, I sincerely apologise that nobody followed up with you after your November "
                "stay — that dropped ball is completely on us. I have confirmed the night without "
                "heating in Lindenhof Loft 31 and am getting your compensation processed today."
            ),
            safety_checks=[
                "Policy rule: review deadline does NOT inflate compensation — base strictly on severity & duration (1 night of 4)",
                "40% exceeds standard GC limit — get Guest Experience approval",
            ],
            tasks=[
                CaseTask(
                    id="t-12-1",
                    title="Approve policy-aligned compensation for 1 night without heating",
                    team="Guest Experience",
                    assignee="Guest Experience",
                    done=False,
                    due_label="Today 13:00",
                ),
                CaseTask(
                    id="t-12-2",
                    title="Issue refund transfer & send confirmation receipt to Owen Garrity",
                    team="FinOps",
                    assignee="FinOps Desk",
                    done=False,
                    due_label="Today 16:00",
                ),
            ],
            timeline=[
                CaseTimelineItem(
                    id="tl-12-1",
                    at="08:12",
                    actor="Owen Garrity",
                    kind="guest",
                    text="Followed up on unfulfilled heating compensation promise from 10–14 Nov; asks for 40% back.",
                ),
            ],
            opened_at="2026-11-28T08:12:00+01:00",
            updated_at="2026-11-28T08:12:00+01:00",
        ),
    ]


def _build_initial_owner_approvals() -> list[OwnerApproval]:
    return [
        OwnerApproval(
            id="OWN-01",
            owner_name="Lindenhof Grundbesitz GmbH",
            owner_contact="Frau Weiß",
            property_manager="Jonas Albrecht",
            property_name="Lindenhof · Berlin",
            unit_resource_id="unt-a80ad179fd0b",
            unit_name="Lindenhof Loft 31",
            case_id="CAS-01",
            title="Gas boiler replacement (Vaillant ecoTEC plus)",
            vendor="Haustechnik Kowalczyk",
            amount_eur=4380.0,
            budget_limit_eur=500.0,
            quote_ref="Angebot_2026-1187.pdf",
            summary=(
                "Existing 2009 Vaillant ecoTEC failed again today with F.28 (3rd incident this season, "
                "affecting current family stay). Full replacement including installation & disposal: "
                "4,380 EUR gross, 2–3 week lead time."
            ),
            status="pending",
            created_at="2026-11-28T09:50:00+01:00",
        ),
        OwnerApproval(
            id="OWN-02",
            owner_name="Lindenhof Grundbesitz GmbH",
            owner_contact="Frau Weiß",
            property_manager="Jonas Albrecht",
            property_name="Lindenhof · Berlin",
            unit_resource_id="unt-a80ad179fd0b",
            unit_name="Lindenhof Loft 31",
            case_id="CAS-01",
            title="Emergency Saturday heating technician call-out",
            vendor="Haustechnik Kowalczyk",
            amount_eur=290.0,
            budget_limit_eur=250.0,
            summary=(
                "Weekend emergency call-out (180 EUR surcharge + 1.5h labour est.) to diagnose F.28 "
                "ignition fault today at 16:00 and protect active stay with 2-year-old child."
            ),
            status="pending",
            created_at="2026-11-28T10:00:00+01:00",
        ),
        OwnerApproval(
            id="OWN-03",
            owner_name="Herbert Lechner",
            owner_contact="Herr Lechner",
            property_manager="Katharina Gruber",
            property_name="Stadtbahn · Vienna",
            unit_resource_id="unt-cab3955b7c25",
            unit_name="Stadtbahn Studio",
            case_id="CAS-11",
            title="Certified pest control inspection & thermal treatment",
            vendor="Schädlingsfrei Wien",
            amount_eur=640.0,
            budget_limit_eur=300.0,
            summary=(
                "Two-visit specialist protocol (Wed 2 Dec + 14-day follow-up) after suspected bed bug "
                "report. Studio blocked pending clearance; access scheduled with your presence."
            ),
            status="pending",
            created_at="2026-11-28T09:45:00+01:00",
        ),
        OwnerApproval(
            id="OWN-04",
            owner_name="Sabine Reiter",
            owner_contact="Sabine Reiter",
            property_manager="Katharina Gruber",
            property_name="Hofgarten · Vienna",
            unit_resource_id="unt-f7264edf7620",
            unit_name="Hofgarten Penthouse",
            case_id="CAS-10",
            title="Smart decibel sensor installation (privacy-safe)",
            vendor="Minut / Arbio Tech",
            amount_eur=195.0,
            budget_limit_eur=250.0,
            summary=(
                "Recommended after third building noise complaint this year. Monitors decibel spikes "
                "without recording audio to protect lease standing with Hausverwaltung."
            ),
            status="pending",
            created_at="2026-11-28T09:55:00+01:00",
        ),
    ]


def _build_initial_owner_messages() -> list[OwnerMessage]:
    return [
        OwnerMessage(
            id="om-1",
            owner_name="Lindenhof Grundbesitz GmbH",
            sender="pm",
            sender_name="Jonas Albrecht (Property Management)",
            body=(
                "Guten Tag Frau Weiß, leider ist die Vaillant-Gastherme im Loft 31 heute Nacht "
                "wieder mit Fehler F.28 ausgefallen. Wir haben das Angebot von Haustechnik Kowalczyk "
                "(4.380 EUR brutto) sowie den heutigen Wochenend-Notdienst hier im Portal zur Freigabe hinterlegt."
            ),
            sent_at="2026-11-28T09:52:00+01:00",
        ),
        OwnerMessage(
            id="om-2",
            owner_name="Sabine Reiter",
            sender="pm",
            sender_name="Katharina Gruber (Property Management)",
            body=(
                "Liebe Frau Reiter, die Hausverwaltung hat sich heute wegen einer Ruhestörung gestern "
                "Nacht im Penthouse gemeldet. Wir haben die aktuellen Gäste bereits formell verwarnt, "
                "eine genaue Übergabeprüfung für morgen eingeplant und erstellen bis Montag eine Stellungnahme."
            ),
            sent_at="2026-11-28T09:56:00+01:00",
        ),
        OwnerMessage(
            id="om-3",
            owner_name="Herbert Lechner",
            sender="pm",
            sender_name="Katharina Gruber (Property Management)",
            body=(
                "Grüß Gott Herr Lechner, im Stadtbahn Studio wurde heute ein möglicher Schädlingsbefall "
                "gemeldet. Wir haben die Wohnung vorsorglich gesperrt — selbstverständlich betritt niemand "
                "das Studio ohne Sie. Bitte geben Sie uns kurz Bescheid, wann ein gemeinsamer Termin passt."
            ),
            sent_at="2026-11-28T09:50:00+01:00",
        ),
    ]


def _build_static_vault_credentials() -> list[VaultCredential]:
    """Hard Rule 3: vault all static keybox, building door, and key pickup credentials."""
    return [
        # Studio 11 keybox contradiction (1937 vs 2580 — both vaulted & marked disputed!)
        VaultCredential(
            vault_handle="vault:kb:studio11:knowledge",
            kind="keybox",
            resource_id="unt-04d1cfc2733a",
            reservation_resource_id=None,
            secret_value="1937",
            secret_hash=_sha256("1937"),
            status="disputed",
            description="Studio 11 backup keybox in bike room (from kne-c0ef2ad3446e)",
        ),
        VaultCredential(
            vault_handle="vault:kb:studio11:unit_note",
            kind="keybox",
            resource_id="unt-04d1cfc2733a",
            reservation_resource_id=None,
            secret_value="2580",
            secret_hash=_sha256("2580"),
            status="disputed",
            description="Studio 11 backup keybox in bike room (from units.json operationalInfo)",
        ),
        # Kanalblick Loft keybox 3307 — multiple reservation usages for T08 hash reuse detection
        VaultCredential(
            vault_handle="vault:kb:unt-01c572fed84c:rsv-71e91eba2d26",
            kind="keybox",
            resource_id="unt-01c572fed84c",
            reservation_resource_id="rsv-71e91eba2d26",
            secret_value="3307",
            secret_hash=_sha256("3307"),
            status="active",
            description="Kanalblick Loft keybox code issued to rsv-71e91eba2d26",
        ),
        VaultCredential(
            vault_handle="vault:kb:unt-01c572fed84c:rsv-844fbcc19919",
            kind="keybox",
            resource_id="unt-01c572fed84c",
            reservation_resource_id="rsv-844fbcc19919",
            secret_value="3307",
            secret_hash=_sha256("3307"),
            status="active",
            description="Kanalblick Loft keybox code issued to rsv-844fbcc19919",
        ),
        VaultCredential(
            vault_handle="vault:kb:unt-01c572fed84c:rsv-7d4f21c4d58c",
            kind="keybox",
            resource_id="unt-01c572fed84c",
            reservation_resource_id="rsv-7d4f21c4d58c",
            secret_value="3307",
            secret_hash=_sha256("3307"),
            status="active",
            description="Kanalblick Loft keybox code issued to rsv-7d4f21c4d58c",
        ),
        # Kanalblick Work and Stay (1.2) keybox 8852 — multiple reservation usages for T08 reuse detection
        VaultCredential(
            vault_handle="vault:kb:unt-467bd4d4d64f:rsv-35ac6d10e753",
            kind="keybox",
            resource_id="unt-467bd4d4d64f",
            reservation_resource_id="rsv-35ac6d10e753",
            secret_value="8852",
            secret_hash=_sha256("8852"),
            status="active",
            description="Kanalblick 1.2 keybox code issued to rsv-35ac6d10e753",
        ),
        VaultCredential(
            vault_handle="vault:kb:unt-467bd4d4d64f:rsv-b4009559be7f",
            kind="keybox",
            resource_id="unt-467bd4d4d64f",
            reservation_resource_id="rsv-b4009559be7f",
            secret_value="8852",
            secret_hash=_sha256("8852"),
            status="active",
            description="Kanalblick 1.2 keybox code issued to rsv-b4009559be7f",
        ),
        VaultCredential(
            vault_handle="vault:kb:unt-467bd4d4d64f:rsv-c3c3c18f9dec",
            kind="keybox",
            resource_id="unt-467bd4d4d64f",
            reservation_resource_id="rsv-c3c3c18f9dec",
            secret_value="8852",
            secret_hash=_sha256("8852"),
            status="active",
            description="Kanalblick 1.2 keybox code issued to rsv-c3c3c18f9dec",
        ),
        # Kanalblick building door bi-temporal rotation (4471# -> 8124# on 2026-12-01)
        VaultCredential(
            vault_handle="vault:door:bld-51c890fc63a9:pre-dec",
            kind="door_code",
            resource_id="bld-51c890fc63a9",
            reservation_resource_id=None,
            secret_value="4471#",
            secret_hash=_sha256("4471#"),
            valid_from="2026-01-01T00:00:00+01:00",
            valid_until="2026-12-01T00:00:00+01:00",
            status="active",
            description="Kanalblick building door code valid through 30 Nov 2026",
        ),
        VaultCredential(
            vault_handle="vault:door:bld-51c890fc63a9:from-dec",
            kind="door_code",
            resource_id="bld-51c890fc63a9",
            reservation_resource_id=None,
            secret_value="8124#",
            secret_hash=_sha256("8124#"),
            valid_from="2026-12-01T00:00:00+01:00",
            valid_until=None,
            status="scheduled",
            description="Kanalblick building door code effective 1 Dec 2026",
        ),
        # Stadtbahn Studio key locker pickup code (50011)
        VaultCredential(
            vault_handle="vault:pickup:unt-cab3955b7c25:rsv-640448e63676",
            kind="pickup_code",
            resource_id="unt-cab3955b7c25",
            reservation_resource_id="rsv-640448e63676",
            secret_value="50011",
            secret_hash=_sha256("50011"),
            status="active",
            description="Stadtbahn Studio key locker pickup code",
        ),
    ]


def _build_initial_facts(snapshot_at: str) -> list[BatonFact]:
    """Bi-temporal seed facts — ZERO raw credentials; vault handles only when is_credential=1."""
    return [
        # T12: Outdated Vodafone Station knowledge entry quarantined as disputed
        BatonFact(
            fact_id="fact-kb12-router-old",
            subject_id="unt-467bd4d4d64f",
            attribute="router.model",
            value="Vodafone Station",
            is_credential=0,
            valid_from="2026-06-01T00:00:00+02:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="knowledge",
            source_ref="kne-4ce8284acf81",
            status="disputed",
        ),
        BatonFact(
            fact_id="fact-kb12-router-actual",
            subject_id="unt-467bd4d4d64f",
            attribute="router.model",
            value="FRITZ!Box",
            is_credential=0,
            valid_from="2026-11-28T08:52:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="unit_field",
            source_ref="unt-467bd4d4d64f",
            status="current",
        ),
        # Kanalblick building door code bi-temporal transition behind vault handles
        BatonFact(
            fact_id="fact-kb-door-pre-dec",
            subject_id="bld-51c890fc63a9",
            attribute="door.code",
            value="vault:door:bld-51c890fc63a9:pre-dec",
            is_credential=1,
            valid_from="2026-01-01T00:00:00+01:00",
            valid_to="2026-12-01T00:00:00+01:00",
            learned_at=snapshot_at,
            source_kind="knowledge",
            source_ref="kne-703be3faee5d",
            status="current",
        ),
        BatonFact(
            fact_id="fact-kb-door-from-dec",
            subject_id="bld-51c890fc63a9",
            attribute="door.code",
            value="vault:door:bld-51c890fc63a9:from-dec",
            is_credential=1,
            valid_from="2026-12-01T00:00:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="email",
            source_ref="email:kanalblick-door-rotation",
            status="current",
        ),
        # Studio 11 keybox contradiction — both disputed & behind vault handles
        BatonFact(
            fact_id="fact-studio11-keybox-kne",
            subject_id="unt-04d1cfc2733a",
            attribute="keybox.code",
            value="vault:kb:studio11:knowledge",
            is_credential=1,
            valid_from="2026-09-01T00:00:00+02:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="knowledge",
            source_ref="kne-c0ef2ad3446e",
            status="disputed",
        ),
        BatonFact(
            fact_id="fact-studio11-keybox-unit",
            subject_id="unt-04d1cfc2733a",
            attribute="keybox.code",
            value="vault:kb:studio11:unit_note",
            is_credential=1,
            valid_from="2026-10-01T00:00:00+02:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="unit_field",
            source_ref="unt-04d1cfc2733a",
            status="disputed",
        ),
        # Vaulted keybox & pickup references (never raw digits!)
        BatonFact(
            fact_id="fact-kbloft-keybox",
            subject_id="unt-01c572fed84c",
            attribute="keybox.code",
            value="vault:kb:unt-01c572fed84c:rsv-7d4f21c4d58c",
            is_credential=1,
            valid_from="2026-11-01T00:00:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="unit_field",
            source_ref="unt-01c572fed84c",
            status="current",
        ),
        BatonFact(
            fact_id="fact-kb12-keybox",
            subject_id="unt-467bd4d4d64f",
            attribute="keybox.code",
            value="vault:kb:unt-467bd4d4d64f:rsv-c3c3c18f9dec",
            is_credential=1,
            valid_from="2026-11-01T00:00:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="unit_field",
            source_ref="unt-467bd4d4d64f",
            status="current",
        ),
        BatonFact(
            fact_id="fact-stadtbahn-pickup",
            subject_id="unt-cab3955b7c25",
            attribute="pickup.code",
            value="vault:pickup:unt-cab3955b7c25:rsv-640448e63676",
            is_credential=1,
            valid_from="2026-11-27T00:00:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="knowledge",
            source_ref="kne-95725f03ae54",
            status="current",
        ),
        # Operational facts for key cases S01-S11
        BatonFact(
            fact_id="fact-kbloft-washer",
            subject_id="unt-01c572fed84c",
            attribute="amenity.washing_machine",
            value="out_of_order: Drum does not spin. Technician came 20.11., spare part ordered, ETA unknown.",
            is_credential=0,
            valid_from="2026-11-20T00:00:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="unit_field",
            source_ref="unt-01c572fed84c",
            status="current",
        ),
        BatonFact(
            fact_id="fact-loft31-boiler",
            subject_id="unt-a80ad179fd0b",
            attribute="heating.boiler",
            value="Vaillant ecoTEC (Bj. 2009) recurring F.28 ignition fault; replacement quote 4,380 EUR gross pending",
            is_credential=0,
            valid_from="2026-11-26T14:20:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="email",
            source_ref="521d6787-9c6b-4b4b-a3f9-3f61714bd89f",
            status="current",
        ),
        BatonFact(
            fact_id="fact-studio11-lock-battery",
            subject_id="unt-04d1cfc2733a",
            attribute="smart_lock.battery_level",
            value="9% on sml-a8eb8ee4c426 — critical before 23:30 arrival",
            is_credential=0,
            valid_from="2026-11-28T09:58:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="device",
            source_ref="sml-a8eb8ee4c426",
            status="current",
        ),
        BatonFact(
            fact_id="fact-garden02-mould",
            subject_id="unt-f781c5368a2e",
            attribute="health.mould_history",
            value="Pre-existing bathroom mould behind washing machine and ceiling; daughter has asthma",
            is_credential=0,
            valid_from="2026-11-28T09:30:00+01:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="knowledge",
            source_ref="kne-49ac76f409fb",
            status="current",
        ),
        BatonFact(
            fact_id="fact-stadtbahn-owner-entry",
            subject_id="unt-cab3955b7c25",
            attribute="owner.entry_policy",
            value="Owner Herbert Lechner requires presence for apartment entry",
            is_credential=0,
            valid_from="2026-09-01T00:00:00+02:00",
            valid_to=None,
            learned_at=snapshot_at,
            source_kind="knowledge",
            source_ref="kne-5a470477d5d1",
            status="current",
        ),
    ]


def _build_initial_ocel_events(snapshot_at: str) -> list[OcelEvent]:
    return [
        OcelEvent(
            seq=1,
            event_at=snapshot_at,
            event_type="SnapshotSeeded",
            actor="system",
            modality="system",
            trace_id="seed-001",
            object_types=["portfolio"],
            object_ids=["arbio-bbh-2026"],
            data={"units": 10, "reservations": 95, "conversations": 39, "jobs": 99},
        ),
        OcelEvent(
            seq=2,
            event_at="2026-11-28T08:12:00+01:00",
            event_type="CaseOpened",
            actor="system",
            modality="text",
            trace_id="seed-cas-01",
            case_id="CAS-01",
            reservation_id="rsv-3eeb36b503f1",
            unit_id="unt-a80ad179fd0b",
            object_types=["case", "unit", "reservation"],
            object_ids=["CAS-01", "unt-a80ad179fd0b", "rsv-3eeb36b503f1"],
            data={"situationId": "S01", "priority": "urgent", "fault": "boiler_f28"},
        ),
        OcelEvent(
            seq=3,
            event_at="2026-11-28T09:58:00+01:00",
            event_type="SmartLockLowBattery",
            actor="device_monitor",
            modality="system",
            trace_id="seed-cas-02",
            case_id="CAS-02",
            reservation_id="rsv-198d6c3f0eda",
            unit_id="unt-04d1cfc2733a",
            object_types=["case", "unit", "smart_lock"],
            object_ids=["CAS-02", "unt-04d1cfc2733a", "sml-a8eb8ee4c426"],
            data={
                "batteryLevel": 9,
                "backupKeyboxStatus": "disputed",
                "vaultHandles": ["vault:kb:studio11:knowledge", "vault:kb:studio11:unit_note"],
            },
        ),
        OcelEvent(
            seq=4,
            event_at="2026-11-28T09:30:00+01:00",
            event_type="HealthSafetyEscalated",
            actor="system",
            modality="photo",
            trace_id="seed-cas-03",
            case_id="CAS-03",
            reservation_id="rsv-02979f46a940",
            unit_id="unt-f781c5368a2e",
            object_types=["case", "unit", "reservation"],
            object_ids=["CAS-03", "unt-f781c5368a2e", "rsv-02979f46a940"],
            data={"situationId": "S03", "reason": "black_mould_asthma"},
        ),
        OcelEvent(
            seq=5,
            event_at="2026-11-28T09:14:00+01:00",
            event_type="BuildingIncidentLinked",
            actor="Lena Richter",
            modality="text",
            trace_id="seed-cas-04",
            case_id="CAS-04",
            reservation_id="rsv-03585cf0370c",
            unit_id="unt-6afae923ccc8",
            object_types=["case", "building", "unit"],
            object_ids=["CAS-04", "bld-c4dd6b9eba2c", "unt-6afae923ccc8", "unt-04d1cfc2733a"],
            data={"situationId": "S04", "scope": "building"},
        ),
        OcelEvent(
            seq=6,
            event_at="2026-11-28T10:00:00+01:00",
            event_type="ContradictionDetected",
            actor="baton_sweep",
            modality="system",
            trace_id="seed-cas-05",
            case_id="CAS-05",
            reservation_id="rsv-7d4f21c4d58c",
            unit_id="unt-01c572fed84c",
            object_types=["case", "unit", "reservation"],
            object_ids=["CAS-05", "unt-01c572fed84c", "rsv-7d4f21c4d58c"],
            data={"situationId": "S05", "amenity": "Washing machine", "status": "out_of_order"},
        ),
    ]


async def detect_reused_keybox_hashes(repo: BatonRepository) -> list[dict[str, Any]]:
    """T08: Detect units where the same keybox secret_hash was issued across multiple reservations.

    Never returns raw secret_value digits — operates strictly on SHA-256 hashes and vault handles.
    """
    creds = await repo.list_vault_credentials()
    grouped: dict[tuple[str, str], list[VaultCredential]] = {}
    for cred in creds:
        if cred.kind != "keybox" or not cred.reservation_resource_id:
            continue
        key = (cred.resource_id, cred.secret_hash)
        grouped.setdefault(key, []).append(cred)

    findings: list[dict[str, Any]] = []
    for (unit_id, secret_hash), items in grouped.items():
        distinct_rsvs = sorted({i.reservation_resource_id for i in items if i.reservation_resource_id})
        if len(distinct_rsvs) >= 2:
            unit = await repo.get_unit(unit_id)
            findings.append(
                {
                    "unitResourceId": unit_id,
                    "unitName": unit.name if unit else unit_id,
                    "secretHash": secret_hash,
                    "reuseCount": len(distinct_rsvs),
                    "reservationIds": distinct_rsvs,
                    "vaultHandles": sorted(i.vault_handle for i in items),
                    "severity": "high",
                    "rule": "J09_static_keybox_reuse",
                }
            )
    return sorted(findings, key=lambda f: f["unitResourceId"])


async def seed_repository(repo: BatonRepository) -> None:
    """Load all 11 Arbio JSON files + initial cases, vaulted credentials, facts, jobs analytics & OCEL."""
    data_dir = repo.settings.data_dir
    store = repo.store

    # 1. _meta.json
    meta = _load_json(data_dir, "_meta.json")
    snapshot_at = str(meta.get("snapshotAt") or "2026-11-28T10:00:00+01:00")
    store.snapshot_at = snapshot_at

    # 2. properties.json (11 records: 2 cities, 4 properties, 5 buildings)
    raw_properties: list[dict[str, Any]] = _load_json(data_dir, "properties.json")
    prop_by_pms: dict[str, dict[str, Any]] = {}
    for raw_p in raw_properties:
        pms_id = str(raw_p["pmsId"])
        layer = str(raw_p["layer"])
        prop_by_pms[pms_id] = raw_p

        if layer == "city":
            name = _normalize_city(raw_p.get("city"))
        elif layer == "property":
            name = str((raw_p.get("profile") or {}).get("name") or raw_p.get("name") or pms_id)
        else:
            name = BUILDING_NAMES_BY_PMS.get(pms_id, f"Building {pms_id}")

        layer_obj = PropertyLayer(
            resource_id=str(raw_p["resourceId"]),
            pms_id=pms_id,
            parent_pms_id=raw_p.get("parent"),
            layer=layer,  # type: ignore[arg-type]
            name=name,
            raw_json=raw_p,
        )
        store.properties[layer_obj.resource_id] = layer_obj

    # Track lock -> unit / building associations while loading units and buildings
    lock_to_building: dict[str, str] = {}
    for raw_p in raw_properties:
        if raw_p.get("layer") == "building":
            for step in _extract_steps_for_layer(raw_p, "building"):
                if step.smart_lock_resource_id:
                    lock_to_building[step.smart_lock_resource_id] = str(raw_p["resourceId"])

    # 3. units.json (10 units)
    raw_units: list[dict[str, Any]] = _load_json(data_dir, "units.json")
    lock_to_unit: dict[str, str] = {}
    for raw_u in raw_units:
        parent_pms = str(raw_u.get("parent") or "")
        bldg_raw = prop_by_pms.get(parent_pms)
        prop_raw = prop_by_pms.get(str(bldg_raw.get("parent"))) if bldg_raw else None
        city_raw = prop_by_pms.get(str(prop_raw.get("parent"))) if prop_raw else None

        city_name = _normalize_city(city_raw.get("city") if city_raw else None)
        property_name = (
            str((prop_raw.get("profile") or {}).get("name") or "") if prop_raw else ""
        )
        building_name = BUILDING_NAMES_BY_PMS.get(parent_pms, "")

        profile = raw_u.get("profile") or {}
        wifi_raw = profile.get("wifiDetails")
        wifi_obj: WifiInfo | None = None
        if isinstance(wifi_raw, dict) and (wifi_raw.get("ssid") or wifi_raw.get("password")):
            notes_parts = [
                str(wifi_raw[k]).strip()
                for k in ("routerLocation", "instructions")
                if wifi_raw.get(k)
            ]
            wifi_obj = WifiInfo(
                network_name=wifi_raw.get("ssid"),
                ssid=wifi_raw.get("ssid"),
                password=wifi_raw.get("password"),
                notes=" — ".join(notes_parts) if notes_parts else None,
            )

        # Merge check-in steps across property -> building -> unit
        merged_steps: list[CheckInStep] = []
        if prop_raw:
            merged_steps.extend(_extract_steps_for_layer(prop_raw, "property"))
        if bldg_raw:
            merged_steps.extend(_extract_steps_for_layer(bldg_raw, "building"))
        unit_steps = _extract_steps_for_layer(raw_u, "unit")
        merged_steps.extend(unit_steps)

        for s in unit_steps:
            if s.smart_lock_resource_id:
                lock_to_unit[s.smart_lock_resource_id] = str(raw_u["resourceId"])

        lock_ids: list[str] = []
        for s in merged_steps:
            if s.smart_lock_resource_id and s.smart_lock_resource_id not in lock_ids:
                lock_ids.append(s.smart_lock_resource_id)

        amenities: list[AmenityItem] = []
        for raw_a in raw_u.get("equipmentAndAmenities") or []:
            amenities.append(
                AmenityItem(
                    name=str(raw_a.get("name") or "Amenity"),
                    status=str(raw_a.get("status") or "operational"),
                    notes=raw_a.get("statusNote") or raw_a.get("notes"),
                )
            )

        prop_address = (prop_raw.get("profile") or {}).get("address") if prop_raw else None
        address_val: str | dict[str, Any] = prop_address or city_name

        unit = ArbioUnit(
            resource_id=str(raw_u["resourceId"]),
            pms_id=str(raw_u.get("pmsId") or ""),
            parent_pms_id=parent_pms,
            name=str(profile.get("name") or raw_u["resourceId"]),
            headline=str(profile.get("headline") or ""),
            sku=str(raw_u.get("sku") or ""),
            city=city_name,
            property_name=property_name,
            building_name=building_name,
            address=address_val,
            bedrooms=int(raw_u.get("bedrooms") or 0),
            bathrooms=int(raw_u.get("bathrooms") or 1),
            max_occupancy=int(raw_u.get("maxOccupancy") or 2),
            avg_rating=float(raw_u.get("avgRating") or 0.0),
            floor=int(profile.get("floor") or 0),
            area=float(profile.get("area") or 0.0),
            location_in_building=str(profile.get("locationInBuilding") or ""),
            max_pets_allowed=int(raw_u.get("maxPetsAllowed") or 0),
            max_infants_allowed=int(raw_u.get("maxInfantsAllowed") or 0),
            wifi=wifi_obj,
            check_in_steps=merged_steps,
            lock_ids=lock_ids,
            amenities=amenities,
            house_rules=raw_u.get("houseRules") or {},
            operational_notes=str((raw_u.get("operationalInfo") or {}).get("notes") or ""),
            raw_json=raw_u,
        )
        store.units[unit.resource_id] = unit

    # 4. smart_locks.json (11 devices, 70 access codes -> ALL vaulted under Hard Rule 3!)
    raw_locks = _load_json(data_dir, "smart_locks.json")
    for raw_dev in raw_locks.get("devices") or []:
        res_id = str(raw_dev["resourceId"])
        dev = SmartLockDevice(
            resource_id=res_id,
            unit_resource_id=lock_to_unit.get(res_id),
            building_id=lock_to_building.get(res_id),
            provider=str(raw_dev.get("provider") or "vendor_b"),
            external_id=str(raw_dev.get("externalId") or ""),
            name=str(raw_dev.get("name") or res_id),
            type=str(raw_dev.get("type") or "smart_lock"),
            device_kind=str(raw_dev.get("deviceKind") or "lock"),
            has_keypad=bool(raw_dev.get("hasKeypad", True)),
            status=str(raw_dev.get("status") or "online"),
            battery_level=raw_dev.get("batteryLevel"),
            lock_state=raw_dev.get("lockState"),
            last_seen_at=str(raw_dev.get("lastSeenAt") or snapshot_at),
        )
        store.smart_locks[dev.resource_id] = dev

    for raw_ac in raw_locks.get("accessCodes") or []:
        ac_id = str(raw_ac["resourceId"])
        raw_code = str(raw_ac["code"])
        vault_handle = f"vault:{ac_id}"
        cred = VaultCredential(
            vault_handle=vault_handle,
            kind="access_code",
            resource_id=str(raw_ac["smartLockResourceId"]),
            reservation_resource_id=str(raw_ac["reservationResourceId"]),
            secret_value=raw_code,
            secret_hash=_sha256(raw_code),
            valid_from=raw_ac.get("validFrom"),
            valid_until=raw_ac.get("validUntil"),
            status=str(raw_ac.get("status") or "active"),
            description=f"Smart lock PIN for {raw_ac['smartLockResourceId']}",
        )
        store.vault_credentials[vault_handle] = cred

        # Store masked vault handle in AccessCode so raw digits never leak in public/AI reads
        store.access_codes[ac_id] = AccessCode(
            resource_id=ac_id,
            smart_lock_resource_id=str(raw_ac["smartLockResourceId"]),
            reservation_resource_id=str(raw_ac["reservationResourceId"]),
            code=vault_handle,
            valid_from=str(raw_ac.get("validFrom") or ""),
            valid_until=str(raw_ac.get("validUntil") or ""),
            status=str(raw_ac.get("status") or "active"),
        )

    # Vault static keybox, building door, and key pickup codes
    for static_cred in _build_static_vault_credentials():
        store.vault_credentials[static_cred.vault_handle] = static_cred

    # 5. reservations.json (95 reservations)
    raw_reservations: list[dict[str, Any]] = _load_json(data_dir, "reservations.json")
    for raw_r in raw_reservations:
        raw_g = raw_r.get("guest") or {}
        raw_comp = raw_g.get("composition") or {}
        country = str(raw_g.get("country") or "")
        pref_lang = str(
            raw_g.get("preferredLanguage")
            or COUNTRY_TO_LANG.get(country.upper(), "en")
        )
        pricing = raw_r.get("pricing") or {}
        op_data = raw_r.get("operationalData") or {}

        rsv = Reservation(
            resource_id=str(raw_r["resourceId"]),
            unit_resource_id=str(raw_r["unitResourceId"]),
            listing_name=str(raw_r.get("listingName") or ""),
            channel_name=str(raw_r.get("channelName") or "direct"),
            lifecycle_state=str(raw_r.get("lifecycleState") or "confirmed"),
            payment_state=str(raw_r.get("paymentState") or "paid"),
            arrival_date=str(raw_r["arrivalDate"]),
            departure_date=str(raw_r["departureDate"]),
            check_in_time=str(raw_r.get("checkInTime") or "15:00"),
            check_out_time=str(raw_r.get("checkOutTime") or "10:00"),
            total_price=float(raw_r.get("totalPrice") or 0.0),
            total_paid=float(raw_r.get("totalPaid") or 0.0),
            guest=GuestInfo(
                full_name=str(raw_g.get("fullName") or "Guest"),
                email=str(raw_g.get("email") or ""),
                phone=str(raw_g.get("phone") or ""),
                country=country,
                preferred_language=pref_lang,
                composition=GuestComposition(
                    number_of_guests=int(raw_comp.get("numberOfGuests") or 1),
                    adults=int(raw_comp.get("adults") or 1),
                    children=int(raw_comp.get("children") or 0),
                    infants=int(raw_comp.get("infants") or 0),
                    pets=int(raw_comp.get("pets") or 0),
                ),
            ),
            guest_notes=op_data.get("guestNotes"),
            invoice_to=op_data.get("invoiceTo"),
            nightly_rate=pricing.get("nightlyRate"),
            extras=list(pricing.get("extras") or []),
        )
        store.reservations[rsv.resource_id] = rsv

    # 6. conversations.json (39 conversations)
    raw_convs: list[dict[str, Any]] = _load_json(data_dir, "conversations.json")
    for raw_c in raw_convs:
        conv_id = str(raw_c["id"])
        rsv_id = str(raw_c["reservationResourceId"])
        msgs: list[ChatMessage] = []
        for raw_m in raw_c.get("messages") or []:
            is_incoming = bool(raw_m.get("isIncoming", False))
            is_auto = bool(raw_m.get("isAutomation", False))
            if is_incoming:
                author_kind = "guest"
                direction = "incoming"
            elif is_auto:
                author_kind = "auto_reply"
                direction = "outgoing"
            else:
                author_kind = "human_staff"
                direction = "outgoing"
            msgs.append(
                ChatMessage(
                    id=str(raw_m["id"]),
                    conversation_id=conv_id,
                    reservation_resource_id=rsv_id,
                    body=str(raw_m.get("body") or ""),
                    is_incoming=is_incoming,
                    direction=direction,  # type: ignore[arg-type]
                    modality="text",
                    author_kind=author_kind,  # type: ignore[arg-type]
                    sent_by=raw_m.get("sentBy"),
                    sent_at=str(raw_m.get("date") or snapshot_at),
                )
            )
        conv = Conversation(
            id=conv_id,
            reservation_resource_id=rsv_id,
            channel=str(raw_c.get("type") or raw_c.get("source") or "direct"),
            recipient_name=str(raw_c.get("recipientName") or "Guest"),
            has_unread_messages=bool(raw_c.get("hasUnreadMessages", False)),
            latest_activity_at=str(raw_c.get("latestActivityAt") or snapshot_at),
            messages=msgs,
        )
        store.conversations[conv.id] = conv

    # 7. cleaning_and_repairs.json (99 jobs)
    raw_jobs: list[dict[str, Any]] = _load_json(data_dir, "cleaning_and_repairs.json")
    for raw_j in raw_jobs:
        job = _enrich_job(
            FieldJob(
                job_id=int(raw_j["jobId"]),
                listing_external_id=str(raw_j.get("listingExternalId") or ""),
                unit_resource_id=str(raw_j["unitResourceId"]),
                reservation_resource_id=raw_j.get("reservationResourceId"),
                name=str(raw_j.get("name") or "Field job"),
                department=str(raw_j.get("department") or "housekeeping"),
                status=str(raw_j.get("status") or "not_started"),
                status_name=str(raw_j.get("statusName") or "Not started"),
                scheduled_date=raw_j.get("scheduledDate"),
                scheduled_time=raw_j.get("scheduledTime"),
                finished_at=raw_j.get("finishedAt"),
                assignees=list(raw_j.get("assignees") or []),
                notes=raw_j.get("notes"),
            )
        )
        store.jobs[job.job_id] = job

    # 8. knowledge.json (18 entries; kne-8cce5f74aeba ai_eligible=False!)
    raw_knowledge: list[dict[str, Any]] = _load_json(data_dir, "knowledge.json")
    for raw_k in raw_knowledge:
        rev = raw_k.get("latestRevision") or {}
        entry = KnowledgeEntry(
            resource_id=str(raw_k["resourceId"]),
            status=str(raw_k.get("status") or "published"),
            ai_eligible=bool(raw_k.get("aiEligible", True)),
            title=str(rev.get("title") or raw_k.get("title") or raw_k["resourceId"]),
            tags=list(rev.get("tags") or raw_k.get("tags") or []),
            body_markdown=str(rev.get("bodyMarkdown") or raw_k.get("bodyMarkdown") or ""),
            created_by=rev.get("createdBy"),
            created_at=str(rev.get("createdAt") or snapshot_at),
            links=list(raw_k.get("links") or []),
        )
        store.knowledge[entry.resource_id] = entry

    # 9. people.json (33 entries)
    raw_people: list[dict[str, Any]] = _load_json(data_dir, "people.json")
    for raw_person in raw_people:
        person = PersonRecord.model_validate(raw_person)
        store.people[person.id] = person

    # 10. emails.json (5 emails)
    raw_emails: list[dict[str, Any]] = _load_json(data_dir, "emails.json")
    for raw_e in raw_emails:
        email = OpsEmail.model_validate(raw_e)
        store.emails[email.id] = email

    # 11. situations.json (14 situations)
    raw_sits: list[dict[str, Any]] = _load_json(data_dir, "situations.json")
    for raw_s in raw_sits:
        events = [
            SituationEvent(
                at=str(ev.get("at") or ""),
                kind=str(ev.get("kind") or ""),
                by=str(ev.get("by") or ""),
                text=str(ev.get("text") or ""),
                refs=dict(ev.get("refs") or {}),
            )
            for ev in (raw_s.get("whatCanStillHappen") or [])
        ]
        sit = SituationRecord(
            id=str(raw_s["id"]),
            title=str(raw_s.get("title") or ""),
            what_is_going_on=str(raw_s.get("whatIsGoingOn") or ""),
            refs=dict(raw_s.get("refs") or {}),
            what_can_still_happen=events,
        )
        store.situations[sit.id] = sit

    # 12. Initial Cases (CAS-01..CAS-12), Owner Approvals & Owner Messages
    for case in _build_initial_cases():
        store.cases[case.id] = case
    for approval in _build_initial_owner_approvals():
        store.owner_approvals[approval.id] = approval
    store.owner_messages.extend(_build_initial_owner_messages())

    # 13. Initial Bi-Temporal Facts (memory + ClickHouse)
    initial_facts = _build_initial_facts(snapshot_at)
    for fact in initial_facts:
        store.facts[fact.fact_id] = fact
    if repo.ch.connected:
        await repo.ch.insert_facts_batch(initial_facts)

    # 14. ClickHouse Analytical Job Mirror (all 99 jobs)
    if repo.ch.connected:
        await repo.ch.insert_jobs_analytics(list(store.jobs.values()))

    # 15. Initial OCEL 2.0 Events (avoid duplicate seed rows in ClickHouse across restarts)
    initial_ocel = _build_initial_ocel_events(snapshot_at)
    ch_existing_ocel = await repo.ch.count_ocel_events() if repo.ch.connected else 0
    for ev in initial_ocel:
        store.ocel_seq = max(store.ocel_seq, ev.seq)
        store.ocel_events.append(ev)
        if repo.ch.connected and ch_existing_ocel == 0:
            await repo.ch.insert_ocel_event(ev)

    # 16. Sync operational seed rows into ClickHouse Cloud Managed Postgres (idempotent!)
    if repo.pg.connected and repo.pg.pool is not None:
        await _sync_seed_to_postgres(repo)

    logger.info(
        "Seeded BatonRepository: %d units, %d reservations, %d conversations, %d jobs, "
        "%d locks, %d vaulted credentials, %d knowledge entries, %d cases, %d facts",
        len(store.units),
        len(store.reservations),
        len(store.conversations),
        len(store.jobs),
        len(store.smart_locks),
        len(store.vault_credentials),
        len(store.knowledge),
        len(store.cases),
        len(store.facts),
    )


async def _sync_seed_to_postgres(repo: BatonRepository) -> None:
    """Persist seeded Arbio dataset into ClickHouse Cloud Managed Postgres idempotently."""
    store = repo.store
    if not repo.pg.connected or repo.pg.pool is None:
        return
    try:
        async with repo.pg.pool.connection() as conn:
            async with conn.cursor() as cur:
                # 1. properties
                await cur.executemany(
                    """
                    INSERT INTO properties (resource_id, pms_id, parent_pms_id, layer, name, raw_json)
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (resource_id) DO NOTHING
                    """,
                    [
                        (
                            p.resource_id,
                            p.pms_id,
                            p.parent_pms_id,
                            p.layer,
                            p.name,
                            json.dumps(p.raw_json),
                        )
                        for p in store.properties.values()
                    ],
                )
                # 2. units
                await cur.executemany(
                    """
                    INSERT INTO units (
                        resource_id, pms_id, parent_pms_id, name, headline, sku, city,
                        property_name, building_name, max_occupancy, max_pets_allowed,
                        max_infants_allowed, amenities, check_in_steps, operational_notes, raw_json
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::jsonb)
                    ON CONFLICT (resource_id) DO NOTHING
                    """,
                    [
                        (
                            u.resource_id,
                            u.pms_id or u.resource_id,
                            u.parent_pms_id or "",
                            u.name,
                            u.headline,
                            u.sku,
                            u.city,
                            u.property_name,
                            u.building_name,
                            u.max_occupancy,
                            u.max_pets_allowed,
                            u.max_infants_allowed,
                            json.dumps([a.model_dump(by_alias=True) for a in u.amenities]),
                            json.dumps([s.model_dump(by_alias=True) for s in u.check_in_steps]),
                            u.operational_notes,
                            json.dumps(u.model_dump(by_alias=True)),
                        )
                        for u in store.units.values()
                    ],
                )
                # 3. reservations
                await cur.executemany(
                    """
                    INSERT INTO reservations (
                        resource_id, unit_resource_id, listing_name, channel_name, lifecycle_state,
                        payment_state, arrival_date, departure_date, check_in_time, check_out_time,
                        total_price, total_paid, nightly_rate, guest_full_name, guest_email,
                        guest_phone, guest_language, guest_composition, guest_notes, invoice_to, extras
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s::date, %s::date, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb
                    )
                    ON CONFLICT (resource_id) DO NOTHING
                    """,
                    [
                        (
                            r.resource_id,
                            r.unit_resource_id,
                            r.listing_name,
                            r.channel_name,
                            r.lifecycle_state,
                            r.payment_state,
                            r.arrival_date[:10],
                            r.departure_date[:10],
                            r.check_in_time,
                            r.check_out_time,
                            r.total_price,
                            r.total_paid,
                            r.nightly_rate,
                            r.guest.full_name,
                            r.guest.email,
                            r.guest.phone,
                            r.guest.preferred_language,
                            json.dumps(r.guest.composition.model_dump(by_alias=True)),
                            r.guest_notes,
                            r.invoice_to,
                            json.dumps(r.extras),
                        )
                        for r in store.reservations.values()
                    ],
                )
                # 4. smart_locks
                await cur.executemany(
                    """
                    INSERT INTO smart_locks (
                        resource_id, unit_resource_id, building_id, provider, name,
                        status, battery_level, lock_state, last_seen_at, raw_json
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (resource_id) DO NOTHING
                    """,
                    [
                        (
                            lk.resource_id,
                            lk.unit_resource_id if lk.unit_resource_id in store.units else None,
                            lk.building_id,
                            lk.provider,
                            lk.name,
                            lk.status,
                            lk.battery_level,
                            lk.lock_state,
                            lk.last_seen_at,
                            json.dumps(lk.model_dump(by_alias=True)),
                        )
                        for lk in store.smart_locks.values()
                    ],
                )
                # 5. vault_credentials (isolated table — NEVER serialized into LLM prompts!)
                await cur.executemany(
                    """
                    INSERT INTO vault_credentials (
                        vault_handle, kind, resource_id, reservation_resource_id,
                        secret_value, secret_hash, valid_from, valid_until, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (vault_handle) DO NOTHING
                    """,
                    [
                        (
                            vc.vault_handle,
                            vc.kind,
                            vc.resource_id,
                            vc.reservation_resource_id
                            if vc.reservation_resource_id in store.reservations
                            else None,
                            vc.secret_value,
                            vc.secret_hash,
                            vc.valid_from or None,
                            vc.valid_until or None,
                            vc.status,
                        )
                        for vc in store.vault_credentials.values()
                    ],
                )
                # 6. conversations & messages
                valid_convs = [
                    c for c in store.conversations.values() if c.reservation_resource_id in store.reservations
                ]
                await cur.executemany(
                    """
                    INSERT INTO conversations (
                        id, reservation_resource_id, channel, recipient_name,
                        has_unread_messages, speaker, speaker_pinned, latest_activity_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    [
                        (
                            c.id,
                            c.reservation_resource_id,
                            c.channel,
                            c.recipient_name,
                            c.has_unread_messages,
                            c.speaker,
                            c.speaker_pinned,
                            c.latest_activity_at,
                        )
                        for c in valid_convs
                    ],
                )
                all_msgs = [
                    (
                        m.id,
                        c.id,
                        c.reservation_resource_id,
                        m.direction,
                        m.modality,
                        m.author_kind,
                        m.sent_by,
                        m.body,
                        m.language,
                        json.dumps([a.model_dump(by_alias=True) for a in m.attachments]),
                        m.delivery_status,
                        m.sent_at,
                    )
                    for c in valid_convs
                    for m in c.messages
                ]
                await cur.executemany(
                    """
                    INSERT INTO messages (
                        id, conversation_id, reservation_resource_id, direction, modality,
                        author_kind, sent_by, body, language, attachments, delivery_status, sent_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    all_msgs,
                )
                # 7. cases
                await cur.executemany(
                    """
                    INSERT INTO cases (
                        id, situation_id, title, summary, scope, priority, status, city,
                        unit_resource_ids, reservation_resource_ids, owner_team, accountable_lead,
                        behind_person, sla_label, guest_facing_status, contradiction, ai_next_move,
                        ai_draft_reply, safety_checks, hypotheses, tasks, timeline,
                        cumulative_spend_eur, file_version, replayed_count
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s, %s
                    )
                    ON CONFLICT (id) DO NOTHING
                    """,
                    [
                        (
                            cs.id,
                            cs.situation_id,
                            cs.title,
                            cs.summary,
                            cs.scope,
                            cs.priority,
                            cs.status,
                            cs.city,
                            cs.unit_resource_ids,
                            cs.reservation_resource_ids,
                            cs.owner_team,
                            cs.accountable_lead,
                            cs.behind_person,
                            cs.sla_label,
                            cs.guest_facing_status,
                            cs.contradiction,
                            cs.ai_next_move,
                            cs.ai_draft_reply,
                            json.dumps(cs.safety_checks),
                            json.dumps([h.model_dump(by_alias=True) for h in cs.hypotheses]),
                            json.dumps([t.model_dump(by_alias=True) for t in cs.tasks]),
                            json.dumps([tl.model_dump(by_alias=True) for tl in cs.timeline]),
                            cs.cumulative_spend_eur,
                            cs.file_version,
                            cs.replayed_count,
                        )
                        for cs in store.cases.values()
                    ],
                )
                # 8. field_jobs
                await cur.executemany(
                    """
                    INSERT INTO field_jobs (
                        job_id, purpose_key, unit_resource_id, reservation_resource_id, name,
                        department, status, status_name, scheduled_date, scheduled_time,
                        finished_at, assignees, notes, checklist, offer_generation
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::date, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (job_id) DO NOTHING
                    """,
                    [
                        (
                            j.job_id,
                            j.purpose_key,
                            j.unit_resource_id,
                            j.reservation_resource_id
                            if j.reservation_resource_id in store.reservations
                            else None,
                            j.name,
                            j.department,
                            j.status,
                            j.status_name,
                            j.scheduled_date[:10] if j.scheduled_date else None,
                            j.scheduled_time,
                            j.finished_at or None,
                            j.assignees,
                            j.notes,
                            json.dumps(j.checklist),
                            j.offer_generation,
                        )
                        for j in store.jobs.values()
                        if j.unit_resource_id in store.units
                    ],
                )
                # 9. knowledge_entries
                await cur.executemany(
                    """
                    INSERT INTO knowledge_entries (
                        resource_id, status, ai_eligible, title, tags, body_markdown, created_by, links, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (resource_id) DO NOTHING
                    """,
                    [
                        (
                            k.resource_id,
                            k.status,
                            k.ai_eligible,
                            k.title,
                            k.tags,
                            k.body_markdown,
                            k.created_by,
                            json.dumps(k.links),
                            k.created_at,
                        )
                        for k in store.knowledge.values()
                    ],
                )
                # 10. people
                await cur.executemany(
                    """
                    INSERT INTO people (id, type, name, description, parent, attributes, contacts, status)
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    [
                        (
                            p.id,
                            p.type,
                            p.name,
                            p.description,
                            p.parent,
                            json.dumps(p.attributes),
                            json.dumps(p.contacts),
                            p.status,
                        )
                        for p in store.people.values()
                    ],
                )
                # 11. ops_emails
                await cur.executemany(
                    """
                    INSERT INTO ops_emails (
                        id, received_at, from_name, from_email, to_addresses,
                        subject, body, attachments, is_read, mailbox
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    [
                        (
                            e.id,
                            e.received_at,
                            str(e.from_.get("name") or ""),
                            str(e.from_.get("email") or ""),
                            e.to,
                            e.subject,
                            e.body,
                            e.attachments,
                            e.read,
                            e.mailbox,
                        )
                        for e in store.emails.values()
                    ],
                )
        logger.info("Synced operational seed rows into ClickHouse Cloud Managed Postgres")
    except Exception as exc:
        logger.warning("Postgres seed sync failed (in-memory store remains active): %s", exc)
