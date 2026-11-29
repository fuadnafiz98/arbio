import * as React from "react"
import { toast } from "@workspace/ui/components/toast"

import rawSnapshot from "@/data/arbio-snapshot.json"
import type {
  AccessCode,
  AgentActivityStep,
  AgentRunState,
  ArbioUnit,
  CallKeyframe,
  CallKind,
  CallSession,
  CallTranscriptLine,
  CasePriority,
  CaseProofAttachment,
  CaseRecord,
  CaseScope,
  CaseStatus,
  ChatMessage,
  Conversation,
  CopilotCard,
  DevActorClaims,
  DevPersona,
  FieldJob,
  GuestEntryConsent,
  KnowledgeEntry,
  OpsEmail,
  OwnerApproval,
  OwnerMessage,
  PersonRecord,
  Reservation,
  SituationRecord,
  SmartLockDevice,
  TeamName,
} from "@/data/types"
import {
  fetchBootstrap,
  fetchSimPersonas,
  openEventStream,
  postAcceptVoiceSession,
  postAgentReply,
  postCaseConsent,
  postCopilotDraft,
  postCreateVoiceSession,
  postDeclineVoiceSession,
  postGuestEntryConsentDecision,
  postGuestMessage,
  postHandoffVoiceSession,
  postMarkConversationRead,
  postPropertyConsentDecision,
  postRemoteUnlock,
  postTicketDone,
  postUploadPhoto,
  postVendorAcceptTicket,
  postVendorDoneTicket,
  postVendorRequestEntry,
  postVendorUpdateTicket,
  postVoiceNote,
  type AgentReplyResult,
  type CreateCallSessionResponse,
  type GuestMessageResponse,
  type UnlockResponse,
  type VoiceNoteResponse,
} from "@/lib/api-client"
import {
  postCaseNote,
  postCaseReleaseToAi,
  postTicketDecision,
  postVendorDeclineTicket,
  postVendorStartTicket,
  postVendorTimeOff,
} from "@/lib/peak-season-api"

const snapshot = rawSnapshot as unknown as {
  meta: { snapshotAt: string; timezone: string; note: string }
  units: ArbioUnit[]
  smartLocks: SmartLockDevice[]
  accessCodes: AccessCode[]
  reservations: Reservation[]
  conversations: Conversation[]
  jobs: FieldJob[]
  knowledge: KnowledgeEntry[]
  people: PersonRecord[]
  emails: OpsEmail[]
  situations: SituationRecord[]
}

