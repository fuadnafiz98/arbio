import * as React from "react"
import { useParams, useSearchParams } from "react-router"
import { Avatar, AvatarFallback, AvatarImage } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BellIcon,
  BoltIcon,
  CalendarIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  CircleCheckIcon,
  ClipboardIcon,
  ClockIcon,
  CopyIcon,
  InfoIcon,
  PenIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { getUnitPhotos } from "@/components/guest/guest-helpers"
import { SegmentedFilter } from "@/components/segmented-filter"
import {
  BottomTabBar,
  type BottomTabItem,
} from "@/components/bottom-tab-bar"
import { VendorCalendarView } from "@/components/vendor/vendor-calendar-view"
import { SwipeChecklistRow, VendorBottomDrawer } from "@/components/vendor/vendor-gestures"
import { VendorHeader } from "@/components/vendor/vendor-header"
import {
  VendorTicketDrawer,
  type PrimaryCompletePayload,
} from "@/components/vendor/vendor-ticket-drawer"
import { VendorTimeOffCard } from "@/components/vendor/vendor-unavailability-actions"
import { resolveWorkerContext } from "@/components/vendor/vendor-workers"
import { useArbioStore } from "@/data/store"
import type {
  AccessCode,
  ArbioUnit,
  CaseRecord,
  DevActorClaims,
  FieldJob,
  KnowledgeEntry,
  Reservation,
  SmartLockDevice,
} from "@/data/types"

type TechTab = "today" | "locks" | "calendar" | "done"

const VALID_TECH_TABS: readonly TechTab[] = ["today", "locks", "calendar", "done"]

const DESKTOP_MODE_OPTIONS = [
  { value: "today", label: "Jobs" },
  { value: "calendar", label: "Calendar" },
] as const

function parseTechTab(value: string | null): TechTab {
  if (value === "urgent" || value === "backlog") return "today"
  if (value && (VALID_TECH_TABS as readonly string[]).includes(value)) {
    return value as TechTab
  }
  return "today"
}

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

function matchesVendorWorkerScope(job: FieldJob, actor?: DevActorClaims): boolean {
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

type StatusBadgeIcon = "clock" | "check" | "alert" | "pen" | "info" | "calendar" | "live"

function getJobStatusMeta(
  job: FieldJob
): {
  label: string
  variant: "warning" | "destructive" | "success" | "secondary"
  icon: StatusBadgeIcon
} {
  const isStarted = Boolean(job.startedAt || job.rawStatus === "in_progress")
  if (job.rawStatus === "cancelled") {
    return { label: "Cancelled", variant: "destructive", icon: "alert" }
  }
  if (job.status === "blocked" || job.rawStatus === "blocked") {
    return { label: "Blocked", variant: "destructive", icon: "alert" }
  }
  if (job.rawStatus === "on_hold") {
    const eur = job.costEstimateEur != null ? `${formatEurCompact(job.costEstimateEur)} · ` : ""
    return { label: `${eur}Awaiting approval`, variant: "warning", icon: "clock" }
  }
  if (needsEstimate(job)) {
    return { label: "Quote needed", variant: "warning", icon: "pen" }
  }
  if (job.entryRequired) {
    return { label: "Entry consent", variant: "warning", icon: "info" }
  }
  if (job.rawStatus === "done_claimed") {
    return { label: "Proof needed", variant: "warning", icon: "clock" }
  }
  if (isStarted) {
    return { label: "In progress", variant: "success", icon: "live" }
  }
  if (job.rawStatus === "offered") {
    return { label: "New offer", variant: "warning", icon: "clock" }
  }
  if (job.rawStatus === "accepted") {
    if (job.quoteRequired && job.costEstimateEur != null) {
      return {
        label: `${formatEurCompact(job.costEstimateEur)} approved`,
        variant: "success",
        icon: "check",
      }
    }
    return { label: "Accepted", variant: "success", icon: "check" }
  }
  return {
    label: (job.rawStatus ?? job.statusName).replace(/_/g, " "),
    variant: "secondary",
    icon: "calendar",
  }
}

function StatusIcon({ kind }: { kind: StatusBadgeIcon }) {
  switch (kind) {
    case "live":
      return <span className="size-1.5 shrink-0 rounded-full bg-success" aria-hidden="true" />
    case "check":
      return <CircleCheckIcon className="size-3.5 shrink-0" aria-hidden="true" />
    case "alert":
      return <TriangleAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
    case "pen":
      return <PenIcon className="size-3.5 shrink-0" aria-hidden="true" />
    case "info":
      return <InfoIcon className="size-3.5 shrink-0" aria-hidden="true" />
    case "calendar":
      return <CalendarIcon className="size-3.5 shrink-0" aria-hidden="true" />
    default:
      return <ClockIcon className="size-3.5 shrink-0" aria-hidden="true" />
  }
}

function isTechnicalCase(cs: CaseRecord): boolean {
  if (cs.ownerTeam === "Maintenance") return true
  if (NON_TECH_RE.test(cs.title)) return false
  return TECH_KEYWORD_RE.test(cs.title)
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
      return (
        propToken.length > 2 &&
        k.title.toLowerCase().includes(propToken) &&
        (k.tags.includes("technical") ||
          k.tags.includes("access") ||
          k.tags.includes("safety") ||
          k.tags.includes("parking"))
      )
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
        <span className="size-1.5 shrink-0 rounded-full bg-success" aria-hidden="true" />
        <span className="font-mono text-[11px] tabular-nums">Wired</span>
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
        className="h-1.5 w-14 shrink-0 overflow-hidden rounded-full bg-chip"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`Battery ${pct}%`}
      >
        <div className={cn("h-full rounded-full", fillClass)} style={{ width: `${pct}%` }} />
      </div>
      <span className={cn("font-mono text-xs font-medium tabular-nums", textClass)}>{pct}%</span>
    </div>
  )
}

