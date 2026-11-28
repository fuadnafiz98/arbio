import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  ArrowRightIcon,
  BellIcon,
  BoltIcon,
  BotIcon,
  CheckIcon,
  CircleCheckIcon,
  InfoIcon,
  PhoneIcon,
  SendIcon,
  Settings2Icon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@workspace/ui/components/sheet"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter } from "@/components/segmented-filter"
import { formatUnitAddress } from "@/components/teams/team-helpers"
import { TeamsShell } from "@/components/teams/teams-shell"
import { useArbioStore } from "@/data/store"
import type {
  AccessCode,
  ArbioUnit,
  CaseRecord,
  KnowledgeEntry,
  PersonRecord,
  SmartLockDevice,
} from "@/data/types"

type CityFilter = "all" | "Berlin" | "Vienna"
type StatusFilter = "active" | "done"

const CITY_OPTIONS = [
  { value: "all", label: "All" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
] as const

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "done", label: "Done" },
] as const

const BLOCKER_CHIPS = [
  "Part arrives Monday",
  "Need owner approval > €500",
  "Boiler room locked / Hausverwaltung",
  "Guest not home",
] as const

const OPS_AI_QUICK_TOPICS = [
  { id: "access", label: "Access & key box" },
  { id: "manual", label: "Boiler / hardware guide" },
  { id: "pm", label: "On-call PM phone" },
  { id: "rules", label: "Weekend rules" },
] as const

interface TechChecklistItem {
  label: string
  done: boolean
}

interface UnifiedTechJob {
  id: string
  source: "store" | "case"
  storeJobId?: number
  linkedCaseId?: string
  linkedTaskId?: string
  linkedLockId?: string
  priority: "urgent" | "high" | "normal"
  status: "not_started" | "in_progress" | "blocked" | "finished"
  title: string
  unitResourceId: string
  city: "Berlin" | "Vienna"
  scheduledLabel: string
  assignee: string
  notes?: string | null
  alreadyChecked: string[]
  checklist: TechChecklistItem[]
  blocker?: string | null
  finishedAtLabel?: string | null
}

interface OpsAiMessage {
  id: string
  role: "ai" | "tech"
  text: string
  phone?: { label: string; number: string }
}

interface SynthJobOverride {
  status?: "not_started" | "in_progress" | "blocked" | "finished"
  checklist?: TechChecklistItem[]
  blocker?: string | null
  note?: string
  finishedAtLabel?: string
}

function getPhoneNumber(person?: PersonRecord): string | null {
  const phone = person?.contacts?.find((c) => c.type === "phone")?.value
  return phone ?? null
}

function getUnitPrimaryLock(
  unit: ArbioUnit | undefined,
  smartLocks: SmartLockDevice[]
): SmartLockDevice | undefined {
  if (!unit) return undefined
  const unitLocks = smartLocks.filter((l) => unit.lockIds.includes(l.resourceId))
  return (
    unitLocks.find((l) => l.deviceKind === "lock" || l.batteryLevel !== null) ?? unitLocks[0]
  )
}

function getUnitActiveCode(
  unit: ArbioUnit | undefined,
  accessCodes: AccessCode[],
  smartLocks: SmartLockDevice[]
): { code: string; lockName: string } | null {
  if (!unit) return null
  const lockIds = new Set(unit.lockIds)
  const matching = accessCodes.filter(
    (c) => lockIds.has(c.smartLockResourceId) && c.status !== "expired"
  )
  const preferred =
    matching.find((c) => c.status === "active") ?? matching[0]
  if (!preferred) return null
  const lock = smartLocks.find((l) => l.resourceId === preferred.smartLockResourceId)
  return {
    code: preferred.code,
    lockName: lock?.name ?? "Keypad",
  }
}

function getBackupAccessSummary(unit?: ArbioUnit): string {
  if (!unit) return "Check with on-call PM for physical key access."
  if (unit.resourceId === "unt-04d1cfc2733a") {
    return "Backup key box in courtyard bike room · Code 1937"
  }
  if (unit.propertyName.toLowerCase().includes("lindenhof")) {
    return "Courtyard bike room (left side) holds apartment backup key boxes. Sophie Wendt has spare master set."
  }
  if (unit.propertyName.toLowerCase().includes("kanalblick")) {
    return "Building keypad (Siedle): 4471# (rotates 1st of month). Key boxes in bike room."
  }
  if (unit.resourceId === "unt-cab3955b7c25") {
    return "KeyPoint locker inside corner Trafik (Mon–Sat 06–19). Call owner Herr Lechner (Top 9) before entering."
  }
  if (unit.propertyName.toLowerCase().includes("hofgarten")) {
    return "Smart keypad on building & unit doors. Backup key box on unit floor; Katharina holds office spares."
  }
  return "Backup key box available via local Field Ops."
}

