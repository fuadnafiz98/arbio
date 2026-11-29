import * as React from "react"
import { useSearchParams } from "react-router"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BoltIcon,
  CalendarIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  CircleCheckIcon,
  ClipboardIcon,
  ClockIcon,
  CopyIcon,
  HouseIcon,
  InfoIcon,
  PenIcon,
  RefreshIcon,
  Settings2Icon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { getUnitPhotos } from "@/components/guest/guest-helpers"
import { SegmentedFilter } from "@/components/segmented-filter"
import {
  VendorBottomTabBar,
  type VendorBottomTabItem,
} from "@/components/vendor/vendor-bottom-tabs"
import { VendorCalendarView } from "@/components/vendor/vendor-calendar-view"
import { SwipeChecklistRow, VendorBottomDrawer } from "@/components/vendor/vendor-gestures"
import { VendorHeader } from "@/components/vendor/vendor-header"
import {
  VendorTicketDrawer,
  type PrimaryCompletePayload,
} from "@/components/vendor/vendor-ticket-drawer"
import { VendorTimeOffCard } from "@/components/vendor/vendor-unavailability-actions"
import { useArbioStore } from "@/data/store"
import type {
  AccessCode,
  ArbioUnit,
  CaseRecord,
  DevActorClaims,
  DevPersona,
  FieldJob,
  KnowledgeEntry,
  Reservation,
  SmartLockDevice,
} from "@/data/types"

type CityFilter = "all" | "Berlin" | "Vienna"
type TechMobileTab = "urgent" | "locks" | "calendar" | "backlog" | "done"

const VALID_TECH_MOBILE_TABS: readonly TechMobileTab[] = [
  "urgent",
  "locks",
  "calendar",
  "backlog",
  "done",
]

const DESKTOP_MODE_OPTIONS = [
  { value: "dispatch", label: "Dispatch" },
  { value: "calendar", label: "Calendar" },
] as const

function parseTechMobileTab(value: string | null): TechMobileTab {
  if (value && (VALID_TECH_MOBILE_TABS as readonly string[]).includes(value)) {
    return value as TechMobileTab
  }
  return "urgent"
}

const CITY_OPTIONS = [
  { value: "all", label: "All" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
] as const

const QUICK_BLOCKER_CHIPS = [
  "Missing spare part",
  "Guest inside unit",
  "Hausverwaltung required",
  "Owner sign-off > limit",
  "Lock unreachable",
] as const

const TECH_KEYWORD_RE = /boiler|heating|lock|smoke|internet|washing|repair|mould/i
const NON_TECH_RE = /compensation|refund|extension|double booking/i

interface UnlockFeedback {
  ok: boolean
  message: string
  at: string
}

type BlockerTarget =
  | { kind: "case"; item: CaseRecord; unitName: string }
  | { kind: "job"; item: FieldJob; unitName: string }

type InfoTarget =
  | { kind: "case"; caseId: string; unitId?: string }
  | { kind: "job"; jobId: number; unitId?: string }
  | { kind: "lock"; lockId: string; unitId?: string }

type TicketTarget =
  | { kind: "case"; caseId: string }
  | { kind: "job"; jobId: number }

function getCaseCommentProofCount(cs: CaseRecord): number {
  return cs.timeline.reduce(
    (acc, item) => acc + Math.max(item.kind === "comment" ? 1 : 0, item.attachments?.length ?? 0),
    0
  )
}

function getJobCommentProofCount(job: FieldJob): number {
  return (job.proofLogs ?? []).reduce(
    (acc, item) => acc + Math.max(item.kind === "comment" ? 1 : 0, item.attachments?.length ?? 0),
    0
  )
}

const HEADER_WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] as const
const HEADER_MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const

function formatShiftDateBadge(isoOrDate: string): string {
  const [y, m, d] = isoOrDate.slice(0, 10).split("-").map(Number)
  if (!y || !m || !d) return "Sat 28 Nov"
  const date = new Date(Date.UTC(y, m - 1, d))
  return `${HEADER_WEEKDAYS[date.getUTCDay()]} ${d} ${HEADER_MONTHS[m - 1]}`
}

function matchesVendorWorkerScope(
  job: FieldJob,
  actor?: DevActorClaims
): boolean {
  if (job.ticketId == null) return true
  const selectedVendorId = actor?.vendor_id ?? null
  if (job.vendorId == null || (selectedVendorId != null && job.vendorId !== selectedVendorId)) {
    return false
  }
  const selectedWorkerId = actor?.worker_id ?? null
  const jobWorkerId = job.workerId ?? null
  if (selectedWorkerId != null && jobWorkerId != null && jobWorkerId !== selectedWorkerId) {
    return false
  }
  return true
}

function isJobDone(job: FieldJob): boolean {
  if (job.ticketId != null) {
    return job.rawStatus === "proven" || job.rawStatus === "closed"
  }
  return job.status === "finished"
}

function hasJobPhotoProof(job: FieldJob): boolean {
  return (job.proofLogs ?? []).some((log) =>
    (log.attachments ?? []).some((att) => att.kind === "image" && Boolean(att.url))
  )
}

function isQuoteOrHoldBlocked(job: FieldJob): boolean {
  return (
    job.rawStatus === "on_hold" ||
    job.rawStatus === "cancelled" ||
    Boolean(job.quoteRequired && job.costEstimateEur == null) ||
    Boolean(job.entryRequired)
  )
}

function needsEstimate(job: FieldJob): boolean {
  return Boolean(
    job.quoteRequired &&
      job.costEstimateEur == null &&
      job.rawStatus !== "cancelled" &&
      !isJobDone(job)
  )
}

function formatEurCompact(amount: number): string {
  return `€${amount.toLocaleString("de-DE")}`
}

function getJobEstimateBadge(
  job: FieldJob
): { label: string; variant: "warning" | "destructive" | "success" } | null {
  if (job.rawStatus === "cancelled") {
    return { label: "Cancelled", variant: "destructive" }
  }
  if (job.rawStatus === "on_hold") {
    const eur = job.costEstimateEur != null ? `${formatEurCompact(job.costEstimateEur)} · ` : ""
    return { label: `${eur}On hold (awaiting approval)`, variant: "warning" }
  }
  if (needsEstimate(job)) {
    return { label: "Estimate required", variant: "warning" }
  }
  if (job.entryRequired) {
    return { label: "Guest entry required", variant: "warning" }
  }
  if (
    job.quoteRequired &&
    job.costEstimateEur != null &&
    job.rawStatus !== "on_hold" &&
    job.rawStatus !== "cancelled"
  ) {
    const approved = (job.budgetCeilingEur ?? -1) >= job.costEstimateEur
    return {
      label: `${formatEurCompact(job.costEstimateEur)} ${approved ? "approved" : "submitted"}`,
      variant: "success",
    }
  }
  return null
}

function isTechnicalCase(cs: CaseRecord): boolean {
  if (cs.ownerTeam === "Maintenance") return true
  if (NON_TECH_RE.test(cs.title)) return false
  return TECH_KEYWORD_RE.test(cs.title)
}

function getAlreadyCheckedLine(cs: CaseRecord): string {
  switch (cs.id) {
    case "CAS-01":
      return "Boiler reset tried twice — F.28 returned within 2h. Space heater running; €4,380 replacement quote pending."
    case "CAS-02":
      return "Keybox code disputed — verify courtyard bike room key box physically. Front-building heating also out (CAS-04)."
    case "CAS-04":
      return "Building-level fault — do NOT touch central heating controls. Hausverwaltung emergency line required."
    case "CAS-06":
      return "Sealed 10-year Ei Electronics smoke detector — battery cannot be swapped. Replace full unit before Berger arrives."
    case "CAS-03":
      return "Recurring damp wall (03/2025, 01/2026) — do NOT advise airing. Block flat post-move for inspection."
    case "CAS-05":
      return "Washing machine is out_of_order (auto-reply error). Garage remote sits inside kitchen drawer."
    case "CAS-09":
      return "Outdated KB says Vodafone Station — unit actually has a FRITZ!Box. Guest restart already failed."
    default:
      return cs.contradiction ?? cs.safetyChecks[0] ?? cs.aiNextMove
  }
}

function getPrimaryLockForUnit(
  unit: ArbioUnit | undefined,
  smartLocks: SmartLockDevice[]
): SmartLockDevice | undefined {
  if (!unit) return undefined
  const matches = smartLocks.filter((l) => unit.lockIds.includes(l.resourceId))
  return (
    matches.find((l) => l.batteryLevel !== null && l.batteryLevel <= 35) ??
    matches.find((l) => l.deviceKind === "lock" || l.batteryLevel !== null) ??
    matches[0]
  )
}

function getUnitForLock(lock: SmartLockDevice, units: ArbioUnit[]): ArbioUnit | undefined {
  const direct = units.filter((u) => u.lockIds.includes(lock.resourceId))
  if (direct.length === 1) return direct[0]
  if (direct.length > 1) {
    const byName = direct.find((u) =>
      lock.name.toLowerCase().includes(u.name.split(" ").slice(-1)[0]?.toLowerCase() ?? "")
    )
    return byName ?? direct[0]
  }
  return undefined
}

function getLockCity(lock: SmartLockDevice, units: ArbioUnit[]): "Berlin" | "Vienna" {
  const unit = getUnitForLock(lock, units)
  if (unit?.city === "Vienna") return "Vienna"
  if (unit?.city === "Berlin") return "Berlin"
  const lower = lock.name.toLowerCase()
  if (lower.includes("hofgarten") || lower.includes("stadtbahn")) return "Vienna"
  return "Berlin"
}

function getActiveCodesForUnit(
  unit: ArbioUnit | undefined,
  accessCodes: AccessCode[],
  smartLocks: SmartLockDevice[]
): { id: string; code: string; lockName: string; status: string }[] {
  if (!unit) return []
  const lockSet = new Set(unit.lockIds)
  const byLock = new Map<string, { id: string; code: string; lockName: string; status: string }>()
  for (const c of accessCodes) {
    if (!lockSet.has(c.smartLockResourceId) || c.status === "expired") continue
    const existing = byLock.get(c.smartLockResourceId)
    const isVault = c.code.startsWith("vault:")
    // Prefer direct numeric PIN over vaulted placeholder; deduplicate to 1 active code per lock
    if (!existing || (existing.code.startsWith("vault:") && !isVault)) {
      const lock = smartLocks.find((l) => l.resourceId === c.smartLockResourceId)
      byLock.set(c.smartLockResourceId, {
        id: c.resourceId,
        code: isVault ? "Vaulted PIN · Active" : c.code,
        lockName: lock?.name ?? "Keypad",
        status: c.status,
      })
    }
  }
  return Array.from(byLock.values())
}

function getUnitKnowledge(unit: ArbioUnit | undefined, knowledge: KnowledgeEntry[]): KnowledgeEntry[] {
  if (!unit) return []
  const propToken = unit.propertyName.split(" ")[0]?.toLowerCase() ?? ""
  return knowledge
    .filter((k) => {
      const linkedDirect = k.links.some(
        (lnk) => lnk.resourceType === "unit" && lnk.resourceId === unit.resourceId
      )
      if (linkedDirect) return true
      const propMatch =
        propToken.length > 2 &&
        k.title.toLowerCase().includes(propToken) &&
        (k.tags.includes("technical") ||
          k.tags.includes("access") ||
          k.tags.includes("safety") ||
          k.tags.includes("parking"))
      return propMatch
    })
    .slice(0, 3)
}

function getNextArrivalLabel(
  unitId: string | undefined,
  reservations: Reservation[]
): string | null {
  if (!unitId) return null
  const matching = reservations.find(
    (r) =>
      r.unitResourceId === unitId &&
      r.arrivalDate === "2026-11-28" &&
      r.lifecycleState !== "completed"
  )
  if (!matching) return null
  const arrivalNote = matching.guestNotes?.match(/\b2\d:\d\d\b/)?.[0] ?? matching.checkInTime
  return `${matching.guest.fullName} · ${arrivalNote} arrival`
}

function formatFloorLabel(unit?: ArbioUnit): string {
  if (!unit) return ""
  if (unit.floor === 0) return "Ground floor"
  return `Floor ${unit.floor}`
}

function formatLastSeen(iso: string): string {
  if (!iso.includes("T")) return iso
  return iso.split("T")[1]?.slice(0, 5) ?? iso
}

function getBatteryTone(level: number | null): "critical" | "low" | "healthy" | "wired" {
  if (level === null) return "wired"
  if (level <= 15) return "critical"
  if (level <= 35) return "low"
  return "healthy"
}

function BatteryBar({ level }: { level: number | null }) {
  const tone = getBatteryTone(level)
  if (tone === "wired") {
    return (
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <span className="size-2 shrink-0 rounded-full bg-success" aria-hidden="true" />
        <span className="font-mono text-[11px] tabular-nums">Mains wired</span>
      </div>
    )
  }

  const pct = Math.max(0, Math.min(100, level ?? 0))
  const fillClass =
    tone === "critical"
      ? "bg-destructive"
      : tone === "low"
        ? "bg-warning"
        : "bg-success"

  const textClass =
    tone === "critical"
      ? "text-destructive"
      : tone === "low"
        ? "text-warning"
        : "text-title"

  return (
    <div className="flex items-center gap-2">
      <div
        className="h-2 w-16 shrink-0 overflow-hidden rounded-md bg-chip"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`Battery ${pct}%`}
      >
        <div className={cn("h-full rounded-md", fillClass)} style={{ width: `${pct}%` }} />
      </div>
      <span className={cn("font-mono text-xs font-semibold tabular-nums", textClass)}>{pct}%</span>
    </div>
  )
}