const INITIAL_CASES: CaseRecord[] = [
  {
    id: "CAS-01",
    situationId: "S01",
    title: "Gas boiler F.28 — no heating or hot water (2yo child)",
    summary:
      "Lindenhof Loft 31 dropped to 15°C overnight. Reset helped briefly before F.28 returned. Electric heater only warms living room; bedroom under roof remains cold.",
    scope: "unit",
    priority: "urgent",
    status: "waiting_team",
    city: "Berlin",
    unitResourceIds: ["unt-a80ad179fd0b"],
    reservationResourceIds: ["rsv-3eeb36b503f1"],
    ownerTeam: "Maintenance",
    accountableLead: "Lena Richter",
    slaLabel: "Urgent · At once",
    guestFacingStatus:
      "We are coordinating an emergency heating technician for today and checking warm backup options for your family.",
    contradiction:
      "Email in ops mailbox (26 Nov) shows Vaillant ecoTEC quote (4,380 EUR) already pending for this unit — boiler is end-of-life (Bj. 2009).",
    aiNextMove:
      "Call Haustechnik Kowalczyk for 16:00 weekend slot (180 EUR call-out), hold Lindenhof alternative unit in case part isn't available, and flag owner approval for Jonas.",
    aiDraftReply:
      "Hi Anna, I completely understand how uncomfortable this is with your son. We are confirming an emergency technician visit for this afternoon and checking a warm backup apartment nearby just in case the boiler needs a replacement part. I will update you with the exact time within 30 minutes.",
    safetyChecks: [
      "Do not promise repair completion before technician confirms part availability",
      "Owner consent required above budget — route through Property Management (Jonas)",
      "Guest has a 2-year-old child — prioritize warmth/relocation if repair slips to Monday",
    ],
    tasks: [
      {
        id: "t-01-1",
        title: "Book emergency Saturday visit with Haustechnik Kowalczyk (180 EUR call-out)",
        team: "Property Management",
        assignee: "Jonas Albrecht",
        done: false,
        dueLabel: "Today 11:30",
      },
      {
        id: "t-01-2",
        title: "Hold warm backup apartment in Berlin in case ignition part waits for Monday",
        team: "Central Ops",
        assignee: "Miriam Koch",
        done: false,
        dueLabel: "Today 12:00",
      },
      {
        id: "t-01-3",
        title: "Review 4,380 EUR Vaillant replacement quote with Lindenhof Grundbesitz GmbH",
        team: "Property Management",
        assignee: "Jonas Albrecht",
        done: false,
        dueLabel: "Mon 09:00",
      },
      {
        id: "t-01-4",
        title: "Send 30-min warmth & technician ETA update to Anna Zielińska",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 10:30",
      },
    ],
    timeline: [
      {
        id: "tl-01-1",
        at: "08:12",
        actor: "Anna Zielińska",
        kind: "guest",
        text: "Reported gas boiler showing error F.28, 15°C in apartment, no hot water.",
      },
      {
        id: "tl-01-2",
        at: "08:15",
        actor: "Auto-reply",
        kind: "system",
        text: "Sent boiler reset steps. Temporary recovery, F.28 returned.",
      },
      {
        id: "tl-01-3",
        at: "09:04",
        actor: "Lena Richter",
        kind: "team",
        text: "Pointed guest to electric space heater in hallway cupboard and escalated to PM.",
      },
      {
        id: "tl-01-4",
        at: "09:58",
        actor: "Arbio AI Copilot",
        kind: "system",
        text: "Linked ops email quote Angebot_2026-1187.pdf (4,380 EUR Vaillant ecoTEC) to case.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-02",
    situationId: "S02",
    title: "Proactive: Smart lock battery 9% before 23:30 arrival",
    summary:
      "Lindenhof Studio 11 lock (sml-a8eb8ee4c426) is at 9% battery. Daniel Okafor lands late from Lagos via Frankfurt and arrives around 23:30 tonight.",
    scope: "unit",
    priority: "urgent",
    status: "open",
    city: "Berlin",
    unitResourceIds: ["unt-04d1cfc2733a"],
    reservationResourceIds: ["rsv-198d6c3f0eda"],
    ownerTeam: "Maintenance",
    accountableLead: "Sophie Wendt",
    slaLabel: "Before 18:00 today",
    guestFacingStatus:
      "Your self check-in code is active for tonight. Our local team is completing a pre-arrival lock check so your entry is seamless.",
    contradiction:
      "Unit is also in Lindenhof Front Building where central heating/hot water is currently reported cold (linked to CAS-04).",
    aiNextMove:
      "Dispatch Sophie Wendt to swap 4x AA batteries in sml-a8eb8ee4c426 before 18:00 AND verify front-building heating before Daniel arrives at 23:30.",
    aiDraftReply:
      "Hi Daniel, safe travels to Berlin! We noticed your late arrival around 23:30 and are doing a quick battery check on the apartment keypad today so your personal code works smoothly on the first try. We will also share backup key box instructions just in case.",
    safetyChecks: [
      "Verify key box code in bike room exists before sending late-night instructions",
      "Check front-building central heating status (CAS-04) prior to 23:30 arrival",
    ],
    tasks: [
      {
        id: "t-02-1",
        title: "Replace 4x AA batteries on Lindenhof 11 smart lock (sml-a8eb8ee4c426)",
        team: "Maintenance",
        assignee: "Sophie Wendt",
        done: false,
        dueLabel: "Today 17:00",
      },
      {
        id: "t-02-2",
        title: "Brief night on-call (Marek) with backup key box code",
        team: "Guest Communication",
        assignee: "Marek Nowak",
        done: false,
        dueLabel: "Today 22:00",
      },
    ],
    timeline: [
      {
        id: "tl-02-1",
        at: "09:58",
        actor: "Smart Lock Monitor",
        kind: "device",
        text: "sml-a8eb8ee4c426 (Lindenhof 11) reported batteryLevel: 9%.",
      },
      {
        id: "tl-02-2",
        at: "10:00",
        actor: "Arbio AI Copilot",
        kind: "system",
        text: "Proactively opened case: arrival rsv-198d6c3f0eda tonight at 23:30 during night-phone shift.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-03",
    situationId: "S03",
    title: "Black mould reported — daughter has asthma (relocation request)",
    summary:
      "Moreau family sent photos of black mould on bathroom ceiling and behind washing machine in Lindenhof Garden Flat 02. Daughter with asthma coughed all night.",
    scope: "reservation",
    priority: "urgent",
    status: "open",
    city: "Berlin",
    unitResourceIds: ["unt-f781c5368a2e"],
    reservationResourceIds: ["rsv-02979f46a940"],
    ownerTeam: "Guest Experience",
    accountableLead: "Lena Richter",
    slaLabel: "Decision before 18:00",
    guestFacingStatus:
      "We take your daughter's health seriously and are checking an immediate apartment move for your remaining 4 nights.",
    contradiction:
      "Auto-reply advised airing the bathroom — insensitive given asthma report and pre-existing mould behind washing machine.",
    aiNextMove:
      "Hold an equal/better 2-bedroom apartment for 4 nights (28 Nov–2 Dec) immediately, offer relocation before 18:00, and block Garden Flat 02 for inspection.",
    aiDraftReply:
      "Bonjour Camille, I am truly sorry about the mould and your daughter's rough night. We are treating this as urgent and are checking a clean, mould-free 2-bedroom apartment for your remaining 4 nights right now. We will come back to you with a concrete move option well before 18:00.",
    safetyChecks: [
      "Hold replacement unit BEFORE offering it to the guest",
      "Check occupancy match: 2 adults + 2 children (4 guests, 2 bedrooms)",
      "Owner (Frau Weiß) must be notified by Property Management only — never by GC",
    ],
    tasks: [
      {
        id: "t-03-1",
        title: "Hold 4-guest replacement apartment for 28 Nov – 2 Dec",
        team: "Central Ops",
        assignee: "Miriam Koch",
        done: false,
        dueLabel: "Today 13:00",
      },
      {
        id: "t-03-2",
        title: "Present relocation option & apology to Camille Moreau in French/English",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 14:00",
      },
      {
        id: "t-03-3",
        title: "Block Garden Flat 02 post-move & send mould photo report to Frau Weiß",
        team: "Property Management",
        assignee: "Jonas Albrecht",
        done: false,
        dueLabel: "Mon 09:00",
      },
    ],
    timeline: [
      {
        id: "tl-03-1",
        at: "09:30",
        actor: "Camille Moreau",
        kind: "guest",
        text: "Sent photos of black mould in bathroom; daughter has asthma; requested move.",
      },
      {
        id: "tl-03-2",
        at: "09:32",
        actor: "Auto-reply",
        kind: "system",
        text: "Replied with standard bathroom ventilation advice (flagged by Copilot for override).",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-04",
    situationId: "S04",
    title: "Lindenhof Front Building — central heating & hot water out",
    summary:
      "Sarah Whitfield in Balcony 21 reports ice-cold shower and cold radiators. Shared building scope: affects Front Building units (Balcony 21 + tonight's arrival Studio 11).",
    scope: "building",
    priority: "urgent",
    status: "waiting_team",
    city: "Berlin",
    unitResourceIds: ["unt-6afae923ccc8", "unt-04d1cfc2733a"],
    reservationResourceIds: ["rsv-03585cf0370c", "rsv-198d6c3f0eda"],
    ownerTeam: "Property Management",
    accountableLead: "Jonas Albrecht",
    slaLabel: "Update guest every 30m",
    guestFacingStatus:
      "Our Berlin team is inspecting the building's central heating right now and contacting the building management emergency line.",
    contradiction:
      "Building-level fault: nobody from Arbio or cleaning may touch central building heating — Hausverwaltung emergency line required.",
    aiNextMove:
      "Dispatch Sophie Wendt to check staircase notice/boiler room, call Hausverwaltung emergency line, and update Sarah Whitfield every 30 min.",
    aiDraftReply:
      "Hi Sarah, thank you for letting us know the radiators are cold too. That points to a building-wide heating issue rather than just the apartment. Our local colleague is checking the building right now and we are calling the building management emergency line. I will update you again within 30 minutes.",
    safetyChecks: [
      "Building emergency rule: update affected guests at least every 30 minutes",
      "Do not send Arbio technician to modify Hausverwaltung central heating",
      "Flag Studio 11 arrival tonight (Daniel Okafor) under same building incident",
    ],
    tasks: [
      {
        id: "t-04-1",
        title: "Inspect Lindenhof Front Building staircase & boiler room notice",
        team: "Property Management",
        assignee: "Sophie Wendt",
        done: false,
        dueLabel: "Today 11:00",
      },
      {
        id: "t-04-2",
        title: "Call Hausverwaltung emergency line & log reference",
        team: "Property Management",
        assignee: "Jonas Albrecht",
        done: false,
        dueLabel: "Today 11:15",
      },
      {
        id: "t-04-3",
        title: "Notify Daniel Okafor (Studio 11) if outage extends past tonight",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 16:30",
      },
    ],
    timeline: [
      {
        id: "tl-04-1",
        at: "08:15",
        actor: "Sarah Whitfield",
        kind: "guest",
        text: "Reported shower is ice cold in Lindenhof Balcony 21.",
      },
      {
        id: "tl-04-2",
        at: "09:10",
        actor: "Sarah Whitfield",
        kind: "guest",
        text: "Confirmed radiators are cold too after running water 5 minutes.",
      },
      {
        id: "tl-04-3",
        at: "09:14",
        actor: "Lena Richter",
        kind: "team",
        text: "Escalated to Building-scope incident linking Front Building units 21 & 11.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-05",
    situationId: "S05",
    title: "Auto-reply contradiction: washing machine OOS + garage remote",
    summary:
      "Carlos Medina & 4 friends arrive at Kanalblick Loft at 15:00 by car. Auto-reply confirmed a washing machine for Sunday match kits, but unit inventory lists it out_of_order.",
    scope: "reservation",
    priority: "high",
    status: "open",
    city: "Berlin",
    unitResourceIds: ["unt-01c572fed84c"],
    reservationResourceIds: ["rsv-7d4f21c4d58c"],
    ownerTeam: "Guest Communication",
    accountableLead: "Lena Richter",
    slaLabel: "Before 15:00 arrival",
    guestFacingStatus:
      "We are preparing Kanalblick Loft for your 15:00 arrival and sending updated garage access + laundry alternatives.",
    contradiction:
      "Auto-reply at 08:56 told Carlos 'yes, there is a washing machine and dryer' — contradicted by units.json status: out_of_order! Also garage remote sits inside the kitchen drawer while guest arrives outside by car.",
    aiNextMove:
      "Correct the washing machine expectation proactively BEFORE 15:00, arrange nearby laundromat voucher, and verify Olena Shevchenko's turnover cleaning (5 towels + sofa bed) + garage remote access.",
    aiDraftReply:
      "Hi Carlos, quick heads-up before your 15:00 arrival: our automated reply earlier missed that the washing machine in Kanalblick Loft is currently out of service for repair. Because you need clean kits after Sunday's match, we would love to cover a nearby laundromat / wash-and-fold voucher right around the corner. Also, one person should quickly grab the garage remote from the kitchen drawer before pulling into Kanalgasse garage.",
    safetyChecks: [
      "Verify CleanCrew prepares 5 towels + sofa bed during today's turnover",
      "Check Dec 1 building door code rotation (stay spans 28 Nov – 2 Dec)",
    ],
    tasks: [
      {
        id: "t-05-1",
        title: "Proactively correct washing machine info & offer laundromat voucher",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 12:30",
      },
      {
        id: "t-05-2",
        title: "Confirm CleanCrew turnover: 5 towels, sofa bed made, trash cleared",
        team: "Cleaning Partner",
        assignee: "Olena Shevchenko",
        done: false,
        dueLabel: "Today 13:30",
      },
      {
        id: "t-05-3",
        title: "Schedule Dec 1 building door code reminder for Carlos Medina",
        team: "Central Ops",
        assignee: "Miriam Koch",
        done: false,
        dueLabel: "Mon 18:00",
      },
    ],
    timeline: [
      {
        id: "tl-05-1",
        at: "08:55",
        actor: "Carlos Medina",
        kind: "guest",
        text: "Asked if flat has a washing machine for football kits after Sunday match.",
      },
      {
        id: "tl-05-2",
        at: "08:56",
        actor: "Auto-reply",
        kind: "system",
        text: "Incorrectly replied yes (missed amenity status: out_of_order).",
      },
      {
        id: "tl-05-3",
        at: "10:00",
        actor: "Arbio AI Copilot",
        kind: "system",
        text: "Detected contradiction against units.json equipmentAndAmenities & flagged before check-in.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-06",
    situationId: "S06",
    title: "Turnover clash + beeping smoke detector (Hoffmann -> Berger)",
    summary:
      "Hofgarten Top 7 (Vienna): Hoffmann wants 13:00 late checkout + reported smoke detector beeping at 03:12. Berger arrives by night train with 4yo + dog wanting 09:00 early check-in.",
    scope: "unit",
    priority: "urgent",
    status: "open",
    city: "Vienna",
    unitResourceIds: ["unt-7c8c5824772c"],
    reservationResourceIds: ["rsv-20f03ee86992", "rsv-a461f8854adb"],
    ownerTeam: "Cleaning Partner",
    accountableLead: "Katharina Gruber",
    slaLabel: "Urgent · Guests waiting now",
    guestFacingStatus:
      "We are coordinating today's changeover and a technician check for the smoke detector so your family has a smooth day.",
    contradiction:
      "Same-day arrival prevents 13:00 late checkout for Hoffmann AND early 09:00 check-in for Berger. Smoke detector battery cannot wait until after Berger checks in.",
    aiNextMove:
      "Decline 13:00 late checkout politely (offer luggage drop), confirm Sauber & Co cleaning window with Dario, and dispatch spare smoke detector / battery before Berger checks in.",
    aiDraftReply:
      "Hallo Markus, vielen Dank für Ihre Nachricht und entschuldigen Sie bitte den piependen Rauchmelder letzte Nacht. Da heute bereits die nächste Familie anreist, ist ein Late Check-out bis 13:00 Uhr leider nicht möglich — wir prüfen aber sofort eine Gepäcklösung und schicken jemanden für den Rauchmelder vorbei.",
    safetyChecks: [
      "Do not allow guests to disable or remove smoke detector permanently",
      "Give Berger family a concrete ready-time + café tip (never ask them to wait indefinitely)",
      "Sync departure cleaning start time with Sauber & Co (Dario Lukić)",
    ],
    tasks: [
      {
        id: "t-06-1",
        title: "Reply to Hoffmann (DE): decline 13:00 checkout & address smoke detector",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 10:15",
      },
      {
        id: "t-06-2",
        title: "Update Berger family (DE) with luggage option + realistic check-in time",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 10:20",
      },
      {
        id: "t-06-3",
        title: "Deliver replacement smoke detector / battery to Hofgarten Top 7",
        team: "Property Management",
        assignee: "Katharina Gruber",
        done: false,
        dueLabel: "Today 13:30",
      },
    ],
    timeline: [
      {
        id: "tl-06-1",
        at: "03:12",
        actor: "Markus Hoffmann",
        kind: "guest",
        text: "Smoke detector in kids room beeps every few seconds; auto-reply only.",
      },
      {
        id: "tl-06-2",
        at: "07:55",
        actor: "Emma Berger",
        kind: "guest",
        text: "Asked for 09:00 early check-in (night train with 4yo + dog).",
      },
      {
        id: "tl-06-3",
        at: "08:40",
        actor: "Markus Hoffmann",
        kind: "guest",
        text: "Requested 13:00 late checkout before 14:30 train.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-07",
    situationId: "S07",
    title: "1-week B2B extension request (Fennwick & Doyle)",
    summary:
      "Arjun Mehta wants to extend Hofgarten Classic 3 from 30 Nov to 7 Dec with corporate invoice to Fennwick & Doyle. Needs desk + stable Wi-Fi.",
    scope: "reservation",
    priority: "medium",
    status: "open",
    city: "Vienna",
    unitResourceIds: ["unt-a3bd2dc97b50"],
    reservationResourceIds: ["rsv-42e3c5922f83"],
    ownerTeam: "Central Ops",
    accountableLead: "Miriam Koch",
    slaLabel: "Same working day",
    guestFacingStatus:
      "We are checking calendar availability for 30 Nov – 7 Dec and preparing your corporate quote for Fennwick & Doyle.",
    aiNextMove:
      "Check Hofgarten Classic 3 calendar (30 Nov–7 Dec), hold extension or desk-equipped alternative, and remember to remove the 30 Nov departure cleaning if same flat.",
    aiDraftReply:
      "Hi Arjun, we would love to host you for another week! I am checking availability for Hofgarten Top 3 from 30 November to 7 December right now and will confirm both the apartment and the Fennwick & Doyle company invoice details today.",
    safetyChecks: [
      "If extending in same flat, remove the original 30 Nov departure cleaning so cleaner does not enter mid-stay",
      "Confirm B2B invoice billing entity (Fennwick & Doyle) with FinOps",
    ],
    tasks: [
      {
        id: "t-07-1",
        title: "Verify calendar availability & remove 30 Nov cleaning if staying in Top 3",
        team: "Central Ops",
        assignee: "Miriam Koch",
        done: false,
        dueLabel: "Today 13:00",
      },
      {
        id: "t-07-2",
        title: "Prepare corporate invoice quote for Fennwick & Doyle",
        team: "FinOps",
        assignee: "FinOps Desk",
        done: false,
        dueLabel: "Today 15:00",
      },
    ],
    timeline: [
      {
        id: "tl-07-1",
        at: "08:05",
        actor: "Arjun Mehta",
        kind: "guest",
        text: "Requested 1-week extension until 7 Dec, invoice to Fennwick & Doyle.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-08",
    situationId: "S08",
    title: "Proactive: Paid double booking detected (Kanalblick 1.2, 3–6 Dec)",
    summary:
      "Expedia booking for Robert Kline (3–6 Dec, paid) overlaps Mei Tanaka's confirmed stay arriving 4 Dec in Kanalblick Work and Stay.",
    scope: "unit",
    priority: "high",
    status: "open",
    city: "Berlin",
    unitResourceIds: ["unt-467bd4d4d64f"],
    reservationResourceIds: ["rsv-e4c67947410e"],
    ownerTeam: "Guest Experience",
    accountableLead: "Miriam Koch",
    slaLabel: "Resolve >48h before 3 Dec",
    guestFacingStatus:
      "Upcoming reservation confirmed — internal calendar check in progress.",
    contradiction:
      "Both reservations are paid! Moving within 48h of arrival incurs OTA cancellation penalties and automatic check-in guides go out 1 Dec / 2 Dec.",
    aiNextMove:
      "Hold an equal/better 2-guest Berlin apartment now (5 days ahead of arrival), pause automatic check-in guide until move is confirmed, and contact Robert Kline first.",
    aiDraftReply:
      "Hi Robert, we are looking forward to welcoming you to Berlin on 3 December. Due to a calendar overlap on Kanalblick 1.2, we have reserved an upgraded apartment for you for the exact same dates at no extra cost. Would you be happy for us to move your booking there?",
    safetyChecks: [
      "Hold replacement unit BEFORE messaging the guest",
      "No answer is NOT a yes — do not close until guest explicitly confirms",
      "Manual moves disable auto check-in messages — schedule manual send",
    ],
    tasks: [
      {
        id: "t-08-1",
        title: "Hold replacement Berlin apartment for 3–6 Dec (2 guests)",
        team: "Central Ops",
        assignee: "Miriam Koch",
        done: false,
        dueLabel: "Today 16:00",
      },
      {
        id: "t-08-2",
        title: "Get Guest Experience sign-off & send single clear move offer",
        team: "Guest Experience",
        assignee: "Guest Experience",
        done: false,
        dueLabel: "Sun 12:00",
      },
    ],
    timeline: [
      {
        id: "tl-08-1",
        at: "Thu 22:14",
        actor: "Channel Manager",
        kind: "system",
        text: "Expedia reservation rsv-e4c67947410e (Robert Kline, 3–6 Dec) confirmed & paid.",
      },
      {
        id: "tl-08-2",
        at: "10:00",
        actor: "Arbio AI Copilot",
        kind: "system",
        text: "Detected overlap with Mei Tanaka (arriving 4 Dec) — 5 days before arrival.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-09",
    situationId: "S09",
    title: "Internet outage before 11:00 client call (FRITZ!Box mismatch)",
    summary:
      "Henrik Lund works remotely from Kanalblick 1.2 for 12 nights. Internet dropped at 08:30 before an 11:00 client call. Auto-reply referenced wrong router.",
    scope: "reservation",
    priority: "high",
    status: "open",
    city: "Berlin",
    unitResourceIds: ["unt-467bd4d4d64f"],
    reservationResourceIds: ["rsv-c3c3c18f9dec"],
    ownerTeam: "Guest Communication",
    accountableLead: "Lena Richter",
    slaLabel: "High · Call at 11:00",
    guestFacingStatus:
      "We are checking the Berlin Neukölln line status and sending backup Wi-Fi / workspace options before your 11:00 call.",
    contradiction:
      "Outdated knowledge entry named 'Vodafone Station', while apartment actually has a FRITZ!Box. Guest works from flat for 12 nights (high urgency).",
    aiNextMove:
      "Check neighbouring Kanalblick unit Wi-Fi fallback or ISP status in 12047 Neukölln, update knowledge entry (Vodafone Station -> FRITZ!Box), and send nearby coworking/café option before 11:00.",
    aiDraftReply:
      "Hi Henrik, apologies for the wrong router name earlier — you are right, Kanalblick 1.2 uses a FRITZ!Box. Since the internet LED stays off after a restart, this looks like a provider line outage in 12047 Neukölln. Let me check if we can share the backup Wi-Fi from the neighbouring unit right now, and I am sending two quiet nearby cafés with fast fiber just in case for your 11:00 call.",
    safetyChecks: [
      "Remote worker staying 12 nights — treat as High urgency per Wi-Fi playbook",
      "Flag outdated Vodafone Station knowledge entry for revision",
    ],
    tasks: [
      {
        id: "t-09-1",
        title: "Verify 12047 ISP outage status & send backup Wi-Fi / café tip before 10:40",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 10:30",
      },
      {
        id: "t-09-2",
        title: "Correct Kanalblick 1.2 knowledge entry (Vodafone Station -> FRITZ!Box)",
        team: "Property Management",
        assignee: "Jonas Albrecht",
        done: false,
        dueLabel: "Mon 12:00",
      },
    ],
    timeline: [
      {
        id: "tl-09-1",
        at: "08:52",
        actor: "Henrik Lund",
        kind: "guest",
        text: "Internet down since 08:30; important client call at 11:00.",
      },
      {
        id: "tl-09-2",
        at: "08:54",
        actor: "Auto-reply",
        kind: "system",
        text: "Told guest to restart Vodafone Station (unit actually has FRITZ!Box).",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-10",
    situationId: "S10",
    title: "Noise & police call (3rd complaint — owner statement by Mon)",
    summary:
      "Hausverwaltung emailed Katharina: loud music 23:00–02:30 in Hofgarten Penthouse, ~10 people, police called at 01:50. Third complaint this year; owner Sabine Reiter will be informed.",
    scope: "unit",
    priority: "high",
    status: "waiting_owner",
    city: "Vienna",
    unitResourceIds: ["unt-f7264edf7620"],
    reservationResourceIds: ["rsv-7cb7747f20b4"],
    ownerTeam: "Property Management",
    accountableLead: "Katharina Gruber",
    slaLabel: "Warn guest today · Statement Mon",
    guestFacingStatus:
      "Quiet hours reminder sent for Hofgarten Penthouse.",
    aiNextMove:
      "Send firm quiet-hours & occupancy notice to Rhys Pendlebury today to prevent a repeat tonight, proactively brief owner Sabine Reiter, and prepare Monday statement for Hausverwaltung.",
    aiDraftReply:
      "Hi Rhys, we received an urgent notice from building management that police were called at 01:50 last night due to music and a large group on the roof terrace. Our house rules strictly cap occupancy at 4 guests and require quiet hours after 22:00. Please ensure tonight stays completely quiet and limited to registered guests so we don't have to terminate the stay early.",
    safetyChecks: [
      "Only Property Management (Katharina) communicates with owner Sabine Reiter",
      "Flag post-checkout inspection for Dario Lukić tomorrow morning",
    ],
    tasks: [
      {
        id: "t-10-1",
        title: "Send formal quiet-hours warning to Rhys Pendlebury before tonight",
        team: "Guest Communication",
        assignee: "Lena Richter",
        done: false,
        dueLabel: "Today 11:30",
      },
      {
        id: "t-10-2",
        title: "Proactively brief owner Sabine Reiter on preventive steps",
        team: "Property Management",
        assignee: "Katharina Gruber",
        done: false,
        dueLabel: "Today 13:00",
      },
      {
        id: "t-10-3",
        title: "Add terrace & damage photo inspection to Sunday departure cleaning",
        team: "Cleaning Partner",
        assignee: "Dario Lukić",
        done: false,
        dueLabel: "Sun 10:30",
      },
    ],
    timeline: [
      {
        id: "tl-10-1",
        at: "09:41",
        actor: "Hausverwaltung Hofgarten",
        kind: "owner",
        text: "Emailed Katharina: police called 01:50, 3rd complaint this year, statement due Monday.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-11",
    situationId: "S11",
    title: "Suspected bed bugs — block tomorrow's arrival & notify owner",
    summary:
      "Chloé Laurent woke with bites and saw small brown bugs at mattress seam in Stadtbahn Studio. Refuses to sleep another night. Mateusz Wójcik arrives tomorrow.",
    scope: "unit",
    priority: "urgent",
    status: "waiting_owner",
    city: "Vienna",
    unitResourceIds: ["unt-cab3955b7c25"],
    reservationResourceIds: ["rsv-3a2725a885d0"],
    ownerTeam: "Property Management",
    accountableLead: "Katharina Gruber",
    slaLabel: "Urgent · Block tomorrow's stay",
    guestFacingStatus:
      "We are reviewing your photos immediately, arranging tonight's alternative stay, and blocking the studio for specialist inspection.",
    aiNextMove:
      "Request photos, immediately block Stadtbahn Studio from tomorrow's check-in (relocate Mateusz Wójcik), coordinate owner Herbert Lechner (requires presence for entry), and book Schädlingsfrei Wien.",
    aiDraftReply:
      "Hi Chloé, I am so sorry you woke up to this — we take any potential bed bug report extremely seriously. Please send over photos when you can, and we will immediately arrange a clean alternative for tonight or cover a reasonable hotel plus refund your unused night.",
    safetyChecks: [
      "Do NOT let cleaner enter and spread bed bugs before pest control protocol",
      "Proactively relocate tomorrow's guest (Mateusz Wójcik) before arrival",
      "Owner Herbert Lechner must be present for entry — Katharina to call",
    ],
    tasks: [
      {
        id: "t-11-1",
        title: "Block Stadtbahn Studio & proactively relocate tomorrow's guest (Mateusz)",
        team: "Central Ops",
        assignee: "Miriam Koch",
        done: false,
        dueLabel: "Today 12:00",
      },
      {
        id: "t-11-2",
        title: "Call owner Herbert Lechner to align on specialist inspection entry",
        team: "Property Management",
        assignee: "Katharina Gruber",
        done: false,
        dueLabel: "Today 14:00",
      },
      {
        id: "t-11-3",
        title: "Approve Chloé's hotel/last-night refund once photos verified",
        team: "Guest Experience",
        assignee: "Guest Experience",
        done: false,
        dueLabel: "Today 15:00",
      },
    ],
    timeline: [
      {
        id: "tl-11-1",
        at: "09:15",
        actor: "Chloé Laurent",
        kind: "guest",
        text: "Reported itchy bites & brown bugs on mattress seam; refuses second night.",
      },
    ],
    replayedCount: 0,
  },
  {
    id: "CAS-12",
    situationId: "S12",
    title: "Unfulfilled heating compensation promise (review closes today)",
    summary:
      "Owen Garrity stayed in Lindenhof Loft 31 (10–14 Nov). Two weeks ago someone promised follow-up for a night without heating; nobody followed up. Asks for 40% back.",
    scope: "reservation",
    priority: "high",
    status: "open",
    city: "Berlin",
    unitResourceIds: ["unt-a80ad179fd0b"],
    reservationResourceIds: ["rsv-4008fed7aa7f"],
    ownerTeam: "Guest Experience",
    accountableLead: "Lena Richter",
    slaLabel: "Today (last day of review window)",
    guestFacingStatus:
      "Our Guest Experience team is reviewing your November stay compensation right now and will confirm today.",
    aiNextMove:
      "Verify 1-night heating outage from Nov history (same recurring boiler in Loft 31!), approve fair policy-aligned refund (NOT driven by review threat), and settle via FinOps today.",
    aiDraftReply:
      "Hi Owen, I sincerely apologise that nobody followed up with you after your November stay — that dropped ball is completely on us. I have confirmed the night without heating in Lindenhof Loft 31 and am getting your compensation processed today. I will confirm the exact refund amount and transfer reference shortly.",
    safetyChecks: [
      "Policy rule: review deadline does NOT inflate compensation — base strictly on severity & duration (1 night of 4)",
      "40% exceeds standard GC limit — get Guest Experience approval",
    ],
    tasks: [
      {
        id: "t-12-1",
        title: "Approve policy-aligned compensation for 1 night without heating",
        team: "Guest Experience",
        assignee: "Guest Experience",
        done: false,
        dueLabel: "Today 13:00",
      },
      {
        id: "t-12-2",
        title: "Issue refund transfer & send confirmation receipt to Owen Garrity",
        team: "FinOps",
        assignee: "FinOps Desk",
        done: false,
        dueLabel: "Today 16:00",
      },
    ],
    timeline: [
      {
        id: "tl-12-1",
        at: "08:12",
        actor: "Owen Garrity",
        kind: "guest",
        text: "Followed up on unfulfilled heating compensation promise from 10–14 Nov; asks for 40% back.",
      },
    ],
    replayedCount: 0,
  },
]

const INITIAL_OWNER_APPROVALS: OwnerApproval[] = [
  {
    id: "OWN-01",
    ownerName: "Lindenhof Grundbesitz GmbH",
    ownerContact: "Frau Weiß",
    propertyManager: "Jonas Albrecht",
    propertyName: "Lindenhof · Berlin",
    unitResourceId: "unt-a80ad179fd0b",
    unitName: "Lindenhof Loft 31",
    caseId: "CAS-01",
    title: "Gas boiler replacement (Vaillant ecoTEC plus)",
    vendor: "Haustechnik Kowalczyk",
    amountEur: 4380,
    budgetLimitEur: 500,
    quoteRef: "Angebot_2026-1187.pdf",
    summary:
      "Existing 2009 Vaillant ecoTEC failed again today with F.28 (3rd incident this season, affecting current family stay). Full replacement including installation & disposal: 4,380 EUR gross, 2–3 week lead time.",
    status: "pending",
    createdAt: "2026-11-28T09:50:00+01:00",
  },
  {
    id: "OWN-02",
    ownerName: "Lindenhof Grundbesitz GmbH",
    ownerContact: "Frau Weiß",
    propertyManager: "Jonas Albrecht",
    propertyName: "Lindenhof · Berlin",
    unitResourceId: "unt-a80ad179fd0b",
    unitName: "Lindenhof Loft 31",
    caseId: "CAS-01",
    title: "Emergency Saturday heating technician call-out",
    vendor: "Haustechnik Kowalczyk",
    amountEur: 290,
    budgetLimitEur: 250,
    summary:
      "Weekend emergency call-out (180 EUR surcharge + 1.5h labour est.) to diagnose F.28 ignition fault today at 16:00 and protect active stay with 2-year-old child.",
    status: "pending",
    createdAt: "2026-11-28T10:00:00+01:00",
  },
  {
    id: "OWN-03",
    ownerName: "Herbert Lechner",
    ownerContact: "Herr Lechner",
    propertyManager: "Katharina Gruber",
    propertyName: "Stadtbahn · Vienna",
    unitResourceId: "unt-cab3955b7c25",
    unitName: "Stadtbahn Studio",
    caseId: "CAS-11",
    title: "Certified pest control inspection & thermal treatment",
    vendor: "Schädlingsfrei Wien",
    amountEur: 640,
    budgetLimitEur: 300,
    summary:
      "Two-visit specialist protocol (Wed 2 Dec + 14-day follow-up) after suspected bed bug report. Studio blocked pending clearance; access scheduled with your presence.",
    status: "pending",
    createdAt: "2026-11-28T09:45:00+01:00",
  },
  {
    id: "OWN-04",
    ownerName: "Sabine Reiter",
    ownerContact: "Sabine Reiter",
    propertyManager: "Katharina Gruber",
    propertyName: "Hofgarten · Vienna",
    unitResourceId: "unt-f7264edf7620",
    unitName: "Hofgarten Penthouse",
    caseId: "CAS-10",
    title: "Smart decibel sensor installation (privacy-safe)",
    vendor: "Minut / Arbio Tech",
    amountEur: 195,
    budgetLimitEur: 250,
    summary:
      "Recommended after third building noise complaint this year. Monitors decibel spikes without recording audio to protect lease standing with Hausverwaltung.",
    status: "pending",
    createdAt: "2026-11-28T09:55:00+01:00",
  },
]

const INITIAL_OWNER_MESSAGES: OwnerMessage[] = [
  {
    id: "om-1",
    ownerName: "Lindenhof Grundbesitz GmbH",
    sender: "pm",
    senderName: "Jonas Albrecht (Property Management)",
    body: "Guten Tag Frau Weiß, leider ist die Vaillant-Gastherme im Loft 31 heute Nacht wieder mit Fehler F.28 ausgefallen. Wir haben das Angebot von Haustechnik Kowalczyk (4.380 EUR brutto) sowie den heutigen Wochenend-Notdienst hier im Portal zur Freigabe hinterlegt.",
    sentAt: "2026-11-28T09:52:00+01:00",
  },
  {
    id: "om-2",
    ownerName: "Sabine Reiter",
    sender: "pm",
    senderName: "Katharina Gruber (Property Management)",
    body: "Liebe Frau Reiter, die Hausverwaltung hat sich heute wegen einer Ruhestörung gestern Nacht im Penthouse gemeldet. Wir haben die aktuellen Gäste bereits formell verwarnt, eine genaue Übergabeprüfung für morgen eingeplant und erstellen bis Montag eine Stellungnahme.",
    sentAt: "2026-11-28T09:56:00+01:00",
  },
  {
    id: "om-3",
    ownerName: "Herbert Lechner",
    sender: "pm",
    senderName: "Katharina Gruber (Property Management)",
    body: "Grüß Gott Herr Lechner, im Stadtbahn Studio wurde heute ein möglicher Schädlingsbefall gemeldet. Wir haben die Wohnung vorsorglich gesperrt — selbstverständlich betritt niemand das Studio ohne Sie. Bitte geben Sie uns kurz Bescheid, wann ein gemeinsamer Termin passt.",
    sentAt: "2026-11-28T09:50:00+01:00",
  },
]

function enrichJobs(jobs: FieldJob[]): FieldJob[] {
  return jobs.map((job) => {
    // Live backend tickets (especially planner-managed work) must never receive synthetic
    // demo checklists or unrelated unit-hardcoded "already checked" notes.
    if (job.ticketId != null) {
      return {
        ...job,
        checklist: job.checklist ?? [],
        alreadyChecked: job.alreadyChecked ?? [],
        blocker: job.blocker ?? null,
      }
    }

    const isHousekeeping =
      job.department === "housekeeping" || job.department === "cleaning"
    const isDone = job.status === "finished"
    const checklist = isHousekeeping
      ? [
          { label: "Confirm unit vacated & inspect for damage", done: isDone },
          { label: "Strip & remake all beds (incl. sofa bed if 3+ guests)", done: isDone },
          { label: "Sanitize bathroom, kitchen & remove all trash", done: isDone },
          { label: "Restock guest towels & verify backup key in place", done: isDone },
        ]
      : [
          { label: "Review guest symptoms & prior troubleshooting notes", done: isDone },
          { label: "Test hardware & record meter / battery reading", done: isDone },
          { label: "Upload completion photo & confirm fix with PM", done: isDone },
        ]

    const alreadyChecked: string[] = []
    if (job.unitResourceId === "unt-a80ad179fd0b") {
      alreadyChecked.push("Guest already reset boiler once — F.28 returned within 2 hours")
      alreadyChecked.push("Electric space heater is running in living room")
    } else if (job.unitResourceId === "unt-04d1cfc2733a") {
      alreadyChecked.push("Smart lock sml-a8eb8ee4c426 battery at 9% — 4x AA needed before 23:30 arrival")
    } else if (job.unitResourceId === "unt-01c572fed84c") {
      alreadyChecked.push("5 guests arriving at 15:00 — prepare 5 towels + sofa bed")
      alreadyChecked.push("Washing machine is out_of_order — leave notice untouched")
    } else if (job.unitResourceId === "unt-7c8c5824772c") {
      alreadyChecked.push("Smoke detector in kids room is beeping — PM bringing spare unit")
    }

    return {
      ...job,
      checklist,
      alreadyChecked,
      blocker: null,
    }
  })
}

export interface CreateCaseInput {
  title: string
  summary: string
  scope: CaseScope
  priority: CasePriority
  unitResourceId: string
  ownerTeam: TeamName
}

interface ArbioStoreValue {
  snapshotAt: string
  backendConnected: boolean
  bootstrapLoaded: boolean
  bootstrapFailed: boolean
  units: ArbioUnit[]
  smartLocks: SmartLockDevice[]
  accessCodes: AccessCode[]
  reservations: Reservation[]
  conversations: Conversation[]
  jobs: FieldJob[]
  knowledge: KnowledgeEntry[]
  people: PersonRecord[]
  emails: OpsEmail[]
  situations: SituationRecord[]
  cases: CaseRecord[]
  ownerApprovals: OwnerApproval[]
  ownerMessages: OwnerMessage[]
  guestEntryConsents: GuestEntryConsent[]
  personas: DevPersona[]
  activeCalls: CallSession[]
  copilotCardsByConv: Record<string, CopilotCard>
  claimWarningsByConv: Record<string, string[]>
  callTranscriptsBySession: Record<string, CallTranscriptLine[]>
  callKeyframesBySession: Record<string, CallKeyframe[]>
  agentRunsByReservation: Record<string, AgentRunState>
  readNotificationIds: string[]
  acknowledgedCleanerAlertIds: string[]
  planningEventSeq: number
  investigationEventSeq: number
  lastInvestigationEvent: { event_id?: number; status?: string; ticket_id?: number | null } | null
  // Actions
  markNotificationRead: (id: string) => void
  markAllNotificationsRead: (ids: string[]) => void
  toggleCleanerAlertAcknowledged: (id: string) => void
  updateSmartLockBattery: (
    lockId: string,
    batteryLevel: number,
    status?: SmartLockDevice["status"]
  ) => void
  sendGuestMessage: (
    reservationId: string,
    body: string,
    files?: File[]
  ) => Promise<GuestMessageResponse | null>
  sendGuestVoiceNote: (
    reservationId: string,
    audioBlob: Blob,
    options?: { filename?: string; wantAudioReply?: boolean; transcriptHint?: string }
  ) => Promise<VoiceNoteResponse | null>
  sendAgentMessage: (
    conversationId: string,
    body: string,
    senderName?: string
  ) => Promise<AgentReplyResult>
  generateCopilotDraft: (conversationId: string) => Promise<CopilotCard | null>
  markConversationRead: (conversationId: string) => void
  createCase: (input: CreateCaseInput) => CaseRecord
  updateCaseStatus: (caseId: string, status: CaseStatus) => void
  updateCasePriority: (caseId: string, priority: CasePriority) => void
  updateCaseDetails: (caseId: string, updates: { title?: string; summary?: string }) => void
  addCaseComment: (
    caseId: string,
    body: string,
    author?: string,
    options?: {
      attachments?: CaseProofAttachment[]
      role?: "technician" | "cleaner" | "admin"
      actorOverride?: DevActorClaims
    }
  ) => Promise<boolean>
  addJobComment: (
    jobId: number,
    body: string,
    author?: string,
    options?: {
      attachments?: CaseProofAttachment[]
      role?: "technician" | "cleaner" | "admin"
      actorOverride?: DevActorClaims
      onError?: (message: string) => void
    }
  ) => Promise<boolean>
  reassignCaseTeam: (caseId: string, team: TeamName) => void
  toggleCaseTask: (caseId: string, taskId: string) => void
  addCaseTask: (caseId: string, title: string, team: TeamName) => void
  recordCaseDecision: (
    caseId: string,
    label: string,
    actor?: string,
    options?: { silent?: boolean }
  ) => void
  simulateNextEvent: (caseId: string) => void
  toggleJobChecklist: (jobId: number, index: number) => void
  refreshBootstrap: () => Promise<void>
  acceptVendorJob: (
    jobId: number,
    actorOverride?: DevActorClaims,
    options?: {
      onError?: (message: string) => void
      workerId?: number | null
      offerGeneration?: number | null
    }
  ) => Promise<boolean>
  startVendorJob: (
    jobId: number,
    actorOverride?: DevActorClaims,
    options?: { offerGeneration?: number | null; startedAt?: string | null }
  ) => Promise<{ ok: boolean; status?: string; error?: string }>
  declineVendorJob: (
    jobId: number,
    reason: string,
    actorOverride?: DevActorClaims,
    options?: { offerGeneration?: number | null }
  ) => Promise<{ ok: boolean; handedTo?: string; error?: string }>
  reportVendorTimeOff: (
    payload: { from: string; to: string; reason?: string; workerId?: number },
    actorOverride?: DevActorClaims
  ) => Promise<{ ok: boolean; handedBackCount?: number; error?: string }>
  decideServerTicket: (
    ticketId: number,
    payload: { option_id?: string; answer?: string; note?: string },
    actorOverride?: DevActorClaims
  ) => Promise<{ ok: boolean; status?: string; error?: string }>
  releaseCaseToAi: (
    caseId: string,
    note?: string,
    actorOverride?: DevActorClaims
  ) => Promise<{ ok: boolean; error?: string }>
  submitVendorEstimate: (
    jobId: number,
    payload: {
      amountEur: number
      scope: string
      actorOverride?: DevActorClaims
    }
  ) => Promise<{ ok: boolean; status?: string; error?: string }>
  requestVendorEntry: (
    jobId: number,
    actorOverride?: DevActorClaims,
    options?: { onError?: (message: string) => void }
  ) => Promise<boolean>
  respondGuestEntryConsent: (
    card: GuestEntryConsent,
    answer: "yes" | "no"
  ) => Promise<{ ok: boolean; card?: GuestEntryConsent; error?: string }>
  completeHandoverTicket: (
    ticketId: number,
    note: string,
    actorOverride?: DevActorClaims,
    options?: { expectedOwnerRef?: string | null }
  ) => Promise<{ ok: boolean; status?: string; error?: string }>
  completeJob: (
    jobId: number,
    note?: string,
    options?: {
      files?: File[]
      photoUrls?: string[]
      actorOverride?: DevActorClaims
      offerGeneration?: number | null
      startedAt?: string | null
      onResult?: (res: {
        ok: boolean
        status?: string
        message?: string
        missingProof?: boolean
      }) => void
    }
  ) => Promise<boolean>
  flagJobBlocker: (jobId: number, blocker: string, actorOverride?: DevActorClaims) => void
  respondOwnerApproval: (
    approvalId: string,
    decision: "approved" | "call_requested" | "declined",
    note?: string,
    options?: {
      stepUpConfirmed?: boolean
      actorOverride?: DevActorClaims
      onError?: (message: string) => void
    }
  ) => Promise<boolean>
  sendOwnerMessage: (ownerName: string, body: string, sender: "owner" | "pm") => void
  triggerRemoteUnlock: (lockId: string) => { ok: boolean; message: string }
  triggerRemoteUnlockAsync: (
    lockId: string,
    context?: { reservationId?: string; caseId?: string; actor?: string }
  ) => Promise<UnlockResponse>
  grantCaseConsent: (
    caseId: string,
    payload: {
      reservationResourceId: string
      kind: "entry" | "move" | "fallback_booking" | "contact"
      termsSummary: string
      attendedOnly?: boolean
    }
  ) => Promise<boolean>
  startCallSession: (payload: {
    reservationId: string
    callKind: CallKind
    initiatedBy: "guest" | "operator"
    cameraEnabled?: boolean
    caseId?: string
    language?: string
  }) => Promise<CreateCallSessionResponse | null>
  acceptCallSession: (sessionId: string, operatorId?: string) => Promise<{ wsUrl: string } | null>
  declineCallSession: (sessionId: string, fallbackToAi?: boolean) => Promise<void>
  handoffCallSession: (
    sessionId: string,
    reason?: "guest_requested" | "operator_takeover",
    operatorId?: string
  ) => Promise<void>
}

const _globalStoreHolder = globalThis as typeof globalThis & {
  __arbioStoreContext?: React.Context<ArbioStoreValue | undefined>
}
const ArbioStoreContext =
  _globalStoreHolder.__arbioStoreContext ??
  (_globalStoreHolder.__arbioStoreContext = React.createContext<ArbioStoreValue | undefined>(
    undefined
  ))

function mergeDeliveryStatus(incoming: ChatMessage, existing?: ChatMessage): ChatMessage {
  const current = existing?.deliveryStatus
  const next = incoming.deliveryStatus
  // A send response can arrive after the live delivery receipt.
  if (
    current &&
    (!next || (next === "queued" && current !== "queued") ||
      (next === "submitted" && ["delivered", "guest_acknowledged", "failed"].includes(current)) ||
      (next === "delivered" && current === "guest_acknowledged"))
  ) {
    return { ...incoming, deliveryStatus: current }
  }
  return incoming
}

function mergeMessageUnique(list: ChatMessage[], incoming: ChatMessage): ChatMessage[] {
  if (list.some((m) => m.id === incoming.id)) {
    return list.map((m) =>
      m.id === incoming.id
        ? { ...m, ...mergeDeliveryStatus(incoming, m), clientKey: m.clientKey ?? incoming.clientKey }
        : m
    )
  }
  // Replace optimistic temp guest message if same body & direction arrived from server
  const tempIdx = list.findIndex(
    (m) =>
      m.id.startsWith("msg-opt-") &&
      m.isIncoming === incoming.isIncoming &&
      m.body.trim() === incoming.body.trim()
  )
  if (tempIdx >= 0) {
    const prev = list[tempIdx]!
    return list.map((m, i) =>
      i === tempIdx ? { ...incoming, clientKey: prev.clientKey ?? prev.id } : m
    )
  }
  return [...list, incoming]
}

function resolveOfferGeneration(job?: FieldJob, explicit?: number | null): number | undefined {
  // Always honor the exact offer_generation captured from the rendered assignment
  // (including 0, or explicit null so a stale rendered view is never silently upgraded).
  if (explicit !== undefined) return explicit ?? undefined
  if (job?.plannerManaged && job.offerGeneration != null) return job.offerGeneration
  return undefined
}

export function ArbioStoreProvider({ children }: { children: React.ReactNode }) {
  const [snapshotAt, setSnapshotAt] = React.useState<string>(snapshot.meta.snapshotAt)
  const [backendConnected, setBackendConnected] = React.useState(false)
  const [bootstrapLoaded, setBootstrapLoaded] = React.useState(false)
  const [bootstrapFailed, setBootstrapFailed] = React.useState(false)
  const [units, setUnits] = React.useState<ArbioUnit[]>(snapshot.units)
  const [smartLocks, setSmartLocks] = React.useState<SmartLockDevice[]>(snapshot.smartLocks)
  const [accessCodes, setAccessCodes] = React.useState<AccessCode[]>(snapshot.accessCodes)
  const [reservations, setReservations] = React.useState<Reservation[]>(snapshot.reservations)
  const [conversations, setConversations] = React.useState<Conversation[]>([])
  const [jobs, setJobs] = React.useState<FieldJob[]>(() => enrichJobs(snapshot.jobs))
  const [knowledge, setKnowledge] = React.useState<KnowledgeEntry[]>(snapshot.knowledge)
  const [people, setPeople] = React.useState<PersonRecord[]>(snapshot.people)
  const [emails, setEmails] = React.useState<OpsEmail[]>(snapshot.emails)
  const [situations, setSituations] = React.useState<SituationRecord[]>(snapshot.situations)
  const [cases, setCases] = React.useState<CaseRecord[]>(INITIAL_CASES)
  const [ownerApprovals, setOwnerApprovals] = React.useState<OwnerApproval[]>(INITIAL_OWNER_APPROVALS)
  const [ownerMessages, setOwnerMessages] = React.useState<OwnerMessage[]>(INITIAL_OWNER_MESSAGES)
  const [guestEntryConsents, setGuestEntryConsents] = React.useState<GuestEntryConsent[]>([])
  const [personas, setPersonas] = React.useState<DevPersona[]>([])
  const [readNotificationIds, setReadNotificationIds] = React.useState<string[]>([])
  const [acknowledgedCleanerAlertIds, setAcknowledgedCleanerAlertIds] = React.useState<string[]>([])
  const [activeCalls, setActiveCalls] = React.useState<CallSession[]>([])
  const [copilotCardsByConv, setCopilotCardsByConv] = React.useState<Record<string, CopilotCard>>(
    {}
  )
  const [claimWarningsByConv, setClaimWarningsByConv] = React.useState<Record<string, string[]>>({})
  const [callTranscriptsBySession, setCallTranscriptsBySession] = React.useState<
    Record<string, CallTranscriptLine[]>
  >({})
  const [callKeyframesBySession, setCallKeyframesBySession] = React.useState<
    Record<string, CallKeyframe[]>
  >({})
  const [agentRunsByReservation, setAgentRunsByReservation] = React.useState<
    Record<string, AgentRunState>
  >({})
  const [planningEventSeq, setPlanningEventSeq] = React.useState(0)
  const [investigationEventSeq, setInvestigationEventSeq] = React.useState(0)
  const [lastInvestigationEvent, setLastInvestigationEvent] = React.useState<{
    event_id?: number
    status?: string
    ticket_id?: number | null
  } | null>(null)

  const backendConnectedRef = React.useRef(false)
  const casesRef = React.useRef(cases)
  const jobsRef = React.useRef(jobs)
  const ownerApprovalsRef = React.useRef(ownerApprovals)
  const guestEntryConsentsRef = React.useRef(guestEntryConsents)
  const conversationsRef = React.useRef(conversations)
  const smartLocksRef = React.useRef(smartLocks)
  const personasRef = React.useRef(personas)
  const sseJobUpdatedAtRef = React.useRef<Record<string, number>>({})
  const sseApprovalUpdatedAtRef = React.useRef<Record<string, number>>({})
  const sseCaseUpdatedAtRef = React.useRef<Record<string, number>>({})
  const sseEntryConsentUpdatedAtRef = React.useRef<Record<string, number>>({})
  const sseConvUpdatedAtRef = React.useRef<Record<string, number>>({})
  const inFlightCompleteJobIdsRef = React.useRef<Set<number>>(new Set())
  const inFlightEntryConsentIdsRef = React.useRef<Set<number>>(new Set())
  const inFlightHandoverTicketIdsRef = React.useRef<Set<number>>(new Set())
  const inFlightStartJobIdsRef = React.useRef<Set<number>>(new Set())
  const inFlightDeclineJobIdsRef = React.useRef<Set<number>>(new Set())
  const inFlightVendorTimeOffRef = React.useRef<boolean>(false)
  const inFlightDecisionTicketIdsRef = React.useRef<Set<number>>(new Set())
  const inFlightReleaseCaseIdsRef = React.useRef<Set<string>>(new Set())

  React.useEffect(() => {
    backendConnectedRef.current = backendConnected
  }, [backendConnected])
  React.useEffect(() => {
    casesRef.current = cases
  }, [cases])
  React.useEffect(() => {
    jobsRef.current = jobs
  }, [jobs])
  React.useEffect(() => {
    ownerApprovalsRef.current = ownerApprovals
  }, [ownerApprovals])
  React.useEffect(() => {
    guestEntryConsentsRef.current = guestEntryConsents
  }, [guestEntryConsents])
  React.useEffect(() => {
    conversationsRef.current = conversations
  }, [conversations])
  React.useEffect(() => {
    smartLocksRef.current = smartLocks
  }, [smartLocks])
  React.useEffect(() => {
    personasRef.current = personas
  }, [personas])

  const patchJobInStore = React.useCallback(
    (jobIdOrTicketId: number, patch: Partial<FieldJob>) => {
      setJobs((prev) => {
        const next = prev.map((j) => {
          if (j.jobId !== jobIdOrTicketId && j.ticketId !== jobIdOrTicketId) return j
          const updated = { ...j, ...patch }
          const key = String(updated.ticketId ?? updated.jobId)
          sseJobUpdatedAtRef.current[key] = Date.now()
          return updated
        })
        jobsRef.current = next
        return next
      })
    },
    []
  )

  const upsertGuestEntryConsent = React.useCallback((incoming: GuestEntryConsent) => {
    if (!incoming || typeof incoming.decisionTicketId !== "number") return
    const key = String(incoming.decisionTicketId)
    sseEntryConsentUpdatedAtRef.current[key] = Date.now()
    setGuestEntryConsents((prev) => {
      const idx = prev.findIndex((c) => c.decisionTicketId === incoming.decisionTicketId)
      let next: GuestEntryConsent[]
      if (idx >= 0) {
        const existing = prev[idx]!
        const existingRev = existing.revision ?? (existing.status === "pending" ? 1 : 2)
        const incomingRev = incoming.revision ?? (incoming.status === "pending" ? 1 : 2)
        if (incomingRev < existingRev) {
          return prev
        }
        if (
          incomingRev === existingRev &&
          existing.updatedAt &&
          incoming.updatedAt &&
          incoming.updatedAt < existing.updatedAt
        ) {
          return prev
        }
        next = prev.map((c, i) => (i === idx ? { ...c, ...incoming } : c))
      } else {
        next = [...prev, incoming]
      }
      guestEntryConsentsRef.current = next
      return next
    })
  }, [])

  const upsertMessageIntoConversations = React.useCallback(
    (msg: ChatMessage, fallbackRsvId?: string) => {
      const targetConvId = msg.conversationId
      const targetRsvId = msg.reservationResourceId ?? fallbackRsvId
      const nowMs = Date.now()
      if (targetConvId) sseConvUpdatedAtRef.current[targetConvId] = nowMs
      if (targetRsvId) sseConvUpdatedAtRef.current[`rsv:${targetRsvId}`] = nowMs
      setConversations((prev) => {
        const matched = prev.some(
          (c) =>
            (targetConvId && c.id === targetConvId) ||
            (targetRsvId && c.reservationResourceId === targetRsvId)
        )
        let next: Conversation[]
        if (!matched && targetRsvId) {
          next = [
            {
              id: targetConvId ?? `conv-${targetRsvId}`,
              reservationResourceId: targetRsvId,
              channel: "direct",
              recipientName: msg.sentBy ?? "Guest",
              hasUnreadMessages: msg.isIncoming,
              unreadMessageCount: msg.isIncoming ? 1 : 0,
              latestActivityAt: msg.sentAt,
              messages: [msg],
            },
            ...prev,
          ]
        } else {
          next = prev.map((c) => {
            const isMatch =
              (targetConvId && c.id === targetConvId) ||
              (targetRsvId && c.reservationResourceId === targetRsvId)
            if (!isMatch) return c
            sseConvUpdatedAtRef.current[c.id] = nowMs
            const messages = mergeMessageUnique(c.messages, msg)
            const addedUnread = msg.isIncoming && messages.length > c.messages.length
            return {
              ...c,
              latestActivityAt: msg.sentAt || c.latestActivityAt,
              hasUnreadMessages: addedUnread || c.hasUnreadMessages,
              unreadMessageCount: (c.unreadMessageCount ?? 0) + Number(addedUnread),
              messages,
            }
          })
        }
        conversationsRef.current = next
        return next
      })
    },
    []
  )

  const upsertCaseRecord = React.useCallback((updated: CaseRecord) => {
    setCases((prev) => {
      const exists = prev.some((c) => c.id === updated.id)
      if (!exists) return [updated, ...prev]
      return prev.map((c) => (c.id === updated.id ? { ...c, ...updated } : c))
    })
  }, [])

  const upsertCallSession = React.useCallback(
    (
      raw: Partial<CallSession> & {
        sessionId?: string
        reservationResourceId?: string
      }
    ) => {
      const sid = raw.sessionId
      if (!sid) return
      const normalizedRsvId = raw.reservationId || raw.reservationResourceId || ""
      setActiveCalls((prev) => {
        if (raw.status === "ended" || raw.status === "declined") {
          return prev.filter((s) => s.sessionId !== sid)
        }
        const exists = prev.some((s) => s.sessionId === sid)
        if (!exists) {
          return [
            {
              sessionId: sid,
              reservationId: normalizedRsvId,
              caseId: raw.caseId ?? null,
              callKind: raw.callKind ?? "human_audio",
              status: raw.status ?? "ringing",
              initiatedBy: raw.initiatedBy ?? "guest",
              operatorId: raw.operatorId ?? null,
              handoffStatus: raw.handoffStatus ?? null,
              handoffTicketId: raw.handoffTicketId ?? null,
              cameraEnabled: raw.cameraEnabled ?? false,
              language: raw.language ?? null,
              startedAt: raw.startedAt ?? new Date().toISOString(),
              summary: raw.summary ?? null,
              copilotCard: raw.copilotCard ?? null,
            },
            ...prev,
          ]
        }
        return prev.map((s) =>
          s.sessionId === sid
            ? { ...s, ...raw, reservationId: normalizedRsvId || s.reservationId }
            : s
        )
      })
    },
    []
  )

  const [sseReconnectNonce, setSseReconnectNonce] = React.useState(0)

  const applyServerBootstrap = React.useCallback(
    (data: Awaited<ReturnType<typeof fetchBootstrap>>, requestedAtMs: number) => {
      if (data.snapshotAt) setSnapshotAt(data.snapshotAt)
      if (Array.isArray(data.units)) setUnits(data.units)
      if (Array.isArray(data.smartLocks)) {
        smartLocksRef.current = data.smartLocks
        setSmartLocks(data.smartLocks)
      }
      if (Array.isArray(data.accessCodes)) setAccessCodes(data.accessCodes)
      if (Array.isArray(data.reservations)) {
        setReservations(data.reservations)
      }
      if (Array.isArray(data.conversations)) {
        const currentByKey = new Map<string, Conversation>()
        for (const existing of conversationsRef.current) {
          currentByKey.set(existing.id, existing)
          if (existing.reservationResourceId) {
            currentByKey.set(`rsv:${existing.reservationResourceId}`, existing)
          }
        }
        const mergedConvs = data.conversations.map((serverConv) => {
          const existing =
            currentByKey.get(serverConv.id) ??
            (serverConv.reservationResourceId
              ? currentByKey.get(`rsv:${serverConv.reservationResourceId}`)
              : undefined)
          const sseAt = Math.max(
            sseConvUpdatedAtRef.current[serverConv.id] ?? 0,
            serverConv.reservationResourceId
              ? (sseConvUpdatedAtRef.current[`rsv:${serverConv.reservationResourceId}`] ?? 0)
              : 0
          )
          if (!existing || sseAt <= requestedAtMs) {
            return serverConv
          }
          // Preserve any fresher SSE/optimistic messages that arrived while bootstrap was in flight
          const currentMessages = new Map(existing.messages.map((msg) => [msg.id, msg]))
          let messages = serverConv.messages.map((msg) => mergeDeliveryStatus(msg, currentMessages.get(msg.id)))
          for (const localMsg of existing.messages) {
            if (!messages.some((m) => m.id === localMsg.id)) {
              messages = mergeMessageUnique(messages, localMsg)
            }
          }
          return {
            ...serverConv,
            messages,
            hasUnreadMessages: existing.hasUnreadMessages,
            unreadMessageCount: existing.unreadMessageCount,
            latestActivityAt:
              existing.latestActivityAt > serverConv.latestActivityAt
                ? existing.latestActivityAt
                : serverConv.latestActivityAt,
          }
        })
        conversationsRef.current = mergedConvs
        setConversations(mergedConvs)
      }
      if (Array.isArray(data.jobs)) {
        const hydratedJobs = enrichJobs(data.jobs)
        const currentByKey = new Map<string, FieldJob>()
        for (const existing of jobsRef.current) {
          currentByKey.set(String(existing.ticketId ?? existing.jobId), existing)
        }
        const mergedJobs = hydratedJobs.map((serverJob) => {
          const key = String(serverJob.ticketId ?? serverJob.jobId)
          const sseAt = sseJobUpdatedAtRef.current[key] ?? 0
          const fresher = sseAt > requestedAtMs ? currentByKey.get(key) : undefined
          return fresher ?? serverJob
        })
        const seenKeys = new Set(mergedJobs.map((j) => String(j.ticketId ?? j.jobId)))
        for (const [key, existing] of currentByKey.entries()) {
          if (!seenKeys.has(key) && (sseJobUpdatedAtRef.current[key] ?? 0) > requestedAtMs) {
            mergedJobs.unshift(existing)
          }
        }
        jobsRef.current = mergedJobs
        setJobs(mergedJobs)
      }
      if (Array.isArray(data.knowledge)) setKnowledge(data.knowledge)
      if (Array.isArray(data.people)) setPeople(data.people)
      if (Array.isArray(data.emails)) setEmails(data.emails)
      if (Array.isArray(data.situations)) setSituations(data.situations)
      if (Array.isArray(data.cases)) {
        const currentById = new Map(casesRef.current.map((c) => [c.id, c]))
        const mergedCases = data.cases.map((serverCase) => {
          const sseAt = sseCaseUpdatedAtRef.current[serverCase.id] ?? 0
          const fresher = sseAt > requestedAtMs ? currentById.get(serverCase.id) : undefined
          return fresher ?? serverCase
        })
        const seenCaseIds = new Set(mergedCases.map((c) => c.id))
        for (const [id, existing] of currentById.entries()) {
          if (!seenCaseIds.has(id) && (sseCaseUpdatedAtRef.current[id] ?? 0) > requestedAtMs) {
            mergedCases.unshift(existing)
          }
        }
        casesRef.current = mergedCases
        setCases(mergedCases)
      }
      if (Array.isArray(data.ownerApprovals)) {
        const currentById = new Map(ownerApprovalsRef.current.map((a) => [a.id, a]))
        const mergedApprovals = data.ownerApprovals.map((serverApproval) => {
          const sseAt = sseApprovalUpdatedAtRef.current[serverApproval.id] ?? 0
          const fresher = sseAt > requestedAtMs ? currentById.get(serverApproval.id) : undefined
          return fresher ?? serverApproval
        })
        const seenApprovalIds = new Set(mergedApprovals.map((a) => a.id))
        for (const [id, existing] of currentById.entries()) {
          if (!seenApprovalIds.has(id) && (sseApprovalUpdatedAtRef.current[id] ?? 0) > requestedAtMs) {
            mergedApprovals.unshift(existing)
          }
        }
        ownerApprovalsRef.current = mergedApprovals
        setOwnerApprovals(mergedApprovals)
      }
      if (Array.isArray(data.ownerMessages)) {
        setOwnerMessages(data.ownerMessages)
      }
      if (Array.isArray(data.guestEntryConsents)) {
        const currentById = new Map(
          guestEntryConsentsRef.current.map((c) => [c.decisionTicketId, c])
        )
        const mergedConsents = data.guestEntryConsents.map((serverCard) => {
          const key = String(serverCard.decisionTicketId)
          const existing = currentById.get(serverCard.decisionTicketId)
          const sseAt = sseEntryConsentUpdatedAtRef.current[key] ?? 0
          if (!existing) return serverCard
          const existingRev = existing.revision ?? (existing.status === "pending" ? 1 : 2)
          const serverRev = serverCard.revision ?? (serverCard.status === "pending" ? 1 : 2)
          if (sseAt > requestedAtMs && existingRev >= serverRev) {
            return existing
          }
          if (existingRev > serverRev) {
            return existing
          }
          return serverCard
        })
        const seenIds = new Set(mergedConsents.map((c) => c.decisionTicketId))
        for (const [id, existing] of currentById.entries()) {
          if (!seenIds.has(id) && (sseEntryConsentUpdatedAtRef.current[String(id)] ?? 0) > requestedAtMs) {
            mergedConsents.push(existing)
          }
        }
        guestEntryConsentsRef.current = mergedConsents
        setGuestEntryConsents(mergedConsents)
      }
      if (Array.isArray(data.activeCalls)) setActiveCalls(data.activeCalls)
    },
    []
  )

  const refreshBootstrap = React.useCallback(async () => {
    const requestedAtMs = Date.now()
    try {
      const [data, fetchedPersonas] = await Promise.all([
        fetchBootstrap(),
        fetchSimPersonas().catch(() => personasRef.current),
      ])
      applyServerBootstrap(data, requestedAtMs)
      if (fetchedPersonas.length > 0) {
        personasRef.current = fetchedPersonas
        setPersonas(fetchedPersonas)
      }
      backendConnectedRef.current = true
      setBackendConnected(true)
      setBootstrapLoaded(true)
      setBootstrapFailed(false)
    } catch {
      // Leave current state intact on transient refresh failure
    }
  }, [applyServerBootstrap])

  // 1. Hydrate from live FastAPI backend (/api/v1/bootstrap + /api/v1/sim/personas) with auto-retry
  React.useEffect(() => {
    let cancelled = false
    let activeController: AbortController | null = null
    let retryTimer: number | null = null

    const attemptBootstrap = () => {
      if (cancelled) return
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer)
        retryTimer = null
      }
      activeController?.abort()
      const controller = new AbortController()
      activeController = controller
      const requestedAtMs = Date.now()

      Promise.all([
        fetchBootstrap(controller.signal),
        fetchSimPersonas(controller.signal).catch(() => [] as DevPersona[]),
      ])
        .then(([data, fetchedPersonas]) => {
          if (cancelled || controller.signal.aborted) return
          applyServerBootstrap(data, requestedAtMs)
          if (fetchedPersonas.length > 0) {
            personasRef.current = fetchedPersonas
            setPersonas(fetchedPersonas)
          }
          const wasOffline = !backendConnectedRef.current
          backendConnectedRef.current = true
          setBackendConnected(true)
          setBootstrapLoaded(true)
          setBootstrapFailed(false)
          if (wasOffline) setSseReconnectNonce((n) => n + 1)
        })
        .catch(() => {
          if (cancelled || controller.signal.aborted) return
          backendConnectedRef.current = false
          setBackendConnected(false)
          setBootstrapFailed(true)
          retryTimer = window.setTimeout(attemptBootstrap, 4000)
        })
    }

    attemptBootstrap()

    const handleReconnectHint = () => {
      if (!backendConnectedRef.current) attemptBootstrap()
    }
    window.addEventListener("online", handleReconnectHint)
    window.addEventListener("focus", handleReconnectHint)

    return () => {
      cancelled = true
      activeController?.abort()
      if (retryTimer !== null) window.clearTimeout(retryTimer)
      window.removeEventListener("online", handleReconnectHint)
      window.removeEventListener("focus", handleReconnectHint)
    }
  }, [applyServerBootstrap])

  // 2. Live SSE EventSource bus (/api/v1/stream)
  React.useEffect(() => {
    if (typeof EventSource === "undefined") return
    let es: EventSource | null = null
    try {
      es = openEventStream()
    } catch {
      return
    }

    es.addEventListener("connected", () => {
      backendConnectedRef.current = true
      setBackendConnected(true)
    })

    const applyMessageEvent = (ev: Event) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent<string>).data) as
          | ChatMessage
          | { message?: ChatMessage; reservationResourceId?: string }
        const msg =
          "body" in parsed && "id" in parsed
            ? parsed
            : parsed.message
              ? { ...parsed.message, reservationResourceId: parsed.message.reservationResourceId ?? parsed.reservationResourceId }
              : null
        if (msg) upsertMessageIntoConversations(msg)
      } catch {
        // Ignore malformed SSE payload
      }
    }
    es.addEventListener("message.created", applyMessageEvent)
    es.addEventListener("message.updated", applyMessageEvent)

    es.addEventListener("conversation.updated", (ev) => {
      try {
        const conv = JSON.parse((ev as MessageEvent<string>).data) as Partial<Conversation> & {
          id?: string
          reservationResourceId?: string
        }
        const nowMs = Date.now()
        if (conv.id) sseConvUpdatedAtRef.current[conv.id] = nowMs
        if (conv.reservationResourceId) {
          sseConvUpdatedAtRef.current[`rsv:${conv.reservationResourceId}`] = nowMs
        }
        setConversations((prev) => {
          const next = prev.map((c) => {
            const isMatch =
              (conv.id && c.id === conv.id) ||
              (conv.reservationResourceId &&
                c.reservationResourceId === conv.reservationResourceId)
            if (!isMatch) return c
            sseConvUpdatedAtRef.current[c.id] = nowMs
            const currentMessages = new Map(c.messages.map((message) => [message.id, message]))
            return {
              ...c,
              ...conv,
              messages:
                Array.isArray(conv.messages) && conv.messages.length >= c.messages.length
                  ? conv.messages.map((message) => mergeDeliveryStatus(message, currentMessages.get(message.id)))
                  : c.messages,
            }
          })
          conversationsRef.current = next
          return next
        })
      } catch {
        // Ignore
      }
    })

    es.addEventListener("guest.entry_consent.updated", (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent<string>).data) as
          | GuestEntryConsent
          | { card?: GuestEntryConsent }
        const card =
          parsed && typeof parsed === "object" && "decisionTicketId" in parsed
            ? (parsed as GuestEntryConsent)
            : parsed && typeof parsed === "object" && "card" in parsed && parsed.card
              ? parsed.card
              : null
        if (card && typeof card.decisionTicketId === "number") {
          upsertGuestEntryConsent(card)
        }
      } catch {
        // Ignore malformed SSE payload
      }
    })

    es.addEventListener("case.updated", (ev) => {
      try {
        const updated = JSON.parse((ev as MessageEvent<string>).data) as CaseRecord
        if (updated?.id) {
          sseCaseUpdatedAtRef.current[updated.id] = Date.now()
          upsertCaseRecord(updated)
        }
      } catch {
        // Ignore
      }
    })

    es.addEventListener("job.updated", (ev) => {
      try {
        const updated = JSON.parse((ev as MessageEvent<string>).data) as FieldJob
        if (!updated || (typeof updated.jobId !== "number" && typeof updated.ticketId !== "number")) {
          return
        }
        const enriched = enrichJobs([updated])[0]!
        const key = String(enriched.ticketId ?? enriched.jobId)
        sseJobUpdatedAtRef.current[key] = Date.now()
        setJobs((prev) => {
          const idx = prev.findIndex((j) =>
            enriched.ticketId != null && j.ticketId != null
              ? j.ticketId === enriched.ticketId
              : j.jobId === enriched.jobId
          )
          const next =
            idx >= 0
              ? prev.map((j, i) =>
                  i === idx
                    ? {
                        ...j,
                        ...enriched,
                        proofLogs:
                          Array.isArray(enriched.proofLogs) && enriched.proofLogs.length > 0
                            ? enriched.proofLogs
                            : j.proofLogs,
                      }
                    : j
                )
              : [enriched, ...prev]
          jobsRef.current = next
          return next
        })
      } catch {
        // Ignore
      }
    })

    es.addEventListener("approval.updated", (ev) => {
      try {
        const updated = JSON.parse((ev as MessageEvent<string>).data) as OwnerApproval
        if (!updated?.id) return
        sseApprovalUpdatedAtRef.current[updated.id] = Date.now()
        setOwnerApprovals((prev) => {
          const idx = prev.findIndex((a) => a.id === updated.id)
          const next =
            idx >= 0
              ? prev.map((a, i) => (i === idx ? { ...a, ...updated } : a))
              : [updated, ...prev]
          ownerApprovalsRef.current = next
          return next
        })
      } catch {
        // Ignore
      }
    })

    es.addEventListener("copilot.updated", (ev) => {
      try {
        const card = JSON.parse((ev as MessageEvent<string>).data) as CopilotCard
        if (card?.conversationId) {
          setCopilotCardsByConv((prev) => ({ ...prev, [card.conversationId]: card }))
        }
      } catch {
        // Ignore
      }
    })

    es.addEventListener("claim.warning", (ev) => {
      try {
        const warn = JSON.parse((ev as MessageEvent<string>).data) as {
          conversationId?: string
          warnings?: string[]
          refusedReasons?: string[]
          blocked?: boolean
        }
        const messages = [...(warn.refusedReasons ?? []), ...(warn.warnings ?? [])]
        if (warn.conversationId && messages.length > 0) {
          setClaimWarningsByConv((prev) => ({
            ...prev,
            [warn.conversationId!]: messages,
          }))
        }
        if (messages.length > 0) {
          toast.add({
            title: warn.blocked ? "Claim Check blocked message" : "Claim Check warning",
            description: messages[0],
            type: warn.blocked ? "error" : "warning",
          })
        }
      } catch {
        // Ignore
      }
    })

    es.addEventListener("lock.updated", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as {
          lock?: SmartLockDevice
        }
        if (payload.lock?.resourceId) {
          setSmartLocks((prev) =>
            prev.map((l) => (l.resourceId === payload.lock!.resourceId ? payload.lock! : l))
          )
        }
      } catch {
        // Ignore
      }
    })

    es.addEventListener("call.incoming", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as
          | CallSession
          | { session?: CallSession; sessionId?: string; reservationId?: string; callKind?: CallKind; status?: CallSession["status"]; copilotCard?: CopilotCard; summary?: string }
        const sessionObj: Partial<CallSession> =
          "session" in payload && payload.session
            ? { ...payload.session, copilotCard: payload.copilotCard ?? payload.session.copilotCard, summary: payload.summary ?? payload.session.summary }
            : (payload as Partial<CallSession>)
        upsertCallSession(sessionObj)
      } catch {
        // Ignore
      }
    })

    es.addEventListener("call.status", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as
          | CallSession
          | { session?: CallSession; sessionId?: string; status?: CallSession["status"]; operatorId?: string }
        const sessionObj: Partial<CallSession> =
          "session" in payload && payload.session
            ? payload.session
            : (payload as Partial<CallSession>)
        upsertCallSession(sessionObj)
      } catch {
        // Ignore
      }
    })

    es.addEventListener("call.transcript", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as {
          sessionId?: string
          speaker?: string
          text?: string
          translatedText?: string | null
          isFinal?: boolean
          at?: string
        }
        if (!payload.sessionId || !payload.text) return
        const sid = payload.sessionId
        setCallTranscriptsBySession((prev) => {
          const existing = prev[sid] ?? []
          return {
            ...prev,
            [sid]: [
              ...existing.slice(-40),
              {
                id: `ct-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                sessionId: sid,
                speaker: payload.speaker ?? "guest",
                text: payload.text!,
                translatedText: payload.translatedText ?? null,
                isFinal: payload.isFinal ?? true,
                at: payload.at ?? new Date().toISOString(),
              },
            ],
          }
        })
      } catch {
        // Ignore
      }
    })

    es.addEventListener("call.keyframe", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as {
          sessionId?: string
          url?: string
          dataBase64?: string
          scores?: Record<string, unknown>
          at?: string
        }
        if (!payload.sessionId) return
        const sid = payload.sessionId
        setCallKeyframesBySession((prev) => ({
          ...prev,
          [sid]: [
            ...(prev[sid] ?? []).slice(-12),
            {
              id: `kf-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
              sessionId: sid,
              url: payload.url,
              dataBase64: payload.dataBase64,
              scores: payload.scores,
              at: payload.at ?? new Date().toISOString(),
            },
          ],
        }))
      } catch {
        // Ignore
      }
    })

    es.addEventListener("agent.activity", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as {
          reservationId?: string
          stepId?: string
          phase?: AgentActivityStep["phase"]
          label?: string
          status?: AgentActivityStep["status"]
          detail?: string
          durationMs?: number
        }
        const rsvId = payload.reservationId
        if (!rsvId || !payload.stepId) return

        setAgentRunsByReservation((prev) => {
          const cur: AgentRunState = prev[rsvId] ?? {
            active: false,
            steps: [],
            streamingText: "",
            completedStepsByMessageId: {},
          }
          if (payload.phase === "complete") {
            const finalized = cur.steps.map((s) =>
              s.status === "running" ? { ...s, status: "done" as const } : s
            )
            const completedMap =
              cur.streamingMessageId && finalized.length > 0
                ? { ...cur.completedStepsByMessageId, [cur.streamingMessageId]: finalized }
                : cur.completedStepsByMessageId
            return {
              ...prev,
              [rsvId]: {
                active: false,
                steps: [],
                streamingText: "",
                streamingMessageId: undefined,
                completedStepsByMessageId: completedMap,
              },
            }
          }

          const step: AgentActivityStep = {
            stepId: payload.stepId!,
            phase: payload.phase ?? "reasoning",
            label: payload.label ?? "Working…",
            status: payload.status ?? "running",
            detail: payload.detail,
            durationMs: payload.durationMs,
          }
          const idx = cur.steps.findIndex((s) => s.stepId === step.stepId)
          const nextSteps =
            idx >= 0
              ? cur.steps.map((s, i) => (i === idx ? { ...s, ...step } : s))
              : [...cur.steps, step]
          return {
            ...prev,
            [rsvId]: {
              ...cur,
              active: true,
              steps: nextSteps,
            },
          }
        })
      } catch {
        // Ignore
      }
    })

    es.addEventListener("agent.stream", (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent<string>).data) as {
          reservationId?: string
          messageId?: string
          text?: string
          delta?: string
          done?: boolean
        }
        const rsvId = payload.reservationId
        if (!rsvId) return
        setAgentRunsByReservation((prev) => {
          const cur: AgentRunState = prev[rsvId] ?? {
            active: true,
            steps: [],
            streamingText: "",
            completedStepsByMessageId: {},
          }
          const nextText =
            typeof payload.text === "string"
              ? payload.text
              : `${cur.streamingText}${payload.delta ?? ""}`
          const nextSteps = cur.steps.map((s) =>
            s.status === "running" ? { ...s, status: "done" as const } : s
          )
          return {
            ...prev,
            [rsvId]: {
              ...cur,
              active: true,
              steps: nextSteps,
              streamingText: nextText,
              streamingMessageId: payload.messageId ?? cur.streamingMessageId,
            },
          }
        })
      } catch {
        // Ignore
      }
    })

    es.addEventListener("planning.updated", () => {
      setPlanningEventSeq((n) => n + 1)
      void refreshBootstrap()
    })

    es.addEventListener("investigation.updated", (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent<string>).data) as {
          event_id?: number
          status?: string
          ticket_id?: number | null
        }
        if (parsed && typeof parsed === "object") {
          setLastInvestigationEvent({
            ...(typeof parsed.event_id === "number" ? { event_id: parsed.event_id } : {}),
            ...(typeof parsed.status === "string" ? { status: parsed.status } : {}),
            ...(parsed.ticket_id === null || typeof parsed.ticket_id === "number"
              ? { ticket_id: parsed.ticket_id }
              : {}),
          })
        }
      } catch {
        // Ignore malformed SSE payload
      }
      setInvestigationEventSeq((n) => n + 1)
    })

    return () => {
      es?.close()
    }
  }, [
    refreshBootstrap,
    sseReconnectNonce,
    upsertCaseRecord,
    upsertCallSession,
    upsertGuestEntryConsent,
    upsertMessageIntoConversations,
  ])

  const sendGuestMessage = React.useCallback(
    async (reservationId: string, body: string, files?: File[]): Promise<GuestMessageResponse | null> => {
      const trimmed = body.trim()
      if (!trimmed && (!files || files.length === 0)) return null
      const outgoingBody =
        trimmed || (files && files.length === 1 ? "Sent a photo" : `Sent ${files?.length ?? 0} photos`)
      const nowIso = new Date().toISOString()

      // Live backend path
      if (backendConnectedRef.current) {
        // Optimistic guest bubble immediately so UI feels snappy
        const optimisticId = `msg-opt-${Date.now()}`
        upsertMessageIntoConversations(
          {
            id: optimisticId,
            reservationResourceId: reservationId,
            body: outgoingBody,
            isIncoming: true,
            sentBy: null,
            sentAt: nowIso,
            deliveryStatus: "queued",
          },
          reservationId
        )

        // Start immediate typing / live harness trace before HTTP response returns
        setAgentRunsByReservation((prev) => ({
          ...prev,
          [reservationId]: {
            active: true,
            steps: [
              {
                stepId: "intake_score",
                phase: "intake",
                label: "Reviewing stay details & intent",
                status: "running",
              },
            ],
            streamingText: "",
            streamingMessageId: undefined,
            completedStepsByMessageId: prev[reservationId]?.completedStepsByMessageId ?? {},
          },
        }))

        try {
          const res = await postGuestMessage(reservationId, outgoingBody, files)
          if (res.guestMessage) {
            upsertMessageIntoConversations(
              { ...res.guestMessage, reservationResourceId: res.guestMessage.reservationResourceId ?? reservationId },
              reservationId
            )
          }
          if (res.aiReply) {
            upsertMessageIntoConversations(
              { ...res.aiReply, reservationResourceId: res.aiReply.reservationResourceId ?? reservationId },
              reservationId
            )
          }
          // Guarantee live trace clears cleanly and attaches completed steps to the reply
          setAgentRunsByReservation((prev) => {
            const cur = prev[reservationId]
            if (!cur) return prev
            const finalized = cur.steps.map((s) =>
              s.status === "running" ? { ...s, status: "done" as const } : s
            )
            const msgId = res.aiReply?.id ?? cur.streamingMessageId
            const completedMap =
              msgId && finalized.length > 0
                ? { ...cur.completedStepsByMessageId, [msgId]: finalized }
                : cur.completedStepsByMessageId
            return {
              ...prev,
              [reservationId]: {
                active: false,
                steps: [],
                streamingText: "",
                streamingMessageId: undefined,
                completedStepsByMessageId: completedMap,
              },
            }
          })
          if (res.case) upsertCaseRecord(res.case)
          if (res.copilotCard?.conversationId) {
            setCopilotCardsByConv((prev) => ({
              ...prev,
              [res.copilotCard!.conversationId]: res.copilotCard!,
            }))
          }
          toast.add({
            title: res.escalatedToHuman
              ? "Escalated to Arbio Operations"
              : res.aiReply
                ? "Replied by Arbio AI Concierge"
                : "Message delivered",
            description: res.escalatedToHuman
              ? "Synced live to the Support Inbox with Copilot guidance."
              : "Processed via live Arbio backend.",
            type: res.escalatedToHuman ? "warning" : "success",
          })
          return res
        } catch (err) {
          setConversations((previous) =>
            previous.map((conversation) =>
              conversation.reservationResourceId !== reservationId
                ? conversation
                : {
                    ...conversation,
                    messages: conversation.messages.map((message) =>
                      message.id === optimisticId
                        ? { ...message, deliveryStatus: "delivery_unknown" }
                        : message
                    ),
                  }
            )
          )
          setAgentRunsByReservation((prev) => {
            const cur = prev[reservationId]
            if (!cur) return prev
            return {
              ...prev,
              [reservationId]: {
                ...cur,
                active: false,
                steps: [],
                streamingText: "",
                streamingMessageId: undefined,
              },
            }
          })
          toast.add({
            title: "Could not reach backend",
            description: err instanceof Error ? err.message : "Delivery could not be confirmed.",
            type: "error",
          })
          return null
        }
      }

      // Offline fallback (original static demo behavior)
      const rsv = reservations.find((r) => r.resourceId === reservationId)
      const unit = units.find((u) => u.resourceId === rsv?.unitResourceId)
      const lower = outgoingBody.toLowerCase()

      let aiReply: string
      let needsEscalation = false

      if (lower.includes("code") || lower.includes("door") || lower.includes("unlock") || lower.includes("key")) {
        const code = accessCodes.find(
          (c) => c.reservationResourceId === reservationId && c.status !== "expired"
        )
        const unitLock = smartLocks.find((l) => unit?.lockIds.includes(l.resourceId) && l.provider === "vendor_b")
        if (unitLock && unitLock.batteryLevel !== null && unitLock.batteryLevel <= 15) {
          aiReply = `Your personal access code is ${code?.code ?? "available in your check-in guide"}. I also see the apartment keypad battery is low (${unitLock.batteryLevel}%), so I have alerted our local Berlin team right away and unlocked backup key instructions for you.`
          needsEscalation = true
        } else {
          aiReply = `Your personal access code for ${unit?.name ?? "your apartment"} is ${code?.code ?? "active now"}. Enter the code followed by # on the keypad. If you are standing at the door right now, tap "Unlock remotely" on your stay card and I will trigger it immediately.`
        }
      } else if (lower.includes("wifi") || lower.includes("wi-fi") || lower.includes("internet")) {
        aiReply = `I ran a live check on ${unit?.name ?? "your apartment"}'s connection. If the FRITZ!Box internet light stays off after a 30-second power cycle, I have opened a high-priority ticket for our team and can share neighbouring backup Wi-Fi or a nearby fiber café right away.`
        needsEscalation = true
      } else if (lower.includes("late") || lower.includes("checkout") || lower.includes("check-out")) {
        const todayCleaning = jobs.find(
          (j) =>
            j.unitResourceId === unit?.resourceId &&
            j.department === "housekeeping" &&
            j.scheduledDate === rsv?.departureDate
        )
        aiReply = todayCleaning
          ? `I checked the cleaning schedule for ${unit?.name}: departure cleaning is booked at ${todayCleaning.scheduledTime ?? "11:00"} (${todayCleaning.assignees.join(", ") || "Cleaning Partner"}). I have requested a slot check with the cleaning team so we never double-book you and will confirm within 15 minutes.`
          : `Good news — I checked the turnaround schedule for ${unit?.name} and there is room to extend your check-out by 1 hour. I have synced the cleaning plan so nobody arrives early.`
      } else if (lower.includes("heat") || lower.includes("cold") || lower.includes("boiler") || lower.includes("water")) {
        aiReply = `I am very sorry the apartment is cold. I have updated your urgent heating case with your latest message and paged our on-duty Property Management lead in ${unit?.city ?? "Berlin"} to confirm a technician slot or warm backup apartment.`
        needsEscalation = true
      } else if (lower.includes("extend") || lower.includes("extra") || lower.includes("week") || lower.includes("longer")) {
        aiReply = `I have logged your extension request for ${unit?.name}${rsv?.invoiceTo ? ` (billed to ${rsv.invoiceTo})` : ""} and checked live calendar availability. Our Central Ops team is holding the nights and will send your confirmation today.`
        needsEscalation = true
      } else {
        aiReply = `Thanks for reaching out about ${unit?.name ?? "your stay"}. I have checked your reservation details and attached this note to your live support thread — our ${unit?.city ?? ""} team will follow up right away.`
      }

      const guestMsg: ChatMessage = {
        id: `msg-g-${Date.now()}`,
        reservationResourceId: reservationId,
        body: outgoingBody,
        isIncoming: true,
        sentBy: null,
        sentAt: nowIso,
      }
      const replyMsg: ChatMessage = {
        id: `msg-ai-${Date.now() + 1}`,
        reservationResourceId: reservationId,
        body: aiReply,
        isIncoming: false,
        sentBy: "Arbio AI Concierge",
        sentAt: nowIso,
      }
      upsertMessageIntoConversations(guestMsg, reservationId)
      upsertMessageIntoConversations(replyMsg, reservationId)

      toast.add({
        title: needsEscalation ? "AI replied & notified Operations" : "Handled by Arbio AI Concierge",
        description: "Running in offline snapshot mode.",
        type: "success",
      })
      return { guestMessage: guestMsg, aiReply: replyMsg, case: null, escalatedToHuman: needsEscalation }
    },
    [accessCodes, jobs, reservations, smartLocks, units, upsertCaseRecord, upsertMessageIntoConversations]
  )

  const sendGuestVoiceNote = React.useCallback(
    async (
      reservationId: string,
      audioBlob: Blob,
      options?: { filename?: string; wantAudioReply?: boolean; transcriptHint?: string }
    ): Promise<VoiceNoteResponse | null> => {
      // Show live typing indicator immediately while backend transcribes & replies
      setAgentRunsByReservation((prev) => ({
        ...prev,
        [reservationId]: {
          active: true,
          steps: [],
          streamingText: "",
          streamingMessageId: undefined,
          completedStepsByMessageId: prev[reservationId]?.completedStepsByMessageId ?? {},
        },
      }))

      try {
        const res = await postVoiceNote(reservationId, audioBlob, options)
        if (!backendConnectedRef.current) {
          backendConnectedRef.current = true
          setBackendConnected(true)
          setSseReconnectNonce((n) => n + 1)
        }
        if (res.guestMessage) {
          upsertMessageIntoConversations(
            { ...res.guestMessage, reservationResourceId: res.guestMessage.reservationResourceId ?? reservationId },
            reservationId
          )
        }
        if (res.aiReply) {
          const replyWithAudio: ChatMessage =
            res.aiAudioUrl &&
            !(res.aiReply.attachments ?? []).some((a) => a.url === res.aiAudioUrl)
              ? {
                  ...res.aiReply,
                  reservationResourceId: res.aiReply.reservationResourceId ?? reservationId,
                  attachments: [
                    ...(res.aiReply.attachments ?? []),
                    {
                      kind: "audio",
                      mimeType: "audio/wav",
                      url: res.aiAudioUrl,
                      filename: "arbio-reply.wav",
                    },
                  ],
                }
              : {
                  ...res.aiReply,
                  reservationResourceId: res.aiReply.reservationResourceId ?? reservationId,
                }
          upsertMessageIntoConversations(replyWithAudio, reservationId)
        }
        if (res.case) upsertCaseRecord(res.case)
        toast.add({
          title: "Voice note transcribed",
          description: res.aiAudioUrl
            ? "Arbio replied with voice audio."
            : "Synced to your support thread.",
          type: "success",
        })
        return res
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Unable to send voice note."
        const isNetworkError =
          /failed to fetch|networkerror|load failed|econnrefused|502|504/i.test(msg)
        if (isNetworkError) {
          backendConnectedRef.current = false
          setBackendConnected(false)
          toast.add({
            title: "Backend offline",
            description: "Start FastAPI on port 4000 to transcribe & synthesize voice notes.",
            type: "warning",
          })
        } else {
          toast.add({
            title: "Voice note failed",
            description: msg,
            type: "error",
          })
        }
        return null
      } finally {
        setAgentRunsByReservation((prev) => {
          const cur = prev[reservationId]
          if (!cur) return prev
          return {
            ...prev,
            [reservationId]: {
              ...cur,
              active: false,
              steps: [],
              streamingText: "",
              streamingMessageId: undefined,
            },
          }
        })
      }
    },
    [upsertCaseRecord, upsertMessageIntoConversations]
  )

  const sendAgentMessage = React.useCallback(
    async (
      conversationId: string,
      body: string,
      senderName = "Lena Hartmann"
    ): Promise<AgentReplyResult> => {
      const trimmed = body.trim()
      if (!trimmed) {
        return { ok: false, blocked: false, warnings: [], refusedReasons: [] }
      }

      if (backendConnectedRef.current) {
        try {
          const result = await postAgentReply(conversationId, trimmed, senderName)
          if (result.blocked) {
            setClaimWarningsByConv((prev) => ({
              ...prev,
              [conversationId]: result.refusedReasons,
            }))
            toast.add({
              title: "Reply blocked by Arbio Guardrail (HR3)",
              description: result.refusedReasons[0] ?? "Cannot leak raw vault codes or private data.",
              type: "error",
            })
            return result
          }
          if (result.message) {
            upsertMessageIntoConversations({
              ...result.message,
              conversationId: result.message.conversationId ?? conversationId,
            })
          }
          if (result.warnings.length > 0) {
            setClaimWarningsByConv((prev) => ({
              ...prev,
              [conversationId]: result.warnings,
            }))
            toast.add({
              title: "Sent with Claim Check warning",
              description: result.warnings[0],
              type: "warning",
            })
          } else {
            setClaimWarningsByConv((prev) => {
              const next = { ...prev }
              delete next[conversationId]
              return next
            })
            toast.add({
              title: "Reply submitted",
              description: `Submitted as ${senderName}.`,
              type: "success",
            })
          }
          return result
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Failed to send reply"
          toast.add({ title: "Reply error", description: msg, type: "error" })
          return { ok: false, blocked: false, warnings: [], refusedReasons: [], error: msg }
        }
      }

      // Offline fallback
      const nowIso = new Date().toISOString()
      const offlineMsg: ChatMessage = {
        id: `msg-ag-${Date.now()}`,
        conversationId,
        body: trimmed,
        isIncoming: false,
        sentBy: senderName,
        sentAt: nowIso,
      }
      upsertMessageIntoConversations(offlineMsg)
      toast.add({
        title: "Reply saved locally",
        description: `Saved as ${senderName} while offline.`,
        type: "success",
      })
      return { ok: true, blocked: false, message: offlineMsg, warnings: [], refusedReasons: [] }
    },
    [upsertMessageIntoConversations]
  )

  const generateCopilotDraft = React.useCallback(async (conversationId: string): Promise<CopilotCard | null> => {
    if (!backendConnectedRef.current) return null
    try {
      const card = await postCopilotDraft(conversationId)
      setCopilotCardsByConv((prev) => ({ ...prev, [conversationId]: card }))
      return card
    } catch {
      return null
    }
  }, [])

  const markConversationRead = React.useCallback((conversationId: string) => {
    sseConvUpdatedAtRef.current[conversationId] = Date.now()
    setConversations((prev) => {
      const updated = prev.map((c) =>
        c.id === conversationId ? { ...c, hasUnreadMessages: false, unreadMessageCount: 0 } : c
      )
      conversationsRef.current = updated
      return updated
    })
    if (backendConnectedRef.current) {
      void postMarkConversationRead(conversationId).catch(() => {})
    }
  }, [])

  const markNotificationRead = React.useCallback((id: string) => {
    setReadNotificationIds((prev) => (prev.includes(id) ? prev : [...prev, id]))
  }, [])

  const markAllNotificationsRead = React.useCallback((ids: string[]) => {
    setReadNotificationIds((prev) => Array.from(new Set([...prev, ...ids])))
  }, [])

  const toggleCleanerAlertAcknowledged = React.useCallback((id: string) => {
    setAcknowledgedCleanerAlertIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    )
  }, [])

  const updateSmartLockBattery = React.useCallback(
    (lockId: string, batteryLevel: number, status?: SmartLockDevice["status"]) => {
      if (backendConnectedRef.current) {
        return
      }
      const nextLocks = smartLocksRef.current.map((l) =>
        l.resourceId === lockId
          ? {
              ...l,
              batteryLevel,
              status: status ?? (batteryLevel > 15 ? "online" : l.status),
            }
          : l
      )
      smartLocksRef.current = nextLocks
      setSmartLocks(nextLocks)
    },
    []
  )

  const applyCaseTransform = React.useCallback(
    (caseId: string, transform: (cs: CaseRecord) => CaseRecord) => {
      const nextCases = casesRef.current.map((cs) => (cs.id === caseId ? transform(cs) : cs))
      casesRef.current = nextCases
      setCases(nextCases)
    },
    []
  )

  const resolveAdminActor = React.useCallback(
    (actorOverride?: DevActorClaims, expectedTeam?: string | null): DevActorClaims | null => {
      if (actorOverride) {
        if (actorOverride.role !== "admin") return null
        if (expectedTeam && actorOverride.team !== expectedTeam) return null
        return actorOverride
      }
      if (expectedTeam) {
        return (
          personasRef.current.find(
            (p) => p.claims.role === "admin" && p.claims.team === expectedTeam
          )?.claims ?? null
        )
      }
      return personasRef.current.find((p) => p.claims.role === "admin")?.claims ?? null
    },
    []
  )

  const createCase = React.useCallback(
    (input: CreateCaseInput): CaseRecord => {
      const unit = units.find((u) => u.resourceId === input.unitResourceId)
      const existingNums = casesRef.current
        .map((c) => Number.parseInt(c.id.replace(/^CAS-/i, ""), 10))
        .filter((n) => Number.isFinite(n))
      const nextIdNum = existingNums.length > 0 ? Math.max(...existingNums) + 1 : casesRef.current.length + 1
      const nextNum = String(nextIdNum).padStart(2, "0")
      const newCase: CaseRecord = {
        id: `CAS-${nextNum}`,
        title: input.title,
        summary: input.summary,
        scope: input.scope,
        priority: input.priority,
        status: "open",
        city: unit?.city ?? "Berlin",
        unitResourceIds: input.unitResourceId ? [input.unitResourceId] : [],
        reservationResourceIds: [],
        ownerTeam: input.ownerTeam,
        accountableLead: unit?.city === "Vienna" ? "Katharina Gruber" : "Lena Richter",
        slaLabel:
          input.priority === "urgent"
            ? "Urgent · At once"
            : input.priority === "high"
              ? "High · Within 2h"
              : "Same working day",
        guestFacingStatus: "Our operations team has opened a case and is coordinating the fix.",
        aiNextMove: `Coordinate directly with ${input.ownerTeam} and confirm fix with the guest before closing.`,
        aiDraftReply: `Hi there, we have logged "${input.title}" with our ${input.ownerTeam} team and will update you as soon as the work is scheduled.`,
        safetyChecks: [
          "Hand over to a team, not an individual — GC stays accountable for the guest",
          "Close only after fix is confirmed AND guest is notified",
        ],
        tasks: [
          {
            id: `t-new-${Date.now()}`,
            title: `Action & confirm: ${input.title}`,
            team: input.ownerTeam,
            done: false,
            dueLabel: "Today",
          },
        ],
        timeline: [
          {
            id: `tl-new-${Date.now()}`,
            at: "Just now",
            actor: "Lena Richter",
            kind: "team",
            text: `Opened ${input.scope}-scoped case assigned to ${input.ownerTeam}.`,
          },
        ],
        replayedCount: 0,
      }
      if (backendConnectedRef.current) {
        toast.add({
          title: "Server-backed mode — use Operational Intake",
          description:
            "Cases on the live backend are created via Operational Intake or guest/device events rather than local-only drafts.",
          type: "warning",
        })
        return newCase
      }
      const nextCases = [newCase, ...casesRef.current]
      casesRef.current = nextCases
      setCases(nextCases)
      toast.add({
        title: `${newCase.id} created (offline)`,
        description: `${newCase.title} (${newCase.ownerTeam})`,
        type: "success",
      })
      return newCase
    },
    [units]
  )

  const updateCaseStatus = React.useCallback(
    (caseId: string, status: CaseStatus) => {
      if (backendConnectedRef.current && /^\d+$/.test(caseId)) {
        toast.add({
          title: "Status managed by server",
          description: `Case #${caseId} status is authoritative on the server. Complete linked tickets or release the case to AI instead.`,
          type: "warning",
        })
        return
      }
      applyCaseTransform(caseId, (cs) => ({
        ...cs,
        status,
        timeline: [
          ...cs.timeline,
          {
            id: `tl-st-${Date.now()}`,
            at: "Just now",
            actor: "Operations Desk",
            kind: "team",
            text: `Status changed to ${status.replace("_", " ")}.`,
          },
        ],
      }))
      toast.add({
        title: `${caseId} updated`,
        description: `Case status is now ${status.replace("_", " ")}.`,
      })
    },
    [applyCaseTransform]
  )

  const updateCasePriority = React.useCallback(
    (caseId: string, priority: CasePriority) => {
      if (backendConnectedRef.current && /^\d+$/.test(caseId)) {
        toast.add({
          title: "Priority managed by server",
          description: `Case #${caseId} priority is authoritative on the server and cannot be overridden locally.`,
          type: "warning",
        })
        return
      }
      applyCaseTransform(caseId, (cs) => ({
        ...cs,
        priority,
        timeline: [
          ...cs.timeline,
          {
            id: `tl-pr-${Date.now()}`,
            at: "Just now",
            actor: "Admin Ops",
            kind: "team",
            text: `Priority updated to ${priority}.`,
          },
        ],
      }))
      toast.add({
        title: `${caseId} priority set to ${priority}`,
      })
    },
    [applyCaseTransform]
  )

  const recordCaseDecision = React.useCallback(
    (
      caseId: string,
      label: string,
      actor = "Lena Richter (Admin)",
      options?: { silent?: boolean }
    ) => {
      const trimmed = label.trim()
      if (!trimmed) return
      if (backendConnectedRef.current && /^\d+$/.test(caseId)) {
        if (!options?.silent) {
          toast.add({
            title: "Decisions managed by server",
            description: `Record decisions on Case #${caseId} through a server decision ticket or case note.`,
            type: "warning",
          })
        }
        return
      }
      applyCaseTransform(caseId, (cs) => ({
        ...cs,
        timeline: [
          ...cs.timeline,
          {
            id: `tl-dec-${Date.now()}`,
            at: "Just now",
            actor,
            kind: "team",
            text: `Decision recorded: ${trimmed}`,
          },
        ],
      }))
      if (!options?.silent) {
        toast.add({
          title: "Decision logged",
          description: `${caseId} · ${trimmed}`,
          type: "success",
        })
      }
    },
    [applyCaseTransform]
  )

  const reassignCaseTeam = React.useCallback(
    (caseId: string, team: TeamName) => {
      if (backendConnectedRef.current && /^\d+$/.test(caseId)) {
        toast.add({
          title: "Reassign via server ticket",
          description: `Case #${caseId} team ownership is controlled by server tickets. Reassign the active ticket instead.`,
          type: "warning",
        })
        return
      }
      applyCaseTransform(caseId, (cs) => ({
        ...cs,
        ownerTeam: team,
        status: "waiting_team",
        timeline: [
          ...cs.timeline,
          {
            id: `tl-team-${Date.now()}`,
            at: "Just now",
            actor: "Operations Desk",
            kind: "team",
            text: `Handed off active work to ${team} (GC retains guest ownership).`,
          },
        ],
      }))
      toast.add({
        title: `Handed off to ${team}`,
        description: `${caseId} updated with new active team.`,
      })
    },
    [applyCaseTransform]
  )

  const toggleCaseTask = React.useCallback(
    (caseId: string, taskId: string) => {
      if (backendConnectedRef.current && /^\d+$/.test(taskId)) {
        toast.add({
          title: "Managed by server ticket",
          description: `Complete ticket #${taskId} using the Staff Handover action so server status stays authoritative.`,
          type: "warning",
        })
        return
      }
      applyCaseTransform(caseId, (cs) => ({
        ...cs,
        tasks: cs.tasks.map((t) => (t.id === taskId ? { ...t, done: !t.done } : t)),
      }))
    },
    [applyCaseTransform]
  )

  const addCaseTask = React.useCallback(
    (caseId: string, title: string, team: TeamName) => {
      const trimmed = title.trim()
      if (!trimmed) return
      if (backendConnectedRef.current && /^\d+$/.test(caseId)) {
        toast.add({
          title: "Tasks managed by server tickets",
          description: `Case #${caseId} tasks come from authoritative server tickets rather than local-only items.`,
          type: "warning",
        })
        return
      }
      applyCaseTransform(caseId, (cs) => ({
        ...cs,
        tasks: [
          ...cs.tasks,
          {
            id: `t-${Date.now()}`,
            title: trimmed,
            team,
            done: false,
            dueLabel: "Today",
          },
        ],
      }))
      toast.add({ title: "Task added", description: `${trimmed} → ${team}` })
    },
    [applyCaseTransform]
  )

  const updateCaseDetails = React.useCallback(
    (caseId: string, updates: { title?: string; summary?: string }) => {
      if (backendConnectedRef.current && /^\d+$/.test(caseId)) {
        toast.add({
          title: "Case details managed by server",
          description: `Case #${caseId} title and summary are authoritative on the server. Post a case note to add context.`,
          type: "warning",
        })
        return
      }
      const nextTitle = updates.title?.trim()
      const nextSummary = updates.summary?.trim()
      applyCaseTransform(caseId, (cs) => {
        const titleChanged = Boolean(nextTitle && nextTitle !== cs.title)
        const summaryChanged = nextSummary !== undefined && nextSummary !== cs.summary
        if (!titleChanged && !summaryChanged) return cs
        const changeLabel =
          titleChanged && summaryChanged
            ? "Updated issue title and description."
            : titleChanged
              ? "Updated issue title."
              : "Updated issue description."
        return {
          ...cs,
          title: nextTitle || cs.title,
          summary: nextSummary !== undefined ? nextSummary : cs.summary,
          timeline: [
            ...cs.timeline,
            {
              id: `tl-edit-${Date.now()}`,
              at: "Just now",
              actor: "Lena Richter",
              kind: "team",
              text: changeLabel,
            },
          ],
        }
      })
      toast.add({
        title: "Issue updated",
        description: `Saved changes to ${caseId}.`,
      })
    },
    [applyCaseTransform]
  )

  const addCaseComment = React.useCallback(
    async (
      caseId: string,
      body: string,
      author = "Lena Richter",
      options?: {
        attachments?: CaseProofAttachment[]
        role?: "technician" | "cleaner" | "admin"
        actorOverride?: DevActorClaims
      }
    ): Promise<boolean> => {
      const trimmed = body.trim()
      const attachments = options?.attachments ?? []
      if (!trimmed && attachments.length === 0) return false

      const noteText =
        trimmed ||
        `Attached ${attachments.length} ${attachments.length === 1 ? "proof item" : "proof items"}.`

      if (backendConnectedRef.current && /^\d+$/.test(caseId)) {
        const adminActor = resolveAdminActor(options?.actorOverride)
        if (!adminActor) {
          toast.add({
            title: "Admin persona required",
            description: `Select an authenticated admin staff persona to post a note on Case #${caseId}.`,
            type: "warning",
          })
          return false
        }
        try {
          await postCaseNote(caseId, adminActor, { text: noteText })
          await refreshBootstrap()
          toast.add({
            title: "Case note saved",
            description: `Internal note persisted on Case #${caseId}.`,
            type: "success",
          })
          return true
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Backend rejected case note."
          toast.add({
            title: `Could not save note on Case #${caseId}`,
            description: msg,
            type: "error",
          })
          return false
        }
      }

      applyCaseTransform(caseId, (cs) => ({
        ...cs,
        timeline: [
          ...cs.timeline,
          {
            id: `tl-cmt-${Date.now()}`,
            at: "Just now",
            actor: author,
            kind: "comment",
            text: noteText,
            role: options?.role,
            attachments: attachments.length > 0 ? attachments : undefined,
          },
        ],
      }))
      toast.add({
        title: attachments.length > 0 ? "Proof & comment logged" : "Comment added",
        description:
          attachments.length > 0
            ? `Logged ${attachments.length} proof ${attachments.length === 1 ? "file" : "files"} on ${caseId} (offline mode).`
            : `Internal note logged on ${caseId} (offline mode).`,
        type: "success",
      })
      return true
    },
    [applyCaseTransform, refreshBootstrap, resolveAdminActor]
  )

  const resolveOwnerActor = React.useCallback(
    (approval: OwnerApproval, actorOverride?: DevActorClaims): DevActorClaims | null => {
      if (actorOverride?.role === "property_manager") return actorOverride
      const pmPersonas = personasRef.current.filter((p) => p.claims.role === "property_manager")
      const bySub = approval.ownerActorSub
        ? pmPersonas.find((p) => p.claims.sub === approval.ownerActorSub)
        : undefined
      if (bySub) return bySub.claims
      const byProp = approval.propertyId
        ? pmPersonas.find((p) => p.claims.property_ids?.includes(approval.propertyId!))
        : undefined
      if (byProp) return byProp.claims
      const byName = pmPersonas.find((p) => p.claims.name === approval.ownerName)
      return byName?.claims ?? null
    },
    []
  )

  const resolveVendorActor = React.useCallback(
    (job: FieldJob, actorOverride?: DevActorClaims): DevActorClaims | null => {
      // For live backend jobs, strictly require the explicitly selected on-screen vendor/worker actor
      // and preserve both vendor_id and worker_id claims without stripping worker_id.
      if (actorOverride?.role !== "vendor") {
        return null
      }
      if (actorOverride.vendor_id == null) {
        return null
      }
      if (job.vendorId != null && actorOverride.vendor_id !== job.vendorId) {
        return null
      }
      const jobWorkerId = (job as FieldJob & { workerId?: number | null }).workerId
      if (
        jobWorkerId != null &&
        actorOverride.worker_id != null &&
        actorOverride.worker_id !== jobWorkerId
      ) {
        return null
      }
      return {
        ...actorOverride,
        vendor_id: actorOverride.vendor_id,
        ...(actorOverride.worker_id != null ? { worker_id: actorOverride.worker_id } : {}),
      }
    },
    []
  )

  const findJobByKey = React.useCallback((jobIdOrTicketId: number): FieldJob | undefined => {
    return (
      jobsRef.current.find((j) => j.jobId === jobIdOrTicketId) ??
      jobsRef.current.find((j) => j.ticketId === jobIdOrTicketId)
    )
  }, [])

  const addJobComment = React.useCallback(
    async (
      jobId: number,
      body: string,
      author = "Field Partner",
      options?: {
        attachments?: CaseProofAttachment[]
        role?: "technician" | "cleaner" | "admin"
        actorOverride?: DevActorClaims
        onError?: (message: string) => void
      }
    ): Promise<boolean> => {
      const trimmed = body.trim()
      const attachments = options?.attachments ?? []
      if (!trimmed && attachments.length === 0) return false

      const targetJob = findJobByKey(jobId)
      if (backendConnectedRef.current && targetJob?.ticketId != null) {
        const actor = resolveVendorActor(targetJob, options?.actorOverride)
        if (!actor) {
          const msg = `Ticket #${targetJob.ticketId} belongs to vendor #${targetJob.vendorId ?? "unknown"}. Select the assigned vendor persona first.`
          options?.onError?.(msg)
          toast.add({
            title: "Select the assigned vendor persona",
            description: msg,
            type: "warning",
          })
          return false
        }
        try {
          if (targetJob.rawStatus === "offered") {
            const offerGen = resolveOfferGeneration(targetJob)
            await postVendorAcceptTicket(targetJob.ticketId, actor, {
              ...(actor.worker_id != null ? { worker_id: actor.worker_id } : {}),
              ...(offerGen != null ? { offer_generation: offerGen } : {}),
            })
            patchJobInStore(targetJob.jobId, {
              rawStatus: "accepted",
              status: "in_progress",
              statusName: "In progress",
            })
          }
          const uploadedUrls: string[] = []
          for (const att of attachments) {
            if (att.file && att.kind === "image") {
              const uploaded = await postUploadPhoto(att.file, actor)
              uploadedUrls.push(uploaded.url)
            } else if (att.url.startsWith("/api/v1/uploads/")) {
              uploadedUrls.push(att.url)
            }
          }
          await postVendorUpdateTicket(targetJob.ticketId, actor, {
            note: trimmed || undefined,
            photos: uploadedUrls,
          })
          await refreshBootstrap()
          toast.add({
            title: uploadedUrls.length > 0 ? "Proof uploaded to ticket" : "Update posted to ticket",
            description: `Saved to backend ticket #${targetJob.ticketId}.`,
            type: "success",
          })
          return true
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Backend rejected ticket update."
          options?.onError?.(msg)
          toast.add({
            title: "Could not save vendor update",
            description: msg,
            type: "error",
          })
          return false
        }
      }

      const entry = {
        id: `tl-job-cmt-${Date.now()}`,
        at: "Just now",
        actor: author,
        kind: "comment" as const,
        text:
          trimmed ||
          `Attached ${attachments.length} ${attachments.length === 1 ? "proof item" : "proof items"}.`,
        role: options?.role,
        attachments: attachments.length > 0 ? attachments : undefined,
      }
      const nextJobs = jobsRef.current.map((j) =>
        j.jobId === jobId ? { ...j, proofLogs: [...(j.proofLogs ?? []), entry] } : j
      )
      jobsRef.current = nextJobs
      setJobs(nextJobs)
      if (targetJob) {
        const linkedCase = casesRef.current.find(
          (cs) => cs.status !== "resolved" && cs.unitResourceIds.includes(targetJob.unitResourceId)
        )
        if (linkedCase) {
          applyCaseTransform(linkedCase.id, (cs) => ({
            ...cs,
            timeline: [...cs.timeline, { ...entry, id: `${entry.id}-${linkedCase.id}` }],
          }))
        }
      }
      toast.add({
        title: attachments.length > 0 ? "Proof logged to job" : "Note posted",
        description: `Job #${jobId} updated locally (offline mode).`,
        type: "success",
      })
      return true
    },
    [applyCaseTransform, findJobByKey, patchJobInStore, refreshBootstrap, resolveVendorActor]
  )

  const simulateNextEvent = React.useCallback(
    (caseId: string) => {
      const target = casesRef.current.find((c) => c.id === caseId)
      if (!target || !target.situationId) return
      const sit = situations.find((s) => s.id === target.situationId)
      if (!sit) return
      const nextEvt = sit.whatCanStillHappen[target.replayedCount]
      if (!nextEvt) {
        toast.add({
          title: "All timeline events replayed",
          description: `No further scripted events remain for ${target.situationId}.`,
        })
        return
      }

      const timeLabel = nextEvt.at.slice(11, 16) || nextEvt.at
      const kindMapped =
        nextEvt.kind === "guest_message"
          ? "guest"
          : nextEvt.kind === "device_event"
            ? "device"
            : nextEvt.kind === "email"
              ? "owner"
              : "system"

      // Mutate case dynamically!
      applyCaseTransform(caseId, (cs) => {
        const shouldEscalate =
          nextEvt.text.toLowerCase().includes("critical") ||
          nextEvt.text.toLowerCase().includes("hotel") ||
          nextEvt.text.toLowerCase().includes("asthma") ||
          nextEvt.text.toLowerCase().includes("not reachable") ||
          nextEvt.text.toLowerCase().includes("defekt")
        const autoTaskTitle = `React to ${timeLabel} ${nextEvt.kind.replace("_", " ")}: ${nextEvt.text.slice(0, 62)}${nextEvt.text.length > 62 ? "…" : ""}`
        return {
          ...cs,
          priority: shouldEscalate ? "urgent" : cs.priority,
          status: cs.status === "resolved" ? "open" : cs.status,
          replayedCount: cs.replayedCount + 1,
          tasks: [
            ...cs.tasks,
            {
              id: `t-evt-${Date.now()}`,
              title: autoTaskTitle,
              team:
                nextEvt.kind === "device_event"
                  ? "Maintenance"
                  : nextEvt.kind === "email"
                    ? "Property Management"
                    : "Guest Communication",
              done: false,
              dueLabel: `Triggered ${timeLabel}`,
            },
          ],
          timeline: [
            ...cs.timeline,
            {
              id: `tl-evt-${Date.now()}`,
              at: timeLabel,
              actor: nextEvt.by,
              kind: kindMapped,
              text: nextEvt.text,
            },
          ],
        }
      })

      // If it's a guest message, also append into the live conversation!
      if (nextEvt.kind === "guest_message" && target.reservationResourceIds[0]) {
        const rsvId = nextEvt.refs?.reservationResourceId ?? target.reservationResourceIds[0]
        setConversations((prev) =>
          prev.map((c) =>
            c.reservationResourceId === rsvId
              ? {
                  ...c,
                  hasUnreadMessages: true,
                  latestActivityAt: nextEvt.at,
                  messages: [
                    ...c.messages,
                    {
                      id: `msg-sim-${Date.now()}`,
                      body: nextEvt.text,
                      isIncoming: true,
                      sentBy: null,
                      sentAt: nextEvt.at,
                    },
                  ],
                }
              : c
          )
        )
      }

      // If it's a lock battery critical event, update live smart lock telemetry!
      if (nextEvt.kind === "device_event" && nextEvt.text.toLowerCase().includes("5%")) {
        updateSmartLockBattery("sml-a8eb8ee4c426", 5, "battery_critical")
      }

      toast.add({
        title: `Live event @ ${timeLabel} (${nextEvt.by})`,
        description: `${caseId} automatically adapted its tasks and timeline.`,
        type: "warning",
      })
    },
    [applyCaseTransform, situations, updateSmartLockBattery]
  )

  const toggleJobChecklist = React.useCallback((jobId: number, index: number) => {
    const nextJobs = jobsRef.current.map((j) => {
      if (j.jobId !== jobId || !j.checklist) return j
      const nextChecklist = j.checklist.map((item, i) =>
        i === index ? { ...item, done: !item.done } : item
      )
      return {
        ...j,
        status: j.status === "not_started" ? ("in_progress" as const) : j.status,
        statusName: j.status === "not_started" ? "In progress" : j.statusName,
        checklist: nextChecklist,
      }
    })
    jobsRef.current = nextJobs
    setJobs(nextJobs)
  }, [])

  const acceptVendorJob = React.useCallback(
    async (
      jobId: number,
      actorOverride?: DevActorClaims,
      options?: {
        onError?: (message: string) => void
        workerId?: number | null
        offerGeneration?: number | null
      }
    ): Promise<boolean> => {
      const targetJob = findJobByKey(jobId)
      if (!targetJob) return false
      if (!backendConnectedRef.current || targetJob.ticketId == null) {
        const msg = `Job #${jobId} has no server ticketId to accept.`
        options?.onError?.(msg)
        toast.add({
          title: "Backend ticket ID missing",
          description: msg,
          type: "warning",
        })
        return false
      }
      const actor = resolveVendorActor(targetJob, actorOverride)
      if (!actor) {
        const msg = `Ticket #${targetJob.ticketId} requires vendor #${targetJob.vendorId ?? "assigned"}.`
        options?.onError?.(msg)
        toast.add({
          title: "Select the assigned vendor persona",
          description: msg,
          type: "warning",
        })
        return false
      }
      const workerId = options?.workerId ?? actor.worker_id ?? undefined
      const offerGen = resolveOfferGeneration(targetJob, options?.offerGeneration)
      try {
        const res = await postVendorAcceptTicket(targetJob.ticketId, actor, {
          ...(workerId != null ? { worker_id: workerId } : {}),
          ...(offerGen != null ? { offer_generation: offerGen } : {}),
        })
        const nextRawStatus = typeof res.status === "string" ? res.status : "accepted"
        patchJobInStore(targetJob.jobId, {
          rawStatus: nextRawStatus,
          status: nextRawStatus === "accepted" ? "in_progress" : targetJob.status,
          statusName: nextRawStatus === "accepted" ? "In progress" : targetJob.statusName,
          assignees:
            targetJob.assignees.length > 0
              ? targetJob.assignees
              : actor.name
                ? [actor.name]
                : targetJob.assignees,
        })
        void refreshBootstrap()
        toast.add({
          title: `Ticket #${targetJob.ticketId} accepted`,
          description: `Accepted as ${actor.name ?? actor.sub}.`,
          type: "success",
        })
        return true
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend rejected ticket accept."
        options?.onError?.(msg)
        toast.add({
          title: "Accept ticket failed",
          description: msg,
          type: "error",
        })
        return false
      }
    },
    [findJobByKey, patchJobInStore, refreshBootstrap, resolveVendorActor]
  )

  const submitVendorEstimate = React.useCallback(
    async (
      jobId: number,
      payload: {
        amountEur: number
        scope: string
        actorOverride?: DevActorClaims
      }
    ): Promise<{ ok: boolean; status?: string; error?: string }> => {
      const targetJob = findJobByKey(jobId)
      if (!targetJob || targetJob.ticketId == null) {
        return { ok: false, error: "This job does not have a live backend ticket." }
      }
      if (targetJob.costEstimateEur != null) {
        return { ok: false, error: "An estimate has already been submitted for this ticket." }
      }
      if (!Number.isFinite(payload.amountEur) || payload.amountEur < 0) {
        return { ok: false, error: "Enter a valid non-negative estimate amount." }
      }
      const trimmedScope = payload.scope.trim()
      if (!trimmedScope) {
        return { ok: false, error: "Describe the repair work covered by this estimate." }
      }
      const actor = resolveVendorActor(targetJob, payload.actorOverride)
      if (!actor) {
        const msg = `Ticket #${targetJob.ticketId} belongs to vendor #${targetJob.vendorId ?? "assigned"}. Switch the vendor selector first.`
        return { ok: false, error: msg }
      }
      try {
        const res = await postVendorUpdateTicket(targetJob.ticketId, actor, {
          cost_estimate_eur: payload.amountEur,
          note: trimmedScope,
        })
        const nextRawStatus = typeof res.status === "string" ? res.status : targetJob.rawStatus
        const nextEstimate =
          typeof res.cost_estimate_eur === "number" ? res.cost_estimate_eur : payload.amountEur
        const nextCeiling =
          typeof res.budget_ceiling_eur === "number"
            ? res.budget_ceiling_eur
            : targetJob.budgetCeilingEur
        patchJobInStore(targetJob.jobId, {
          rawStatus: nextRawStatus,
          costEstimateEur: nextEstimate,
          budgetCeilingEur: nextCeiling,
          status:
            nextRawStatus === "on_hold"
              ? "on_hold"
              : nextRawStatus === "accepted"
                ? "in_progress"
                : targetJob.status,
          statusName:
            nextRawStatus === "on_hold"
              ? "On hold"
              : nextRawStatus === "accepted"
                ? "In progress"
                : targetJob.statusName,
        })
        void refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        return { ok: true, status: nextRawStatus }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Could not send the estimate."
        toast.add({
          title: "Estimate submission failed",
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      }
    },
    [findJobByKey, patchJobInStore, refreshBootstrap, resolveVendorActor]
  )

  const requestVendorEntry = React.useCallback(
    async (
      jobId: number,
      actorOverride?: DevActorClaims,
      options?: { onError?: (message: string) => void }
    ): Promise<boolean> => {
      const targetJob = findJobByKey(jobId)
      if (!targetJob) return false
      if (!backendConnectedRef.current || targetJob.ticketId == null) {
        const msg = `Job #${jobId} has no server ticketId to request guest entry.`
        options?.onError?.(msg)
        toast.add({
          title: "Backend ticket ID missing",
          description: msg,
          type: "warning",
        })
        return false
      }
      const actor = resolveVendorActor(targetJob, actorOverride)
      if (!actor) {
        const assignedLabel =
          targetJob.assignees[0] ??
          (targetJob.vendorId != null ? `vendor #${targetJob.vendorId}` : "assigned vendor")
        const msg = `Ticket #${targetJob.ticketId} is assigned to ${assignedLabel}.`
        options?.onError?.(msg)
        toast.add({
          title: "Select the assigned vendor persona",
          description: msg,
          type: "warning",
        })
        return false
      }
      try {
        await postVendorRequestEntry(targetJob.ticketId, actor)
        void refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        toast.add({
          title: `Guest entry requested for Ticket #${targetJob.ticketId}`,
          description: "The guest can now allow or decline entry directly in their chat.",
          type: "success",
        })
        return true
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend rejected entry request."
        options?.onError?.(msg)
        toast.add({
          title: "Could not request guest entry",
          description: msg,
          type: "error",
        })
        return false
      }
    },
    [findJobByKey, refreshBootstrap, resolveVendorActor]
  )

  const respondGuestEntryConsent = React.useCallback(
    async (
      card: GuestEntryConsent,
      answer: "yes" | "no"
    ): Promise<{ ok: boolean; card?: GuestEntryConsent; error?: string }> => {
      if (inFlightEntryConsentIdsRef.current.has(card.decisionTicketId)) {
        return { ok: false, error: "Response already being saved…" }
      }
      if (!backendConnectedRef.current) {
        const updated: GuestEntryConsent = {
          ...card,
          status: answer === "yes" ? "granted" : "declined",
          answer,
          answeredAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
          revision: (card.revision ?? 1) + 1,
        }
        upsertGuestEntryConsent(updated)
        return { ok: true, card: updated }
      }
      inFlightEntryConsentIdsRef.current.add(card.decisionTicketId)
      try {
        const updated = await postGuestEntryConsentDecision(card.caseId, card.decisionTicketId, {
          reservationResourceId: card.reservationResourceId,
          answer,
        })
        upsertGuestEntryConsent(updated)
        if (updated.status === "granted" && updated.jobTicketId != null) {
          patchJobInStore(updated.jobTicketId, { entryRequired: false })
        }
        void refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        toast.add({
          title: updated.status === "granted" ? "Entry allowed" : "Entry declined",
          description:
            updated.status === "granted"
              ? `${updated.vendorName || "The technician"} has been notified that entry is approved.`
              : `We let our team know not to enter without a new arrangement.`,
          type: updated.status === "granted" ? "success" : "warning",
        })
        return { ok: true, card: updated }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Could not save your response. Please try again."
        toast.add({
          title: "Could not save response",
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      } finally {
        inFlightEntryConsentIdsRef.current.delete(card.decisionTicketId)
      }
    },
    [patchJobInStore, refreshBootstrap, upsertGuestEntryConsent]
  )

  const completeJob = React.useCallback(
    async (
      jobId: number,
      note?: string,
      options?: {
        files?: File[]
        photoUrls?: string[]
        actorOverride?: DevActorClaims
        offerGeneration?: number | null
        startedAt?: string | null
        onResult?: (res: {
          ok: boolean
          status?: string
          message?: string
          missingProof?: boolean
        }) => void
      }
    ): Promise<boolean> => {
      if (inFlightCompleteJobIdsRef.current.has(jobId)) {
        return false
      }
      const targetJob = findJobByKey(jobId)
      if (backendConnectedRef.current && targetJob?.ticketId != null) {
        const actor = resolveVendorActor(targetJob, options?.actorOverride)
        if (!actor) {
          const assignedLabel =
            targetJob.assignees[0] ??
            (targetJob.vendorId != null ? `vendor #${targetJob.vendorId}` : "assigned vendor")
          const msg = `Ticket #${targetJob.ticketId} is assigned to ${assignedLabel}. Switch the vendor selector to act on it.`
          options?.onResult?.({ ok: false, message: msg })
          toast.add({
            title: "Select the assigned vendor persona",
            description: msg,
            type: "warning",
          })
          return false
        }
        if (targetJob.rawStatus === "cancelled") {
          const msg = "Paid work was cancelled and cannot be marked complete."
          options?.onResult?.({ ok: false, status: "cancelled", message: msg })
          toast.add({
            title: `Ticket #${targetJob.ticketId} is cancelled`,
            description: msg,
            type: "error",
          })
          return false
        }
        if (targetJob.rawStatus === "on_hold") {
          const msg =
            "This estimate is waiting for owner/PM approval. Paid work must wait until approved."
          options?.onResult?.({ ok: false, status: "on_hold", message: msg })
          toast.add({
            title: `Ticket #${targetJob.ticketId} is on hold`,
            description: msg,
            type: "warning",
          })
          return false
        }
        if (targetJob.quoteRequired && targetJob.costEstimateEur == null) {
          const msg =
            "Accept this ticket and submit a repair estimate before starting or completing paid work."
          options?.onResult?.({ ok: false, message: msg })
          toast.add({
            title: `Estimate required for Ticket #${targetJob.ticketId}`,
            description: msg,
            type: "warning",
          })
          return false
        }
        if (targetJob.entryRequired) {
          const msg =
            "Request guest entry and wait for the guest to allow entry before completing this repair."
          options?.onResult?.({ ok: false, message: msg })
          toast.add({
            title: `Guest entry consent required for Ticket #${targetJob.ticketId}`,
            description: msg,
            type: "warning",
          })
          return false
        }
        const existingPhotoUrls = (targetJob.proofLogs ?? []).flatMap((log) =>
          (log.attachments ?? [])
            .filter((att) => att.kind === "image" && Boolean(att.url))
            .map((att) => {
              const mediaMatch = att.url.match(/\/api\/v1\/ui\/media\/([\w-]+)/)
              if (mediaMatch) return `/api/v1/uploads/${mediaMatch[1]}`
              const uploadMatch = att.url.match(/\/api\/v1\/uploads\/[\w-]+/)
              return uploadMatch ? uploadMatch[0] : ""
            })
            .filter(Boolean)
        )
        const pendingFiles = options?.files ?? []
        const providedPhotoUrls = options?.photoUrls ?? []
        const trimmedNote = note?.trim() ?? ""
        const requiresPhoto = targetJob.proofType === "photo"
        const requiresStaffNote = targetJob.proofType === "staff_note"
        if (
          requiresPhoto &&
          pendingFiles.length === 0 &&
          providedPhotoUrls.length === 0 &&
          existingPhotoUrls.length === 0
        ) {
          const msg = "Photo proof is required. Attach at least one work photo before marking this repair finished."
          options?.onResult?.({ ok: false, message: msg, missingProof: true })
          toast.add({
            title: `Photo proof required for Ticket #${targetJob.ticketId}`,
            description: msg,
            type: "warning",
          })
          return false
        }
        if (requiresStaffNote && !trimmedNote) {
          const msg =
            "Observation note is required. Enter what you observed on site before marking finished."
          options?.onResult?.({ ok: false, message: msg, missingProof: true })
          toast.add({
            title: `Observation note required for Ticket #${targetJob.ticketId}`,
            description: msg,
            type: "warning",
          })
          return false
        }

        const offerGen = resolveOfferGeneration(targetJob, options?.offerGeneration)
        inFlightCompleteJobIdsRef.current.add(jobId)
        try {
          if (
            targetJob.rawStatus === "offered" ||
            targetJob.rawStatus === "open" ||
            (!targetJob.rawStatus && targetJob.status === "not_started")
          ) {
            await postVendorAcceptTicket(targetJob.ticketId, actor, {
              ...(actor.worker_id != null ? { worker_id: actor.worker_id } : {}),
              ...(offerGen != null ? { offer_generation: offerGen } : {}),
            })
          }
          const photos: string[] = Array.from(new Set([...existingPhotoUrls, ...providedPhotoUrls]))
          for (const file of pendingFiles) {
            const uploaded = await postUploadPhoto(file, actor)
            if (!photos.includes(uploaded.url)) {
              photos.push(uploaded.url)
            }
          }
          if (requiresPhoto && photos.length === 0) {
            const msg = "Photo upload did not persist. Re-attach a JPEG/PNG/WebP photo and try again."
            options?.onResult?.({ ok: false, message: msg, missingProof: true })
            toast.add({
              title: `Photo upload did not persist for Ticket #${targetJob.ticketId}`,
              description: msg,
              type: "error",
            })
            return false
          }
          const doneNote =
            requiresStaffNote || targetJob.plannerManaged
              ? trimmedNote
              : trimmedNote || "Repair completed and verified on site."
          const res = await postVendorDoneTicket(targetJob.ticketId, actor, {
            note: doneNote,
            photos,
            ...(offerGen != null ? { offer_generation: offerGen } : {}),
          })
          const nextRawStatus = res.status ?? "done_claimed"
          const isProven = nextRawStatus === "proven" || nextRawStatus === "closed"
          const nowIso = new Date().toISOString()

          // Immediately apply server-confirmed ticket state so rows & drawers update on the very first click
          patchJobInStore(targetJob.jobId, {
            rawStatus: nextRawStatus,
            ...(isProven
              ? {
                  status: "finished",
                  statusName: "Finished",
                  finishedAt: nowIso,
                  entryRequired: false,
                  blocker: null,
                  checklist: targetJob.checklist?.map((item) => ({ ...item, done: true })),
                }
              : {
                  status: "in_progress",
                  statusName: "Awaiting proof",
                }),
          })

          // Reconcile full server state in the background without blocking modal dismissal
          void refreshBootstrap()
          window.setTimeout(() => {
            void refreshBootstrap()
          }, 1500)
          window.setTimeout(() => {
            void refreshBootstrap()
          }, 3500)

          const pendingProofMessage =
            targetJob.proofType === "photo"
              ? "Completion was recorded, but a repair photo is still required before closing. Attach a photo and submit again."
              : targetJob.proofType === "staff_note"
                ? "Completion requires a verified staff observation note. Enter what you observed and submit again."
                : targetJob.proofType === "reading"
                  ? "Completion was recorded, but a matching meter/device reading is still required before closing."
                  : "Server kept this job awaiting proof. Add the required verification evidence before closing."

          toast.add({
            title: isProven
              ? `Ticket #${targetJob.ticketId} proven`
              : `Ticket #${targetJob.ticketId} awaiting proof (${nextRawStatus})`,
            description: isProven
              ? "Proof verified by backend — guest update triggered."
              : pendingProofMessage,
            type: isProven ? "success" : "warning",
          })
          options?.onResult?.({
            ok: isProven,
            status: nextRawStatus,
            message: isProven ? undefined : pendingProofMessage,
            missingProof: !isProven,
          })
          return isProven
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Backend rejected completion."
          options?.onResult?.({ ok: false, message: msg })
          toast.add({
            title: `Could not complete ticket #${targetJob.ticketId}`,
            description: msg,
            type: "error",
          })
          return false
        } finally {
          inFlightCompleteJobIdsRef.current.delete(jobId)
        }
      }

      const nowIso = new Date().toISOString()
      const nextJobs = jobsRef.current.map((j) => {
        if (j.jobId !== jobId) return j
        return {
          ...j,
          status: "finished" as const,
          statusName: "Finished",
          finishedAt: nowIso,
          blocker: null,
          notes: note?.trim() ? `${j.notes ? `${j.notes} · ` : ""}${note.trim()}` : j.notes,
          checklist: j.checklist?.map((item) => ({ ...item, done: true })),
        }
      })
      jobsRef.current = nextJobs
      setJobs(nextJobs)

      if (targetJob) {
        const uId = targetJob.unitResourceId
        const jobTitle = targetJob.name
        const affectedCaseIds = casesRef.current
          .filter((cs) => cs.unitResourceIds.includes(uId))
          .map((cs) => cs.id)
        for (const cid of affectedCaseIds) {
          applyCaseTransform(cid, (cs) => ({
            ...cs,
            timeline: [
              ...cs.timeline,
              {
                id: `tl-job-${Date.now()}-${cid}`,
                at: "Just now",
                actor: "Field Partner",
                kind: "team",
                text: `Job #${jobId} (${jobTitle}) marked Finished.${note?.trim() ? ` Note: ${note.trim()}` : ""}`,
              },
            ],
          }))
        }
        if (jobTitle.toLowerCase().includes("batter") || uId === "unt-04d1cfc2733a") {
          updateSmartLockBattery("sml-a8eb8ee4c426", 100, "online")
        }
      }

      toast.add({
        title: `Job #${jobId} completed`,
        description: "Saved locally (offline mode).",
        type: "success",
      })
      options?.onResult?.({ ok: true, status: "finished" })
      return true
    },
    [
      applyCaseTransform,
      findJobByKey,
      patchJobInStore,
      refreshBootstrap,
      resolveVendorActor,
      updateSmartLockBattery,
    ]
  )

  const flagJobBlocker = React.useCallback(
    (jobId: number, blocker: string, actorOverride?: DevActorClaims) => {
      const trimmed = blocker.trim()
      if (!trimmed) return
      const targetJob = findJobByKey(jobId)
      if (backendConnectedRef.current && targetJob?.ticketId != null) {
        const actor = resolveVendorActor(targetJob, actorOverride)
        if (!actor) {
          toast.add({
            title: "Select the assigned vendor persona",
            description: `Ticket #${targetJob.ticketId} requires vendor #${targetJob.vendorId ?? "assigned"}.`,
            type: "warning",
          })
          return
        }
        void (async () => {
          try {
            if (targetJob.rawStatus === "offered") {
              const offerGen = resolveOfferGeneration(targetJob)
              await postVendorAcceptTicket(targetJob.ticketId!, actor, {
                ...(actor.worker_id != null ? { worker_id: actor.worker_id } : {}),
                ...(offerGen != null ? { offer_generation: offerGen } : {}),
              })
            }
            await postVendorUpdateTicket(targetJob.ticketId!, actor, {
              note: trimmed,
              blocked_on: trimmed,
            })
            await refreshBootstrap()
            toast.add({
              title: `Blocker reported on Ticket #${targetJob.ticketId}`,
              description: trimmed,
              type: "error",
            })
          } catch (err) {
            toast.add({
              title: "Could not report blocker",
              description: err instanceof Error ? err.message : "Backend rejected blocker update.",
              type: "error",
            })
          }
        })()
        return
      }

      const nextJobs = jobsRef.current.map((j) =>
        j.jobId === jobId
          ? { ...j, status: "blocked" as const, statusName: "Blocked", blocker: trimmed }
          : j
      )
      jobsRef.current = nextJobs
      setJobs(nextJobs)
      if (targetJob?.unitResourceId) {
        const affectedCaseIds = casesRef.current
          .filter((cs) => cs.unitResourceIds.includes(targetJob.unitResourceId))
          .map((cs) => cs.id)
        for (const cid of affectedCaseIds) {
          applyCaseTransform(cid, (cs) => ({
            ...cs,
            priority: "urgent",
            timeline: [
              ...cs.timeline,
              {
                id: `tl-blk-${Date.now()}-${cid}`,
                at: "Just now",
                actor: "Field Partner",
                kind: "team",
                text: `Flagged blocker on Job #${jobId}: ${trimmed}`,
              },
            ],
          }))
        }
      }
      toast.add({
        title: `Blocker reported on Job #${jobId}`,
        description: trimmed,
        type: "error",
      })
    },
    [applyCaseTransform, findJobByKey, refreshBootstrap, resolveVendorActor]
  )

  const completeHandoverTicket = React.useCallback(
    async (
      ticketId: number,
      note: string,
      actorOverride?: DevActorClaims,
      options?: { expectedOwnerRef?: string | null }
    ): Promise<{ ok: boolean; status?: string; error?: string }> => {
      if (!backendConnectedRef.current) {
        const msg = "Backend is offline. Cannot submit server handover."
        toast.add({ title: `Handover #${ticketId} failed`, description: msg, type: "error" })
        return { ok: false, error: msg }
      }
      const trimmed = note.trim()
      if (!trimmed) {
        return { ok: false, error: "Add a completion note before marking the handover done." }
      }
      if (inFlightHandoverTicketIdsRef.current.has(ticketId)) {
        return { ok: false, error: "Handover completion is already in progress." }
      }
      const expectedTeam = options?.expectedOwnerRef?.trim() || null
      const actor =
        actorOverride?.role === "admin"
          ? actorOverride
          : expectedTeam
            ? personasRef.current.find(
                (p) => p.claims.role === "admin" && p.claims.team === expectedTeam
              )?.claims
            : personasRef.current.find((p) => p.claims.role === "admin")?.claims
      if (!actor) {
        const msg = expectedTeam
          ? `No authenticated staff member on team "${expectedTeam}" is available for handover #${ticketId}.`
          : "No authenticated staff persona available for this handover."
        toast.add({ title: `Handover #${ticketId} failed`, description: msg, type: "warning" })
        return { ok: false, error: msg }
      }
      if (expectedTeam && actor.team !== expectedTeam) {
        const msg = `Only a staff member on team "${expectedTeam}" can complete handover #${ticketId}.`
        toast.add({ title: `Wrong team for handover #${ticketId}`, description: msg, type: "warning" })
        return { ok: false, error: msg }
      }

      inFlightHandoverTicketIdsRef.current.add(ticketId)
      try {
        const res = await postTicketDone(ticketId, actor, { note: trimmed })
        const serverStatus = res.status || "done_claimed"
        const isProven = serverStatus === "proven" || serverStatus === "closed"
        await refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        if (isProven) {
          toast.add({
            title: `Handover #${ticketId} marked ${serverStatus}`,
            description: "Server status synced to Case Board.",
            type: "success",
          })
          return { ok: true, status: serverStatus }
        }
        const msg = `Server returned status "${serverStatus}" instead of proven. Additional verification may still be required.`
        toast.add({
          title: `Handover #${ticketId} status: ${serverStatus}`,
          description: msg,
          type: "warning",
        })
        return { ok: false, status: serverStatus, error: msg }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend rejected handover completion."
        toast.add({
          title: `Handover #${ticketId} failed`,
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      } finally {
        inFlightHandoverTicketIdsRef.current.delete(ticketId)
      }
    },
    [refreshBootstrap]
  )

  const startVendorJob = React.useCallback(
    async (
      jobId: number,
      actorOverride?: DevActorClaims,
      options?: { offerGeneration?: number | null; startedAt?: string | null }
    ): Promise<{ ok: boolean; status?: string; error?: string }> => {
      if (!backendConnectedRef.current) {
        const msg = "Backend is offline. Cannot start server job."
        toast.add({ title: `Start job #${jobId} failed`, description: msg, type: "error" })
        return { ok: false, error: msg }
      }
      const targetJob = findJobByKey(jobId)
      let ticketId: number | null = null
      let actor: DevActorClaims | null = null
      if (targetJob) {
        if (targetJob.ticketId == null) {
          const msg = `Job #${jobId} has no live server ticket to start.`
          toast.add({ title: "Backend ticket ID missing", description: msg, type: "warning" })
          return { ok: false, error: msg }
        }
        ticketId = targetJob.ticketId
        actor = resolveVendorActor(targetJob, actorOverride)
      } else if (
        Number.isInteger(jobId) &&
        jobId > 0 &&
        actorOverride?.role === "vendor" &&
        actorOverride.vendor_id != null
      ) {
        ticketId = jobId
        actor = {
          ...actorOverride,
          vendor_id: actorOverride.vendor_id,
          ...(actorOverride.worker_id != null ? { worker_id: actorOverride.worker_id } : {}),
        }
      }

      if (ticketId == null) {
        const msg = `Job #${jobId} could not be matched to a live server ticket.`
        toast.add({ title: "Ticket not found", description: msg, type: "warning" })
        return { ok: false, error: msg }
      }
      if (!actor) {
        const assignedLabel =
          targetJob?.assignees[0] ??
          (targetJob?.vendorId != null ? `vendor #${targetJob.vendorId}` : "assigned vendor/worker")
        const msg = `Ticket #${ticketId} is assigned to ${assignedLabel}. Select the matching vendor/worker persona first.`
        toast.add({
          title: "Select the assigned vendor/worker persona",
          description: msg,
          type: "warning",
        })
        return { ok: false, error: msg }
      }
      if (inFlightStartJobIdsRef.current.has(ticketId)) {
        return { ok: false, error: "Start request is already in progress." }
      }

      const offerGen = resolveOfferGeneration(targetJob, options?.offerGeneration)
      inFlightStartJobIdsRef.current.add(ticketId)
      try {
        const res = await postVendorStartTicket(
          ticketId,
          actor,
          offerGen != null ? { offer_generation: offerGen } : {}
        )
        const nextStatus = typeof res.status === "string" ? res.status : "in_progress"
        const serverStartedAt =
          typeof res.started_at === "string" && res.started_at.trim()
            ? res.started_at.trim()
            : options?.startedAt !== undefined
              ? options.startedAt
              : targetJob?.startedAt ?? null
        patchJobInStore(targetJob?.jobId ?? ticketId, {
          startedAt: serverStartedAt,
          status: "in_progress",
          statusName: "In progress",
        })
        await refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        toast.add({
          title: `Ticket #${ticketId} started`,
          description: `Work started on site as ${actor.name ?? actor.sub}.`,
          type: "success",
        })
        return { ok: true, status: nextStatus }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend refused starting this job."
        toast.add({
          title: `Cannot start Ticket #${ticketId}`,
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      } finally {
        inFlightStartJobIdsRef.current.delete(ticketId)
      }
    },
    [findJobByKey, patchJobInStore, refreshBootstrap, resolveVendorActor]
  )

  const declineVendorJob = React.useCallback(
    async (
      jobId: number,
      reason: string,
      actorOverride?: DevActorClaims,
      options?: { offerGeneration?: number | null }
    ): Promise<{ ok: boolean; handedTo?: string; error?: string }> => {
      const trimmed = reason.trim()
      if (!trimmed) {
        return { ok: false, error: "Provide a reason before declining this job." }
      }
      if (!backendConnectedRef.current) {
        const msg = "Backend is offline. Cannot decline server job."
        toast.add({ title: `Decline job #${jobId} failed`, description: msg, type: "error" })
        return { ok: false, error: msg }
      }
      const targetJob = findJobByKey(jobId)
      let ticketId: number | null = null
      let actor: DevActorClaims | null = null
      if (targetJob) {
        if (targetJob.ticketId == null) {
          const msg = `Job #${jobId} has no live server ticket to decline.`
          toast.add({ title: "Backend ticket ID missing", description: msg, type: "warning" })
          return { ok: false, error: msg }
        }
        ticketId = targetJob.ticketId
        actor = resolveVendorActor(targetJob, actorOverride)
      } else if (
        Number.isInteger(jobId) &&
        jobId > 0 &&
        actorOverride?.role === "vendor" &&
        actorOverride.vendor_id != null
      ) {
        ticketId = jobId
        actor = {
          ...actorOverride,
          vendor_id: actorOverride.vendor_id,
          ...(actorOverride.worker_id != null ? { worker_id: actorOverride.worker_id } : {}),
        }
      }

      if (ticketId == null) {
        const msg = `Job #${jobId} could not be matched to a live server ticket.`
        toast.add({ title: "Ticket not found", description: msg, type: "warning" })
        return { ok: false, error: msg }
      }
      if (!actor) {
        const assignedLabel =
          targetJob?.assignees[0] ??
          (targetJob?.vendorId != null ? `vendor #${targetJob.vendorId}` : "assigned vendor/worker")
        const msg = `Ticket #${ticketId} is assigned to ${assignedLabel}. Select the matching vendor/worker persona first.`
        toast.add({
          title: "Select the assigned vendor/worker persona",
          description: msg,
          type: "warning",
        })
        return { ok: false, error: msg }
      }
      if (inFlightDeclineJobIdsRef.current.has(ticketId)) {
        return { ok: false, error: "Decline request is already in progress." }
      }

      const offerGen = resolveOfferGeneration(targetJob, options?.offerGeneration)
      inFlightDeclineJobIdsRef.current.add(ticketId)
      try {
        const res = await postVendorDeclineTicket(ticketId, actor, {
          reason: trimmed,
          ...(offerGen != null ? { offer_generation: offerGen } : {}),
        })
        patchJobInStore(targetJob?.jobId ?? ticketId, {
          rawStatus: res.status || "escalated",
          status: "blocked",
          statusName: "Declined / Escalated",
          blocker: trimmed,
        })
        await refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        toast.add({
          title: `Ticket #${ticketId} declined`,
          description: res.handed_to
            ? `Returned to ${res.handed_to} for reallocation.`
            : "Returned to Operations for reallocation.",
          type: "warning",
        })
        return { ok: true, handedTo: res.handed_to }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend rejected job decline."
        toast.add({
          title: `Could not decline Ticket #${ticketId}`,
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      } finally {
        inFlightDeclineJobIdsRef.current.delete(ticketId)
      }
    },
    [findJobByKey, patchJobInStore, refreshBootstrap, resolveVendorActor]
  )

  const reportVendorTimeOff = React.useCallback(
    async (
      payload: { from: string; to: string; reason?: string; workerId?: number },
      actorOverride?: DevActorClaims
    ): Promise<{ ok: boolean; handedBackCount?: number; error?: string }> => {
      const from = payload.from.trim()
      const to = payload.to.trim()
      if (!from || !to) {
        return { ok: false, error: "Provide both start and end timestamps for unavailability." }
      }
      if (!backendConnectedRef.current) {
        const msg = "Backend is offline. Cannot submit unavailability."
        toast.add({ title: "Report unavailability failed", description: msg, type: "error" })
        return { ok: false, error: msg }
      }
      if (actorOverride?.role !== "vendor" || actorOverride.vendor_id == null) {
        const msg = "Select a vendor or worker persona before reporting unavailability."
        toast.add({
          title: "Vendor/worker persona required",
          description: msg,
          type: "warning",
        })
        return { ok: false, error: msg }
      }
      if (inFlightVendorTimeOffRef.current) {
        return { ok: false, error: "Unavailability submission is already in progress." }
      }

      const actor: DevActorClaims = {
        ...actorOverride,
        vendor_id: actorOverride.vendor_id,
        ...(actorOverride.worker_id != null ? { worker_id: actorOverride.worker_id } : {}),
      }
      const workerId = payload.workerId ?? actor.worker_id ?? undefined

      inFlightVendorTimeOffRef.current = true
      try {
        const res = await postVendorTimeOff(actor, {
          from,
          to,
          ...(payload.reason?.trim() ? { reason: payload.reason.trim() } : {}),
          ...(workerId != null ? { worker_id: workerId } : {}),
        })
        const handedBackCount = Array.isArray(res.handed_back) ? res.handed_back.length : 0
        await refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        toast.add({
          title: "Unavailability recorded",
          description:
            handedBackCount > 0
              ? `${handedBackCount} ${handedBackCount === 1 ? "job" : "jobs"} handed back for replanning.`
              : "Schedule unavailability saved on server.",
          type: "success",
        })
        return { ok: true, handedBackCount }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend rejected unavailability report."
        toast.add({
          title: "Could not report unavailability",
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      } finally {
        inFlightVendorTimeOffRef.current = false
      }
    },
    [refreshBootstrap]
  )

  const decideServerTicket = React.useCallback(
    async (
      ticketId: number,
      payload: { option_id?: string; answer?: string; note?: string },
      actorOverride?: DevActorClaims
    ): Promise<{ ok: boolean; status?: string; error?: string }> => {
      if (!backendConnectedRef.current) {
        const msg = "Backend is offline. Cannot submit server decision."
        toast.add({ title: `Decision #${ticketId} failed`, description: msg, type: "error" })
        return { ok: false, error: msg }
      }
      if (inFlightDecisionTicketIdsRef.current.has(ticketId)) {
        return { ok: false, error: "Decision submission is already in progress." }
      }
      const actor = actorOverride ?? resolveAdminActor()
      if (!actor) {
        const msg = "No authenticated staff persona available to submit this decision."
        toast.add({ title: `Decision #${ticketId} failed`, description: msg, type: "warning" })
        return { ok: false, error: msg }
      }

      inFlightDecisionTicketIdsRef.current.add(ticketId)
      try {
        const res = await postTicketDecision(ticketId, actor, payload)
        const serverStatus = typeof res.status === "string" ? res.status : "decided"
        await refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        toast.add({
          title: `Decision #${ticketId} recorded`,
          description: `Server updated ticket status to ${serverStatus}.`,
          type: "success",
        })
        return { ok: true, status: serverStatus }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend rejected ticket decision."
        toast.add({
          title: `Decision #${ticketId} failed`,
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      } finally {
        inFlightDecisionTicketIdsRef.current.delete(ticketId)
      }
    },
    [refreshBootstrap, resolveAdminActor]
  )

  const releaseCaseToAi = React.useCallback(
    async (
      caseId: string,
      note?: string,
      actorOverride?: DevActorClaims
    ): Promise<{ ok: boolean; error?: string }> => {
      if (!backendConnectedRef.current) {
        const msg = "Backend is offline. Cannot release case to AI."
        toast.add({ title: `Release Case #${caseId} failed`, description: msg, type: "error" })
        return { ok: false, error: msg }
      }
      if (inFlightReleaseCaseIdsRef.current.has(caseId)) {
        return { ok: false, error: "Release request is already in progress." }
      }
      const actor = resolveAdminActor(actorOverride)
      if (!actor) {
        const msg = "Select an authenticated admin persona to hand this case back to AI."
        toast.add({ title: `Release Case #${caseId} failed`, description: msg, type: "warning" })
        return { ok: false, error: msg }
      }

      inFlightReleaseCaseIdsRef.current.add(caseId)
      try {
        await postCaseReleaseToAi(caseId, actor, {
          ...(note?.trim() ? { note: note.trim() } : {}),
        })
        await refreshBootstrap()
        window.setTimeout(() => {
          void refreshBootstrap()
        }, 1200)
        toast.add({
          title: `Case #${caseId} handed back to AI`,
          description: "Arbio AI has resumed autonomous handling for this case.",
          type: "success",
        })
        return { ok: true }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Backend rejected releasing case to AI."
        toast.add({
          title: `Could not release Case #${caseId}`,
          description: msg,
          type: "error",
        })
        return { ok: false, error: msg }
      } finally {
        inFlightReleaseCaseIdsRef.current.delete(caseId)
      }
    },
    [refreshBootstrap, resolveAdminActor]
  )

  const respondOwnerApproval = React.useCallback(
    async (
      approvalId: string,
      decision: "approved" | "call_requested" | "declined",
      note?: string,
      options?: {
        stepUpConfirmed?: boolean
        actorOverride?: DevActorClaims
        onError?: (message: string) => void
      }
    ): Promise<boolean> => {
      const target = ownerApprovalsRef.current.find((a) => a.id === approvalId)
      if (backendConnectedRef.current && target) {
        const baseActor = resolveOwnerActor(target, options?.actorOverride)
        if (!baseActor) {
          const msg = `Approval #${target.id} belongs to ${target.ownerName}. Select the matching owner persona.`
          options?.onError?.(msg)
          toast.add({
            title: "Select the matching owner persona",
            description: msg,
            type: "warning",
          })
          return false
        }
        const needsStepUp = target.amountEur > 0 && decision !== "call_requested"
        if (needsStepUp && !options?.stepUpConfirmed && !baseActor.step_up) {
          const msg = `Confirm monetary authorization (€${target.amountEur.toLocaleString("de-DE")}) before submitting.`
          options?.onError?.(msg)
          toast.add({
            title: "Step-up confirmation required",
            description: msg,
            type: "warning",
          })
          return false
        }
        const actor: DevActorClaims = {
          ...baseActor,
          step_up: needsStepUp ? true : Boolean(baseActor.step_up),
        }
        const answer =
          decision === "approved" ? "yes" : decision === "declined" ? "no" : "call_me"
        try {
          await postPropertyConsentDecision(target.id, actor, {
            answer,
            note,
          })
          sseApprovalUpdatedAtRef.current[target.id] = Date.now()
          setOwnerApprovals((prev) => {
            const next = prev.map((a) =>
              a.id === target.id ? { ...a, status: decision, decisionNote: note ?? a.decisionNote } : a
            )
            ownerApprovalsRef.current = next
            return next
          })
          void refreshBootstrap()
          window.setTimeout(() => {
            void refreshBootstrap()
          }, 1500)
          window.setTimeout(() => {
            void refreshBootstrap()
          }, 3500)
          toast.add({
            title:
              decision === "approved"
                ? `Approval #${target.id} recorded`
                : decision === "call_requested"
                  ? `PM call requested (#${target.id})`
                  : `Approval #${target.id} declined`,
            description:
              decision === "approved"
                ? `Backend resumed Case #${target.caseId} and linked repair work.`
                : `Recorded on server for Case #${target.caseId}.`,
            type: decision === "approved" ? "success" : "warning",
          })
          return true
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Backend rejected consent decision."
          options?.onError?.(msg)
          toast.add({
            title: `Owner decision #${target.id} failed`,
            description: msg,
            type: "error",
          })
          return false
        }
      }

      const nextApprovals = ownerApprovalsRef.current.map((a) =>
        a.id === approvalId ? { ...a, status: decision, decisionNote: note } : a
      )
      ownerApprovalsRef.current = nextApprovals
      setOwnerApprovals(nextApprovals)

      if (target?.caseId) {
        applyCaseTransform(target.caseId, (cs) => ({
          ...cs,
          status: decision === "approved" ? "waiting_team" : "waiting_owner",
          timeline: [
            ...cs.timeline,
            {
              id: `tl-own-${Date.now()}`,
              at: "Just now",
              actor: target.ownerContact || "Property Owner",
              kind: "owner",
              text: `Owner ${decision.replace("_", " ")} "${target.title}"${note ? ` — "${note}"` : ""}.`,
            },
          ],
        }))
      }
      toast.add({
        title:
          decision === "approved"
            ? "Owner approval recorded"
            : decision === "call_requested"
              ? "Call requested with Property Manager"
              : "Proposal declined",
        description: `Saved locally (offline mode) for ${target?.caseId || "Operations"}.`,
        type: decision === "approved" ? "success" : "warning",
      })
      return true
    },
    [applyCaseTransform, refreshBootstrap, resolveOwnerActor]
  )

  const sendOwnerMessage = React.useCallback(
    (ownerName: string, body: string, sender: "owner" | "pm") => {
      const trimmed = body.trim()
      if (!trimmed) return
      if (backendConnectedRef.current) {
        toast.add({
          title: "Direct owner chat is offline-only",
          description:
            "On the live backend, send owner notes via approval decisions rather than local-only message threads.",
          type: "warning",
        })
        return
      }
      const newMsg: OwnerMessage = {
        id: `om-${Date.now()}`,
        ownerName,
        sender,
        senderName: sender === "owner" ? ownerName : "Property Management",
        body: trimmed,
        sentAt: new Date().toISOString(),
      }
      setOwnerMessages((prev) => [...prev, newMsg])
      toast.add({
        title: "Message sent (offline)",
        description:
          sender === "owner"
            ? "Delivered directly to your Arbio Property Manager."
            : `Sent to ${ownerName}.`,
      })
    },
    []
  )

  const triggerRemoteUnlockAsync = React.useCallback(
    async (
      lockId: string,
      context?: { reservationId?: string; caseId?: string; actor?: string }
    ): Promise<UnlockResponse> => {
      if (backendConnectedRef.current) {
        try {
          const res = await postRemoteUnlock(lockId, context)
          if (res.lock) {
            setSmartLocks((prev) =>
              prev.map((l) => (l.resourceId === res.lock!.resourceId ? res.lock! : l))
            )
          }
          toast.add({
            title: res.ok ? "Door unlocked remotely" : "Remote unlock unavailable",
            description: res.message,
            type: res.ok ? "success" : "error",
          })
          return res
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Remote unlock failed."
          toast.add({ title: "Unlock error", description: msg, type: "error" })
          return { ok: false, unlocked: false, message: msg }
        }
      }
      const device = smartLocks.find((l) => l.resourceId === lockId)
      if (!device) {
        return { ok: false, unlocked: false, message: "Smart lock not found." }
      }
      if (device.batteryLevel !== null && device.batteryLevel <= 10) {
        return {
          ok: false,
          unlocked: false,
          suggestBackupKeybox: true,
          message: `Lock unreachable (battery ${device.batteryLevel}%). Use backup key box or contact on-call PM.`,
        }
      }
      return { ok: true, unlocked: true, message: `Unlocked ${device.name} remotely.` }
    },
    [smartLocks]
  )

  const triggerRemoteUnlock = React.useCallback(
    (lockId: string) => {
      const device = smartLocks.find((l) => l.resourceId === lockId)
      if (backendConnectedRef.current) {
        void triggerRemoteUnlockAsync(lockId)
      }
      if (!device) {
        return { ok: false, message: "Smart lock not found." }
      }
      if (device.batteryLevel !== null && device.batteryLevel <= 10) {
        if (!backendConnectedRef.current) {
          toast.add({
            title: `Remote unlock failed (${device.name})`,
            description: `Battery critical at ${device.batteryLevel}%. Showing backup key box fallback.`,
            type: "error",
          })
        }
        return {
          ok: false,
          message: `Lock unreachable (battery ${device.batteryLevel}%). Use backup key box or contact on-call PM.`,
        }
      }
      if (!backendConnectedRef.current) {
        toast.add({
          title: `Door unlocked · ${device.name}`,
          description: "Verified via smart lock read-back (relocks in 10s).",
          type: "success",
        })
      }
      return { ok: true, message: `Unlocked ${device.name} remotely.` }
    },
    [smartLocks, triggerRemoteUnlockAsync]
  )

  const grantCaseConsent = React.useCallback(
    async (
      caseId: string,
      payload: {
        reservationResourceId: string
        kind: "entry" | "move" | "fallback_booking" | "contact"
        termsSummary: string
        attendedOnly?: boolean
      }
    ): Promise<boolean> => {
      if (!backendConnectedRef.current) {
        toast.add({
          title: "Consent recorded locally",
          description: payload.termsSummary,
          type: "success",
        })
        return true
      }
      try {
        const res = await postCaseConsent(caseId, payload)
        if (res.case) upsertCaseRecord(res.case)
        toast.add({
          title: "Consent recorded",
          description: payload.termsSummary,
          type: "success",
        })
        return true
      } catch (err) {
        toast.add({
          title: "Consent failed",
          description: err instanceof Error ? err.message : "Could not record consent.",
          type: "error",
        })
        return false
      }
    },
    [upsertCaseRecord]
  )

  const startCallSession = React.useCallback(
    async (payload: {
      reservationId: string
      callKind: CallKind
      initiatedBy: "guest" | "operator"
      cameraEnabled?: boolean
      caseId?: string
      language?: string
    }): Promise<CreateCallSessionResponse | null> => {
      if (!backendConnectedRef.current) return null
      try {
        const res = await postCreateVoiceSession(payload)
        if (res.session) upsertCallSession(res.session)
        return res
      } catch (err) {
        toast.add({
          title: "Call setup failed",
          description: err instanceof Error ? err.message : "Could not connect voice session.",
          type: "error",
        })
        return null
      }
    },
    [upsertCallSession]
  )

  const acceptCallSession = React.useCallback(
    async (sessionId: string, operatorId = "Lena Hartmann"): Promise<{ wsUrl: string } | null> => {
      if (!backendConnectedRef.current) return null
      try {
        const res = await postAcceptVoiceSession(sessionId, operatorId)
        upsertCallSession({ sessionId, status: res.status, operatorId: res.operatorId })
        return { wsUrl: res.wsUrl }
      } catch (err) {
        toast.add({
          title: "Could not accept call",
          description: err instanceof Error ? err.message : "Try again.",
          type: "error",
        })
        return null
      }
    },
    [upsertCallSession]
  )

  const declineCallSession = React.useCallback(
    async (sessionId: string, fallbackToAi = true) => {
      if (!backendConnectedRef.current) return
      try {
        const res = await postDeclineVoiceSession(sessionId, fallbackToAi)
        upsertCallSession({ sessionId, status: res.status })
      } catch {
        // Ignore
      }
    },
    [upsertCallSession]
  )

  const handoffCallSession = React.useCallback(
    async (
      sessionId: string,
      reason: "guest_requested" | "operator_takeover" = "guest_requested",
      operatorId = "Lena Hartmann"
    ) => {
      if (!backendConnectedRef.current) return
      try {
        const res = await postHandoffVoiceSession(sessionId, reason, operatorId)
        upsertCallSession({ sessionId, status: res.status, operatorId: res.operatorId })
        if (res.status === "handoff_ringing") {
          toast.add({ title: "Ringing the duty operator" })
        }
      } catch (err) {
        toast.add({
          title: "Transfer failed",
          description: err instanceof Error ? err.message : "Could not request human handoff.",
          type: "error",
        })
      }
    },
    [upsertCallSession]
  )

  const value = React.useMemo<ArbioStoreValue>(
    () => ({
      snapshotAt,
      backendConnected,
      bootstrapLoaded,
      bootstrapFailed,
      units,
      smartLocks,
      accessCodes,
      reservations,
      conversations,
      jobs,
      knowledge,
      people,
      emails,
      situations,
      cases,
      ownerApprovals,
      ownerMessages,
      guestEntryConsents,
      personas,
      activeCalls,
      copilotCardsByConv,
      claimWarningsByConv,
      callTranscriptsBySession,
      callKeyframesBySession,
      agentRunsByReservation,
      readNotificationIds,
      acknowledgedCleanerAlertIds,
      planningEventSeq,
      investigationEventSeq,
      lastInvestigationEvent,
      markNotificationRead,
      markAllNotificationsRead,
      toggleCleanerAlertAcknowledged,
      updateSmartLockBattery,
      sendGuestMessage,
      sendGuestVoiceNote,
      sendAgentMessage,
      generateCopilotDraft,
      markConversationRead,
      createCase,
      updateCaseStatus,
      updateCasePriority,
      updateCaseDetails,
      addCaseComment,
      addJobComment,
      reassignCaseTeam,
      toggleCaseTask,
      addCaseTask,
      recordCaseDecision,
      simulateNextEvent,
      toggleJobChecklist,
      refreshBootstrap,
      acceptVendorJob,
      startVendorJob,
      declineVendorJob,
      reportVendorTimeOff,
      decideServerTicket,
      releaseCaseToAi,
      submitVendorEstimate,
      requestVendorEntry,
      respondGuestEntryConsent,
      completeHandoverTicket,
      completeJob,
      flagJobBlocker,
      respondOwnerApproval,
      sendOwnerMessage,
      triggerRemoteUnlock,
      triggerRemoteUnlockAsync,
      grantCaseConsent,
      startCallSession,
      acceptCallSession,
      declineCallSession,
      handoffCallSession,
    }),
    [
      snapshotAt,
      backendConnected,
      bootstrapLoaded,
      bootstrapFailed,
      units,
      smartLocks,
      accessCodes,
      reservations,
      conversations,
      jobs,
      knowledge,
      people,
      emails,
      situations,
      cases,
      ownerApprovals,
      ownerMessages,
      guestEntryConsents,
      personas,
      activeCalls,
      copilotCardsByConv,
      claimWarningsByConv,
      callTranscriptsBySession,
      callKeyframesBySession,
      agentRunsByReservation,
      readNotificationIds,
      acknowledgedCleanerAlertIds,
      planningEventSeq,
      investigationEventSeq,
      lastInvestigationEvent,
      markNotificationRead,
      markAllNotificationsRead,
      toggleCleanerAlertAcknowledged,
      updateSmartLockBattery,
      sendGuestMessage,
      sendGuestVoiceNote,
      sendAgentMessage,
      generateCopilotDraft,
      markConversationRead,
      createCase,
      updateCaseStatus,
      updateCasePriority,
      updateCaseDetails,
      addCaseComment,
      addJobComment,
      reassignCaseTeam,
      toggleCaseTask,
      addCaseTask,
      recordCaseDecision,
      simulateNextEvent,
      toggleJobChecklist,
      refreshBootstrap,
      acceptVendorJob,
      startVendorJob,
      declineVendorJob,
      reportVendorTimeOff,
      decideServerTicket,
      releaseCaseToAi,
      submitVendorEstimate,
      requestVendorEntry,
      respondGuestEntryConsent,
      completeHandoverTicket,
      completeJob,
      flagJobBlocker,
      respondOwnerApproval,
      sendOwnerMessage,
      triggerRemoteUnlock,
      triggerRemoteUnlockAsync,
      grantCaseConsent,
      startCallSession,
      acceptCallSession,
      declineCallSession,
      handoffCallSession,
    ]
  )

  return <ArbioStoreContext.Provider value={value}>{children}</ArbioStoreContext.Provider>
}

export function useArbioStore() {
  const ctx = React.useContext(ArbioStoreContext)
  if (!ctx) throw new Error("useArbioStore must be used inside ArbioStoreProvider")
  return ctx
}