function buildOpsAiAnswer(
  topicOrPrompt: string,
  job: UnifiedTechJob | null,
  ctx: {
    unit?: ArbioUnit
    lock?: SmartLockDevice
    activeCode: { code: string; lockName: string } | null
    people: PersonRecord[]
    knowledge: KnowledgeEntry[]
    linkedCase?: CaseRecord
  }
): Omit<OpsAiMessage, "id" | "role"> {
  const lower = topicOrPrompt.toLowerCase()
  const isVienna = (ctx.unit?.city ?? job?.city) === "Vienna"

  const sophie = ctx.people.find((p) => p.name.includes("Sophie Wendt"))
  const jonas = ctx.people.find((p) => p.name.includes("Jonas Albrecht"))
  const katharina = ctx.people.find((p) => p.name.includes("Katharina Gruber"))
  const marek = ctx.people.find((p) => p.name.includes("Marek Nowak"))
  const kowalczyk = ctx.people.find((p) => p.name.includes("Kowalczyk"))
  const wagner = ctx.people.find((p) => p.name.includes("Wagner"))

  if (
    lower.includes("team") ||
    lower.includes("own") ||
    lower.includes("assign") ||
    lower.includes("responsible") ||
    lower.includes("lead")
  ) {
    const ownerTeam = ctx.linkedCase?.ownerTeam ?? "Maintenance"
    const accountableLead =
      ctx.linkedCase?.accountableLead ?? (isVienna ? "Katharina Gruber" : "Lena Richter")
    const fieldPartner = job?.assignee ?? (isVienna ? "Installateur Wagner" : "Sophie Wendt")
    const escalationPhone = isVienna
      ? getPhoneNumber(katharina) ?? "+43 000 678 5589"
      : getPhoneNumber(sophie) ?? "+49 171 39200 53"
    return {
      text: `Job ownership for ${ctx.unit?.name ?? job?.title ?? "this job"}: ${ownerTeam} owns execution (assigned to ${fieldPartner}). ${accountableLead} (Guest Communication) remains accountable for guest updates until the fix is confirmed. Escalation lead on call: ${isVienna ? "Katharina Gruber (PM Vienna)" : "Sophie Wendt (Field Ops Berlin) / Jonas Albrecht (PM)"}.`,
      phone: {
        label: isVienna ? "Call Katharina Gruber (PM Vienna)" : "Call Sophie Wendt (Field Ops Berlin)",
        number: escalationPhone,
      },
    }
  }

  if (
    lower.includes("pm") ||
    lower.includes("phone") ||
    lower.includes("call") ||
    lower.includes("contact") ||
    lower.includes("who")
  ) {
    if (isVienna) {
      const phone = getPhoneNumber(katharina) ?? "+43 000 678 5589"
      const wagnerPhone = getPhoneNumber(wagner) ?? "+43 000 568 2383"
      return {
        text: `Vienna weekend PM on call: Katharina Gruber (${phone}). Plumbing/heating backup: Installateur Wagner (${wagnerPhone}, Sat 08–12). Note: Stefan Huber is offline on weekends.`,
        phone: { label: "Call Katharina Gruber (PM Vienna)", number: phone },
      }
    }
    const sophiePhone = getPhoneNumber(sophie) ?? "+49 171 39200 53"
    const jonasPhone = getPhoneNumber(jonas) ?? "+49 171 39200 55"
    const marekPhone = getPhoneNumber(marek) ?? "+49 30 23125 192"
    return {
      text: `Berlin weekend Field Ops lead: Sophie Wendt (${sophiePhone}) — has car & spare key box. PM escalation: Jonas Albrecht (${jonasPhone}). Night desk (23:00–07:00): Marek Nowak (${marekPhone}).`,
      phone: { label: "Call Sophie Wendt (Field Ops Berlin)", number: sophiePhone },
    }
  }

  if (
    lower.includes("access") ||
    lower.includes("key") ||
    lower.includes("code") ||
    lower.includes("lock") ||
    lower.includes("door")
  ) {
    const codeLine = ctx.activeCode
      ? `Active keypad code (${ctx.activeCode.lockName}): ${ctx.activeCode.code}.`
      : "No active digital keypad code on file for this unit."
    const batteryLine =
      ctx.lock && ctx.lock.batteryLevel !== null
        ? ` Smart lock battery: ${ctx.lock.batteryLevel}% (${ctx.lock.batteryLevel <= 15 ? "CRITICAL — use 4× AA inside the door lock, not outside keypad" : "OK"}).`
        : ""
    return {
      text: `${codeLine}${batteryLine} ${getBackupAccessSummary(ctx.unit)}`,
      phone: isVienna
        ? { label: "Call Katharina Gruber", number: getPhoneNumber(katharina) ?? "+43 000 678 5589" }
        : { label: "Call Sophie Wendt", number: getPhoneNumber(sophie) ?? "+49 171 39200 53" },
    }
  }

  if (
    lower.includes("boiler") ||
    lower.includes("manual") ||
    lower.includes("heat") ||
    lower.includes("f.28") ||
    lower.includes("smoke") ||
    lower.includes("hardware") ||
    lower.includes("washing")
  ) {
    if (job?.unitResourceId === "unt-a80ad179fd0b" || lower.includes("f.28") || lower.includes("boiler")) {
      const kowPhone = getPhoneNumber(kowalczyk) ?? "+49 30 23125 986"
      return {
        text: `Vaillant ecoTEC (Bj. 2009, Loft 31): F.28 = ignition failure. Guest already tried reset and F.28 returned within 2h. Do NOT promise same-day fix until ignition part is confirmed. Owner replacement quote (4,380 EUR) is pending. Weekend heating partner: Haustechnik Kowalczyk (180 EUR call-out).`,
        phone: { label: "Call Haustechnik Kowalczyk", number: kowPhone },
      }
    }
    if (job?.unitResourceId === "unt-6afae923ccc8" || lower.includes("front") || lower.includes("central")) {
      return {
        text: `Lindenhof Front Building (flats 11 & 21) runs on central gas heating managed by HV Brandl — Arbio has NO basement boiler room key and must NOT touch central controls. Check staircase notice and call HV Brandl weekend emergency line.`,
        phone: { label: "Call HV Brandl Emergency", number: "+49 30 23125 299" },
      }
    }
    if (job?.unitResourceId === "unt-7c8c5824772c" || lower.includes("smoke")) {
      const kathPhone = getPhoneNumber(katharina) ?? "+43 000 678 5589"
      return {
        text: `Hofgarten Ei Electronics smoke detectors have sealed 10-year batteries (installed 2016) — battery cannot be swapped. Short beep every 40s = replace whole unit. 2 spares are in the Vienna office (Mariahilfer Straße).`,
        phone: { label: "Call Katharina Gruber", number: kathPhone },
      }
    }
    const matchingKb = ctx.knowledge.find(
      (k) =>
        k.tags.includes("technical") &&
        (ctx.unit?.propertyName &&
          k.title.toLowerCase().includes(ctx.unit.propertyName.split(" ")[0].toLowerCase()))
    )
    if (matchingKb) {
      return {
        text: `${matchingKb.title}: ${matchingKb.bodyMarkdown.replace(/\n+/g, " ").slice(0, 260)}`,
      }
    }
    return {
      text: `Log meter/fault code, capture a quick photo of the unit sticker before ordering parts, and flag any spend above €250–€500 to Property Management so owner approval goes out immediately.`,
    }
  }

  // Weekend rules / default
  const pmPhone = isVienna
    ? getPhoneNumber(katharina) ?? "+43 000 678 5589"
    : getPhoneNumber(sophie) ?? "+49 171 39200 53"
  return {
    text: `Saturday field rules: (1) Never contact property owners directly — route quotes > €500 through PM. (2) Don't touch HV Brandl central building heating. (3) If a repair slips past today, tap "Need Parts / Blocker" right away so Guest Ops can hold a warm backup unit.`,
    phone: {
      label: isVienna ? "Call Katharina Gruber (PM)" : "Call Sophie Wendt (Field Ops)",
      number: pmPhone,
    },
  }
}

const TECH_STATE_STORAGE_KEY = "arbio-tech-state-v1"

interface PersistedTechState {
  swappedLockIds?: string[]
  acknowledgedCaseIds?: string[]
  synthOverrides?: Record<string, SynthJobOverride>
}