export function VendorTechnicianPage() {
  const {
    snapshotAt,
    smartLocks,
    cases,
    jobs,
    units,
    reservations,
    accessCodes,
    knowledge,
    personas,
    triggerRemoteUnlock,
    updateSmartLockBattery,
    toggleCaseTask,
    updateCaseStatus,
    recordCaseDecision,
    toggleJobChecklist,
    acceptVendorJob,
    reportVendorTimeOff,
    completeJob,
    flagJobBlocker,
  } = useArbioStore()

  const [searchParams, setSearchParams] = useSearchParams()
  const activeMobileTab: TechMobileTab = parseTechMobileTab(searchParams.get("tab"))

  const handleSelectMobileTab = React.useCallback(
    (tab: TechMobileTab) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          next.set("tab", tab)
          return next
        },
        { replace: true }
      )
    },
    [setSearchParams]
  )

  const [city, setCity] = React.useState<CityFilter>("all")
  const [selectedVendorKey, setSelectedVendorKey] = React.useState<string>("")
  const [acceptingJobId, setAcceptingJobId] = React.useState<number | null>(null)
  const [completingKey, setCompletingKey] = React.useState<string | null>(null)
  const [showHealthyLocks, setShowHealthyLocks] = React.useState(false)
  const [showCompleted, setShowCompleted] = React.useState(false)
  const [unlockFeedbackByLock, setUnlockFeedbackByLock] = React.useState<
    Record<string, UnlockFeedback>
  >({})
  const [copiedId, setCopiedId] = React.useState<string | null>(null)

  // Blocker Bottom Drawer state
  const [blockerTarget, setBlockerTarget] = React.useState<BlockerTarget | null>(null)
  const [selectedBlockerChip, setSelectedBlockerChip] = React.useState<string>("")
  const [blockerNote, setBlockerNote] = React.useState("")

  // Access & Info Bottom Drawer state
  const [infoTarget, setInfoTarget] = React.useState<InfoTarget | null>(null)

  // 1-Tap Ticket & Multimedia Proof Drawer state
  const [ticketTarget, setTicketTarget] = React.useState<TicketTarget | null>(null)

  // Guarantee only one modal drawer is ever open at a time (no competing backdrops)
  const openTicketDrawer = React.useCallback((target: TicketTarget) => {
    setInfoTarget(null)
    setBlockerTarget(null)
    setTicketTarget(target)
  }, [])

  const openInfoDrawer = React.useCallback((target: InfoTarget) => {
    setTicketTarget(null)
    setBlockerTarget(null)
    setInfoTarget(target)
  }, [])

  const unitsById = React.useMemo(() => {
    const map = new Map<string, ArbioUnit>()
    for (const u of units) map.set(u.resourceId, u)
    return map
  }, [units])

  const techCases = React.useMemo(() => {
    return cases.filter((cs) => {
      if (!isTechnicalCase(cs)) return false
      if (city !== "all" && cs.city !== city) return false
      return true
    })
  }, [cases, city])

  const urgentCases = React.useMemo(() => {
    return techCases
      .filter((cs) => cs.status !== "resolved" && cs.priority === "urgent")
      .sort((a, b) => {
        const aUnit = unitsById.get(a.unitResourceIds[0] ?? "")
        const bUnit = unitsById.get(b.unitResourceIds[0] ?? "")
        const aLock = getPrimaryLockForUnit(aUnit, smartLocks)
        const bLock = getPrimaryLockForUnit(bUnit, smartLocks)
        const aCrit = aLock && aLock.batteryLevel !== null && aLock.batteryLevel <= 15 ? 0 : 1
        const bCrit = bLock && bLock.batteryLevel !== null && bLock.batteryLevel <= 15 ? 0 : 1
        if (aCrit !== bCrit) return aCrit - bCrit
        const aMaint = a.ownerTeam === "Maintenance" ? 0 : 1
        const bMaint = b.ownerTeam === "Maintenance" ? 0 : 1
        if (aMaint !== bMaint) return aMaint - bMaint
        return a.id.localeCompare(b.id)
      })
  }, [techCases, unitsById, smartLocks])

  const scheduledCases = React.useMemo(() => {
    return techCases.filter((cs) => cs.status !== "resolved" && cs.priority !== "urgent")
  }, [techCases])

  const resolvedCases = React.useMemo(() => {
    return techCases.filter((cs) => cs.status === "resolved")
  }, [techCases])

  const maintenanceJobs = React.useMemo(() => {
    return jobs.filter((job) => {
      if (job.department === "housekeeping" || job.department === "cleaning") return false
      const unit = unitsById.get(job.unitResourceId)
      if (city !== "all" && unit?.city !== city) return false
      return true
    })
  }, [jobs, unitsById, city])

  const openMaintenanceJobs = React.useMemo(
    () => maintenanceJobs.filter((j) => !isJobDone(j)),
    [maintenanceJobs]
  )

  const getVendorPersonaKey = React.useCallback(
    (persona: DevPersona) => persona.claims.sub,
    []
  )

  const vendorPersonas = React.useMemo(
    () => personas.filter((p) => p.claims.role === "vendor"),
    [personas]
  )

  // Stable default vendor derived solely from personas (never shifts when SSE jobs stream in)
  const defaultVendorPersona = React.useMemo(() => {
    if (vendorPersonas.length === 0) return undefined
    const textOf = (p: DevPersona) => `${p.label} ${p.claims.name ?? ""}`.toLowerCase()
    const isWorker = (p: DevPersona) => p.claims.worker_id != null
    const isTech = (p: DevPersona) =>
      /tech|handwerk|installat|plumb|maint|electr|heat/i.test(textOf(p))
    const isNonCleaner = (p: DevPersona) => !/clean|housekeep|sauber/i.test(textOf(p))
    return (
      vendorPersonas.find((p) => isWorker(p) && textOf(p).includes("kowalczyk")) ??
      vendorPersonas.find((p) => isWorker(p) && isTech(p)) ??
      vendorPersonas.find((p) => isWorker(p) && isNonCleaner(p)) ??
      vendorPersonas.find((p) => textOf(p).includes("kowalczyk")) ??
      vendorPersonas.find((p) => isTech(p)) ??
      vendorPersonas.find((p) => isNonCleaner(p)) ??
      vendorPersonas.find((p) => isWorker(p)) ??
      vendorPersonas[0]
    )
  }, [vendorPersonas])

  const activeVendorPersona = React.useMemo(
    () =>
      (selectedVendorKey
        ? vendorPersonas.find((p) => getVendorPersonaKey(p) === selectedVendorKey)
        : undefined) ?? defaultVendorPersona,
    [selectedVendorKey, vendorPersonas, defaultVendorPersona, getVendorPersonaKey]
  )

  const activeVendorPersonaKey = activeVendorPersona
    ? getVendorPersonaKey(activeVendorPersona)
    : ""

  const selectedVendorActor: DevActorClaims | undefined = React.useMemo(() => {
    const claims = activeVendorPersona?.claims
    if (!claims) return undefined
    return {
      ...claims,
      ...(claims.vendor_id != null ? { vendor_id: claims.vendor_id } : {}),
      ...(claims.worker_id != null ? { worker_id: claims.worker_id } : {}),
    }
  }, [activeVendorPersona])
  const activeVendorAuthorName = activeVendorPersona?.claims.name ?? "Sophie Wendt"

  const openBackendJobs = React.useMemo(() => {
    return openMaintenanceJobs
      .filter((j) => {
        if (j.ticketId == null) return false
        return matchesVendorWorkerScope(j, selectedVendorActor)
      })
      .sort((a, b) => (b.ticketId ?? 0) - (a.ticketId ?? 0))
  }, [openMaintenanceJobs, selectedVendorActor])

  const openBacklogJobs = React.useMemo(
    () => openMaintenanceJobs.filter((j) => j.ticketId == null),
    [openMaintenanceJobs]
  )

  const finishedMaintenanceJobs = React.useMemo(() => {
    return maintenanceJobs.filter((j) => {
      if (!isJobDone(j)) return false
      if (j.ticketId != null) {
        return matchesVendorWorkerScope(j, selectedVendorActor)
      }
      return true
    })
  }, [maintenanceJobs, selectedVendorActor])

  const filteredLocks = React.useMemo(() => {
    return smartLocks
      .filter((l) => (city === "all" ? true : getLockCity(l, units) === city))
      .sort((a, b) => {
        const aVal = a.batteryLevel ?? 999
        const bVal = b.batteryLevel ?? 999
        if (aVal !== bVal) return aVal - bVal
        return a.name.localeCompare(b.name)
      })
  }, [smartLocks, city, units])

  const attentionLocks = React.useMemo(
    () => filteredLocks.filter((l) => l.batteryLevel !== null && l.batteryLevel <= 35),
    [filteredLocks]
  )

  const healthyLocks = React.useMemo(
    () => filteredLocks.filter((l) => l.batteryLevel === null || l.batteryLevel > 35),
    [filteredLocks]
  )

  const criticalLockCount = React.useMemo(
    () => attentionLocks.filter((l) => l.batteryLevel !== null && l.batteryLevel <= 15).length,
    [attentionLocks]
  )

  const completedTotal = resolvedCases.length + finishedMaintenanceJobs.length

  const mobileTabs = React.useMemo<VendorBottomTabItem<TechMobileTab>[]>(
    () => [
      {
        id: "urgent",
        label: "Urgent",
        icon: TriangleAlertIcon,
        badge: urgentCases.length + openBackendJobs.length,
        badgeTone: "destructive",
      },
      {
        id: "locks",
        label: "Locks",
        icon: BoltIcon,
        badge: criticalLockCount,
        badgeTone: "destructive",
      },
      {
        id: "calendar",
        label: "Calendar",
        icon: CalendarIcon,
      },
      {
        id: "backlog",
        label: "Backlog",
        icon: ClipboardIcon,
        badge: openBacklogJobs.length + scheduledCases.length,
        badgeTone: "neutral",
      },
      {
        id: "done",
        label: "Done",
        icon: CircleCheckIcon,
        badge: completedTotal,
        badgeTone: "neutral",
      },
    ],
    [
      urgentCases.length,
      openBackendJobs.length,
      criticalLockCount,
      openBacklogJobs.length,
      scheduledCases.length,
      completedTotal,
    ]
  )

  const handleTestUnlock = React.useCallback(
    (lockId: string) => {
      const result = triggerRemoteUnlock(lockId)
      const now = new Date()
      const hh = String(now.getHours()).padStart(2, "0")
      const mm = String(now.getMinutes()).padStart(2, "0")
      setUnlockFeedbackByLock((prev) => ({
        ...prev,
        [lockId]: { ok: result.ok, message: result.message, at: `${hh}:${mm}` },
      }))
    },
    [triggerRemoteUnlock]
  )

  const handleAcceptVendorJob = React.useCallback(
    async (
      jobId: number,
      options?: { openDrawerOnSuccess?: boolean; offerGeneration?: number | null }
    ): Promise<boolean> => {
      if (acceptingJobId === jobId) return false
      setAcceptingJobId(jobId)
      try {
        const ok = await acceptVendorJob(jobId, selectedVendorActor, {
          ...(options?.offerGeneration !== undefined
            ? { offerGeneration: options.offerGeneration }
            : {}),
        })
        if (ok && options?.openDrawerOnSuccess) {
          openTicketDrawer({ kind: "job", jobId })
        }
        return ok
      } finally {
        setAcceptingJobId((prev) => (prev === jobId ? null : prev))
      }
    },
    [acceptVendorJob, acceptingJobId, openTicketDrawer, selectedVendorActor]
  )

  const handleQuickCompleteJob = React.useCallback(
    async (job: FieldJob): Promise<boolean> => {
      const key = `job:${job.jobId}`
      if (completingKey === key) return false
      if (isQuoteOrHoldBlocked(job)) {
        toast.add({
          title:
            job.rawStatus === "cancelled"
              ? `Ticket #${job.ticketId ?? job.jobId} is cancelled`
              : job.rawStatus === "on_hold"
                ? `Ticket #${job.ticketId ?? job.jobId} is on hold`
                : job.entryRequired
                  ? `Guest entry consent required for Ticket #${job.ticketId ?? job.jobId}`
                  : `Estimate required for Ticket #${job.ticketId ?? job.jobId}`,
          description:
            job.rawStatus === "cancelled"
              ? "Cancelled tickets cannot be completed."
              : job.rawStatus === "on_hold"
                ? "Paid work must wait until owner approval is recorded."
                : job.entryRequired
                  ? "Request guest entry in the ticket drawer before completing this repair."
                  : "Submit a repair estimate before starting or completing paid work.",
          type: "warning",
        })
        openTicketDrawer({ kind: "job", jobId: job.jobId })
        return false
      }
      if (job.ticketId != null && job.proofType === "photo" && !hasJobPhotoProof(job)) {
        toast.add({
          title: `Photo proof required for Ticket #${job.ticketId}`,
          description: "Attach a work photo in the proof drawer before marking finished.",
          type: "warning",
        })
        openTicketDrawer({ kind: "job", jobId: job.jobId })
        return false
      }
      if (job.ticketId != null && job.proofType === "staff_note") {
        toast.add({
          title: `Observation note required for Ticket #${job.ticketId}`,
          description: "Enter what you observed on site in the proof drawer before marking finished.",
          type: "warning",
        })
        openTicketDrawer({ kind: "job", jobId: job.jobId })
        return false
      }
      const renderedOfferGeneration = job.plannerManaged
        ? (job.offerGeneration ?? null)
        : undefined
      setCompletingKey(key)
      try {
        return await completeJob(job.jobId, undefined, {
          actorOverride: selectedVendorActor,
          ...(renderedOfferGeneration !== undefined
            ? { offerGeneration: renderedOfferGeneration }
            : {}),
          startedAt: job.startedAt ?? null,
        })
      } finally {
        setCompletingKey((prev) => (prev === key ? null : prev))
      }
    },
    [completeJob, completingKey, openTicketDrawer, selectedVendorActor]
  )

  const handleResolveCase = React.useCallback(
    async (
      cs: CaseRecord,
      linkedLock?: SmartLockDevice,
      payload?: PrimaryCompletePayload
    ): Promise<boolean> => {
      const key = `case:${cs.id}`
      if (!payload && completingKey === key) return false
      const linkedJob = jobs.find(
        (j) => j.caseId === cs.id && j.ticketId != null && !isJobDone(j)
      )
      if (linkedJob) {
        if (isQuoteOrHoldBlocked(linkedJob)) {
          const msg =
            linkedJob.rawStatus === "cancelled"
              ? "Cancelled tickets cannot be completed."
              : linkedJob.rawStatus === "on_hold"
                ? "Paid work must wait until owner approval is recorded."
                : linkedJob.entryRequired
                  ? "Request guest entry and wait for guest approval before completing."
                  : "Open the estimate form to submit a repair quote first."
          payload?.onResult?.({ ok: false, message: msg })
          toast.add({
            title:
              linkedJob.rawStatus === "cancelled"
                ? `Ticket #${linkedJob.ticketId} is cancelled`
                : linkedJob.rawStatus === "on_hold"
                  ? `Ticket #${linkedJob.ticketId} is on hold`
                  : linkedJob.entryRequired
                    ? `Guest entry required for Ticket #${linkedJob.ticketId}`
                    : `Estimate required for Ticket #${linkedJob.ticketId}`,
            description: msg,
            type: "warning",
          })
          openTicketDrawer({ kind: "job", jobId: linkedJob.jobId })
          return false
        }
        if (
          linkedJob.proofType === "photo" &&
          !hasJobPhotoProof(linkedJob) &&
          !(payload?.files && payload.files.length > 0)
        ) {
          const msg = "Photo proof is required. Attach at least one work photo before marking finished."
          payload?.onResult?.({ ok: false, message: msg, missingProof: true })
          toast.add({
            title: `Photo proof required for Ticket #${linkedJob.ticketId}`,
            description: msg,
            type: "warning",
          })
          if (!ticketTarget) {
            openTicketDrawer({ kind: "case", caseId: cs.id })
          }
          return false
        }
        if (linkedJob.proofType === "staff_note" && !(payload?.note && payload.note.trim())) {
          const msg =
            "Observation note is required. Enter what you observed on site before marking finished."
          payload?.onResult?.({ ok: false, message: msg, missingProof: true })
          toast.add({
            title: `Observation note required for Ticket #${linkedJob.ticketId}`,
            description: msg,
            type: "warning",
          })
          if (!ticketTarget) {
            openTicketDrawer({ kind: "case", caseId: cs.id })
          }
          return false
        }
        const renderedOfferGeneration =
          payload?.offerGeneration !== undefined
            ? payload.offerGeneration
            : linkedJob.plannerManaged
              ? (linkedJob.offerGeneration ?? null)
              : undefined
        setCompletingKey(key)
        try {
          return await completeJob(linkedJob.jobId, payload?.note, {
            files: payload?.files,
            actorOverride: selectedVendorActor,
            ...(renderedOfferGeneration !== undefined
              ? { offerGeneration: renderedOfferGeneration }
              : {}),
            startedAt:
              payload && "startedAt" in payload
                ? payload.startedAt
                : (linkedJob.startedAt ?? null),
            onResult: payload?.onResult,
          })
        } finally {
          setCompletingKey((prev) => (prev === key ? null : prev))
        }
      }

      const isBatterySwap =
        Boolean(linkedLock && linkedLock.batteryLevel !== null && linkedLock.batteryLevel <= 15) ||
        cs.id === "CAS-02"

      for (const task of cs.tasks) {
        if (!task.done) {
          toggleCaseTask(cs.id, task.id)
        }
      }

      if (isBatterySwap && linkedLock) {
        updateSmartLockBattery(linkedLock.resourceId, 100, "online")
        recordCaseDecision(
          cs.id,
          `4× AA batteries replaced on ${linkedLock.name} (100% verified)`,
          "Field Technician",
          { silent: true }
        )
      } else {
        recordCaseDecision(
          cs.id,
          payload?.note?.trim() || "Field repair completed & verified on site",
          "Field Technician",
          { silent: true }
        )
      }

      updateCaseStatus(cs.id, "resolved")
      toast.add({
        title: isBatterySwap ? `${linkedLock?.name ?? cs.id} batteries swapped` : `${cs.id} marked fixed`,
        description: isBatterySwap
          ? "Smart lock battery synced to 100% online and case resolved."
          : "Synced live to Operations & Guest Communication.",
        type: "success",
      })
      return true
    },
    [
      completeJob,
      completingKey,
      jobs,
      openTicketDrawer,
      recordCaseDecision,
      selectedVendorActor,
      ticketTarget,
      toggleCaseTask,
      updateCaseStatus,
      updateSmartLockBattery,
    ]
  )

  const handleSwapLockBattery = React.useCallback(
    (lock: SmartLockDevice) => {
      updateSmartLockBattery(lock.resourceId, 100, "online")
      const linkedCase = cases.find(
        (c) =>
          c.status !== "resolved" &&
          c.id === "CAS-02" &&
          lock.resourceId === "sml-a8eb8ee4c426"
      )
      if (linkedCase) {
        recordCaseDecision(
          linkedCase.id,
          `Replaced 4× AA batteries on ${lock.name} (100%)`,
          "Field Technician",
          { silent: true }
        )
        updateCaseStatus(linkedCase.id, "resolved")
      }
      setUnlockFeedbackByLock((prev) => ({
        ...prev,
        [lock.resourceId]: {
          ok: true,
          message: `${lock.name} battery refreshed to 100% — ready for remote unlock test.`,
          at: "Now",
        },
      }))
      toast.add({
        title: `${lock.name} battery updated to 100%`,
        description: linkedCase
          ? `${linkedCase.id} automatically resolved and synced.`
          : "Synced live to Smart Lock telemetry.",
        type: "success",
      })
    },
    [cases, recordCaseDecision, updateCaseStatus, updateSmartLockBattery]
  )

  const handleOpenBlocker = (target: BlockerTarget) => {
    setInfoTarget(null)
    setTicketTarget(null)
    setBlockerTarget(target)
    setSelectedBlockerChip("")
    setBlockerNote("")
  }

  const handleSubmitBlocker = (e: React.FormEvent) => {
    e.preventDefault()
    if (!blockerTarget) return
    const parts = [selectedBlockerChip, blockerNote.trim()].filter(Boolean)
    const combined = parts.join(" — ")
    if (!combined) {
      toast.add({
        title: "Select a blocker reason",
        description: "Tap one quick chip or add a short note.",
        type: "warning",
      })
      return
    }

    if (blockerTarget.kind === "job") {
      flagJobBlocker(blockerTarget.item.jobId, combined, selectedVendorActor)
    } else {
      const linkedJob = jobs.find(
        (j) =>
          j.caseId === blockerTarget.item.id &&
          j.ticketId != null &&
          !isJobDone(j)
      )
      if (linkedJob) {
        flagJobBlocker(linkedJob.jobId, combined, selectedVendorActor)
      } else {
        const nextStatus =
          selectedBlockerChip === "Owner sign-off > limit" ? "waiting_owner" : "waiting_team"
        recordCaseDecision(
          blockerTarget.item.id,
          `Field blocker: ${combined}`,
          activeVendorAuthorName,
          { silent: true }
        )
        updateCaseStatus(blockerTarget.item.id, nextStatus)
        toast.add({
          title: `Blocker logged on ${blockerTarget.item.id}`,
          description: combined,
          type: "error",
        })
      }
    }

    setBlockerTarget(null)
    setSelectedBlockerChip("")
    setBlockerNote("")
  }

  const handleCopyText = (id: string, value: string, label: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(value).catch(() => {})
    }
    setCopiedId(id)
    toast.add({
      title: `${label} copied`,
      description: value,
      type: "success",
    })
  }

  // Derive live objects for Access & Info drawer
  const activeInfoCase =
    infoTarget?.kind === "case" ? cases.find((c) => c.id === infoTarget.caseId) : undefined
  const activeInfoJob =
    infoTarget?.kind === "job" ? jobs.find((j) => j.jobId === infoTarget.jobId) : undefined
  const activeInfoLock =
    infoTarget?.kind === "lock"
      ? smartLocks.find((l) => l.resourceId === infoTarget.lockId)
      : undefined
  const activeInfoUnit = (() => {
    if (!infoTarget) return undefined
    if (infoTarget.unitId) return unitsById.get(infoTarget.unitId)
    if (activeInfoCase?.unitResourceIds[0]) return unitsById.get(activeInfoCase.unitResourceIds[0])
    if (activeInfoJob?.unitResourceId) return unitsById.get(activeInfoJob.unitResourceId)
    if (activeInfoLock) return getUnitForLock(activeInfoLock, units)
    return undefined
  })()
  const activeInfoLocks = activeInfoUnit
    ? smartLocks.filter((l) => activeInfoUnit.lockIds.includes(l.resourceId))
    : activeInfoLock
      ? [activeInfoLock]
      : []
  const activeInfoCodes = getActiveCodesForUnit(activeInfoUnit, accessCodes, smartLocks)
  const activeInfoKnowledge = getUnitKnowledge(activeInfoUnit, knowledge)

  const activeInfoCaseLinkedJob = activeInfoCase
    ? jobs.find((j) => j.caseId === activeInfoCase.id && j.ticketId != null && !isJobDone(j))
    : undefined

  // Derive live objects for Ticket & Proof drawer
  const activeTicketCase =
    ticketTarget?.kind === "case" ? cases.find((c) => c.id === ticketTarget.caseId) : undefined
  const activeTicketJob =
    ticketTarget?.kind === "job" ? jobs.find((j) => j.jobId === ticketTarget.jobId) : undefined
  const activeTicketLinkedJob = React.useMemo(() => {
    if (activeTicketJob) return activeTicketJob
    if (!activeTicketCase) return undefined
    return (
      jobs.find(
        (j) => j.caseId === activeTicketCase.id && j.ticketId != null && !isJobDone(j)
      ) ?? jobs.find((j) => j.caseId === activeTicketCase.id && j.ticketId != null)
    )
  }, [activeTicketJob, activeTicketCase, jobs])
  const activeTicketUnit = (() => {
    if (activeTicketCase?.unitResourceIds[0]) {
      return unitsById.get(activeTicketCase.unitResourceIds[0])
    }
    if (activeTicketLinkedJob?.unitResourceId) {
      return unitsById.get(activeTicketLinkedJob.unitResourceId)
    }
    return undefined
  })()
  const activeTicketLock = getPrimaryLockForUnit(activeTicketUnit, smartLocks)
  const activeTicketIsCriticalLock = Boolean(
    activeTicketLock && activeTicketLock.batteryLevel !== null && activeTicketLock.batteryLevel <= 15
  )
  const activeTicketPrimaryComplete = (() => {
    if (activeTicketJob) {
      if (isJobDone(activeTicketJob) || isQuoteOrHoldBlocked(activeTicketJob)) {
        return undefined
      }
      return (payload?: PrimaryCompletePayload) => {
        const renderedOfferGeneration =
          payload?.offerGeneration !== undefined
            ? payload.offerGeneration
            : activeTicketJob.plannerManaged
              ? (activeTicketJob.offerGeneration ?? null)
              : undefined
        return completeJob(activeTicketJob.jobId, payload?.note, {
          files: payload?.files,
          actorOverride: selectedVendorActor,
          ...(renderedOfferGeneration !== undefined
            ? { offerGeneration: renderedOfferGeneration }
            : {}),
          startedAt:
            payload && "startedAt" in payload
              ? payload.startedAt
              : (activeTicketJob.startedAt ?? null),
          onResult: payload?.onResult,
        })
      }
    }
    if (activeTicketLinkedJob && isQuoteOrHoldBlocked(activeTicketLinkedJob)) {
      return undefined
    }
    if (
      activeTicketCase &&
      (activeTicketCase.status !== "resolved" ||
        Boolean(activeTicketLinkedJob && !isJobDone(activeTicketLinkedJob)))
    ) {
      return (payload?: PrimaryCompletePayload) =>
        handleResolveCase(activeTicketCase, activeTicketLock, payload)
    }
    return undefined
  })()
  const activeTicketPrimaryLabel = activeTicketCase
    ? activeTicketIsCriticalLock
      ? "Log Swap Done"
      : "Mark Fixed"
    : activeTicketJob
      ? "Mark Finished"
      : undefined
  const activeTicketOpenBlocker = (() => {
    if (activeTicketCase) {
      return () =>
        handleOpenBlocker({
          kind: "case",
          item: activeTicketCase,
          unitName: activeTicketUnit?.name ?? activeTicketCase.city,
        })
    }
    if (activeTicketJob) {
      return () =>
        handleOpenBlocker({
          kind: "job",
          item: activeTicketJob,
          unitName: activeTicketUnit?.name ?? activeTicketJob.listingExternalId,
        })
    }
    return undefined
  })()

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background text-foreground">
      <VendorHeader
        activeRole="technician"
        rightSlot={
          <div className="hidden lg:block">
            <SegmentedFilter
              ariaLabel="Switch technician view"
              value={activeMobileTab === "calendar" ? "calendar" : "dispatch"}
              onChange={(mode) => handleSelectMobileTab(mode === "calendar" ? "calendar" : "urgent")}
              options={DESKTOP_MODE_OPTIONS}
            />
          </div>
        }
      />

      {activeMobileTab === "calendar" ? (
        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <VendorCalendarView
            role="technician"
            cityFilter={city}
            vendorActor={selectedVendorActor}
            onOpenTicket={openTicketDrawer}
          />
        </main>
      ) : (
      <main className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain">
        <div className="mx-auto w-full max-w-6xl space-y-5 px-4 pt-3 pb-6 sm:px-6 sm:pt-4 lg:pb-[max(2rem,env(safe-area-inset-bottom))]">
          {/* Compact Top Control Bar — keeps Priority #1 immediately above the fold on 390px */}
          <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border/70 pb-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="text-lg font-semibold tracking-tight text-balance text-title sm:text-xl">
                  Technician Dispatch
                </h1>
                <span className="hidden font-mono text-xs text-faint sm:inline">
                  {formatShiftDateBadge(snapshotAt)}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">
                {openBackendJobs.length > 0 && (
                  <>
                    <span className="font-semibold text-title">
                      {openBackendJobs.length} live {openBackendJobs.length === 1 ? "ticket" : "tickets"}
                    </span>
                    {" · "}
                  </>
                )}
                <span className={cn("font-semibold", urgentCases.length > 0 ? "text-destructive" : "text-success")}>
                  {urgentCases.length} urgent now
                </span>
                {" · "}
                <span className={cn("font-semibold", criticalLockCount > 0 ? "text-destructive" : "text-title")}>
                  {criticalLockCount} critical {criticalLockCount === 1 ? "lock" : "locks"}
                </span>
                {openBacklogJobs.length + scheduledCases.length > 0 && (
                  <>
                    {" · "}
                    <span>{openBacklogJobs.length + scheduledCases.length} backlog</span>
                  </>
                )}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {vendorPersonas.length > 0 && (
                <label className="inline-flex min-h-11 items-center gap-1.5 rounded-lg bg-panel px-2.5 py-1 text-xs ring-1 ring-border/70 sm:min-h-9">
                  <span className="font-mono text-[10px] font-semibold tracking-wide text-faint uppercase">
                    Vendor
                  </span>
                  <select
                    aria-label="Select active vendor persona"
                    value={activeVendorPersonaKey}
                    onChange={(e) => setSelectedVendorKey(e.target.value)}
                    className="min-h-11 max-w-48 truncate bg-transparent py-0.5 text-base font-medium text-title outline-none sm:min-h-9 sm:text-sm"
                  >
                    {vendorPersonas.map((p) => {
                      const personaKey = getVendorPersonaKey(p)
                      return (
                        <option key={personaKey} value={personaKey}>
                          {p.label}
                        </option>
                      )
                    })}
                  </select>
                </label>
              )}

              <SegmentedFilter
                ariaLabel="Filter dispatches by city"
                value={city}
                onChange={setCity}
                options={CITY_OPTIONS}
                className="shrink-0"
              />
            </div>
          </div>

          <VendorTimeOffCard
            key={activeVendorPersonaKey || "default"}
            workerLabel={activeVendorPersona?.label ?? activeVendorAuthorName}
            defaultDate={snapshotAt.slice(0, 10)}
            onSubmitTimeOff={({ from, to, reason }) =>
              reportVendorTimeOff(
                {
                  from,
                  to,
                  reason,
                  workerId: selectedVendorActor?.worker_id ?? undefined,
                },
                selectedVendorActor
              )
            }
          />

          {/* Responsive 2-column Desktop (Dispatch Queue 7 cols + Smart Lock Monitor 5 cols) / Single-tab Mobile */}
          <div
            className={cn(
              "grid-cols-1 items-start gap-5 lg:grid lg:grid-cols-12",
              activeMobileTab === "done" ? "hidden" : "grid"
            )}
          >
            {/* LEFT COLUMN: LIVE BACKEND TICKETS + PRIORITY 1 (URGENT NOW) + PRIORITY 3 (BACKLOG) */}
            <div
              className={cn(
                "min-w-0 space-y-5 lg:col-span-7",
                activeMobileTab === "urgent" || activeMobileTab === "backlog"
                  ? "block"
                  : "hidden lg:block"
              )}
            >
              {/* LIVE BACKEND VENDOR TICKETS (immediately visible above urgent cases) */}
              {openBackendJobs.length > 0 && (
                <section
                  aria-labelledby="live-vendor-tickets-heading"
                  className={cn(
                    "min-w-0 space-y-3",
                    activeMobileTab === "urgent" ? "block" : "hidden lg:block"
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="size-2 shrink-0 rounded-full bg-brand" aria-hidden="true" />
                      <h2
                        id="live-vendor-tickets-heading"
                        className="text-sm font-semibold text-title sm:text-base"
                      >
                        Live Repair Tickets
                      </h2>
                      <Badge variant="brand" className="rounded-md font-mono text-[11px] tabular-nums">
                        {openBackendJobs.length}
                      </Badge>
                    </div>
                    <span className="font-mono text-xs text-faint">Synced with backend</span>
                  </div>

                  <div className="space-y-3">
                    {openBackendJobs.map((job) => {
                      const unit = unitsById.get(job.unitResourceId)
                      const isBlocked = job.status === "blocked" || job.rawStatus === "blocked"
                      const isOffered = job.rawStatus === "offered"
                      const isOnHold = job.rawStatus === "on_hold"
                      const isCancelled = job.rawStatus === "cancelled"
                      const isDoneClaimed = job.rawStatus === "done_claimed"
                      const quoteBlocked = isQuoteOrHoldBlocked(job)
                      const estimateNeeded = needsEstimate(job)
                      const estimateBadge = getJobEstimateBadge(job)
                      const isVendorMismatch = !matchesVendorWorkerScope(job, selectedVendorActor)
                      const isAcceptable = Boolean(
                        job.vendorId != null &&
                          !isVendorMismatch &&
                          (job.rawStatus === "offered" || job.rawStatus === "open")
                      )
                      const isStarted = Boolean(job.startedAt || job.rawStatus === "in_progress")
                      const commentProofCount = getJobCommentProofCount(job)
                      const rawStatusVariant =
                        job.rawStatus === "proven" || job.rawStatus === "closed" || isStarted
                          ? "success"
                          : isBlocked || isCancelled || job.rawStatus === "needs_owner"
                            ? "destructive"
                            : isOffered || isDoneClaimed || isOnHold
                              ? "warning"
                              : "secondary"
                      const rawStatusLabel = isDoneClaimed
                        ? "Awaiting proof"
                        : isStarted
                          ? "In progress"
                          : (job.rawStatus ?? job.statusName).replace(/_/g, " ")

                      return (
                        <article
                          key={job.jobId}
                          className="min-w-0 space-y-3 rounded-xl bg-panel p-4 ring-1 ring-brand/30"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {job.ticketId != null && (
                                <Badge variant="brand" className="rounded-md font-mono text-[11px] tabular-nums">
                                  Ticket #{job.ticketId}
                                </Badge>
                              )}
                              {job.caseId && (
                                <Badge variant="secondary" className="rounded-md font-mono text-[11px] tabular-nums">
                                  Case #{job.caseId}
                                </Badge>
                              )}
                              <Badge
                                variant={rawStatusVariant}
                                className="rounded-md font-mono text-[11px] capitalize"
                              >
                                {rawStatusLabel}
                              </Badge>
                              {estimateBadge && (
                                <Badge
                                  variant={estimateBadge.variant}
                                  className="rounded-md font-mono text-[11px] tabular-nums"
                                >
                                  {estimateBadge.label}
                                </Badge>
                              )}
                              <Badge variant="secondary" className="rounded-md text-[11px] capitalize">
                                {job.department}
                              </Badge>
                              {(job.scheduledDate || job.scheduledTime) && (
                                <Badge
                                  variant="secondary"
                                  className="gap-1 rounded-md font-mono text-[11px] tabular-nums"
                                >
                                  <ClockIcon className="size-3 shrink-0" aria-hidden="true" />
                                  <span>
                                    {job.scheduledDate ? formatShiftDateBadge(job.scheduledDate) : ""}
                                    {job.scheduledDate && job.scheduledTime ? " · " : ""}
                                    {job.scheduledTime ?? ""}
                                  </span>
                                </Badge>
                              )}
                              {isVendorMismatch && (
                                <Badge variant="warning" className="rounded-md text-[11px]">
                                  Assigned to {job.assignees[0] ?? `vendor #${job.vendorId}`}
                                </Badge>
                              )}
                            </div>
                            <span className="font-mono text-xs text-faint tabular-nums">
                              #{job.jobId}
                            </span>
                          </div>

                          <div className="min-w-0 space-y-1">
                            <h3 className="text-base font-semibold text-balance text-title">
                              <button
                                type="button"
                                onClick={() => setTicketTarget({ kind: "job", jobId: job.jobId })}
                                className="w-full rounded-md text-left underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/30"
                              >
                                {job.name}
                              </button>
                            </h3>
                            <p className="text-xs text-muted-foreground">
                              {unit?.name ?? job.listingExternalId}
                              {unit ? ` · ${formatFloorLabel(unit)} · ${unit.city}` : ""}
                              {job.assignees.length > 0 ? ` · ${job.assignees.join(", ")}` : ""}
                            </p>
                            {job.notes && (
                              <p className="rounded-lg bg-background px-3 py-2 text-xs text-pretty text-muted-foreground">
                                {job.notes}
                              </p>
                            )}
                          </div>

                          {job.blocker && (
                            <div className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive">
                              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                              <span>Blocker: {job.blocker}</span>
                            </div>
                          )}

                          {job.checklist && job.checklist.length > 0 && (
                            <div className="space-y-1.5">
                              {job.checklist.map((step, idx) => (
                                <SwipeChecklistRow
                                  key={idx}
                                  label={step.label}
                                  checked={step.done}
                                  onToggle={() => toggleJobChecklist(job.jobId, idx)}
                                />
                              ))}
                            </div>
                          )}

                          <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
                            {isAcceptable && estimateNeeded ? (
                              <>
                                <Button
                                  type="button"
                                  variant="brand"
                                  disabled={acceptingJobId === job.jobId}
                                  onClick={() =>
                                    void handleAcceptVendorJob(job.jobId, {
                                      openDrawerOnSuccess: true,
                                      ...(job.plannerManaged
                                        ? { offerGeneration: job.offerGeneration ?? null }
                                        : {}),
                                    })
                                  }
                                  className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                                >
                                  <CheckIcon className="size-4 shrink-0" />
                                  <span>
                                    {acceptingJobId === job.jobId
                                      ? "Accepting…"
                                      : "Accept to Quote"}
                                  </span>
                                </Button>
                                <Button
                                  type="button"
                                  variant="secondary"
                                  onClick={() =>
                                    setTicketTarget({ kind: "job", jobId: job.jobId })
                                  }
                                  className="col-span-2 min-h-11 gap-1.5 bg-background px-3 text-title hover:bg-chip sm:col-span-1 sm:min-h-9"
                                >
                                  <PenIcon className="size-4 shrink-0" />
                                  <span>Open Estimate</span>
                                </Button>
                              </>
                            ) : job.rawStatus === "accepted" && estimateNeeded ? (
                              <Button
                                type="button"
                                variant="brand"
                                onClick={() =>
                                  setTicketTarget({ kind: "job", jobId: job.jobId })
                                }
                                className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                              >
                                <PenIcon className="size-4 shrink-0" />
                                <span>Give Estimate</span>
                              </Button>
                            ) : isOnHold ? (
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() =>
                                  setTicketTarget({ kind: "job", jobId: job.jobId })
                                }
                                className="col-span-2 min-h-11 gap-1.5 bg-background px-3 text-title hover:bg-chip sm:col-span-1 sm:min-h-9"
                              >
                                <PenIcon className="size-4 shrink-0" />
                                <span>View Estimate</span>
                              </Button>
                            ) : job.entryRequired && job.rawStatus === "accepted" ? (
                              <Button
                                type="button"
                                variant="brand"
                                onClick={() =>
                                  setTicketTarget({ kind: "job", jobId: job.jobId })
                                }
                                className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                              >
                                <PenIcon className="size-4 shrink-0" />
                                <span>Request Guest Entry</span>
                              </Button>
                            ) : isCancelled ? null : (
                              <>
                                {isAcceptable && (
                                  <Button
                                    type="button"
                                    variant="brand"
                                    disabled={acceptingJobId === job.jobId}
                                    onClick={() =>
                                      void handleAcceptVendorJob(job.jobId, {
                                        ...(job.plannerManaged
                                          ? { offerGeneration: job.offerGeneration ?? null }
                                          : {}),
                                      })
                                    }
                                    className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                                  >
                                    <CheckIcon className="size-4 shrink-0" />
                                    <span>
                                      {acceptingJobId === job.jobId
                                        ? "Accepting…"
                                        : job.scheduledTime
                                          ? `Accept Assignment (${job.scheduledTime})`
                                          : "Accept Assignment"}
                                    </span>
                                  </Button>
                                )}
                                <Button
                                  type="button"
                                  variant={isAcceptable ? "secondary" : "brand"}
                                  onClick={() =>
                                    setTicketTarget({ kind: "job", jobId: job.jobId })
                                  }
                                  className={cn(
                                    "col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9",
                                    isAcceptable && "bg-background text-title hover:bg-chip"
                                  )}
                                >
                                  <PenIcon className="size-4 shrink-0" />
                                  <span>{isAcceptable ? "Details & Proof" : "Complete / Proof"}</span>
                                  {commentProofCount > 0 && (
                                    <span className="inline-flex min-w-4.5 shrink-0 items-center justify-center rounded-md bg-background/20 px-1 font-mono text-[10px] leading-tight font-semibold tabular-nums">
                                      {commentProofCount}
                                    </span>
                                  )}
                                </Button>
                                {!quoteBlocked && !isAcceptable && !(job.plannerManaged && !isStarted) && (
                                  <Button
                                    type="button"
                                    variant="secondary"
                                    disabled={completingKey === `job:${job.jobId}`}
                                    onClick={() => void handleQuickCompleteJob(job)}
                                    className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                                  >
                                    <CheckIcon className="size-4 shrink-0" />
                                    <span className="truncate">
                                      {completingKey === `job:${job.jobId}`
                                        ? "Finishing…"
                                        : "Quick Finish"}
                                    </span>
                                  </Button>
                                )}
                              </>
                            )}
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() =>
                                openInfoDrawer({
                                  kind: "job",
                                  jobId: job.jobId,
                                  unitId: unit?.resourceId,
                                })
                              }
                              className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                            >
                              <InfoIcon className="size-4 shrink-0" />
                              <span className="truncate">Access &amp; Info</span>
                            </Button>
                            {!isCancelled && (
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() =>
                                  handleOpenBlocker({
                                    kind: "job",
                                    item: job,
                                    unitName: unit?.name ?? job.listingExternalId,
                                  })
                                }
                                className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                              >
                                <TriangleAlertIcon className="size-4 shrink-0 text-destructive" />
                                <span className="truncate">Blocker</span>
                              </Button>
                            )}
                          </div>
                        </article>
                      )
                    })}
                  </div>
                </section>
              )}

              <section
                aria-labelledby="urgent-now-heading"
                className={cn(
                  "min-w-0 space-y-3",
                  activeMobileTab === "urgent" ? "block" : "hidden lg:block"
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="size-2 shrink-0 rounded-full bg-destructive" aria-hidden="true" />
                    <h2
                      id="urgent-now-heading"
                      className="text-sm font-semibold text-title sm:text-base"
                    >
                      Urgent Now
                    </h2>
                    <Badge variant="destructive" className="rounded-md font-mono text-[11px] tabular-nums">
                      {urgentCases.length}
                    </Badge>
                  </div>
                  <span className="text-xs text-faint">Swipe right or tap steps</span>
                </div>

                {urgentCases.length === 0 ? (
                  <div className="flex items-center gap-3 rounded-xl bg-success-muted p-4 text-success">
                    <CircleCheckIcon className="size-5 shrink-0" />
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-title">All urgent dispatches cleared</p>
                      <p className="text-xs text-muted-foreground">
                        No open emergency tickets in {city === "all" ? "Berlin or Vienna" : city}.
                      </p>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {urgentCases.map((cs, cardIdx) => {
                      const unit = unitsById.get(cs.unitResourceIds[0] ?? "")
                      const primaryLock = getPrimaryLockForUnit(unit, smartLocks)
                      const isCriticalLock = Boolean(
                        primaryLock && primaryLock.batteryLevel !== null && primaryLock.batteryLevel <= 15
                      )
                      const isHeroCritical = cardIdx === 0 && isCriticalLock
                      const unlockFeedback = primaryLock
                        ? unlockFeedbackByLock[primaryLock.resourceId]
                        : undefined
                      const visibleTasks = cs.tasks.slice(0, 2)
                      const extraTaskCount = Math.max(0, cs.tasks.length - visibleTasks.length)
                      const doneCount = cs.tasks.filter((t) => t.done).length
                      const alreadyChecked = getAlreadyCheckedLine(cs)
                      const nextArrival = getNextArrivalLabel(unit?.resourceId, reservations)
                      const commentProofCount = getCaseCommentProofCount(cs)
                      const linkedBackendJob = jobs.find(
                        (j) => j.caseId === cs.id && j.ticketId != null && !isJobDone(j)
                      )
                      const linkedJobEstimateBadge = linkedBackendJob
                        ? getJobEstimateBadge(linkedBackendJob)
                        : null
                      const linkedJobQuoteBlocked = Boolean(
                        linkedBackendJob && isQuoteOrHoldBlocked(linkedBackendJob)
                      )
                      const linkedJobMismatch = Boolean(
                        linkedBackendJob &&
                          ((linkedBackendJob.vendorId != null &&
                            selectedVendorActor?.vendor_id !== linkedBackendJob.vendorId) ||
                            (linkedBackendJob.workerId != null &&
                              selectedVendorActor?.worker_id !== linkedBackendJob.workerId))
                      )

                      return (
                        <article
                          key={cs.id}
                          className={cn(
                            "min-w-0 space-y-3 rounded-xl bg-panel p-4",
                            isHeroCritical
                              ? "ring-1 ring-destructive/30 dark:ring-destructive/35"
                              : "dark:ring-1 dark:ring-white/6"
                          )}
                        >
                          {/* Card Header: Priority + SLA + Unit & Floor */}
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                              {isCriticalLock && primaryLock ? (
                                <Badge
                                  variant="destructive"
                                  className="rounded-md py-0.5 pr-2 pl-1.5 font-mono text-[11px] font-semibold ring-1 ring-destructive/25 tabular-nums"
                                >
                                  <BoltIcon className="size-3" />
                                  {primaryLock.batteryLevel}% Battery
                                </Badge>
                              ) : (
                                <Badge variant="destructive" className="rounded-md text-[11px] font-semibold">
                                  Urgent
                                </Badge>
                              )}
                              {linkedBackendJob?.ticketId != null && (
                                <Badge variant="brand" className="rounded-md font-mono text-[11px] tabular-nums">
                                  Ticket #{linkedBackendJob.ticketId}
                                </Badge>
                              )}
                              {linkedBackendJob?.rawStatus && (
                                <Badge
                                  variant={
                                    linkedBackendJob.rawStatus === "done_claimed" ||
                                    linkedBackendJob.rawStatus === "on_hold"
                                      ? "warning"
                                      : linkedBackendJob.rawStatus === "cancelled"
                                        ? "destructive"
                                        : "secondary"
                                  }
                                  className="rounded-md font-mono text-[11px] capitalize"
                                >
                                  {linkedBackendJob.rawStatus === "done_claimed"
                                    ? "Awaiting proof"
                                    : linkedBackendJob.rawStatus.replace(/_/g, " ")}
                                </Badge>
                              )}
                              {linkedJobEstimateBadge && (
                                <Badge
                                  variant={linkedJobEstimateBadge.variant}
                                  className="rounded-md font-mono text-[11px] tabular-nums"
                                >
                                  {linkedJobEstimateBadge.label}
                                </Badge>
                              )}
                              {linkedJobMismatch && linkedBackendJob && (
                                <Badge variant="warning" className="rounded-md text-[11px]">
                                  Assigned to{" "}
                                  {linkedBackendJob.assignees[0] ??
                                    `vendor #${linkedBackendJob.vendorId}`}
                                </Badge>
                              )}
                              <span className="inline-flex items-center gap-1 rounded-md bg-background py-0.5 pr-2 pl-1.5 font-mono text-[11px] text-title ring-1 ring-border/60 tabular-nums">
                                <ClockIcon className="size-3 shrink-0 text-faint" />
                                {cs.slaLabel}
                              </span>
                            </div>
                            <span className="font-mono text-xs text-faint tabular-nums">{cs.id}</span>
                          </div>

                          {/* Headline & Unit Metadata (1-tap opens Ticket & Proof) */}
                          <div className="min-w-0 space-y-1">
                            <h3 className="text-base font-semibold text-balance text-title">
                              <button
                                type="button"
                                onClick={() => setTicketTarget({ kind: "case", caseId: cs.id })}
                                className="w-full rounded-md text-left underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/30"
                              >
                                {cs.title}
                              </button>
                            </h3>
                            <div className="space-y-0.5 text-xs text-muted-foreground">
                              <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                                <span className="inline-flex items-center gap-1 font-medium text-foreground">
                                  <HouseIcon className="size-3.5 shrink-0 text-faint" />
                                  {unit?.name ?? cs.city}
                                </span>
                                {unit && (
                                  <span className="tabular-nums">· {formatFloorLabel(unit)}</span>
                                )}
                                <span>· {cs.city}</span>
                              </div>
                              {nextArrival && (
                                <p className="font-medium text-title tabular-nums">{nextArrival}</p>
                              )}
                            </div>
                          </div>

                          {/* Already Checked / Guardrail Strip (px-3.5 aligns icon column with checklist rows below) */}
                          <div
                            className={cn(
                              "flex items-start gap-2.5 rounded-lg px-3.5 py-2.5 text-xs text-pretty",
                              isHeroCritical
                                ? "bg-destructive-muted text-foreground ring-1 ring-destructive/20"
                                : "bg-warning-muted text-warning"
                            )}
                          >
                            <TriangleAlertIcon
                              className={cn(
                                "mt-0.5 size-4 shrink-0",
                                isHeroCritical ? "text-destructive" : "text-warning"
                              )}
                            />
                            <p className="min-w-0 flex-1 leading-snug">
                              <span
                                className={cn(
                                  "font-semibold",
                                  isHeroCritical ? "text-destructive" : "text-title"
                                )}
                              >
                                Already checked:{" "}
                              </span>
                              <span className="text-foreground">{alreadyChecked}</span>
                            </p>
                          </div>

                          {/* Direct 1-Tap / Swipe-Right Subtasks */}
                          {visibleTasks.length > 0 && (
                            <div className="space-y-1.5">
                              {visibleTasks.map((task) => (
                                <SwipeChecklistRow
                                  key={task.id}
                                  label={task.title}
                                  sublabel={`${task.team} · Due ${task.dueLabel}`}
                                  checked={task.done}
                                  onToggle={() => toggleCaseTask(cs.id, task.id)}
                                />
                              ))}
                              {extraTaskCount > 0 && (
                                <button
                                  type="button"
                                  onClick={() => setTicketTarget({ kind: "case", caseId: cs.id })}
                                  className="inline-flex min-h-11 items-center gap-1 rounded-md px-1.5 text-xs font-medium text-muted-foreground hover:text-title active:text-title sm:min-h-8"
                                >
                                  <span>
                                    +{extraTaskCount} more {extraTaskCount === 1 ? "step" : "steps"} ({doneCount}/{cs.tasks.length} done)
                                  </span>
                                </button>
                              )}
                            </div>
                          )}

                          {/* Live Inline Unlock Feedback Banner */}
                          {unlockFeedback && (
                            <div
                              role="status"
                              className={cn(
                                "flex items-start gap-2.5 rounded-lg px-3.5 py-2.5 text-xs font-medium",
                                unlockFeedback.ok
                                  ? "bg-success-muted text-success"
                                  : "bg-destructive-muted text-destructive"
                              )}
                            >
                              {unlockFeedback.ok ? (
                                <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
                              ) : (
                                <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                              )}
                              <div className="min-w-0 flex-1">
                                <p className="leading-snug text-pretty">{unlockFeedback.message}</p>
                                <p className="mt-0.5 font-mono text-[11px] opacity-80 tabular-nums">
                                  Tested {unlockFeedback.at}
                                </p>
                              </div>
                            </div>
                          )}

                          {/* Fewest-Click Action Bar (44px min touch targets & balanced 2-col symmetry on mobile) */}
                          <div className="grid grid-cols-2 gap-2 pt-0.5 sm:flex sm:flex-wrap sm:items-center">
                            {linkedBackendJob?.ticketId != null &&
                              linkedBackendJob.vendorId != null &&
                              !linkedJobMismatch &&
                              (linkedBackendJob.rawStatus === "offered" ||
                                linkedBackendJob.rawStatus === "open") && (
                              <Button
                                type="button"
                                variant={needsEstimate(linkedBackendJob) ? "brand" : "default"}
                                disabled={acceptingJobId === linkedBackendJob.jobId}
                                onClick={() =>
                                  void handleAcceptVendorJob(linkedBackendJob.jobId, {
                                    openDrawerOnSuccess: needsEstimate(linkedBackendJob),
                                    ...(linkedBackendJob.plannerManaged
                                      ? { offerGeneration: linkedBackendJob.offerGeneration ?? null }
                                      : {}),
                                  })
                                }
                                className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                              >
                                <CheckIcon className="size-4 shrink-0" />
                                <span>
                                  {acceptingJobId === linkedBackendJob.jobId
                                    ? "Accepting…"
                                    : needsEstimate(linkedBackendJob)
                                      ? "Accept to Quote"
                                      : linkedBackendJob.scheduledTime
                                        ? `Accept Assignment (${linkedBackendJob.scheduledTime})`
                                        : "Accept Assignment"}
                                </span>
                              </Button>
                            )}
                            {linkedJobQuoteBlocked && linkedBackendJob ? (
                              linkedBackendJob.rawStatus !== "cancelled" ? (
                                <Button
                                  type="button"
                                  variant={needsEstimate(linkedBackendJob) ? "brand" : "secondary"}
                                  onClick={() =>
                                    setTicketTarget({ kind: "job", jobId: linkedBackendJob.jobId })
                                  }
                                  className={cn(
                                    "col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9",
                                    !needsEstimate(linkedBackendJob) &&
                                      "bg-background text-title hover:bg-chip"
                                  )}
                                >
                                  <PenIcon className="size-4 shrink-0" />
                                  <span>
                                    {needsEstimate(linkedBackendJob)
                                      ? linkedBackendJob.rawStatus === "offered" ||
                                        linkedBackendJob.rawStatus === "open"
                                        ? "Open Estimate"
                                        : "Give Estimate"
                                      : "View Estimate"}
                                  </span>
                                </Button>
                              ) : null
                            ) : (
                              <Button
                                type="button"
                                variant={isHeroCritical ? "default" : "brand"}
                                disabled={completingKey === `case:${cs.id}`}
                                onClick={() => void handleResolveCase(cs, primaryLock)}
                                className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                              >
                                <CheckIcon className="size-4 shrink-0" />
                                <span>
                                  {completingKey === `case:${cs.id}`
                                    ? "Finishing…"
                                    : isCriticalLock
                                      ? "Log Swap Done"
                                      : "Mark Fixed"}
                                </span>
                              </Button>
                            )}

                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() => setTicketTarget({ kind: "case", caseId: cs.id })}
                              className={cn(
                                "min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3",
                                primaryLock ? "col-span-1" : "col-span-2 sm:col-span-1"
                              )}
                            >
                              <PenIcon className="size-4 shrink-0" />
                              <span className="truncate">Ticket &amp; Proof</span>
                              {commentProofCount > 0 && (
                                <span className="inline-flex min-w-4.5 shrink-0 items-center justify-center rounded-md bg-brand px-1 font-mono text-[10px] leading-tight font-semibold text-brand-foreground tabular-nums">
                                  {commentProofCount}
                                </span>
                              )}
                            </Button>

                            {primaryLock && (
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() => handleTestUnlock(primaryLock.resourceId)}
                                className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                              >
                                <BoltIcon className="size-4 shrink-0" />
                                <span className="truncate">Test Unlock</span>
                              </Button>
                            )}

                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() =>
                                setInfoTarget({
                                  kind: "case",
                                  caseId: cs.id,
                                  unitId: unit?.resourceId,
                                })
                              }
                              className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                            >
                              <InfoIcon className="size-4 shrink-0" />
                              <span className="truncate">Access &amp; Info</span>
                            </Button>

                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() =>
                                handleOpenBlocker({
                                  kind: "case",
                                  item: cs,
                                  unitName: unit?.name ?? cs.city,
                                })
                              }
                              className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                            >
                              <TriangleAlertIcon className="size-4 shrink-0 text-destructive" />
                              <span className="truncate">Blocker</span>
                            </Button>
                          </div>
                        </article>
                      )
                    })}
                  </div>
                )}
              </section>

              {/* PRIORITY 3 (Desktop stays in left column below Urgent Now; on Mobile shown in Backlog tab) */}
              <section
                aria-labelledby="scheduled-backlog-heading"
                className={cn(
                  "min-w-0 space-y-3",
                  activeMobileTab === "backlog" ? "block" : "hidden lg:block"
                )}
              >
                <BacklogSectionContent
                  headingId="scheduled-backlog-heading"
                  openMaintenanceJobs={openBacklogJobs}
                  allJobs={jobs}
                  scheduledCases={scheduledCases}
                  unitsById={unitsById}
                  smartLocks={smartLocks}
                  unlockFeedbackByLock={unlockFeedbackByLock}
                  selectedVendorActor={selectedVendorActor}
                  acceptingJobId={acceptingJobId}
                  completingKey={completingKey}
                  onAcceptJob={(jobId, openDrawerOnSuccess) => {
                    const renderedJob = jobs.find((j) => j.jobId === jobId)
                    void handleAcceptVendorJob(jobId, {
                      openDrawerOnSuccess,
                      ...(renderedJob?.plannerManaged
                        ? { offerGeneration: renderedJob.offerGeneration ?? null }
                        : {}),
                    })
                  }}
                  onToggleJobChecklist={toggleJobChecklist}
                  onCompleteJob={(job) => void handleQuickCompleteJob(job)}
                  onToggleCaseTask={toggleCaseTask}
                  onResolveCase={(cs, lock) => void handleResolveCase(cs, lock)}
                  onTestUnlock={handleTestUnlock}
                  onOpenBlocker={handleOpenBlocker}
                  onOpenInfo={openInfoDrawer}
                  onOpenTicket={openTicketDrawer}
                />
              </section>
            </div>

            {/* RIGHT COLUMN (Desktop 5 cols) / MOBILE LOCKS TAB: PRIORITY 2 — SMART LOCK MONITOR */}
            <aside
              aria-labelledby="smart-lock-monitor-heading"
              className={cn(
                "min-w-0 space-y-3 lg:sticky lg:top-4 lg:col-span-5",
                activeMobileTab === "locks" ? "block" : "hidden lg:block"
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  <BoltIcon className="size-4 shrink-0 text-title" />
                  <h2
                    id="smart-lock-monitor-heading"
                    className="text-sm font-semibold text-title sm:text-base"
                  >
                    Smart Lock Monitor
                  </h2>
                </div>
                <span className="font-mono text-xs text-faint tabular-nums">
                  {filteredLocks.length} devices
                </span>
              </div>

              <div className="space-y-2.5 rounded-xl bg-panel p-3.5">
                {/* Critical / Low Locks (<= 35%) — ALWAYS EXPANDED */}
                {attentionLocks.length === 0 ? (
                  <div className="flex items-center gap-2.5 rounded-lg bg-success-muted px-3 py-2.5 text-xs text-success">
                    <CircleCheckIcon className="size-4 shrink-0" />
                    <span className="font-medium text-title">
                      All smart lock batteries above 35%
                    </span>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {attentionLocks.map((lock) => {
                      const unit = getUnitForLock(lock, units)
                      const arrival = getNextArrivalLabel(unit?.resourceId, reservations)
                      const feedback = unlockFeedbackByLock[lock.resourceId]
                      const isCrit = lock.batteryLevel !== null && lock.batteryLevel <= 15

                      return (
                        <div
                          key={lock.resourceId}
                          className={cn(
                            "space-y-2.5 rounded-lg bg-background p-3 ring-1",
                            isCrit ? "ring-destructive/35" : "ring-warning/30"
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="text-sm font-semibold text-title">
                                  {lock.name}
                                </span>
                                <Badge
                                  variant={isCrit ? "destructive" : "warning"}
                                  className="rounded-md text-[10px] font-semibold"
                                >
                                  {isCrit ? "Critical" : "Low"}
                                </Badge>
                              </div>
                              <p className="mt-0.5 truncate text-xs text-muted-foreground">
                                {unit?.locationInBuilding ?? `${getLockCity(lock, units)} · ${lock.externalId}`}
                              </p>
                              {arrival && (
                                <p className="mt-0.5 text-xs font-medium text-destructive">
                                  {arrival}
                                </p>
                              )}
                            </div>
                            <BatteryBar level={lock.batteryLevel} />
                          </div>

                          {feedback && (
                            <div
                              role="status"
                              className={cn(
                                "rounded-md px-2.5 py-1.5 text-xs font-medium",
                                feedback.ok
                                  ? "bg-success-muted text-success"
                                  : "bg-background text-destructive"
                              )}
                            >
                              {feedback.message}
                            </div>
                          )}

                          <div className="grid grid-cols-2 gap-2">
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() => handleTestUnlock(lock.resourceId)}
                              className="min-h-11 gap-1.5 bg-panel px-2.5 text-title hover:bg-chip sm:min-h-9"
                            >
                              <BoltIcon className="size-3.5" />
                              <span>Test Unlock</span>
                            </Button>
                            <Button
                              type="button"
                              variant="default"
                              onClick={() => handleSwapLockBattery(lock)}
                              className="min-h-11 gap-1.5 px-2.5 sm:min-h-9"
                            >
                              <CheckIcon className="size-3.5" />
                              <span>Log Swap (100%)</span>
                            </Button>
                          </div>

                          <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                            <span className="font-mono tabular-nums">
                              Seen {formatLastSeen(lock.lastSeenAt)} · {lock.lockState ?? "ready"}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                setInfoTarget({
                                  kind: "lock",
                                  lockId: lock.resourceId,
                                  unitId: unit?.resourceId,
                                })
                              }
                              className="inline-flex min-h-11 items-center rounded-md px-2 -mr-2 font-medium text-title underline-offset-2 hover:underline active:bg-background/60 sm:min-h-8"
                            >
                              Codes &amp; unit
                            </button>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}

                {/* Collapsible Toggle for Healthy & Wired Locks (> 35%) */}
                {healthyLocks.length > 0 && (
                  <div className="pt-1">
                    <button
                      type="button"
                      aria-expanded={showHealthyLocks}
                      onClick={() => setShowHealthyLocks((prev) => !prev)}
                      className="flex min-h-11 w-full items-center justify-between gap-2 rounded-lg bg-background px-3 py-2 text-xs font-medium text-title hover:bg-chip sm:min-h-9"
                    >
                      <span>
                        {showHealthyLocks
                          ? `Hide ${healthyLocks.length} healthy locks`
                          : `Show all ${healthyLocks.length} healthy locks`}
                      </span>
                      {showHealthyLocks ? (
                        <ChevronUpIcon className="size-4 shrink-0 text-faint" />
                      ) : (
                        <ChevronDownIcon className="size-4 shrink-0 text-faint" />
                      )}
                    </button>

                    {showHealthyLocks && (
                      <div className="mt-2 space-y-1.5">
                        {healthyLocks.map((lock) => {
                          const unit = getUnitForLock(lock, units)
                          const feedback = unlockFeedbackByLock[lock.resourceId]
                          return (
                            <div
                              key={lock.resourceId}
                              className="space-y-1.5 rounded-lg bg-background px-3 py-2.5"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <div className="min-w-0">
                                  <p className="truncate text-xs font-semibold text-title">
                                    {lock.name}
                                  </p>
                                  <p className="truncate font-mono text-[11px] text-faint">
                                    {getLockCity(lock, units)} · {lock.type.replace("_", " ")}
                                  </p>
                                </div>
                                <div className="flex shrink-0 items-center gap-2">
                                  <BatteryBar level={lock.batteryLevel} />
                                  <Button
                                    type="button"
                                    variant="secondary"
                                    size="sm"
                                    onClick={() => handleTestUnlock(lock.resourceId)}
                                    className="min-h-9 px-2.5 text-xs sm:min-h-7"
                                  >
                                    Test
                                  </Button>
                                </div>
                              </div>
                              {feedback && (
                                <p
                                  role="status"
                                  className={cn(
                                    "rounded-md px-2 py-1 text-[11px] font-medium",
                                    feedback.ok
                                      ? "bg-success-muted text-success"
                                      : "bg-destructive-muted text-destructive"
                                  )}
                                >
                                  {feedback.message}
                                </p>
                              )}
                              {unit && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setInfoTarget({
                                      kind: "lock",
                                      lockId: lock.resourceId,
                                      unitId: unit.resourceId,
                                    })
                                  }
                                  className="text-[11px] font-medium text-muted-foreground hover:text-title"
                                >
                                  {unit.name} · View door code
                                </button>
                              )}
                            </div>
                          )
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </aside>
          </div>

          {/* PRIORITY 4 — COMPLETED THIS SHIFT (Always expanded in mobile Done tab; quiet collapsible footer on desktop) */}
          <section
            aria-label="Completed this shift"
            className={cn(
              "min-w-0 lg:border-t lg:border-border/70 lg:pt-4",
              activeMobileTab === "done" ? "block" : "hidden lg:block"
            )}
          >
            {/* Mobile tab header (auto-expanded, no extra toggle required) */}
            <div className="flex items-center justify-between gap-2 lg:hidden">
              <div className="flex min-w-0 items-center gap-2">
                <CircleCheckIcon className="size-4 shrink-0 text-success" />
                <h2 className="text-sm font-semibold text-title">Completed This Shift</h2>
                <Badge variant="success" className="rounded-md font-mono text-[11px] tabular-nums">
                  {completedTotal}
                </Badge>
              </div>
              <span className="text-xs text-faint">Synced to Ops</span>
            </div>

            {/* Desktop collapsible toggle */}
            <button
              type="button"
              aria-expanded={showCompleted}
              onClick={() => setShowCompleted((prev) => !prev)}
              className="hidden min-h-11 w-full items-center justify-between gap-2 rounded-xl bg-panel px-4 py-2.5 text-left hover:bg-chip sm:min-h-10 lg:flex"
            >
              <div className="flex min-w-0 items-center gap-2">
                <CircleCheckIcon className="size-4 shrink-0 text-success" />
                <h2 id="completed-shift-heading" className="text-sm font-semibold text-title">
                  Completed This Shift
                </h2>
                <Badge variant="success" className="rounded-md font-mono text-[11px] tabular-nums">
                  {completedTotal}
                </Badge>
              </div>
              {showCompleted ? (
                <ChevronUpIcon className="size-4 shrink-0 text-faint" />
              ) : (
                <ChevronDownIcon className="size-4 shrink-0 text-faint" />
              )}
            </button>

            <div className={cn("mt-2.5 space-y-2", showCompleted ? "block" : "block lg:hidden")}>
              {completedTotal === 0 ? (
                <p className="rounded-xl bg-panel px-4 py-3 text-xs text-muted-foreground">
                  Completed dispatches and maintenance jobs will appear here with a 1-tap Reopen option.
                </p>
              ) : (
                <>
                  {resolvedCases.map((cs) => {
                    const unit = unitsById.get(cs.unitResourceIds[0] ?? "")
                    return (
                      <div
                        key={cs.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-panel px-4 py-3"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono text-xs text-faint">{cs.id}</span>
                            <button
                              type="button"
                              onClick={() => setTicketTarget({ kind: "case", caseId: cs.id })}
                              className="truncate rounded-md text-left text-sm font-medium text-muted-foreground line-through outline-none hover:text-title focus-visible:ring-2 focus-visible:ring-ring/30"
                            >
                              {cs.title}
                            </button>
                          </div>
                          <p className="mt-0.5 text-xs text-faint">
                            {unit?.name ?? cs.city} · Synced to Operations
                          </p>
                        </div>
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => {
                            updateCaseStatus(cs.id, "open")
                            toast.add({
                              title: `${cs.id} reopened`,
                              description: "Moved back to active dispatch queue.",
                            })
                          }}
                          className="min-h-11 gap-1.5 bg-background px-3 text-title hover:bg-chip sm:min-h-8"
                        >
                          <RefreshIcon className="size-3.5" />
                          <span>Reopen</span>
                        </Button>
                      </div>
                    )
                  })}

                  {finishedMaintenanceJobs.map((job) => {
                    const unit = unitsById.get(job.unitResourceId)
                    return (
                      <div
                        key={job.jobId}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-panel px-4 py-3"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono text-xs text-faint">
                              {job.ticketId != null ? `Ticket #${job.ticketId}` : `#${job.jobId}`}
                            </span>
                            {job.caseId && (
                              <span className="font-mono text-xs text-faint">Case #{job.caseId}</span>
                            )}
                            <button
                              type="button"
                              onClick={() => setTicketTarget({ kind: "job", jobId: job.jobId })}
                              className="truncate rounded-md text-left text-sm font-medium text-muted-foreground line-through outline-none hover:text-title focus-visible:ring-2 focus-visible:ring-ring/30"
                            >
                              {job.name}
                            </button>
                          </div>
                          <p className="mt-0.5 text-xs text-faint">
                            {unit?.name ?? job.listingExternalId} · Finished{" "}
                            {job.finishedAt?.slice(11, 16) ?? "today"}
                          </p>
                        </div>
                        <Badge variant="success" className="rounded-md text-[11px] capitalize">
                          {(job.rawStatus ?? "Synced").replace(/_/g, " ")}
                        </Badge>
                      </div>
                    )
                  })}
                </>
              )}
            </div>
          </section>
        </div>
      </main>
      )}

      {/* NATIVE MOBILE BOTTOM TAB BAR (< lg, flush to bottom of h-dvh shell with safe-area padding) */}
      <VendorBottomTabBar<TechMobileTab>
        ariaLabel="Technician sections"
        tabs={mobileTabs}
        activeTab={activeMobileTab}
        onSelect={handleSelectMobileTab}
      />

      {/* 2-TAP BLOCKER DRAWER */}
      <VendorBottomDrawer
        open={Boolean(blockerTarget)}
        onOpenChange={(open) => {
          if (!open) setBlockerTarget(null)
        }}
        title="Report Field Blocker"
        description={
          blockerTarget
            ? `${blockerTarget.kind === "case" ? blockerTarget.item.id : `#${blockerTarget.item.jobId}`} · ${blockerTarget.unitName}`
            : undefined
        }
        footer={
          <div className="flex w-full gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setBlockerTarget(null)}
              className="min-h-11 flex-1 sm:min-h-9"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              form="tech-blocker-form"
              variant="destructive"
              className="min-h-11 flex-1 font-semibold sm:min-h-9"
            >
              Send Blocker Alert
            </Button>
          </div>
        }
      >
        <form id="tech-blocker-form" onSubmit={handleSubmitBlocker} className="space-y-4">
          <div className="space-y-2">
            <p className="text-xs font-semibold text-title">1-tap reason (no typing needed)</p>
            <div className="flex flex-wrap gap-2">
              {QUICK_BLOCKER_CHIPS.map((chip) => {
                const selected = selectedBlockerChip === chip
                return (
                  <button
                    key={chip}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => setSelectedBlockerChip(selected ? "" : chip)}
                    className={cn(
                      "min-h-11 rounded-md px-3 py-2 text-xs font-medium transition-colors sm:min-h-9",
                      selected
                        ? "bg-destructive-muted text-destructive ring-1 ring-destructive/40"
                        : "bg-panel text-title hover:bg-chip"
                    )}
                  >
                    {chip}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="tech-blocker-note" className="text-xs font-semibold text-title">
              Optional note for Operations
            </label>
            <textarea
              id="tech-blocker-note"
              name="blockerNote"
              aria-label="Optional blocker note for Operations"
              rows={3}
              value={blockerNote}
              onChange={(e) => setBlockerNote(e.target.value)}
              placeholder="Part code, ETA, or meter reading…"
              className="w-full resize-none rounded-xl bg-panel px-3.5 py-3 text-base text-foreground placeholder:text-faint outline-none focus-visible:ring-2 focus-visible:ring-ring/30 sm:text-sm"
            />
          </div>
        </form>
      </VendorBottomDrawer>

      {/* ACCESS & INFO BOTTOM DRAWER */}
      <VendorBottomDrawer
        open={Boolean(infoTarget)}
        onOpenChange={(open) => {
          if (!open) setInfoTarget(null)
        }}
        title={activeInfoUnit?.name ?? activeInfoCase?.title ?? activeInfoLock?.name ?? "Unit Access & Info"}
        description={
          activeInfoUnit
            ? `${activeInfoUnit.locationInBuilding} · ${activeInfoUnit.city}`
            : undefined
        }
        footer={
          <div className="flex w-full gap-2">
            {activeInfoCase &&
              activeInfoCase.status !== "resolved" &&
              (activeInfoCaseLinkedJob && isQuoteOrHoldBlocked(activeInfoCaseLinkedJob) ? (
                activeInfoCaseLinkedJob.rawStatus !== "cancelled" ? (
                  <Button
                    type="button"
                    variant="brand"
                    onClick={() => {
                      openTicketDrawer({ kind: "job", jobId: activeInfoCaseLinkedJob.jobId })
                    }}
                    className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
                  >
                    <PenIcon className="size-4" />
                    <span>
                      {needsEstimate(activeInfoCaseLinkedJob)
                        ? "Give Estimate"
                        : activeInfoCaseLinkedJob.entryRequired
                          ? "Request Guest Entry"
                          : "View Estimate"}
                    </span>
                  </Button>
                ) : null
              ) : (
                <Button
                  type="button"
                  variant="brand"
                  disabled={completingKey === `case:${activeInfoCase.id}`}
                  onClick={() => {
                    const lock = getPrimaryLockForUnit(activeInfoUnit, smartLocks)
                    void handleResolveCase(activeInfoCase, lock).then((ok) => {
                      if (ok) setInfoTarget(null)
                    })
                  }}
                  className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
                >
                  <CheckIcon className="size-4" />
                  <span>
                    {completingKey === `case:${activeInfoCase.id}` ? "Finishing…" : "Mark Fixed"}
                  </span>
                </Button>
              ))}
            {activeInfoJob &&
              !isJobDone(activeInfoJob) &&
              (isQuoteOrHoldBlocked(activeInfoJob) ? (
                activeInfoJob.rawStatus !== "cancelled" ? (
                  <Button
                    type="button"
                    variant="brand"
                    onClick={() => {
                      openTicketDrawer({ kind: "job", jobId: activeInfoJob.jobId })
                    }}
                    className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
                  >
                    <PenIcon className="size-4" />
                    <span>
                      {needsEstimate(activeInfoJob)
                        ? "Give Estimate"
                        : activeInfoJob.entryRequired
                          ? "Request Guest Entry"
                          : "View Estimate"}
                    </span>
                  </Button>
                ) : null
              ) : (
                <Button
                  type="button"
                  variant="brand"
                  disabled={completingKey === `job:${activeInfoJob.jobId}`}
                  onClick={() => {
                    void handleQuickCompleteJob(activeInfoJob).then((ok) => {
                      if (ok) setInfoTarget(null)
                    })
                  }}
                  className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
                >
                  <CheckIcon className="size-4" />
                  <span>
                    {completingKey === `job:${activeInfoJob.jobId}`
                      ? "Finishing…"
                      : "Mark Finished"}
                  </span>
                </Button>
              ))}
            <Button
              type="button"
              variant="secondary"
              onClick={() => setInfoTarget(null)}
              className="min-h-11 flex-1 sm:min-h-9"
            >
              Close
            </Button>
          </div>
        }
      >
        <div className="space-y-4">
          {/* Unit Photo + Exact Location */}
          {activeInfoUnit && (
            <div className="overflow-hidden rounded-xl bg-panel">
              <div className="relative h-36 w-full bg-chip">
                <img
                  src={getUnitPhotos(activeInfoUnit.resourceId)[0]}
                  alt={activeInfoUnit.name}
                  className="size-full object-cover"
                />
              </div>
              <div className="space-y-1 p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-title">{activeInfoUnit.name}</span>
                  <Badge variant="secondary" className="rounded-md font-mono text-[11px]">
                    {formatFloorLabel(activeInfoUnit)}
                  </Badge>
                </div>
                <p className="text-xs text-pretty text-muted-foreground">
                  {activeInfoUnit.locationInBuilding}
                </p>
                {activeInfoUnit.operationalNotes && (
                  <p className="pt-1 text-xs text-pretty text-foreground">
                    {activeInfoUnit.operationalNotes}
                  </p>
                )}
              </div>
            </div>
          )}

          {/* Active Door Codes (1-Tap Copy) */}
          <div className="space-y-2">
            <h3 className="text-xs font-semibold text-title">Active Door Codes</h3>
            {activeInfoCodes.length === 0 ? (
              <p className="rounded-lg bg-panel px-3 py-2.5 text-xs text-muted-foreground">
                No active keypad codes found — check physical key box instructions below.
              </p>
            ) : (
              <div className="space-y-1.5">
                {activeInfoCodes.map((entry) => (
                  <div
                    key={entry.id}
                    className="flex items-center justify-between gap-2 rounded-lg bg-panel px-3 py-2.5"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-xs text-muted-foreground">{entry.lockName}</p>
                      <p className="font-mono text-sm font-semibold text-title tabular-nums">
                        {entry.code}
                      </p>
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => handleCopyText(entry.id, entry.code, "Door code")}
                      className="min-h-11 gap-1.5 bg-background px-3 text-title hover:bg-chip sm:min-h-8"
                    >
                      {copiedId === entry.id ? (
                        <CheckIcon className="size-3.5 text-success" />
                      ) : (
                        <CopyIcon className="size-3.5" />
                      )}
                      <span>{copiedId === entry.id ? "Copied" : "Copy"}</span>
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Linked Smart Locks + Remote Test Unlock */}
          {activeInfoLocks.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-xs font-semibold text-title">Smart Locks &amp; Battery</h3>
              <div className="space-y-2">
                {activeInfoLocks.map((lock) => {
                  const feedback = unlockFeedbackByLock[lock.resourceId]
                  return (
                    <div key={lock.resourceId} className="space-y-2 rounded-lg bg-panel p-3">
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <p className="truncate text-xs font-semibold text-title">{lock.name}</p>
                          <p className="font-mono text-[11px] text-faint">
                            {lock.externalId} · {lock.lockState ?? "pinpad"}
                          </p>
                        </div>
                        <BatteryBar level={lock.batteryLevel} />
                      </div>

                      {feedback && (
                        <p
                          role="status"
                          className={cn(
                            "rounded-md px-2.5 py-1.5 text-xs font-medium",
                            feedback.ok
                              ? "bg-success-muted text-success"
                              : "bg-destructive-muted text-destructive"
                          )}
                        >
                          {feedback.message}
                        </p>
                      )}

                      <div className="flex gap-2">
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => handleTestUnlock(lock.resourceId)}
                          className="min-h-11 flex-1 gap-1.5 bg-background text-title hover:bg-chip sm:min-h-9"
                        >
                          <BoltIcon className="size-3.5" />
                          <span>Test Unlock</span>
                        </Button>
                        {lock.batteryLevel !== null && lock.batteryLevel <= 35 && (
                          <Button
                            type="button"
                            variant="default"
                            onClick={() => handleSwapLockBattery(lock)}
                            className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
                          >
                            <CheckIcon className="size-3.5" />
                            <span>Log Swap (100%)</span>
                          </Button>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {/* Wi-Fi & Equipment Knowledge Notes */}
          {(activeInfoUnit?.wifi || activeInfoKnowledge.length > 0) && (
            <div className="space-y-2">
              <h3 className="text-xs font-semibold text-title">Wi-Fi &amp; Equipment Notes</h3>
              {activeInfoUnit?.wifi && (
                <div className="flex items-center justify-between gap-2 rounded-lg bg-panel px-3 py-2.5">
                  <div className="min-w-0">
                    <p className="text-xs text-muted-foreground">
                      Wi-Fi: {activeInfoUnit.wifi.networkName ?? activeInfoUnit.wifi.ssid ?? "Unit Wi-Fi"}
                    </p>
                    <p className="truncate font-mono text-xs font-semibold text-title">
                      {activeInfoUnit.wifi.password ?? "See router label"}
                    </p>
                  </div>
                  {activeInfoUnit.wifi.password && (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() =>
                        handleCopyText(
                          `wifi-${activeInfoUnit.resourceId}`,
                          activeInfoUnit.wifi?.password ?? "",
                          "Wi-Fi password"
                        )
                      }
                      className="min-h-11 gap-1.5 bg-background px-3 text-title hover:bg-chip sm:min-h-8"
                    >
                      <CopyIcon className="size-3.5" />
                      <span>Copy</span>
                    </Button>
                  )}
                </div>
              )}

              {activeInfoKnowledge.map((kb) => (
                <div key={kb.resourceId} className="space-y-1 rounded-lg bg-panel p-3">
                  <p className="text-xs font-semibold text-title">{kb.title}</p>
                  <p className="text-xs leading-relaxed text-pretty text-muted-foreground">
                    {kb.bodyMarkdown.replace(/\*\*/g, "").slice(0, 260)}
                    {kb.bodyMarkdown.length > 260 ? "…" : ""}
                  </p>
                </div>
              ))}
            </div>
          )}

          {/* Full Interactive Checklist inside Drawer */}
          {activeInfoCase && activeInfoCase.tasks.length > 0 && (
            <div className="space-y-2 border-t border-border/60 pt-4">
              <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                Full Checklist ({activeInfoCase.tasks.filter((t) => t.done).length}/
                {activeInfoCase.tasks.length})
              </h3>
              <div className="space-y-1.5 rounded-xl bg-panel p-2">
                {activeInfoCase.tasks.map((task) => (
                  <SwipeChecklistRow
                    key={task.id}
                    label={task.title}
                    sublabel={`${task.team} · Due ${task.dueLabel}`}
                    checked={task.done}
                    onToggle={() => toggleCaseTask(activeInfoCase.id, task.id)}
                  />
                ))}
              </div>
            </div>
          )}

          {activeInfoJob && activeInfoJob.checklist && activeInfoJob.checklist.length > 0 && (
            <div className="space-y-2 border-t border-border/60 pt-4">
              <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                Job Checklist
              </h3>
              <div className="space-y-1.5 rounded-xl bg-panel p-2">
                {activeInfoJob.checklist.map((step, idx) => (
                  <SwipeChecklistRow
                    key={idx}
                    label={step.label}
                    checked={step.done}
                    disabled={isJobDone(activeInfoJob)}
                    onToggle={() => toggleJobChecklist(activeInfoJob.jobId, idx)}
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      </VendorBottomDrawer>

      {/* 1-TAP TICKET & MULTIMEDIA PROOF DRAWER */}
      <VendorTicketDrawer
        open={Boolean(ticketTarget)}
        onOpenChange={(open) => {
          if (!open) setTicketTarget(null)
        }}
        role="technician"
        authorName={activeVendorAuthorName}
        vendorActor={selectedVendorActor}
        caseRecord={activeTicketCase}
        job={activeTicketLinkedJob}
        unit={activeTicketUnit}
        primaryLock={activeTicketLock}
        onPrimaryComplete={activeTicketPrimaryComplete}
        primaryCompleteLabel={activeTicketPrimaryLabel}
        onOpenBlocker={activeTicketOpenBlocker}
      />
    </div>
  )
}

interface BacklogSectionProps {
  headingId: string
  openMaintenanceJobs: FieldJob[]
  allJobs: FieldJob[]
  scheduledCases: CaseRecord[]
  unitsById: Map<string, ArbioUnit>
  smartLocks: SmartLockDevice[]
  unlockFeedbackByLock: Record<string, UnlockFeedback>
  selectedVendorActor?: DevActorClaims
  acceptingJobId: number | null
  completingKey: string | null
  onAcceptJob: (jobId: number, openDrawerOnSuccess?: boolean) => void
  onToggleJobChecklist: (jobId: number, index: number) => void
  onCompleteJob: (job: FieldJob) => void
  onToggleCaseTask: (caseId: string, taskId: string) => void
  onResolveCase: (cs: CaseRecord, linkedLock?: SmartLockDevice) => void
  onTestUnlock: (lockId: string) => void
  onOpenBlocker: (target: BlockerTarget) => void
  onOpenInfo: (target: InfoTarget) => void
  onOpenTicket: (target: TicketTarget) => void
}

function BacklogSectionContent({
  headingId,
  openMaintenanceJobs,
  allJobs,
  scheduledCases,
  unitsById,
  smartLocks,
  unlockFeedbackByLock,
  selectedVendorActor,
  acceptingJobId,
  completingKey,
  onAcceptJob,
  onToggleJobChecklist,
  onCompleteJob,
  onToggleCaseTask,
  onResolveCase,
  onTestUnlock,
  onOpenBlocker,
  onOpenInfo,
  onOpenTicket,
}: BacklogSectionProps) {
  const totalCount = openMaintenanceJobs.length + scheduledCases.length

  return (
    <>
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <Settings2Icon className="size-4 shrink-0 text-faint" />
          <h2 id={headingId} className="text-sm font-semibold text-title sm:text-base">
            Scheduled Maintenance &amp; Parts Backlog
          </h2>
          <Badge variant="secondary" className="rounded-md font-mono text-[11px] tabular-nums">
            {totalCount}
          </Badge>
        </div>
      </div>

      {totalCount === 0 ? (
        <div className="flex items-center gap-2.5 rounded-xl bg-panel p-4 text-xs text-muted-foreground">
          <ClipboardIcon className="size-4 shrink-0 text-faint" />
          <span>No scheduled maintenance backlog in this city.</span>
        </div>
      ) : (
        <div className="space-y-3">
          {/* Maintenance Field Jobs (e.g. #31143390 Washing Machine Repair) */}
          {openMaintenanceJobs.map((job) => {
            const unit = unitsById.get(job.unitResourceId)
            const isBlocked = job.status === "blocked" || job.rawStatus === "blocked"
            const isCancelled = job.rawStatus === "cancelled"
            const quoteBlocked = isQuoteOrHoldBlocked(job)
            const estimateBadge = getJobEstimateBadge(job)
            const isVendorMismatch = Boolean(
              job.ticketId != null &&
                ((job.vendorId != null && selectedVendorActor?.vendor_id !== job.vendorId) ||
                  (job.workerId != null && selectedVendorActor?.worker_id !== job.workerId))
            )
            const commentProofCount = getJobCommentProofCount(job)
            return (
              <article key={job.jobId} className="min-w-0 space-y-3 rounded-xl bg-panel p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant="brand" className="rounded-md text-[11px] font-mono tabular-nums">
                      {job.ticketId != null ? `Ticket #${job.ticketId}` : "Field Job"}
                    </Badge>
                    {job.caseId && (
                      <Badge variant="secondary" className="rounded-md font-mono text-[11px] tabular-nums">
                        Case #{job.caseId}
                      </Badge>
                    )}
                    <Badge
                      variant={isBlocked || isCancelled ? "destructive" : "warning"}
                      className="rounded-md text-[11px] capitalize"
                    >
                      {job.rawStatus === "done_claimed"
                        ? "Awaiting proof"
                        : (job.rawStatus ?? job.statusName).replace(/_/g, " ")}
                    </Badge>
                    {estimateBadge && (
                      <Badge
                        variant={estimateBadge.variant}
                        className="rounded-md font-mono text-[11px] tabular-nums"
                      >
                        {estimateBadge.label}
                      </Badge>
                    )}
                    {isVendorMismatch && (
                      <Badge variant="warning" className="rounded-md text-[11px]">
                        Assigned to {job.assignees[0] ?? `vendor #${job.vendorId}`}
                      </Badge>
                    )}
                  </div>
                  <span className="font-mono text-xs text-faint tabular-nums">#{job.jobId}</span>
                </div>

                <div className="min-w-0 space-y-1">
                  <h3 className="text-base font-semibold text-balance text-title">
                    <button
                      type="button"
                      onClick={() => onOpenTicket({ kind: "job", jobId: job.jobId })}
                      className="w-full rounded-md text-left underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/30"
                    >
                      {job.name}
                    </button>
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    {unit?.name ?? job.listingExternalId}
                    {unit ? ` · ${formatFloorLabel(unit)} · ${unit.city}` : ""}
                    {job.assignees.length > 0 ? ` · ${job.assignees.join(", ")}` : ""}
                  </p>
                  {job.notes && (
                    <p className="rounded-lg bg-background px-3 py-2 text-xs text-pretty text-muted-foreground">
                      {job.notes}
                    </p>
                  )}
                </div>

                {job.blocker && (
                  <div className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive">
                    <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                    <span>Blocker: {job.blocker}</span>
                  </div>
                )}

                {job.checklist && job.checklist.length > 0 && (
                  <div className="space-y-1.5">
                    {job.checklist.map((step, idx) => (
                      <SwipeChecklistRow
                        key={idx}
                        label={step.label}
                        checked={step.done}
                        onToggle={() => onToggleJobChecklist(job.jobId, idx)}
                      />
                    ))}
                  </div>
                )}

                <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
                  {job.ticketId != null &&
                    job.vendorId != null &&
                    !isVendorMismatch &&
                    (job.rawStatus === "offered" || job.rawStatus === "open") && (
                    <Button
                      type="button"
                      variant={needsEstimate(job) ? "brand" : "default"}
                      disabled={acceptingJobId === job.jobId}
                      onClick={() => onAcceptJob(job.jobId, needsEstimate(job))}
                      className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                    >
                      <CheckIcon className="size-4 shrink-0" />
                      <span>
                        {acceptingJobId === job.jobId
                          ? "Accepting…"
                          : needsEstimate(job)
                            ? "Accept to Quote"
                            : job.scheduledTime
                              ? `Accept Assignment (${job.scheduledTime})`
                              : "Accept Assignment"}
                      </span>
                    </Button>
                  )}
                  {quoteBlocked ? (
                    !isCancelled ? (
                      <Button
                        type="button"
                        variant={needsEstimate(job) ? "brand" : "secondary"}
                        onClick={() => onOpenTicket({ kind: "job", jobId: job.jobId })}
                        className={cn(
                          "col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9",
                          !needsEstimate(job) && "bg-background text-title hover:bg-chip"
                        )}
                      >
                        <PenIcon className="size-4 shrink-0" />
                        <span>
                          {needsEstimate(job)
                            ? job.rawStatus === "offered" || job.rawStatus === "open"
                              ? "Open Estimate"
                              : "Give Estimate"
                            : "View Estimate"}
                        </span>
                      </Button>
                    ) : null
                  ) : (
                    <Button
                      type="button"
                      variant="brand"
                      disabled={completingKey === `job:${job.jobId}`}
                      onClick={() => onCompleteJob(job)}
                      className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                    >
                      <CheckIcon className="size-4 shrink-0" />
                      <span>
                        {completingKey === `job:${job.jobId}` ? "Finishing…" : "Mark Finished"}
                      </span>
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => onOpenTicket({ kind: "job", jobId: job.jobId })}
                    className="col-span-2 min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:col-span-1 sm:min-h-9 sm:px-3"
                  >
                    <PenIcon className="size-4 shrink-0" />
                    <span className="truncate">Ticket &amp; Proof</span>
                    {commentProofCount > 0 && (
                      <span className="inline-flex min-w-4.5 shrink-0 items-center justify-center rounded-md bg-brand px-1 font-mono text-[10px] leading-tight font-semibold text-brand-foreground tabular-nums">
                        {commentProofCount}
                      </span>
                    )}
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() =>
                      onOpenInfo({
                        kind: "job",
                        jobId: job.jobId,
                        unitId: unit?.resourceId,
                      })
                    }
                    className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                  >
                    <InfoIcon className="size-4 shrink-0" />
                    <span className="truncate">Access &amp; Info</span>
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() =>
                      onOpenBlocker({
                        kind: "job",
                        item: job,
                        unitName: unit?.name ?? job.listingExternalId,
                      })
                    }
                    className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                  >
                    <TriangleAlertIcon className="size-4 shrink-0 text-destructive" />
                    <span className="truncate">Blocker</span>
                  </Button>
                </div>
              </article>
            )
          })}

          {/* Non-urgent Technical Cases (e.g. CAS-05, CAS-09) */}
          {scheduledCases.map((cs) => {
            const unit = unitsById.get(cs.unitResourceIds[0] ?? "")
            const primaryLock = getPrimaryLockForUnit(unit, smartLocks)
            const unlockFeedback = primaryLock
              ? unlockFeedbackByLock[primaryLock.resourceId]
              : undefined
            const alreadyChecked = getAlreadyCheckedLine(cs)
            const visibleTasks = cs.tasks.slice(0, 2)
            const commentProofCount = getCaseCommentProofCount(cs)
            const linkedBackendJob = allJobs.find(
              (j) => j.caseId === cs.id && j.ticketId != null && !isJobDone(j)
            )
            const linkedEstimateBadge = linkedBackendJob
              ? getJobEstimateBadge(linkedBackendJob)
              : null
            const linkedQuoteBlocked = Boolean(
              linkedBackendJob && isQuoteOrHoldBlocked(linkedBackendJob)
            )

            return (
              <article key={cs.id} className="min-w-0 space-y-3 rounded-xl bg-panel p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant="warning" className="rounded-md text-[11px] capitalize">
                      {cs.priority}
                    </Badge>
                    {linkedBackendJob?.ticketId != null && (
                      <Badge variant="brand" className="rounded-md font-mono text-[11px] tabular-nums">
                        Ticket #{linkedBackendJob.ticketId}
                      </Badge>
                    )}
                    {linkedEstimateBadge && (
                      <Badge
                        variant={linkedEstimateBadge.variant}
                        className="rounded-md font-mono text-[11px] tabular-nums"
                      >
                        {linkedEstimateBadge.label}
                      </Badge>
                    )}
                    <span className="inline-flex items-center gap-1 rounded-md bg-background px-2 py-0.5 font-mono text-[11px] text-title tabular-nums">
                      <ClockIcon className="size-3 shrink-0 text-faint" />
                      {cs.slaLabel}
                    </span>
                  </div>
                  <span className="font-mono text-xs text-faint tabular-nums">{cs.id}</span>
                </div>

                <div className="min-w-0 space-y-1">
                  <h3 className="text-base font-semibold text-balance text-title">
                    <button
                      type="button"
                      onClick={() => onOpenTicket({ kind: "case", caseId: cs.id })}
                      className="w-full rounded-md text-left underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/30"
                    >
                      {cs.title}
                    </button>
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    {unit?.name ?? cs.city}
                    {unit ? ` · ${formatFloorLabel(unit)}` : ""} · {cs.city}
                  </p>
                </div>

                <div className="flex items-start gap-2 rounded-lg bg-background px-3 py-2 text-xs text-pretty text-foreground">
                  <InfoIcon className="mt-0.5 size-3.5 shrink-0 text-faint" />
                  <p className="min-w-0 flex-1 leading-snug">
                    <span className="font-semibold text-title">Already checked: </span>
                    {alreadyChecked}
                  </p>
                </div>

                {visibleTasks.length > 0 && (
                  <div className="space-y-1.5">
                    {visibleTasks.map((task) => (
                      <SwipeChecklistRow
                        key={task.id}
                        label={task.title}
                        sublabel={`${task.team} · Due ${task.dueLabel}`}
                        checked={task.done}
                        onToggle={() => onToggleCaseTask(cs.id, task.id)}
                      />
                    ))}
                  </div>
                )}

                {unlockFeedback && (
                  <div
                    role="status"
                    className={cn(
                      "rounded-lg px-3 py-2 text-xs font-medium",
                      unlockFeedback.ok
                        ? "bg-success-muted text-success"
                        : "bg-destructive-muted text-destructive"
                    )}
                  >
                    {unlockFeedback.message}
                  </div>
                )}

                <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
                  {linkedQuoteBlocked && linkedBackendJob ? (
                    linkedBackendJob.rawStatus !== "cancelled" ? (
                      <Button
                        type="button"
                        variant={needsEstimate(linkedBackendJob) ? "brand" : "secondary"}
                        onClick={() =>
                          onOpenTicket({ kind: "job", jobId: linkedBackendJob.jobId })
                        }
                        className={cn(
                          "col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9",
                          !needsEstimate(linkedBackendJob) &&
                            "bg-background text-title hover:bg-chip"
                        )}
                      >
                        <PenIcon className="size-4 shrink-0" />
                        <span>
                          {needsEstimate(linkedBackendJob) ? "Give Estimate" : "View Estimate"}
                        </span>
                      </Button>
                    ) : null
                  ) : (
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={completingKey === `case:${cs.id}`}
                      onClick={() => onResolveCase(cs, primaryLock)}
                      className="col-span-2 min-h-11 gap-1.5 bg-brand px-3 text-brand-foreground hover:bg-brand-hover sm:col-span-1 sm:min-h-9"
                    >
                      <CheckIcon className="size-4 shrink-0" />
                      <span>
                        {completingKey === `case:${cs.id}` ? "Finishing…" : "Mark Fixed"}
                      </span>
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => onOpenTicket({ kind: "case", caseId: cs.id })}
                    className={cn(
                      "min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3",
                      primaryLock ? "col-span-1" : "col-span-2 sm:col-span-1"
                    )}
                  >
                    <PenIcon className="size-4 shrink-0" />
                    <span className="truncate">Ticket &amp; Proof</span>
                    {commentProofCount > 0 && (
                      <span className="inline-flex min-w-4.5 shrink-0 items-center justify-center rounded-md bg-brand px-1 font-mono text-[10px] leading-tight font-semibold text-brand-foreground tabular-nums">
                        {commentProofCount}
                      </span>
                    )}
                  </Button>
                  {primaryLock && (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => onTestUnlock(primaryLock.resourceId)}
                      className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                    >
                      <BoltIcon className="size-4 shrink-0" />
                      <span className="truncate">Test Unlock</span>
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() =>
                      onOpenInfo({
                        kind: "case",
                        caseId: cs.id,
                        unitId: unit?.resourceId,
                      })
                    }
                    className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                  >
                    <InfoIcon className="size-4 shrink-0" />
                    <span className="truncate">Access &amp; Info</span>
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() =>
                      onOpenBlocker({
                        kind: "case",
                        item: cs,
                        unitName: unit?.name ?? cs.city,
                      })
                    }
                    className="min-h-11 min-w-0 gap-1.5 bg-background px-2.5 text-title hover:bg-chip sm:min-h-9 sm:px-3"
                  >
                    <TriangleAlertIcon className="size-4 shrink-0 text-destructive" />
                    <span className="truncate">Blocker</span>
                  </Button>
                </div>
              </article>
            )
          })}
        </div>
      )}
    </>
  )
}