export function VendorTechnicianPage() {
  const {
    bootstrapLoaded: backendConnected,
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

  const { workerId } = useParams<{ workerId?: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const activeTab: TechTab = parseTechTab(searchParams.get("tab"))

  const handleSelectTab = React.useCallback(
    (tab: TechTab) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          if (tab === "today") {
            next.delete("tab")
          } else {
            next.set("tab", tab)
          }
          return next
        },
        { replace: true }
      )
    },
    [setSearchParams]
  )

  const {
    worker,
    persona: activeVendorPersona,
    curatedOptions,
  } = React.useMemo(
    () => resolveWorkerContext("technician", workerId, personas),
    [workerId, personas]
  )

  const workerCity = worker.city

  const selectedVendorActor: DevActorClaims | undefined = React.useMemo(() => {
    const claims = activeVendorPersona?.claims
    if (!claims) return undefined
    return {
      ...claims,
      ...(claims.vendor_id != null ? { vendor_id: claims.vendor_id } : {}),
      ...(claims.worker_id != null ? { worker_id: claims.worker_id } : {}),
    }
  }, [activeVendorPersona])

  const activeVendorAuthorName = activeVendorPersona?.claims.name ?? worker.name

  const [acceptingJobId, setAcceptingJobId] = React.useState<number | null>(null)
  const [completingKey, setCompletingKey] = React.useState<string | null>(null)
  const [showHealthyLocks, setShowHealthyLocks] = React.useState(false)
  const [showCompleted, setShowCompleted] = React.useState(false)
  const [timeOffOpen, setTimeOffOpen] = React.useState(false)
  const [unlockFeedbackByLock, setUnlockFeedbackByLock] = React.useState<
    Record<string, UnlockFeedback>
  >({})
  const [copiedId, setCopiedId] = React.useState<string | null>(null)

  const [blockerTarget, setBlockerTarget] = React.useState<BlockerTarget | null>(null)
  const [selectedBlockerChip, setSelectedBlockerChip] = React.useState<string>("")
  const [blockerNote, setBlockerNote] = React.useState("")
  const [infoTarget, setInfoTarget] = React.useState<InfoTarget | null>(null)
  const [ticketTarget, setTicketTarget] = React.useState<TicketTarget | null>(null)
  const [openedQuoteDecisions, setOpenedQuoteDecisions] = React.useState<ReadonlySet<number>>(
    () => new Set()
  )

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

  const maintenanceJobs = React.useMemo(() => {
    return jobs.filter((job) => {
      if (job.department === "housekeeping" || job.department === "cleaning") return false
      if (job.ticketId != null) {
        return matchesVendorWorkerScope(job, selectedVendorActor)
      }
      const unit = unitsById.get(job.unitResourceId)
      return !unit || unit.city === workerCity
    })
  }, [jobs, selectedVendorActor, unitsById, workerCity])

  const openBackendJobs = React.useMemo(() => {
    return maintenanceJobs
      .filter((j) => j.ticketId != null && !isJobDone(j))
      .sort((a, b) => {
        const ta = a.scheduledTime ?? "99:99"
        const tb = b.scheduledTime ?? "99:99"
        if (ta !== tb) return ta.localeCompare(tb)
        return (b.ticketId ?? 0) - (a.ticketId ?? 0)
      })
  }, [maintenanceJobs])

  const approvedQuoteNotices = openBackendJobs.flatMap((job) => {
    const decisionId = job.approvedQuoteDecisionId
    return decisionId != null &&
      !openedQuoteDecisions.has(decisionId) &&
      !job.startedAt &&
      ["open", "offered", "accepted"].includes(job.rawStatus ?? "")
      ? [{ decisionId, job }]
      : []
  })

  const openBacklogJobs = React.useMemo(
    () => maintenanceJobs.filter((j) => j.ticketId == null && !isJobDone(j)),
    [maintenanceJobs]
  )

  const finishedMaintenanceJobs = React.useMemo(
    () => maintenanceJobs.filter((j) => isJobDone(j)),
    [maintenanceJobs]
  )

  const techCases = React.useMemo(() => {
    return cases.filter((cs) => {
      if (!isTechnicalCase(cs)) return false
      if (cs.city !== workerCity) return false
      return true
    })
  }, [cases, workerCity])

  const urgentCases = React.useMemo(() => {
    return techCases
      .filter((cs) => cs.status !== "resolved" && cs.priority === "urgent")
      .sort((a, b) => a.id.localeCompare(b.id))
  }, [techCases])

  const resolvedCases = React.useMemo(
    () => techCases.filter((cs) => cs.status === "resolved"),
    [techCases]
  )

  const filteredLocks = React.useMemo(() => {
    return smartLocks
      .filter((l) => getLockCity(l, units) === workerCity)
      .sort((a, b) => {
        const aVal = a.batteryLevel ?? 999
        const bVal = b.batteryLevel ?? 999
        if (aVal !== bVal) return aVal - bVal
        return a.name.localeCompare(b.name)
      })
  }, [smartLocks, workerCity, units])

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

  const openTotal = openBackendJobs.length + urgentCases.length + openBacklogJobs.length
  const completedTotal = finishedMaintenanceJobs.length + resolvedCases.length

  const mobileTabs = React.useMemo<BottomTabItem<TechTab>[]>(
    () => [
      {
        id: "today",
        label: "Today",
        icon: ClipboardIcon,
        badge: backendConnected ? openTotal : 0,
        badgeTone: backendConnected && urgentCases.length > 0 ? "destructive" : "brand",
      },
      {
        id: "locks",
        label: "Locks",
        icon: BoltIcon,
        badge: backendConnected ? criticalLockCount : 0,
        badgeTone: "destructive",
      },
      {
        id: "calendar",
        label: "Calendar",
        icon: CalendarIcon,
      },
      {
        id: "done",
        label: "Done",
        icon: CircleCheckIcon,
        badge: backendConnected ? completedTotal : 0,
        badgeTone: "neutral",
      },
    ],
    [backendConnected, openTotal, urgentCases.length, criticalLockCount, completedTotal]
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
        openTicketDrawer({ kind: "job", jobId: job.jobId })
        return false
      }
      if (job.ticketId != null && job.proofType === "photo" && !hasJobPhotoProof(job)) {
        toast.add({
          title: `Photo proof required for #${job.ticketId}`,
          description: "Attach a completion photo before marking finished.",
          type: "warning",
        })
        openTicketDrawer({ kind: "job", jobId: job.jobId })
        return false
      }
      if (job.ticketId != null && job.proofType === "staff_note") {
        toast.add({
          title: `Note required for #${job.ticketId}`,
          description: "Enter what you observed on site before marking finished.",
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
          if (!ticketTarget) {
            openTicketDrawer({ kind: "case", caseId: cs.id })
          }
          return false
        }
        if (linkedJob.proofType === "staff_note" && !(payload?.note && payload.note.trim())) {
          const msg = "Observation note is required before marking finished."
          payload?.onResult?.({ ok: false, message: msg, missingProof: true })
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
        if (!task.done) toggleCaseTask(cs.id, task.id)
      }

      if (isBatterySwap && linkedLock) {
        updateSmartLockBattery(linkedLock.resourceId, 100, "online")
        recordCaseDecision(
          cs.id,
          `4× AA batteries replaced on ${linkedLock.name} (100% verified)`,
          activeVendorAuthorName,
          { silent: true }
        )
      } else {
        recordCaseDecision(
          cs.id,
          payload?.note?.trim() || "Field repair completed & verified on site",
          activeVendorAuthorName,
          { silent: true }
        )
      }

      updateCaseStatus(cs.id, "resolved")
      toast.add({
        title: isBatterySwap ? `${linkedLock?.name ?? cs.id} batteries swapped` : `${cs.id} marked fixed`,
        description: "Synced live to Operations.",
        type: "success",
      })
      return true
    },
    [
      activeVendorAuthorName,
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
          activeVendorAuthorName,
          { silent: true }
        )
        updateCaseStatus(linkedCase.id, "resolved")
      }
      setUnlockFeedbackByLock((prev) => ({
        ...prev,
        [lock.resourceId]: {
          ok: true,
          message: `Battery updated to 100% — ready for remote unlock.`,
          at: "Now",
        },
      }))
      toast.add({
        title: `${lock.name} battery at 100%`,
        description: "Synced to Smart Lock telemetry.",
        type: "success",
      })
    },
    [activeVendorAuthorName, cases, recordCaseDecision, updateCaseStatus, updateSmartLockBattery]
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
        description: "Pick one quick reason or add a short note.",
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

  // Active drawer objects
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

  const renderJobCard = (job: FieldJob) => {
    const unit = unitsById.get(job.unitResourceId)
    const statusMeta = getJobStatusMeta(job)
    const isOnHold = job.rawStatus === "on_hold"
    const isCancelled = job.rawStatus === "cancelled"
    const estimateNeeded = needsEstimate(job)
    const isAcceptable = Boolean(
      job.vendorId != null &&
        matchesVendorWorkerScope(job, selectedVendorActor) &&
        (job.rawStatus === "offered" || job.rawStatus === "open")
    )
    const checklist = job.checklist ?? []
    const doneSteps = checklist.filter((s) => s.done).length

    const primaryAction = (() => {
      if (isCancelled) return null
      if (isAcceptable && estimateNeeded) {
        return (
          <Button
            type="button"
            variant="brand"
            disabled={acceptingJobId === job.jobId}
            onClick={() =>
              void handleAcceptVendorJob(job.jobId, {
                openDrawerOnSuccess: true,
                ...(job.plannerManaged ? { offerGeneration: job.offerGeneration ?? null } : {}),
              })
            }
            className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
          >
            <CheckIcon className="size-3.5 shrink-0" />
            <span>
              {acceptingJobId === job.jobId
                ? "Accepting…"
                : job.assessmentOnly
                  ? "Accept Assessment"
                  : "Accept to Quote"}
            </span>
          </Button>
        )
      }
      if (job.rawStatus === "accepted" && estimateNeeded) {
        return (
          <Button
            type="button"
            variant="brand"
            onClick={() => openTicketDrawer({ kind: "job", jobId: job.jobId })}
            className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
          >
            <PenIcon className="size-3.5 shrink-0" />
            <span>Give Estimate</span>
          </Button>
        )
      }
      if (isOnHold) {
        return (
          <Button
            type="button"
            variant="secondary"
            onClick={() => openTicketDrawer({ kind: "job", jobId: job.jobId })}
            className="min-h-10 flex-1 gap-1.5 bg-background px-3 text-sm text-title hover:bg-chip sm:min-h-9 sm:flex-initial"
          >
            <span>View Estimate</span>
          </Button>
        )
      }
      if (job.entryRequired && job.rawStatus === "accepted") {
        return (
          <Button
            type="button"
            variant="brand"
            onClick={() => openTicketDrawer({ kind: "job", jobId: job.jobId })}
            className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
          >
            <span>Request Entry</span>
          </Button>
        )
      }
      if (isAcceptable) {
        return (
          <Button
            type="button"
            variant="brand"
            disabled={acceptingJobId === job.jobId}
            onClick={() =>
              void handleAcceptVendorJob(job.jobId, {
                ...(job.plannerManaged ? { offerGeneration: job.offerGeneration ?? null } : {}),
              })
            }
            className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
          >
            <CheckIcon className="size-3.5 shrink-0" />
            <span>
              {acceptingJobId === job.jobId
                ? "Accepting…"
                : job.scheduledTime
                  ? `Accept (${job.scheduledTime})`
                  : "Accept"}
            </span>
          </Button>
        )
      }
      return (
        <Button
          type="button"
          variant="brand"
          onClick={() => openTicketDrawer({ kind: "job", jobId: job.jobId })}
          className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
        >
          <CheckIcon className="size-3.5 shrink-0" />
          <span>Complete &amp; Proof</span>
        </Button>
      )
    })()

    return (
      <article
        key={job.jobId}
        className="min-w-0 space-y-3 rounded-xl bg-panel p-4 ring-1 ring-border/50"
      >
        {/* Top row: semantic status badge with icon + clean scheduled time (no raw IDs) */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <Badge
              variant={statusMeta.variant}
              className="gap-1.5 rounded-full py-1 pr-2.5 pl-1.5 text-[11px] font-medium"
            >
              <StatusIcon kind={statusMeta.icon} />
              <span>{statusMeta.label}</span>
            </Badge>
            {checklist.length > 0 && (
              <span className="font-mono text-[11px] text-faint tabular-nums">
                {doneSteps}/{checklist.length} steps
              </span>
            )}
          </div>
          {job.scheduledTime && (
            <span className="inline-flex shrink-0 items-center gap-1 font-mono text-xs font-medium text-title tabular-nums">
              <ClockIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span>{job.scheduledTime}</span>
            </span>
          )}
        </div>

        {/* Title & quiet location */}
        <div className="min-w-0 space-y-0.5">
          <h3 className="text-[15px] leading-snug font-semibold text-balance text-title">
            <button
              type="button"
              onClick={() => openTicketDrawer({ kind: "job", jobId: job.jobId })}
              className="w-full rounded-md text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/30"
            >
              {job.name}
            </button>
          </h3>
          <p className="truncate text-xs text-muted-foreground">
            {unit?.name ?? job.listingExternalId}
            {unit ? ` · ${formatFloorLabel(unit)}` : ""}
          </p>
        </div>

        {job.notes?.trim() && (
          <p className="line-clamp-2 text-xs leading-relaxed text-pretty text-muted-foreground">
            {job.notes.trim()}
          </p>
        )}

        {job.blocker && (
          <div className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
            <span className="min-w-0 flex-1">{job.blocker}</span>
          </div>
        )}

        {/* Single clean action row */}
        <div className="flex items-center gap-2 pt-0.5">
          {primaryAction}
          <Button
            type="button"
            variant="secondary"
            onClick={() => openTicketDrawer({ kind: "job", jobId: job.jobId })}
            className="min-h-10 bg-background px-3 text-sm font-medium text-title hover:bg-chip sm:min-h-9"
          >
            Details
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`Access and door codes for ${unit?.name ?? job.name}`}
            onClick={() =>
              openInfoDrawer({
                kind: "job",
                jobId: job.jobId,
                unitId: unit?.resourceId,
              })
            }
            className="size-10 shrink-0 rounded-lg bg-background text-muted-foreground hover:bg-chip hover:text-title sm:size-9"
          >
            <InfoIcon className="size-4" />
          </Button>
        </div>
      </article>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background text-foreground">
      <VendorHeader
        activeRole="technician"
        worker={worker}
        workerOptions={curatedOptions}
        onOpenTimeOff={() => setTimeOffOpen(true)}
        rightSlot={
          <div className="hidden lg:block">
            <SegmentedFilter
              ariaLabel="Switch technician view"
              value={activeTab === "calendar" ? "calendar" : "today"}
              onChange={(mode) => handleSelectTab(mode === "calendar" ? "calendar" : "today")}
              options={DESKTOP_MODE_OPTIONS}
            />
          </div>
        }
      />

      {activeTab === "calendar" ? (
        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <VendorCalendarView
            role="technician"
            cityFilter={workerCity}
            vendorActor={selectedVendorActor}
            onOpenTicket={openTicketDrawer}
          />
        </main>
      ) : (
        <main className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain">
          <div className="mx-auto w-full max-w-5xl space-y-5 px-4 pt-4 pb-6 sm:px-6 lg:pb-[max(2rem,env(safe-area-inset-bottom))]">
            {/* Calm Single-Worker Shift Header */}
            <div className="flex items-baseline justify-between gap-3">
              <div className="min-w-0">
                <h1 className="truncate text-lg font-semibold tracking-tight text-title sm:text-xl">
                  {worker.name}
                </h1>
                <p className="mt-0.5 truncate text-xs text-muted-foreground">
                  {worker.subtitle} · {formatShiftDateBadge(snapshotAt)}
                </p>
              </div>
              <p className="shrink-0 font-mono text-xs text-muted-foreground tabular-nums">
                {!backendConnected ? (
                  <span className="inline-block h-3.5 w-24 animate-pulse rounded bg-panel align-middle" />
                ) : (
                  <>
                    {openTotal} open
                    {criticalLockCount > 0 ? ` · ${criticalLockCount} low lock` : ""}
                  </>
                )}
              </p>
            </div>

            {/* 2-Column Desktop (Jobs 7 cols + Locks 5 cols) / Tabbed Mobile */}
            <div
              className={cn(
                "grid-cols-1 items-start gap-6 lg:grid lg:grid-cols-12",
                activeTab === "done" ? "hidden" : "grid"
              )}
            >
              {/* LEFT: ASSIGNED JOBS + URGENT */}
              <div
                className={cn(
                  "min-w-0 space-y-5 lg:col-span-7",
                  activeTab === "today" ? "block" : "hidden lg:block"
                )}
              >
                {!backendConnected ? (
                  <div className="space-y-2.5" aria-busy="true" aria-label="Loading assignments">
                    {[0, 1, 2].map((i) => (
                      <div
                        key={i}
                        className="h-32 animate-pulse rounded-xl bg-panel ring-1 ring-border/40"
                      />
                    ))}
                  </div>
                ) : openBackendJobs.length > 0 || openBacklogJobs.length > 0 || urgentCases.length > 0 ? (
                  <>
                    {openBackendJobs.length > 0 && (
                      <section aria-label="Assigned tickets" className="space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                            Assigned today
                          </h2>
                          <span className="font-mono text-xs text-faint tabular-nums">
                            {openBackendJobs.length}
                          </span>
                        </div>
                        <div className="space-y-2.5">
                          {openBackendJobs.map((job) => renderJobCard(job))}
                        </div>
                      </section>
                    )}

                    {urgentCases.length > 0 && (
                      <section aria-label="Urgent dispatches" className="space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                            Urgent alerts
                          </h2>
                          <span className="font-mono text-xs text-faint tabular-nums">
                            {urgentCases.length}
                          </span>
                        </div>
                        <div className="space-y-2.5">
                          {urgentCases.map((cs) => {
                            const unit = unitsById.get(cs.unitResourceIds[0] ?? "")
                            const primaryLock = getPrimaryLockForUnit(unit, smartLocks)
                            const isCriticalLock = Boolean(
                              primaryLock &&
                                primaryLock.batteryLevel !== null &&
                                primaryLock.batteryLevel <= 15
                            )
                            return (
                              <article
                                key={cs.id}
                                className="min-w-0 space-y-3 rounded-xl bg-panel p-4 ring-1 ring-border/50"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <Badge
                                    variant="destructive"
                                    className="gap-1.5 rounded-full py-1 pr-2.5 pl-1.5 text-[11px] font-medium"
                                  >
                                    {isCriticalLock && primaryLock ? (
                                      <BoltIcon className="size-3.5 shrink-0" aria-hidden="true" />
                                    ) : (
                                      <TriangleAlertIcon
                                        className="size-3.5 shrink-0"
                                        aria-hidden="true"
                                      />
                                    )}
                                    <span>
                                      {isCriticalLock && primaryLock
                                        ? `${primaryLock.batteryLevel}% battery`
                                        : "Urgent"}
                                    </span>
                                  </Badge>
                                  <span className="inline-flex items-center gap-1 font-mono text-xs text-muted-foreground tabular-nums">
                                    <ClockIcon className="size-3.5 shrink-0 text-faint" aria-hidden="true" />
                                    <span>{cs.slaLabel}</span>
                                  </span>
                                </div>

                                <div className="min-w-0 space-y-0.5">
                                  <h3 className="text-[15px] leading-snug font-semibold text-balance text-title">
                                    <button
                                      type="button"
                                      onClick={() => openTicketDrawer({ kind: "case", caseId: cs.id })}
                                      className="w-full rounded-md text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/30"
                                    >
                                      {cs.title}
                                    </button>
                                  </h3>
                                  <p className="truncate text-xs text-muted-foreground">
                                    {unit?.name ?? cs.city}
                                    {unit ? ` · ${formatFloorLabel(unit)}` : ""}
                                  </p>
                                </div>

                                <div className="flex items-center gap-2 pt-0.5">
                                  <Button
                                    type="button"
                                    variant="brand"
                                    disabled={completingKey === `case:${cs.id}`}
                                    onClick={() => void handleResolveCase(cs, primaryLock)}
                                    className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
                                  >
                                    <CheckIcon className="size-3.5 shrink-0" />
                                    <span>
                                      {completingKey === `case:${cs.id}`
                                        ? "Finishing…"
                                        : isCriticalLock
                                          ? "Log Swap Done"
                                          : "Mark Fixed"}
                                    </span>
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="secondary"
                                    onClick={() => openTicketDrawer({ kind: "case", caseId: cs.id })}
                                    className="min-h-10 bg-background px-3 text-sm font-medium text-title hover:bg-chip sm:min-h-9"
                                  >
                                    Details
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="ghost"
                                    size="icon"
                                    aria-label={`Access and door codes for ${unit?.name ?? cs.title}`}
                                    onClick={() =>
                                      openInfoDrawer({
                                        kind: "case",
                                        caseId: cs.id,
                                        unitId: unit?.resourceId,
                                      })
                                    }
                                    className="size-10 shrink-0 rounded-lg bg-background text-muted-foreground hover:bg-chip hover:text-title sm:size-9"
                                  >
                                    <InfoIcon className="size-4" />
                                  </Button>
                                </div>
                              </article>
                            )
                          })}
                        </div>
                      </section>
                    )}

                    {openBacklogJobs.length > 0 && (
                      <section aria-label="Other field jobs" className="space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                            Scheduled
                          </h2>
                          <span className="font-mono text-xs text-faint tabular-nums">
                            {openBacklogJobs.length}
                          </span>
                        </div>
                        <div className="space-y-2.5">
                          {openBacklogJobs.map((job) => renderJobCard(job))}
                        </div>
                      </section>
                    )}
                  </>
                ) : (
                  <div className="flex flex-col items-center gap-2 rounded-xl bg-panel px-6 py-10 text-center">
                    <span className="inline-flex size-10 items-center justify-center rounded-full bg-success-muted text-success">
                      <CircleCheckIcon className="size-5" />
                    </span>
                    <p className="text-sm font-semibold text-title">No open assignments</p>
                    <p className="max-w-xs text-xs text-pretty text-muted-foreground">
                      New repair tickets or quote requests for {worker.name} will appear here live.
                    </p>
                  </div>
                )}
              </div>

              {/* RIGHT: SMART LOCK MONITOR (desktop right rail / mobile Locks tab) */}
              <aside
                aria-labelledby="smart-lock-monitor-heading"
                className={cn(
                  "min-w-0 space-y-2.5 lg:sticky lg:top-4 lg:col-span-5",
                  activeTab === "locks" ? "block" : "hidden lg:block"
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <h2
                    id="smart-lock-monitor-heading"
                    className="text-xs font-medium tracking-wide text-muted-foreground uppercase"
                  >
                    Smart Locks · {workerCity}
                  </h2>
                  <span className="font-mono text-xs text-faint tabular-nums">
                    {filteredLocks.length}
                  </span>
                </div>

                <div className="space-y-2.5 rounded-xl bg-panel p-3.5 ring-1 ring-border/50">
                  {attentionLocks.length === 0 ? (
                    <div className="flex items-center gap-2.5 rounded-lg bg-background px-3 py-2.5 text-xs text-muted-foreground">
                      <CircleCheckIcon className="size-4 shrink-0 text-success" />
                      <span>All {workerCity} lock batteries are healthy</span>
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
                            className="space-y-2.5 rounded-lg bg-background p-3 ring-1 ring-border/60"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div className="min-w-0">
                                <div className="flex items-center gap-1.5">
                                  <span className="truncate text-sm font-medium text-title">
                                    {lock.name}
                                  </span>
                                  <Badge
                                    variant={isCrit ? "destructive" : "warning"}
                                    className="rounded-md px-1.5 py-0 text-[10px] font-medium"
                                  >
                                    {isCrit ? "Critical" : "Low"}
                                  </Badge>
                                </div>
                                <p className="mt-0.5 truncate text-xs text-muted-foreground">
                                  {unit?.name ?? lock.externalId}
                                  {arrival ? ` · ${arrival}` : ""}
                                </p>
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
                                    : "bg-destructive-muted text-destructive"
                                )}
                              >
                                {feedback.message}
                              </div>
                            )}

                            <div className="flex items-center gap-2">
                              <Button
                                type="button"
                                variant="default"
                                onClick={() => handleSwapLockBattery(lock)}
                                className="min-h-9 flex-1 gap-1.5 px-2.5 text-xs"
                              >
                                <CheckIcon className="size-3.5" />
                                <span>Log Swap (100%)</span>
                              </Button>
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() => handleTestUnlock(lock.resourceId)}
                                className="min-h-9 bg-panel px-2.5 text-xs text-title hover:bg-chip"
                              >
                                Test
                              </Button>
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {healthyLocks.length > 0 && (
                    <div>
                      <button
                        type="button"
                        aria-expanded={showHealthyLocks}
                        onClick={() => setShowHealthyLocks((prev) => !prev)}
                        className="flex min-h-9 w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-background hover:text-title"
                      >
                        <span>
                          {showHealthyLocks
                            ? `Hide ${healthyLocks.length} healthy locks`
                            : `${healthyLocks.length} healthy locks`}
                        </span>
                        {showHealthyLocks ? (
                          <ChevronUpIcon className="size-3.5 shrink-0" />
                        ) : (
                          <ChevronDownIcon className="size-3.5 shrink-0" />
                        )}
                      </button>

                      {showHealthyLocks && (
                        <div className="mt-1.5 divide-y divide-border/50 overflow-hidden rounded-lg bg-background">
                          {healthyLocks.map((lock) => {
                            const feedback = unlockFeedbackByLock[lock.resourceId]
                            return (
                              <div key={lock.resourceId} className="space-y-1.5 px-3 py-2">
                                <div className="flex items-center justify-between gap-2">
                                  <span className="truncate text-xs font-medium text-title">
                                    {lock.name}
                                  </span>
                                  <div className="flex shrink-0 items-center gap-2">
                                    <BatteryBar level={lock.batteryLevel} />
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="sm"
                                      onClick={() => handleTestUnlock(lock.resourceId)}
                                      className="h-7 px-2 text-xs text-muted-foreground hover:text-title"
                                    >
                                      Test
                                    </Button>
                                  </div>
                                </div>
                                {feedback && (
                                  <p
                                    role="status"
                                    className={cn(
                                      "text-[11px] font-medium",
                                      feedback.ok ? "text-success" : "text-destructive"
                                    )}
                                  >
                                    {feedback.message}
                                  </p>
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

            {/* COMPLETED SECTION */}
            <section
              aria-label="Completed jobs"
              className={cn(
                "min-w-0 lg:border-t lg:border-border/60 lg:pt-4",
                activeTab === "done" ? "block" : "hidden lg:block"
              )}
            >
              <button
                type="button"
                aria-expanded={showCompleted}
                onClick={() => setShowCompleted((prev) => !prev)}
                className="hidden min-h-9 w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-xs font-medium text-muted-foreground transition-colors hover:bg-panel hover:text-title lg:flex"
              >
                <span>Completed ({completedTotal})</span>
                {showCompleted ? (
                  <ChevronUpIcon className="size-3.5 shrink-0" />
                ) : (
                  <ChevronDownIcon className="size-3.5 shrink-0" />
                )}
              </button>

              <div className={cn("mt-2 space-y-2", showCompleted ? "block" : "block lg:hidden")}>
                {completedTotal === 0 ? (
                  <p className="rounded-xl bg-panel px-4 py-4 text-xs text-muted-foreground">
                    Completed assignments will appear here.
                  </p>
                ) : (
                  <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                    {finishedMaintenanceJobs.map((job) => {
                      const unit = unitsById.get(job.unitResourceId)
                      return (
                        <button
                          key={job.jobId}
                          type="button"
                          onClick={() => openTicketDrawer({ kind: "job", jobId: job.jobId })}
                          className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-chip"
                        >
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-sm font-medium text-title">{job.name}</p>
                            <p className="mt-0.5 truncate text-xs text-muted-foreground">
                              {unit?.name ?? job.listingExternalId}
                            </p>
                          </div>
                          <span className="shrink-0 font-mono text-xs text-success tabular-nums">
                            {job.finishedAt?.slice(11, 16) ?? "Done"}
                          </span>
                        </button>
                      )
                    })}
                    {resolvedCases.map((cs) => {
                      const unit = unitsById.get(cs.unitResourceIds[0] ?? "")
                      return (
                        <button
                          key={cs.id}
                          type="button"
                          onClick={() => openTicketDrawer({ kind: "case", caseId: cs.id })}
                          className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-chip"
                        >
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-sm font-medium text-title">{cs.title}</p>
                            <p className="mt-0.5 truncate text-xs text-muted-foreground">
                              {unit?.name ?? cs.city}
                            </p>
                          </div>
                          <span className="shrink-0 font-mono text-xs text-success">Fixed</span>
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>
            </section>
          </div>
        </main>
      )}

      {/* CLEAN 4-TAB MOBILE BOTTOM BAR */}
      <div aria-live="polite" className="max-h-36 shrink-0 overflow-y-auto">
        {approvedQuoteNotices.map(({ decisionId, job }) => (
          <div key={decisionId} className="mx-auto w-full max-w-5xl px-4 pb-2 sm:px-6">
            <Button
              type="button"
              variant="secondary"
              className="h-auto min-h-11 w-full justify-start gap-2.5 bg-success-muted px-3 py-2 text-left text-success"
              onClick={() => {
                setOpenedQuoteDecisions((opened) => new Set(opened).add(decisionId))
                openTicketDrawer({ kind: "job", jobId: job.jobId })
              }}
            >
              <BellIcon className="size-4 shrink-0" aria-hidden="true" />
              <span className="min-w-0 whitespace-normal">
                <span className="block font-semibold">
                  {job.costEstimateEur != null ? `${formatEurCompact(job.costEstimateEur)} quote approved` : "Repair quote approved"}
                </span>
                <span className="block text-xs font-normal text-foreground">
                  {unitsById.get(job.unitResourceId)?.name ?? job.name} · Open repair
                </span>
              </span>
            </Button>
          </div>
        ))}
      </div>

      <BottomTabBar<TechTab>
        ariaLabel="Technician sections"
        tabs={mobileTabs}
        activeTab={activeTab}
        onSelect={handleSelectTab}
      />

      {/* PROFILE & AVAILABILITY DRAWER (opened from top-right avatar menu) */}
      <VendorBottomDrawer
        open={timeOffOpen}
        onOpenChange={setTimeOffOpen}
        title="Profile & availability"
        description={worker.subtitle}
      >
        <div className="space-y-5">
          <div className="flex items-center gap-3 rounded-xl bg-panel p-3.5 ring-1 ring-border/50">
            <Avatar className="size-11 shrink-0 rounded-full outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
              {worker.avatarUrl ? <AvatarImage src={worker.avatarUrl} alt="" /> : null}
              <AvatarFallback className="bg-background text-sm font-semibold text-title">
                {worker.initials}
              </AvatarFallback>
            </Avatar>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <p className="truncate text-sm font-semibold text-title">{worker.name}</p>
                <Badge variant="success" className="rounded-md px-1.5 py-0 text-[10px] font-medium">
                  On shift
                </Badge>
              </div>
              <p className="mt-0.5 truncate text-xs text-muted-foreground">{worker.subtitle}</p>
            </div>
          </div>

          <div className="space-y-2.5">
            <div>
              <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                Report sick or unavailable
              </h3>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Hand back overlapping jobs to Operations for automatic reassignment.
              </p>
            </div>
            <VendorTimeOffCard
              key={worker.id}
              embedded
              defaultOpen
              workerLabel={worker.name}
              defaultDate={snapshotAt.slice(0, 10)}
              onClose={() => setTimeOffOpen(false)}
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
          </div>
        </div>
      </VendorBottomDrawer>

      {/* BLOCKER DRAWER */}
      <VendorBottomDrawer
        open={Boolean(blockerTarget)}
        onOpenChange={(open) => {
          if (!open) setBlockerTarget(null)
        }}
        title="Report field blocker"
        description={
          blockerTarget
            ? `${blockerTarget.kind === "case" ? blockerTarget.item.id : `#${blockerTarget.item.ticketId ?? blockerTarget.item.jobId}`} · ${blockerTarget.unitName}`
            : undefined
        }
        footer={
          <div className="flex w-full gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setBlockerTarget(null)}
              className="min-h-10 flex-1 sm:min-h-9"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              form="tech-blocker-form"
              variant="destructive"
              className="min-h-10 flex-1 font-medium sm:min-h-9"
            >
              Send Blocker Alert
            </Button>
          </div>
        }
      >
        <form id="tech-blocker-form" onSubmit={handleSubmitBlocker} className="space-y-4">
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">Quick reason</p>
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
                      "min-h-9 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors",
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
            <label htmlFor="tech-blocker-note" className="text-xs font-medium text-muted-foreground">
              Optional note for Operations
            </label>
            <textarea
              id="tech-blocker-note"
              name="blockerNote"
              rows={3}
              value={blockerNote}
              onChange={(e) => setBlockerNote(e.target.value)}
              placeholder="Part code, ETA, or meter reading…"
              className="w-full resize-none rounded-xl bg-panel px-3.5 py-2.5 text-sm text-foreground placeholder:text-faint outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
            />
          </div>
        </form>
      </VendorBottomDrawer>

      {/* ACCESS & INFO DRAWER */}
      <VendorBottomDrawer
        open={Boolean(infoTarget)}
        onOpenChange={(open) => {
          if (!open) setInfoTarget(null)
        }}
        title={activeInfoUnit?.name ?? activeInfoCase?.title ?? activeInfoLock?.name ?? "Access & Info"}
        description={
          activeInfoUnit
            ? `${activeInfoUnit.locationInBuilding} · ${activeInfoUnit.city}`
            : undefined
        }
        footer={
          <div className="flex w-full gap-2">
            {activeInfoJob && !isJobDone(activeInfoJob) && !isQuoteOrHoldBlocked(activeInfoJob) && (
              <Button
                type="button"
                variant="brand"
                disabled={completingKey === `job:${activeInfoJob.jobId}`}
                onClick={() => {
                  void handleQuickCompleteJob(activeInfoJob).then((ok) => {
                    if (ok) setInfoTarget(null)
                  })
                }}
                className="min-h-10 flex-1 gap-1.5 sm:min-h-9"
              >
                <CheckIcon className="size-4" />
                <span>Mark Finished</span>
              </Button>
            )}
            <Button
              type="button"
              variant="secondary"
              onClick={() => setInfoTarget(null)}
              className="min-h-10 flex-1 sm:min-h-9"
            >
              Close
            </Button>
          </div>
        }
      >
        <div className="space-y-4">
          {activeInfoUnit && (
            <div className="overflow-hidden rounded-xl bg-panel">
              <div className="relative h-32 w-full bg-chip">
                <img
                  src={getUnitPhotos(activeInfoUnit.resourceId)[0]}
                  alt={activeInfoUnit.name}
                  className="size-full object-cover"
                />
              </div>
              <div className="space-y-1 p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-title">{activeInfoUnit.name}</span>
                  <span className="font-mono text-xs text-muted-foreground">
                    {formatFloorLabel(activeInfoUnit)}
                  </span>
                </div>
                <p className="text-xs text-pretty text-muted-foreground">
                  {activeInfoUnit.locationInBuilding}
                </p>
              </div>
            </div>
          )}

          <div className="space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground">Active Door Codes</h3>
            {activeInfoCodes.length === 0 ? (
              <p className="rounded-lg bg-panel px-3 py-2.5 text-xs text-muted-foreground">
                No active keypad codes found — check physical key box instructions.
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
                      size="sm"
                      onClick={() => handleCopyText(entry.id, entry.code, "Door code")}
                      className="gap-1.5 bg-background text-title hover:bg-chip"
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

          {activeInfoLocks.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-xs font-medium text-muted-foreground">Smart Locks</h3>
              <div className="space-y-2">
                {activeInfoLocks.map((lock) => {
                  const feedback = unlockFeedbackByLock[lock.resourceId]
                  return (
                    <div key={lock.resourceId} className="space-y-2 rounded-lg bg-panel p-3">
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <p className="truncate text-xs font-medium text-title">{lock.name}</p>
                          <p className="font-mono text-[11px] text-faint">
                            Seen {formatLastSeen(lock.lastSeenAt)}
                          </p>
                        </div>
                        <BatteryBar level={lock.batteryLevel} />
                      </div>
                      {feedback && (
                        <p
                          role="status"
                          className={cn(
                            "text-xs font-medium",
                            feedback.ok ? "text-success" : "text-destructive"
                          )}
                        >
                          {feedback.message}
                        </p>
                      )}
                      <div className="flex gap-2">
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          onClick={() => handleTestUnlock(lock.resourceId)}
                          className="flex-1 bg-background text-title hover:bg-chip"
                        >
                          Test Unlock
                        </Button>
                        {lock.batteryLevel !== null && lock.batteryLevel <= 35 && (
                          <Button
                            type="button"
                            variant="default"
                            size="sm"
                            onClick={() => handleSwapLockBattery(lock)}
                            className="flex-1"
                          >
                            Log Swap (100%)
                          </Button>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {(activeInfoUnit?.wifi || activeInfoKnowledge.length > 0) && (
            <div className="space-y-2">
              <h3 className="text-xs font-medium text-muted-foreground">Wi-Fi &amp; Notes</h3>
              {activeInfoUnit?.wifi && (
                <div className="flex items-center justify-between gap-2 rounded-lg bg-panel px-3 py-2.5">
                  <div className="min-w-0">
                    <p className="text-xs text-muted-foreground">
                      {activeInfoUnit.wifi.networkName ?? activeInfoUnit.wifi.ssid ?? "Unit Wi-Fi"}
                    </p>
                    <p className="truncate font-mono text-xs font-semibold text-title">
                      {activeInfoUnit.wifi.password ?? "See router label"}
                    </p>
                  </div>
                  {activeInfoUnit.wifi.password && (
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() =>
                        handleCopyText(
                          `wifi-${activeInfoUnit.resourceId}`,
                          activeInfoUnit.wifi?.password ?? "",
                          "Wi-Fi password"
                        )
                      }
                      className="bg-background text-title hover:bg-chip"
                    >
                      Copy
                    </Button>
                  )}
                </div>
              )}
              {activeInfoKnowledge.map((kb) => (
                <div key={kb.resourceId} className="space-y-1 rounded-lg bg-panel p-3">
                  <p className="text-xs font-medium text-title">{kb.title}</p>
                  <p className="text-xs leading-relaxed text-pretty text-muted-foreground">
                    {kb.bodyMarkdown.replace(/\*\*/g, "").slice(0, 220)}
                    {kb.bodyMarkdown.length > 220 ? "…" : ""}
                  </p>
                </div>
              ))}
            </div>
          )}

          {activeInfoJob && activeInfoJob.checklist && activeInfoJob.checklist.length > 0 && (
            <div className="space-y-2 border-t border-border/60 pt-3">
              <h3 className="text-xs font-medium text-muted-foreground">Checklist</h3>
              <div className="space-y-1.5">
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

      {/* TICKET, ESTIMATE & PROOF DRAWER */}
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
