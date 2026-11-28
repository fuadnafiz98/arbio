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
import { VendorTicketDrawer } from "@/components/vendor/vendor-ticket-drawer"
import { useArbioStore } from "@/data/store"
import type {
  AccessCode,
  ArbioUnit,
  CaseRecord,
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
    smartLocks,
    cases,
    jobs,
    units,
    reservations,
    accessCodes,
    knowledge,
    triggerRemoteUnlock,
    updateSmartLockBattery,
    toggleCaseTask,
    updateCaseStatus,
    recordCaseDecision,
    toggleJobChecklist,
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
      if (job.department !== "maintenance") return false
      const unit = unitsById.get(job.unitResourceId)
      if (city !== "all" && unit?.city !== city) return false
      return true
    })
  }, [jobs, unitsById, city])

  const openMaintenanceJobs = React.useMemo(
    () => maintenanceJobs.filter((j) => j.status !== "finished"),
    [maintenanceJobs]
  )

  const finishedMaintenanceJobs = React.useMemo(
    () => maintenanceJobs.filter((j) => j.status === "finished"),
    [maintenanceJobs]
  )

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
        badge: urgentCases.length,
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
        badge: openMaintenanceJobs.length + scheduledCases.length,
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
      criticalLockCount,
      openMaintenanceJobs.length,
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

  const handleResolveCase = React.useCallback(
    (cs: CaseRecord, linkedLock?: SmartLockDevice) => {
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
        recordCaseDecision(cs.id, "Field repair completed & verified on site", "Field Technician", {
          silent: true,
        })
      }

      updateCaseStatus(cs.id, "resolved")
      toast.add({
        title: isBatterySwap ? `${linkedLock?.name ?? cs.id} batteries swapped` : `${cs.id} marked fixed`,
        description: isBatterySwap
          ? "Smart lock battery synced to 100% online and case resolved."
          : "Synced live to Operations & Guest Communication.",
        type: "success",
      })
    },
    [recordCaseDecision, toggleCaseTask, updateCaseStatus, updateSmartLockBattery]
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
      flagJobBlocker(blockerTarget.item.jobId, combined)
    } else {
      const nextStatus =
        selectedBlockerChip === "Owner sign-off > limit" ? "waiting_owner" : "waiting_team"
      recordCaseDecision(
        blockerTarget.item.id,
        `Field blocker: ${combined}`,
        "Field Technician",
        { silent: true }
      )
      updateCaseStatus(blockerTarget.item.id, nextStatus)
      toast.add({
        title: `Blocker logged on ${blockerTarget.item.id}`,
        description: combined,
        type: "error",
      })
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

  // Derive live objects for Ticket & Proof drawer
  const activeTicketCase =
    ticketTarget?.kind === "case" ? cases.find((c) => c.id === ticketTarget.caseId) : undefined
  const activeTicketJob =
    ticketTarget?.kind === "job" ? jobs.find((j) => j.jobId === ticketTarget.jobId) : undefined
  const activeTicketUnit = (() => {
    if (activeTicketCase?.unitResourceIds[0]) {
      return unitsById.get(activeTicketCase.unitResourceIds[0])
    }
    if (activeTicketJob?.unitResourceId) {
      return unitsById.get(activeTicketJob.unitResourceId)
    }
    return undefined
  })()
  const activeTicketLock = getPrimaryLockForUnit(activeTicketUnit, smartLocks)
  const activeTicketIsCriticalLock = Boolean(
    activeTicketLock && activeTicketLock.batteryLevel !== null && activeTicketLock.batteryLevel <= 15
  )
  const activeTicketPrimaryComplete = (() => {
    if (activeTicketCase && activeTicketCase.status !== "resolved") {
      return () => handleResolveCase(activeTicketCase, activeTicketLock)
    }
    if (activeTicketJob && activeTicketJob.status !== "finished") {
      return () => completeJob(activeTicketJob.jobId)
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
            onOpenTicket={setTicketTarget}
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
                <span className="hidden font-mono text-xs text-faint sm:inline">Sat 28 Nov</span>
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">
                <span className={cn("font-semibold", urgentCases.length > 0 ? "text-destructive" : "text-success")}>
                  {urgentCases.length} urgent now
                </span>
                {" · "}
                <span className={cn("font-semibold", criticalLockCount > 0 ? "text-destructive" : "text-title")}>
                  {criticalLockCount} critical {criticalLockCount === 1 ? "lock" : "locks"}
                </span>
                {openMaintenanceJobs.length + scheduledCases.length > 0 && (
                  <>
                    {" · "}
                    <span>{openMaintenanceJobs.length + scheduledCases.length} backlog</span>
                  </>
                )}
              </p>
            </div>

            <SegmentedFilter
              ariaLabel="Filter dispatches by city"
              value={city}
              onChange={setCity}
              options={CITY_OPTIONS}
              className="shrink-0"
            />
          </div>

          {/* Responsive 2-column Desktop (Dispatch Queue 7 cols + Smart Lock Monitor 5 cols) / Single-tab Mobile */}
          <div
            className={cn(
              "grid-cols-1 items-start gap-5 lg:grid lg:grid-cols-12",
              activeMobileTab === "done" ? "hidden" : "grid"
            )}
          >
            {/* LEFT COLUMN: PRIORITY 1 (URGENT NOW) + PRIORITY 3 (BACKLOG) */}
            <div
              className={cn(
                "min-w-0 space-y-5 lg:col-span-7",
                activeMobileTab === "urgent" || activeMobileTab === "backlog"
                  ? "block"
                  : "hidden lg:block"
              )}
            >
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
                            <Button
                              type="button"
                              variant={isHeroCritical ? "default" : "brand"}
                              onClick={() => handleResolveCase(cs, primaryLock)}
                              className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                            >
                              <CheckIcon className="size-4 shrink-0" />
                              <span>{isCriticalLock ? "Log Swap Done" : "Mark Fixed"}</span>
                            </Button>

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
                  openMaintenanceJobs={openMaintenanceJobs}
                  scheduledCases={scheduledCases}
                  unitsById={unitsById}
                  smartLocks={smartLocks}
                  unlockFeedbackByLock={unlockFeedbackByLock}
                  onToggleJobChecklist={toggleJobChecklist}
                  onCompleteJob={(jobId) => completeJob(jobId)}
                  onToggleCaseTask={toggleCaseTask}
                  onResolveCase={handleResolveCase}
                  onTestUnlock={handleTestUnlock}
                  onOpenBlocker={handleOpenBlocker}
                  onOpenInfo={setInfoTarget}
                  onOpenTicket={setTicketTarget}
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
            aria-labelledby="completed-shift-heading"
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
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono text-xs text-faint">#{job.jobId}</span>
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
                        <Badge variant="success" className="rounded-md text-[11px]">
                          Synced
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
            {activeInfoCase && activeInfoCase.status !== "resolved" && (
              <Button
                type="button"
                variant="brand"
                onClick={() => {
                  const lock = getPrimaryLockForUnit(activeInfoUnit, smartLocks)
                  handleResolveCase(activeInfoCase, lock)
                  setInfoTarget(null)
                }}
                className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
              >
                <CheckIcon className="size-4" />
                <span>Mark Fixed</span>
              </Button>
            )}
            {activeInfoJob && activeInfoJob.status !== "finished" && (
              <Button
                type="button"
                variant="brand"
                onClick={() => {
                  completeJob(activeInfoJob.jobId)
                  setInfoTarget(null)
                }}
                className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
              >
                <CheckIcon className="size-4" />
                <span>Mark Finished</span>
              </Button>
            )}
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
                    disabled={activeInfoJob.status === "finished"}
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
        authorName="Sophie Wendt"
        caseRecord={activeTicketCase}
        job={activeTicketJob}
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
  scheduledCases: CaseRecord[]
  unitsById: Map<string, ArbioUnit>
  smartLocks: SmartLockDevice[]
  unlockFeedbackByLock: Record<string, UnlockFeedback>
  onToggleJobChecklist: (jobId: number, index: number) => void
  onCompleteJob: (jobId: number) => void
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
  scheduledCases,
  unitsById,
  smartLocks,
  unlockFeedbackByLock,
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
            const isBlocked = job.status === "blocked"
            const commentProofCount = getJobCommentProofCount(job)
            return (
              <article key={job.jobId} className="min-w-0 space-y-3 rounded-xl bg-panel p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <Badge variant="brand" className="rounded-md text-[11px]">
                      Field Job
                    </Badge>
                    <Badge
                      variant={isBlocked ? "destructive" : "warning"}
                      className="rounded-md text-[11px]"
                    >
                      {job.statusName}
                    </Badge>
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
                  <Button
                    type="button"
                    variant="brand"
                    onClick={() => onCompleteJob(job.jobId)}
                    className="col-span-2 min-h-11 gap-1.5 px-3 sm:col-span-1 sm:min-h-9"
                  >
                    <CheckIcon className="size-4 shrink-0" />
                    <span>Mark Finished</span>
                  </Button>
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

            return (
              <article key={cs.id} className="min-w-0 space-y-3 rounded-xl bg-panel p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge variant="warning" className="rounded-md text-[11px] capitalize">
                      {cs.priority}
                    </Badge>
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
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => onResolveCase(cs, primaryLock)}
                    className="col-span-2 min-h-11 gap-1.5 bg-brand px-3 text-brand-foreground hover:bg-brand-hover sm:col-span-1 sm:min-h-9"
                  >
                    <CheckIcon className="size-4 shrink-0" />
                    <span>Mark Fixed</span>
                  </Button>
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