function loadPersistedTechState(): PersistedTechState {
  if (typeof window === "undefined") return {}
  try {
    const raw = window.localStorage.getItem(TECH_STATE_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as PersistedTechState
    return parsed && typeof parsed === "object" ? parsed : {}
  } catch {
    return {}
  }
}

export function TeamTechnicianPage() {
  const {
    cases,
    jobs,
    units,
    smartLocks,
    accessCodes,
    people,
    knowledge,
    toggleJobChecklist,
    completeJob,
    flagJobBlocker,
    recordCaseDecision,
    toggleCaseTask,
    updateCasePriority,
    updateSmartLockBattery,
    triggerRemoteUnlock,
  } = useArbioStore()

  const [cityFilter, setCityFilter] = React.useState<CityFilter>("all")
  const [statusFilter, setStatusFilter] = React.useState<StatusFilter>("active")
  const [swappedLockIds, setSwappedLockIds] = React.useState<Set<string>>(
    () => new Set(loadPersistedTechState().swappedLockIds ?? [])
  )
  const [acknowledgedCaseIds, setAcknowledgedCaseIds] = React.useState<Set<string>>(
    () => new Set(loadPersistedTechState().acknowledgedCaseIds ?? [])
  )
  const [synthOverrides, setSynthOverrides] = React.useState<Record<string, SynthJobOverride>>(
    () => loadPersistedTechState().synthOverrides ?? {}
  )
  const [unlockFeedback, setUnlockFeedback] = React.useState<
    Record<string, { ok: boolean; message: string }>
  >({})

  React.useEffect(() => {
    if (typeof window === "undefined") return
    try {
      window.localStorage.setItem(
        TECH_STATE_STORAGE_KEY,
        JSON.stringify({
          swappedLockIds: Array.from(swappedLockIds),
          acknowledgedCaseIds: Array.from(acknowledgedCaseIds),
          synthOverrides,
        })
      )
    } catch {
      // Ignore storage quota errors
    }
  }, [swappedLockIds, acknowledgedCaseIds, synthOverrides])

  // Blocker Sheet state
  const [blockerTarget, setBlockerTarget] = React.useState<UnifiedTechJob | null>(null)
  const [selectedBlockerChip, setSelectedBlockerChip] = React.useState<string>("")
  const [customBlockerNote, setCustomBlockerNote] = React.useState("")

  // Ops AI Quick-Help Sheet state
  const [aiTarget, setAiTarget] = React.useState<UnifiedTechJob | null>(null)
  const [aiMessagesByJob, setAiMessagesByJob] = React.useState<Record<string, OpsAiMessage[]>>({})
  const [aiInput, setAiInput] = React.useState("")

  // Optional quick completion note per job (inline, non-intrusive)
  const [completionNotes, setCompletionNotes] = React.useState<Record<string, string>>({})

  // Build unified maintenance job list: real store maintenance jobs + case-driven urgent field repairs
  const allTechJobs = React.useMemo<UnifiedTechJob[]>(() => {
    const list: UnifiedTechJob[] = []

    const cas02 = cases.find((c) => c.id === "CAS-02")
    const cas01 = cases.find((c) => c.id === "CAS-01")
    const cas04 = cases.find((c) => c.id === "CAS-04")
    const cas06 = cases.find((c) => c.id === "CAS-06")
    const cas11 = cases.find((c) => c.id === "CAS-11")

    const lock11 = smartLocks.find((l) => l.resourceId === "sml-a8eb8ee4c426")
    const lock11Swapped =
      swappedLockIds.has("sml-a8eb8ee4c426") ||
      (lock11?.batteryLevel !== null && (lock11?.batteryLevel ?? 0) > 15)

    // 1. Synthesized urgent job: Smart Lock 9% battery swap (Lindenhof Studio 11)
    if (cas02) {
      const id = "synth-lock-11"
      const ov = synthOverrides[id]
      const defaultChecklist: TechChecklistItem[] = [
        { label: "Open inside lock cover (not outside keypad) & remove old batteries", done: lock11Swapped },
        { label: "Install 4× fresh AA batteries & verify 100% online", done: lock11Swapped },
        { label: "Test Daniel Okafor's access code & confirm bike room key box 1937", done: lock11Swapped },
      ]
      const status: UnifiedTechJob["status"] =
        ov?.status ?? (lock11Swapped || cas02.status === "resolved" ? "finished" : "not_started")
      list.push({
        id,
        source: "case",
        linkedCaseId: "CAS-02",
        linkedTaskId: "t-02-1",
        linkedLockId: "sml-a8eb8ee4c426",
        priority: "urgent",
        status,
        title: "Swap 4× AA smart lock batteries (9% critical)",
        unitResourceId: "unt-04d1cfc2733a",
        city: "Berlin",
        scheduledLabel: "Before 18:00 · Arrival 23:30",
        assignee: "Sophie Wendt",
        notes: ov?.note ?? "Guest Daniel Okafor lands late from Lagos. Prevent midnight lockout.",
        alreadyChecked: [
          "Smart lock sml-a8eb8ee4c426 reported 9% battery at 09:58 (4× AA go inside lock, not outside keypad)",
          "Backup key box in courtyard bike room — code 1937",
          "Unit is also in Front Building (CAS-04) — check radiators while inside",
        ],
        checklist: ov?.checklist ?? defaultChecklist,
        blocker: ov?.blocker ?? null,
        finishedAtLabel: ov?.finishedAtLabel ?? (status === "finished" ? "Swapped" : null),
      })
    }

    // 2. Synthesized urgent job: Gas Boiler F.28 (Lindenhof Loft 31)
    if (cas01) {
      const id = "synth-boiler-31"
      const ov = synthOverrides[id]
      const defaultChecklist: TechChecklistItem[] = [
        { label: "Read Vaillant ecoTEC F.28 ignition fault & gas valve pressure", done: false },
        { label: "Confirm if repairable today or if part arrives Monday", done: false },
        { label: "Send warmth ETA to PM Jonas / Sophie (2yo child in flat)", done: false },
      ]
      const status: UnifiedTechJob["status"] =
        ov?.status ?? (cas01.status === "resolved" ? "finished" : "in_progress")
      list.push({
        id,
        source: "case",
        linkedCaseId: "CAS-01",
        linkedTaskId: "t-01-1",
        priority: "urgent",
        status,
        title: "Gas boiler F.28 — no heating or hot water (15°C)",
        unitResourceId: "unt-a80ad179fd0b",
        city: "Berlin",
        scheduledLabel: "Today 16:00 · Emergency",
        assignee: "Haustechnik Kowalczyk",
        notes: ov?.note ?? "180 EUR weekend call-out. Boiler Bj. 2009 — replacement quote 4,380 EUR pending.",
        alreadyChecked: [
          "Guest Anna Zielińska already reset boiler once — F.28 returned within 2 hours",
          "Electric space heater is running in living room; roof bedroom still 15°C",
          "Do NOT promise full fix before confirming ignition part stock",
        ],
        checklist: ov?.checklist ?? defaultChecklist,
        blocker: ov?.blocker ?? null,
        finishedAtLabel: ov?.finishedAtLabel ?? null,
      })
    }

    // 3. Synthesized urgent job: Front Building Central Heating Check (Lindenhof Balcony 21)
    if (cas04) {
      const id = "synth-heating-front"
      const ov = synthOverrides[id]
      const defaultChecklist: TechChecklistItem[] = [
        { label: "Check Lindenhof Front Building staircase for HV Brandl notice", done: false },
        { label: "Confirm cold pipes / radiator state (do NOT alter central boiler)", done: false },
        { label: "Call HV Brandl weekend emergency line (030 23125 299) & log ref", done: false },
      ]
      const status: UnifiedTechJob["status"] =
        ov?.status ?? (cas04.status === "resolved" ? "finished" : "not_started")
      list.push({
        id,
        source: "case",
        linkedCaseId: "CAS-04",
        linkedTaskId: "t-04-1",
        priority: "urgent",
        status,
        title: "Front Building central heating & hot water check",
        unitResourceId: "unt-6afae923ccc8",
        city: "Berlin",
        scheduledLabel: "Today 11:00 · Building",
        assignee: "Sophie Wendt",
        notes: ov?.note ?? "Building-wide outage affecting Balcony 21 + tonight's Studio 11 arrival.",
        alreadyChecked: [
          "Guest Sarah Whitfield ran shower 5 min — still ice cold; radiators cold too",
          "HV Brandl controls central boiler — Arbio has no basement key; do not touch controls",
        ],
        checklist: ov?.checklist ?? defaultChecklist,
        blocker: ov?.blocker ?? null,
        finishedAtLabel: ov?.finishedAtLabel ?? null,
      })
    }

    // 4. Synthesized urgent job (Vienna): Smoke detector replacement (Hofgarten Family 7)
    if (cas06) {
      const id = "synth-smoke-top7"
      const ov = synthOverrides[id]
      const defaultChecklist: TechChecklistItem[] = [
        { label: "Pick up spare Ei Electronics detector (Vienna office / Katharina)", done: false },
        { label: "Twist faulty 2016 detector off ceiling in kids room & fit new unit", done: false },
        { label: "Run test beep & confirm quiet before Berger family arrives", done: false },
      ]
      const status: UnifiedTechJob["status"] =
        ov?.status ?? (cas06.status === "resolved" ? "finished" : "not_started")
      list.push({
        id,
        source: "case",
        linkedCaseId: "CAS-06",
        linkedTaskId: "t-06-3",
        priority: "urgent",
        status,
        title: "Replace beeping smoke detector (kids room)",
        unitResourceId: "unt-7c8c5824772c",
        city: "Vienna",
        scheduledLabel: "Today 13:30 · Same-day turnover",
        assignee: "Installateur Wagner",
        notes: ov?.note ?? "10-year sealed Ei Electronics unit — replace entire detector.",
        alreadyChecked: [
          "Short beep every 40s since 03:12 (end-of-life fault on 2016 unit)",
          "Battery is sealed and cannot be changed — swap full detector",
          "Sync entry around Sauber & Co turnover cleaning (Dario Lukić)",
        ],
        checklist: ov?.checklist ?? defaultChecklist,
        blocker: ov?.blocker ?? null,
        finishedAtLabel: ov?.finishedAtLabel ?? null,
      })
    }

    // 5. Real store maintenance jobs (e.g. #31143390 Washing machine at Kanalblick Loft)
    for (const job of jobs) {
      if (job.department !== "maintenance") continue
      const unit = units.find((u) => u.resourceId === job.unitResourceId)
      const normalizedStatus: UnifiedTechJob["status"] =
        job.status === "finished"
          ? "finished"
          : job.status === "blocked"
            ? "blocked"
            : job.status === "in_progress"
              ? "in_progress"
              : "not_started"
      list.push({
        id: `store-job-${job.jobId}`,
        source: "store",
        storeJobId: job.jobId,
        priority: normalizedStatus === "blocked" ? "urgent" : "high",
        status: normalizedStatus,
        title: job.name,
        unitResourceId: job.unitResourceId,
        city: unit?.city === "Vienna" ? "Vienna" : "Berlin",
        scheduledLabel: job.scheduledDate
          ? `${job.scheduledDate}${job.scheduledTime ? ` · ${job.scheduledTime}` : ""}`
          : "Awaiting part ETA",
        assignee: job.assignees.join(", ") || "ElektroBlitz Berlin",
        notes: job.notes,
        alreadyChecked:
          job.alreadyChecked && job.alreadyChecked.length > 0
            ? job.alreadyChecked
            : ["Unit inventory marks washing machine out_of_order — confirm spare part before visit"],
        checklist: job.checklist ?? [
          { label: "Inspect appliance & confirm replacement part", done: normalizedStatus === "finished" },
          { label: "Run full test cycle & check drain seal", done: normalizedStatus === "finished" },
          { label: "Remove out-of-order sign & notify Ops", done: normalizedStatus === "finished" },
        ],
        blocker: job.blocker ?? null,
        finishedAtLabel: job.finishedAt ? job.finishedAt.slice(11, 16) : null,
      })
    }

    // 6. Synthesized Vienna specialist job: Pest inspection protocol (Stadtbahn Studio)
    if (cas11) {
      const id = "synth-pest-stadtbahn"
      const ov = synthOverrides[id]
      const defaultChecklist: TechChecklistItem[] = [
        { label: "Confirm entry slot with owner Herr Lechner (Top 9)", done: false },
        { label: "Inspect mattress seam & schedule 2-visit thermal treatment", done: false },
        { label: "Confirm unit clearance date with Katharina Gruber", done: false },
      ]
      const status: UnifiedTechJob["status"] =
        ov?.status ?? (cas11.status === "resolved" ? "finished" : "not_started")
      list.push({
        id,
        source: "case",
        linkedCaseId: "CAS-11",
        linkedTaskId: "t-11-2",
        priority: "high",
        status,
        title: "Suspected bed bugs — specialist inspection",
        unitResourceId: "unt-cab3955b7c25",
        city: "Vienna",
        scheduledLabel: "Pending owner entry · Studio blocked",
        assignee: "Schädlingsfrei Wien",
        notes: ov?.note ?? "Owner Herr Lechner (Top 9) must be present for entry. 2 visits, 14 days apart.",
        alreadyChecked: [
          "Studio blocked for tomorrow's guest (Mateusz Wójcik being relocated)",
          "Cleaner instructed NOT to enter before pest protocol",
          "Owner consent & presence required — coordinate via Katharina",
        ],
        checklist: ov?.checklist ?? defaultChecklist,
        blocker: ov?.blocker ?? null,
        finishedAtLabel: ov?.finishedAtLabel ?? null,
      })
    }

    return list
  }, [cases, jobs, smartLocks, swappedLockIds, synthOverrides, units])

  // Critical smart locks (battery <= 15% and not swapped yet)
  const criticalLocks = React.useMemo(() => {
    return smartLocks.filter((lock) => {
      if (lock.batteryLevel === null || lock.batteryLevel > 15) return false
      if (swappedLockIds.has(lock.resourceId)) return false
      const unit = units.find((u) => u.lockIds.includes(lock.resourceId))
      if (cityFilter !== "all" && unit && unit.city !== cityFilter) return false
      return true
    })
  }, [smartLocks, swappedLockIds, units, cityFilter])

  // Urgent maintenance/building dispatch alerts (CAS-01, CAS-04, plus any urgent maintenance/building open cases)
  const urgentDispatchCases = React.useMemo(() => {
    return cases.filter((cs) => {
      if (cs.status === "resolved") return false
      const isFieldEmergency =
        cs.id === "CAS-01" ||
        cs.id === "CAS-04" ||
        cs.id === "CAS-06" ||
        cs.scope === "building" ||
        (cs.priority === "urgent" && cs.ownerTeam === "Maintenance" && cs.id !== "CAS-02")
      if (!isFieldEmergency) return false
      if (cityFilter !== "all" && cs.city !== cityFilter) return false
      return true
    })
  }, [cases, cityFilter])

  // Blocked maintenance jobs
  const blockedTechJobs = React.useMemo(() => {
    return allTechJobs.filter((j) => {
      if (j.status !== "blocked") return false
      if (cityFilter !== "all" && j.city !== cityFilter) return false
      return true
    })
  }, [allTechJobs, cityFilter])

  // Filtered jobs for the main list
  const visibleJobs = React.useMemo(() => {
    return allTechJobs.filter((j) => {
      if (cityFilter !== "all" && j.city !== cityFilter) return false
      if (statusFilter === "active" && j.status === "finished") return false
      if (statusFilter === "done" && j.status !== "finished") return false
      return true
    })
  }, [allTechJobs, cityFilter, statusFilter])

  const activeCount = React.useMemo(
    () =>
      allTechJobs.filter(
        (j) => (cityFilter === "all" || j.city === cityFilter) && j.status !== "finished"
      ).length,
    [allTechJobs, cityFilter]
  )

  const doneCount = React.useMemo(
    () =>
      allTechJobs.filter(
        (j) => (cityFilter === "all" || j.city === cityFilter) && j.status === "finished"
      ).length,
    [allTechJobs, cityFilter]
  )

  const totalAlertCount =
    criticalLocks.length + urgentDispatchCases.length + blockedTechJobs.length

  const isCaseAcknowledged = React.useCallback(
    (cs: CaseRecord) =>
      acknowledgedCaseIds.has(cs.id) ||
      cs.timeline.some((t) => t.text.toLowerCase().includes("en route")),
    [acknowledgedCaseIds]
  )

  const handleMarkBatterySwapped = (lock: SmartLockDevice) => {
    const unit = units.find((u) => u.lockIds.includes(lock.resourceId))
    const linkedStoreJob = jobs.find(
      (j) =>
        j.department === "maintenance" &&
        unit &&
        j.unitResourceId === unit.resourceId &&
        j.status !== "finished"
    )

    if (linkedStoreJob) {
      completeJob(linkedStoreJob.jobId, `Replaced 4× AA batteries on ${lock.name} (100%)`)
    } else {
      recordCaseDecision(
        "CAS-02",
        `Replaced 4× AA batteries on ${lock.name} — battery restored to 100%`,
        "Sophie Wendt (Field Ops)"
      )
      const cas02 = cases.find((c) => c.id === "CAS-02")
      const lockTask = cas02?.tasks.find((t) => t.id === "t-02-1" && !t.done)
      if (lockTask) {
        toggleCaseTask("CAS-02", lockTask.id)
      }
    }

    updateSmartLockBattery(lock.resourceId, 100, "online")

    setSwappedLockIds((prev) => {
      const next = new Set(prev)
      next.add(lock.resourceId)
      return next
    })

    if (lock.resourceId === "sml-a8eb8ee4c426") {
      setSynthOverrides((prev) => ({
        ...prev,
        "synth-lock-11": {
          ...prev["synth-lock-11"],
          status: "finished",
          blocker: null,
          finishedAtLabel: "Just now",
          checklist: [
            { label: "Open inside lock cover (not outside keypad) & remove old batteries", done: true },
            { label: "Install 4× fresh AA batteries & verify 100% online", done: true },
            { label: "Test Daniel Okafor's access code & confirm bike room key box 1937", done: true },
          ],
        },
      }))
    }
  }

  const handleAcknowledgeCase = (cs: CaseRecord) => {
    const actor =
      cs.city === "Vienna"
        ? "Installateur Wagner (Field Ops)"
        : cs.id === "CAS-01"
          ? "Haustechnik Kowalczyk (Heating)"
          : "Sophie Wendt (Field Ops)"
    recordCaseDecision(cs.id, "Field technician acknowledged & en route to site", actor)
    setAcknowledgedCaseIds((prev) => {
      const next = new Set(prev)
      next.add(cs.id)
      return next
    })
  }

  const handleToggleChecklist = (job: UnifiedTechJob, index: number) => {
    if (job.status === "finished") return
    if (job.source === "store" && job.storeJobId !== undefined) {
      toggleJobChecklist(job.storeJobId, index)
      return
    }
    setSynthOverrides((prev) => {
      const currentList = prev[job.id]?.checklist ?? job.checklist
      const nextList = currentList.map((item, i) =>
        i === index ? { ...item, done: !item.done } : item
      )
      const currentStatus = prev[job.id]?.status ?? job.status
      return {
        ...prev,
        [job.id]: {
          ...prev[job.id],
          checklist: nextList,
          status: currentStatus === "not_started" ? "in_progress" : currentStatus,
        },
      }
    })
  }

  const handleMarkJobFixed = (job: UnifiedTechJob) => {
    const note = completionNotes[job.id]?.trim()
    if (job.source === "store" && job.storeJobId !== undefined) {
      completeJob(job.storeJobId, note)
      return
    }

    if (job.linkedLockId) {
      updateSmartLockBattery(job.linkedLockId, 100, "online")
      setSwappedLockIds((prev) => {
        const next = new Set(prev)
        next.add(job.linkedLockId!)
        return next
      })
    }

    if (job.linkedCaseId) {
      recordCaseDecision(
        job.linkedCaseId,
        `Marked fixed: ${job.title}${note ? ` · ${note}` : ""}`,
        `${job.assignee} (Field Tech)`,
        { silent: true }
      )
      if (job.linkedTaskId) {
        const linkedCase = cases.find((c) => c.id === job.linkedCaseId)
        const task = linkedCase?.tasks.find((t) => t.id === job.linkedTaskId && !t.done)
        if (task) toggleCaseTask(job.linkedCaseId, task.id)
      }
    }

    setSynthOverrides((prev) => ({
      ...prev,
      [job.id]: {
        ...prev[job.id],
        status: "finished",
        blocker: null,
        note: note || prev[job.id]?.note,
        finishedAtLabel: "Just now",
        checklist: job.checklist.map((item) => ({ ...item, done: true })),
      },
    }))

    toast.add({
      title: "Repair marked fixed",
      description: `${job.title} synced to Operations.`,
      type: "success",
    })
  }

  const handleUnlockDoor = (jobId: string, lock: SmartLockDevice, isSwapped: boolean) => {
    if (isSwapped) {
      const msg = `Unlocked ${lock.name} remotely (battery 100%, relocks in 10s).`
      toast.add({
        title: `Door unlocked · ${lock.name}`,
        description: "Verified via smart lock read-back (relocks in 10s).",
        type: "success",
      })
      setUnlockFeedback((prev) => ({ ...prev, [jobId]: { ok: true, message: msg } }))
      return
    }
    const res = triggerRemoteUnlock(lock.resourceId)
    setUnlockFeedback((prev) => ({ ...prev, [jobId]: res }))
  }

  const openBlockerSheet = (job: UnifiedTechJob) => {
    setBlockerTarget(job)
    setSelectedBlockerChip("")
    setCustomBlockerNote("")
  }

  const handleSubmitBlocker = (e: React.FormEvent) => {
    e.preventDefault()
    if (!blockerTarget) return
    const parts = [selectedBlockerChip, customBlockerNote.trim()].filter(Boolean)
    const reason = parts.join(" — ")
    if (!reason) return

    if (blockerTarget.source === "store" && blockerTarget.storeJobId !== undefined) {
      flagJobBlocker(blockerTarget.storeJobId, reason)
    } else {
      if (blockerTarget.linkedCaseId) {
        recordCaseDecision(
          blockerTarget.linkedCaseId,
          `Field blocker flagged (${blockerTarget.title}): ${reason}`,
          `${blockerTarget.assignee} (Field Tech)`
        )
        updateCasePriority(blockerTarget.linkedCaseId, "urgent")
      }
      setSynthOverrides((prev) => ({
        ...prev,
        [blockerTarget.id]: {
          ...prev[blockerTarget.id],
          status: "blocked",
          blocker: reason,
        },
      }))
      toast.add({
        title: "Blocker sent to Operations",
        description: reason,
        type: "error",
      })
    }

    setBlockerTarget(null)
    setSelectedBlockerChip("")
    setCustomBlockerNote("")
  }

  const openOpsAiSheet = (job: UnifiedTechJob) => {
    setAiTarget(job)
    setAiInput("")
    setAiMessagesByJob((prev) => {
      if (prev[job.id] && prev[job.id].length > 0) return prev
      const unit = units.find((u) => u.resourceId === job.unitResourceId)
      const lock = getUnitPrimaryLock(unit, smartLocks)
      const activeCode = getUnitActiveCode(unit, accessCodes, smartLocks)
      const linkedCase = job.linkedCaseId ? cases.find((c) => c.id === job.linkedCaseId) : undefined
      const initialReply = buildOpsAiAnswer("access", job, {
        unit,
        lock,
        activeCode,
        people,
        knowledge,
        linkedCase,
      })
      return {
        ...prev,
        [job.id]: [
          {
            id: `ai-init-${job.id}`,
            role: "ai",
            text: `Quick site brief for ${unit?.name ?? job.title}: ${initialReply.text}`,
            phone: initialReply.phone,
          },
        ],
      }
    })
  }

  const sendOpsAiQuery = (queryText: string) => {
    if (!aiTarget || !queryText.trim()) return
    const unit = units.find((u) => u.resourceId === aiTarget.unitResourceId)
    const lock = getUnitPrimaryLock(unit, smartLocks)
    const activeCode = getUnitActiveCode(unit, accessCodes, smartLocks)
    const linkedCase = aiTarget.linkedCaseId
      ? cases.find((c) => c.id === aiTarget.linkedCaseId)
      : undefined
    const reply = buildOpsAiAnswer(queryText, aiTarget, {
      unit,
      lock,
      activeCode,
      people,
      knowledge,
      linkedCase,
    })

    setAiMessagesByJob((prev) => {
      const existing = prev[aiTarget.id] ?? []
      const seq = existing.length + 1
      return {
        ...prev,
        [aiTarget.id]: [
          ...existing,
          { id: `u-${aiTarget.id}-${seq}`, role: "tech", text: queryText.trim() },
          {
            id: `a-${aiTarget.id}-${seq + 1}`,
            role: "ai",
            text: reply.text,
            phone: reply.phone,
          },
        ],
      }
    })
    setAiInput("")
  }

  const aiTargetUnit = aiTarget
    ? units.find((u) => u.resourceId === aiTarget.unitResourceId)
    : undefined

  return (
    <TeamsShell activeTab="technician" title="Technician">
      <div className="mx-auto w-full max-w-5xl space-y-6 px-4 py-5 pb-10 sm:px-6 md:py-6">
        {/* Compact Shift Header + Filter Bar */}
        <section aria-label="Technician shift controls" className="space-y-3.5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-xl font-semibold tracking-tight text-title sm:text-2xl">
                  Field Tech · Saturday Shift
                </h1>
                <Badge variant="secondary" className="rounded-full font-mono text-xs tabular-nums">
                  {activeCount} open · {doneCount} done
                </Badge>
              </div>
              <p className="text-base text-muted-foreground sm:text-sm">
                Sophie Wendt, Haustechnik Kowalczyk, ElektroBlitz, Wagner &amp; Schädlingsfrei
              </p>
            </div>

            {totalAlertCount > 0 && (
              <div className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-destructive-muted px-3 py-1.5 text-xs font-medium text-destructive">
                <BellIcon className="size-3.5 shrink-0" />
                <span className="tabular-nums">
                  {totalAlertCount} urgent {totalAlertCount === 1 ? "alert" : "alerts"}
                </span>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <SegmentedFilter
              ariaLabel="Filter repair jobs by city"
              value={cityFilter}
              onChange={setCityFilter}
              options={CITY_OPTIONS}
            />
            <SegmentedFilter
              ariaLabel="Filter repair jobs by status"
              value={statusFilter}
              onChange={setStatusFilter}
              options={STATUS_OPTIONS}
            />
          </div>
        </section>

        {/* URGENT DISPATCH ALERTS — Notification-heavy top stack */}
        {totalAlertCount > 0 && (
          <section aria-label="Urgent dispatch alerts" className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <BoltIcon className="size-4 shrink-0 text-destructive" />
                <h2 className="text-sm font-semibold tracking-wide text-title uppercase">
                  Urgent Dispatch Alerts
                </h2>
              </div>
              <span className="font-mono text-xs text-faint tabular-nums">Live sync</span>
            </div>

            <div className="space-y-2.5">
              {/* 1. Critical smart lock battery alerts */}
              {criticalLocks.map((lock) => {
                const unit = units.find((u) => u.lockIds.includes(lock.resourceId))
                return (
                  <div
                    key={lock.resourceId}
                    className="flex flex-col gap-3 rounded-2xl border border-destructive/25 bg-destructive-muted/60 p-4 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="flex min-w-0 items-start gap-3">
                      <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-xl bg-destructive text-white">
                        <TriangleAlertIcon className="size-4 shrink-0" />
                      </span>
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-base font-semibold text-title sm:text-sm">
                            Smart Lock {lock.batteryLevel}% — {unit?.name ?? lock.name}
                          </p>
                          <Badge variant="destructive" className="rounded-full font-mono tabular-nums">
                            {lock.batteryLevel}% Battery
                          </Badge>
                          <span className="text-xs text-muted-foreground">{unit?.city ?? "Berlin"}</span>
                        </div>
                        <p className="text-base text-foreground sm:text-sm">
                          Guest arrives at 23:30 tonight. Swap 4× AA inside the door lock before 18:00
                          (backup key box in bike room: <span className="font-mono font-medium">1937</span>).
                        </p>
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-2 sm:pl-3">
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="lg"
                        className="min-h-11 w-full bg-background sm:w-auto"
                        onClick={() => handleMarkBatterySwapped(lock)}
                      >
                        <CheckIcon className="size-4 shrink-0" />
                        Mark Battery Swapped
                      </Button>
                    </div>
                  </div>
                )
              })}

              {/* 2. Blocked maintenance job alerts */}
              {blockedTechJobs.map((job) => {
                const unit = units.find((u) => u.resourceId === job.unitResourceId)
                return (
                  <div
                    key={`alert-blk-${job.id}`}
                    className="flex flex-col gap-3 rounded-2xl border border-destructive/25 bg-destructive-muted/50 p-4 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="flex min-w-0 items-start gap-3">
                      <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-xl bg-destructive/15 text-destructive">
                        <TriangleAlertIcon className="size-4 shrink-0" />
                      </span>
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-base font-semibold text-title sm:text-sm">
                            Blocked · {unit?.name ?? job.title}
                          </p>
                          <Badge variant="destructive" className="rounded-full">
                            Blocked
                          </Badge>
                          <span className="text-xs text-muted-foreground">{job.city}</span>
                        </div>
                        <p className="text-base text-foreground sm:text-sm">
                          {job.blocker ?? "Blocker flagged on repair job — Ops notified."}
                        </p>
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-2 sm:pl-3">
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="lg"
                        className="min-h-11 w-full bg-background sm:w-auto"
                        onClick={() => openOpsAiSheet(job)}
                      >
                        <BotIcon className="size-4 shrink-0" />
                        Ask Ops AI
                      </Button>
                    </div>
                  </div>
                )
              })}

              {/* 3. Urgent maintenance & building cases (CAS-01, CAS-04, CAS-06...) */}
              {urgentDispatchCases.map((cs) => {
                const unit = units.find((u) => cs.unitResourceIds.includes(u.resourceId))
                const acknowledged = isCaseAcknowledged(cs)
                return (
                  <div
                    key={cs.id}
                    className={cn(
                      "flex flex-col gap-3 rounded-2xl border p-4 sm:flex-row sm:items-center sm:justify-between",
                      acknowledged
                        ? "border-border/70 bg-panel"
                        : "border-warning/35 bg-warning-muted/45"
                    )}
                  >
                    <div className="flex min-w-0 items-start gap-3">
                      <span
                        className={cn(
                          "mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-xl",
                          acknowledged
                            ? "bg-success-muted text-success"
                            : "bg-warning/20 text-warning"
                        )}
                      >
                        {acknowledged ? (
                          <CircleCheckIcon className="size-4 shrink-0" />
                        ) : (
                          <BoltIcon className="size-4 shrink-0" />
                        )}
                      </span>
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs text-faint">{cs.id}</span>
                          <p className="text-base font-semibold text-title sm:text-sm">
                            {unit?.name ?? cs.city} — {cs.title}
                          </p>
                          <Badge
                            variant={acknowledged ? "success" : "warning"}
                            className="rounded-full"
                          >
                            {acknowledged ? "En Route" : cs.slaLabel}
                          </Badge>
                        </div>
                        <p className="text-base text-muted-foreground sm:text-sm">
                          {cs.summary}
                        </p>
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-2 sm:pl-3">
                      {acknowledged ? (
                        <span className="inline-flex min-h-11 items-center gap-1.5 rounded-xl bg-success-muted px-3.5 text-sm font-medium text-success">
                          <CircleCheckIcon className="size-4 shrink-0" />
                          En Route · Logged
                        </span>
                      ) : (
                        <Button
                          type="button"
                          variant="tactile-soft"
                          size="lg"
                          className="min-h-11 w-full bg-background sm:w-auto"
                          onClick={() => handleAcknowledgeCase(cs)}
                        >
                          <ArrowRightIcon className="size-4 shrink-0" />
                          Acknowledge &amp; En Route
                        </Button>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        )}

        {/* MY REPAIR JOBS TODAY — Big thumb-friendly mobile-first cards */}
        <section aria-label="My repair jobs today" className="space-y-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Settings2Icon className="size-4 shrink-0 text-muted-foreground" />
              <h2 className="text-sm font-semibold tracking-wide text-title uppercase">
                My Repair Jobs Today
              </h2>
            </div>
            <span className="font-mono text-xs text-faint tabular-nums">
              {visibleJobs.length} {visibleJobs.length === 1 ? "job" : "jobs"}
            </span>
          </div>

          {visibleJobs.length === 0 ? (
            <div className="flex flex-col items-center gap-2.5 rounded-2xl bg-panel px-6 py-12 text-center">
              <CircleCheckIcon className="size-6 text-success" />
              <p className="text-base font-semibold text-title">
                {statusFilter === "active" ? "All caught up!" : "No finished repairs yet"}
              </p>
              <p className="max-w-sm text-base text-muted-foreground sm:text-sm">
                {statusFilter === "active"
                  ? "Every repair job in this city filter is done. Switch to Done to review completed work."
                  : "Completed repairs will appear here as soon as you tap Mark Fixed."}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {visibleJobs.map((job, idx) => {
                const unit = units.find((u) => u.resourceId === job.unitResourceId)
                const lock = getUnitPrimaryLock(unit, smartLocks)
                const activeCode = getUnitActiveCode(unit, accessCodes, smartLocks)
                const isLockSwapped = Boolean(lock && swappedLockIds.has(lock.resourceId))
                const effectiveBattery = lock
                  ? isLockSwapped
                    ? 100
                    : lock.batteryLevel
                  : null
                const isBatteryCritical =
                  effectiveBattery !== null && effectiveBattery <= 15
                const isDone = job.status === "finished"
                const isBlocked = job.status === "blocked"
                const isTopPrimaryActive = statusFilter === "active" && !isDone && idx === 0
                const feedback = unlockFeedback[job.id]
                const doneChecks = job.checklist.filter((c) => c.done).length
                const formattedAddress = formatUnitAddress(unit)

                const statusLabel =
                  job.status === "finished"
                    ? "Done"
                    : job.status === "blocked"
                      ? "Blocked"
                      : job.status === "in_progress"
                        ? "In progress"
                        : "Not started"

                const statusVariant =
                  job.status === "finished"
                    ? "success"
                    : job.status === "blocked"
                      ? "destructive"
                      : job.status === "in_progress"
                        ? "warning"
                        : "secondary"

                return (
                  <article
                    key={job.id}
                    className={cn(
                      "flex min-w-0 flex-col justify-between gap-4 rounded-2xl border bg-panel p-4 sm:p-5",
                      isBlocked
                        ? "border-destructive/35"
                        : isTopPrimaryActive
                          ? "border-border ring-1 ring-border/70"
                          : "border-border/70"
                    )}
                  >
                    <div className="min-w-0 space-y-4">
                      {/* Card Top Bar: Status Pill + Scheduled Time + City */}
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant={statusVariant} className="rounded-full">
                            {statusLabel}
                          </Badge>
                          <span className="font-mono text-xs text-muted-foreground tabular-nums">
                            {job.scheduledLabel}
                          </span>
                        </div>
                        <span className="shrink-0 rounded-full bg-background px-2.5 py-0.5 text-xs font-medium text-muted-foreground ring-1 ring-border/60">
                          {job.city}
                        </span>
                      </div>

                      {/* Apartment Name + Floor + Address + Repair Title */}
                      <div className="min-w-0 space-y-1.5">
                        <h3 className="text-lg font-semibold leading-snug text-title">
                          {unit?.name ?? job.title}
                        </h3>
                        <p className="text-base text-muted-foreground sm:text-sm">
                          {unit
                            ? `Floor ${unit.floor} · ${unit.locationInBuilding}${
                                formattedAddress && formattedAddress !== unit.city
                                  ? ` · ${formattedAddress}`
                                  : ""
                              }`
                            : formattedAddress || job.city}
                        </p>
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 pt-0.5">
                          <span className="text-base font-medium text-foreground sm:text-sm">
                            {job.title}
                          </span>
                          <span className="text-xs text-faint">· {job.assignee}</span>
                        </div>
                      </div>

                      {/* Door Access Strip */}
                      <div className="rounded-xl border border-border/70 bg-background p-3.5">
                        <div className="flex flex-wrap items-center justify-between gap-3">
                          <div className="min-w-0 space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                                Door Access
                              </span>
                              {effectiveBattery !== null && (
                                <Badge
                                  variant={isBatteryCritical ? "destructive" : "success"}
                                  className="rounded-full font-mono tabular-nums"
                                >
                                  {effectiveBattery}%{isLockSwapped ? " · New" : ""}
                                </Badge>
                              )}
                            </div>

                            {activeCode ? (
                              <p className="text-base text-foreground sm:text-sm">
                                Keypad code:{" "}
                                <span className="font-mono font-semibold tracking-wider text-title tabular-nums">
                                  {activeCode.code}
                                </span>
                                <span className="text-muted-foreground">
                                  {" "}
                                  ({activeCode.lockName})
                                </span>
                              </p>
                            ) : (
                              <p className="text-base text-foreground sm:text-sm">
                                {getBackupAccessSummary(unit)}
                              </p>
                            )}
                          </div>

                          {lock && (
                            <Button
                              type="button"
                              variant="tactile-soft"
                              size="lg"
                              className="min-h-11 w-full shrink-0 sm:w-auto"
                              onClick={() => handleUnlockDoor(job.id, lock, isLockSwapped)}
                            >
                              <BoltIcon className="size-4 shrink-0" />
                              Unlock Door
                            </Button>
                          )}
                        </div>

                        {feedback && (
                          <div
                            role="status"
                            className={cn(
                              "mt-2.5 flex items-start gap-2 rounded-lg px-3 py-2 text-base sm:text-sm",
                              feedback.ok
                                ? "bg-success-muted text-success"
                                : "bg-destructive-muted text-destructive"
                            )}
                          >
                            {feedback.ok ? (
                              <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
                            ) : (
                              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                            )}
                            <span className="min-w-0 flex-1">
                              {feedback.message}
                              {!feedback.ok && unit && (
                                <> — {getBackupAccessSummary(unit)}</>
                              )}
                            </span>
                          </div>
                        )}
                      </div>

                      {/* "Already checked — don't repeat" callout */}
                      {job.alreadyChecked.length > 0 && (
                        <div className="space-y-1.5 rounded-xl bg-background/80 p-3.5 ring-1 ring-border/60">
                          <div className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-title uppercase">
                            <InfoIcon className="size-3.5 shrink-0 text-muted-foreground" />
                            Already checked — don&apos;t repeat
                          </div>
                          <ul className="space-y-1 text-base text-muted-foreground sm:text-sm">
                            {job.alreadyChecked.map((note, noteIdx) => (
                              <li key={noteIdx} className="leading-snug">
                                • {note}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* Blocker Callout (if flagged) */}
                      {job.blocker && (
                        <div className="flex items-start gap-2.5 rounded-xl bg-destructive-muted p-3.5 text-base text-destructive sm:text-sm">
                          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                          <div className="min-w-0">
                            <p className="font-semibold">Blocker reported to Ops</p>
                            <p>{job.blocker}</p>
                          </div>
                        </div>
                      )}

                      {/* Big Touch-Friendly Checklist */}
                      <div className="space-y-2">
                        <div className="flex items-center justify-between text-xs text-muted-foreground">
                          <span className="font-semibold tracking-wide uppercase">
                            On-site steps
                          </span>
                          <span className="font-mono tabular-nums">
                            {doneChecks}/{job.checklist.length}
                          </span>
                        </div>
                        <div className="space-y-1.5">
                          {job.checklist.map((item, checkIdx) => (
                            <label
                              key={checkIdx}
                              className={cn(
                                "flex min-h-11 cursor-pointer items-center gap-3 rounded-xl bg-background px-3.5 py-2.5 ring-1 ring-border/50 transition-colors active:bg-panel/80",
                                isDone && "cursor-default opacity-80"
                              )}
                            >
                              <Checkbox
                                checked={item.done}
                                disabled={isDone}
                                onCheckedChange={() => handleToggleChecklist(job, checkIdx)}
                                className="size-5 shrink-0 sm:size-4"
                              />
                              <span
                                className={cn(
                                  "min-w-0 flex-1 text-base leading-snug text-foreground sm:text-sm",
                                  item.done && "text-faint line-through"
                                )}
                              >
                                {item.label}
                              </span>
                            </label>
                          ))}
                        </div>
                      </div>
                    </div>

                    {/* Simple Footer Actions */}
                    {!isDone ? (
                      <div className="space-y-2.5 border-t border-border/60 pt-3.5">
                        <Input
                          name={`completion-note-${job.id}`}
                          aria-label={`Optional handover note for ${unit?.name ?? job.title}`}
                          value={completionNotes[job.id] ?? ""}
                          onChange={(e) =>
                            setCompletionNotes((prev) => ({
                              ...prev,
                              [job.id]: e.target.value,
                            }))
                          }
                          placeholder="Optional quick fix note (e.g. battery 100%, tested OK)…"
                          className="h-10 bg-background max-sm:text-base sm:h-9 sm:text-sm"
                        />

                        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                          <Button
                            type="button"
                            variant={isTopPrimaryActive ? "brand" : "tactile-soft"}
                            size="lg"
                            className="min-h-11 flex-1"
                            onClick={() => handleMarkJobFixed(job)}
                          >
                            <CheckIcon className="size-4 shrink-0" />
                            Mark Fixed
                          </Button>

                          <div className="grid grid-cols-2 gap-2 sm:flex sm:shrink-0">
                            <Button
                              type="button"
                              variant="outline"
                              size="lg"
                              className="min-h-11 bg-background"
                              onClick={() => openBlockerSheet(job)}
                            >
                              <TriangleAlertIcon className="size-4 shrink-0 text-destructive" />
                              Need Parts / Blocker
                            </Button>

                            <Button
                              type="button"
                              variant="ghost"
                              size="lg"
                              className="min-h-11"
                              onClick={() => openOpsAiSheet(job)}
                            >
                              <BotIcon className="size-4 shrink-0" />
                              Ask Ops AI
                            </Button>
                          </div>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-3.5 text-base text-success sm:text-sm">
                        <span className="inline-flex items-center gap-1.5 font-medium">
                          <CircleCheckIcon className="size-4 shrink-0" />
                          Fixed &amp; synced to Operations
                        </span>
                        <span className="font-mono text-xs text-faint tabular-nums">
                          {job.finishedAtLabel ?? "Done"}
                        </span>
                      </div>
                    )}
                  </article>
                )
              })}
            </div>
          )}
        </section>
      </div>

      {/* 1-Tap Report Blocker Sheet */}
      <Sheet
        open={blockerTarget !== null}
        onOpenChange={(open) => {
          if (!open) setBlockerTarget(null)
        }}
      >
        <SheetContent
          side="bottom"
          className="mx-auto max-h-[88dvh] max-w-lg rounded-t-2xl p-0"
        >
          <form onSubmit={handleSubmitBlocker} className="flex min-h-0 flex-col">
            <SheetHeader className="border-b border-border/70 px-5 pt-5 pb-4">
              <SheetTitle className="text-lg font-semibold text-title">
                Report Blocker or Missing Part
              </SheetTitle>
              <SheetDescription className="text-base text-muted-foreground sm:text-sm">
                {blockerTarget
                  ? `${units.find((u) => u.resourceId === blockerTarget.unitResourceId)?.name ?? blockerTarget.title} — alerts Property Management immediately.`
                  : "Alerts Property Management immediately."}
              </SheetDescription>
            </SheetHeader>

            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain px-5 py-4">
              <div className="space-y-2">
                <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  1-tap reason
                </p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {BLOCKER_CHIPS.map((chip) => {
                    const active = selectedBlockerChip === chip
                    return (
                      <button
                        key={chip}
                        type="button"
                        onClick={() =>
                          setSelectedBlockerChip((prev) => (prev === chip ? "" : chip))
                        }
                        className={cn(
                          "flex min-h-11 items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-left text-base font-medium transition-colors sm:text-sm",
                          active
                            ? "border-destructive bg-destructive-muted text-destructive"
                            : "border-border bg-background text-foreground hover:bg-panel"
                        )}
                      >
                        <span className="min-w-0 flex-1">{chip}</span>
                        {active && <CheckIcon className="size-4 shrink-0" />}
                      </button>
                    )
                  })}
                </div>
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="tech-blocker-custom-note"
                  className="block text-xs font-semibold tracking-wide text-muted-foreground uppercase"
                >
                  Extra detail (optional)
                </label>
                <Input
                  id="tech-blocker-custom-note"
                  name="blocker-note"
                  aria-label="Custom blocker note"
                  value={customBlockerNote}
                  onChange={(e) => setCustomBlockerNote(e.target.value)}
                  placeholder="e.g. Need Vaillant ignition board, guest agrees to space heater…"
                  className="h-11 bg-background max-sm:text-base sm:h-10 sm:text-sm"
                />
              </div>
            </div>

            <SheetFooter className="border-t border-border/70 px-5 pt-3 pb-[max(1rem,env(safe-area-inset-bottom))] sm:flex-row sm:justify-end">
              <Button
                type="button"
                variant="tactile-soft"
                size="lg"
                className="min-h-11"
                onClick={() => setBlockerTarget(null)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                variant="destructive"
                size="lg"
                className="min-h-11"
                disabled={!selectedBlockerChip && !customBlockerNote.trim()}
              >
                <TriangleAlertIcon className="size-4 shrink-0" />
                Send Blocker Alert
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>

      {/* Compact Ops AI Quick-Help Sheet */}
      <Sheet
        open={aiTarget !== null}
        onOpenChange={(open) => {
          if (!open) setAiTarget(null)
        }}
      >
        <SheetContent
          side="bottom"
          className="mx-auto flex max-h-[88dvh] max-w-lg flex-col rounded-t-2xl p-0"
        >
          <SheetHeader className="shrink-0 border-b border-border/70 px-5 pt-5 pb-3.5">
            <div className="flex items-center gap-2">
              <BotIcon className="size-4 shrink-0 text-title" />
              <SheetTitle className="text-lg font-semibold text-title">
                Ops AI Field Help
              </SheetTitle>
            </div>
            <SheetDescription className="text-base text-muted-foreground sm:text-sm">
              {aiTargetUnit
                ? `${aiTargetUnit.name} · Access codes, manuals, key box & on-call PM`
                : "Instant answers for access codes, manuals & on-call PM"}
            </SheetDescription>
          </SheetHeader>

          {/* Quick 1-tap topic pills */}
          <div className="shrink-0 border-b border-border/60 px-5 py-3">
            <div className="flex flex-wrap gap-2">
              {OPS_AI_QUICK_TOPICS.map((topic) => (
                <Button
                  key={topic.id}
                  type="button"
                  variant="tactile-soft"
                  size="sm"
                  className="min-h-9 rounded-full px-3"
                  onClick={() => sendOpsAiQuery(topic.label)}
                >
                  {topic.label}
                </Button>
              ))}
            </div>
          </div>

          {/* Messages */}
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-5 py-4">
            {aiTarget &&
              (aiMessagesByJob[aiTarget.id] ?? []).map((msg) => (
                <div
                  key={msg.id}
                  className={cn(
                    "space-y-2 rounded-2xl p-3.5 text-base sm:text-sm",
                    msg.role === "tech"
                      ? "ml-8 bg-title text-background"
                      : "mr-4 bg-panel text-foreground"
                  )}
                >
                  <p className="leading-relaxed">{msg.text}</p>
                  {msg.phone && (
                    <a
                      href={`tel:${msg.phone.number.replace(/\s+/g, "")}`}
                      className="inline-flex min-h-10 items-center gap-2 rounded-xl bg-background px-3 py-1.5 text-sm font-medium text-title ring-1 ring-border/70 hover:bg-muted"
                    >
                      <PhoneIcon className="size-4 shrink-0" />
                      <span>{msg.phone.label}</span>
                      <span className="font-mono text-xs text-muted-foreground tabular-nums">
                        {msg.phone.number}
                      </span>
                    </a>
                  )}
                </div>
              ))}
          </div>

          {/* Ask input */}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              sendOpsAiQuery(aiInput)
            }}
            className="flex shrink-0 items-center gap-2 border-t border-border/70 px-5 pt-3 pb-[max(1rem,env(safe-area-inset-bottom))]"
          >
            <Input
              name="ops-ai-question"
              aria-label="Ask Ops AI about access codes, boiler manual, or on-call phone"
              value={aiInput}
              onChange={(e) => setAiInput(e.target.value)}
              placeholder="Ask code, boiler error, key box, PM…"
              className="h-11 flex-1 bg-background max-sm:text-base sm:h-10 sm:text-sm"
            />
            <Button
              type="submit"
              variant="brand"
              size="lg"
              className="min-h-11 shrink-0"
              disabled={!aiInput.trim()}
            >
              <SendIcon className="size-4 shrink-0" />
              Ask
            </Button>
          </form>
        </SheetContent>
      </Sheet>
    </TeamsShell>
  )
}
