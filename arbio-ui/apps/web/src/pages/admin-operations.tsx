import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  ArrowRightIcon,
  BoltIcon,
  CheckIcon,
  CircleCheckIcon,
  ClipboardIcon,
  EyeIcon,
  HouseIcon,
  InfoIcon,
  PlusIcon,
  SearchIcon,
  TriangleAlertIcon,
  UsersIcon,
  XIcon,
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
import { cn } from "@workspace/ui/lib/utils"

import { AdminHeader } from "@/components/admin/admin-header"
import { CASE_PRIORITY_META, formatTimeShort } from "@/components/admin/admin-helpers"
import {
  formatDateRange,
  formatGuestCount,
  formatLifecycleLabel,
  formatShortDate,
  getUnitPhotos,
} from "@/components/guest/guest-helpers"
import { useArbioStore } from "@/data/store"
import type { ArbioUnit, CaseRecord, FieldJob, Reservation, SmartLockDevice } from "@/data/types"
import { Link, navigate } from "@/lib/router"

type OperationsTab = "apartments" | "locks" | "jobs"
type CityFilter = "all" | "Berlin" | "Vienna"
type JobStatusFilter = "open" | "all" | "finished"
type JobDeptFilter = "all" | "housekeeping" | "maintenance"

const CITY_FILTERS: { id: CityFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "Berlin", label: "Berlin" },
  { id: "Vienna", label: "Vienna" },
]

const JOB_STATUS_FILTERS: { id: JobStatusFilter; label: string }[] = [
  { id: "open", label: "Open" },
  { id: "all", label: "All" },
  { id: "finished", label: "Finished" },
]

const JOB_DEPT_FILTERS: { id: JobDeptFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "housekeeping", label: "Housekeeping" },
  { id: "maintenance", label: "Maintenance" },
]

const MONO_PANEL_CLASS = "overflow-hidden rounded-xl bg-panel"

const NESTED_WELL_CLASS = "rounded-lg bg-background ring-1 ring-border/60"

const SEGMENTED_TRACK_CLASS = "inline-flex items-center gap-0.5 rounded-lg bg-panel p-1"

const SEGMENTED_THUMB_BASE_CLASS =
  "rounded-[calc(var(--radius-lg)-3px)] outline-none focus-visible:ring-2 focus-visible:ring-ring/30"

const SEGMENTED_THUMB_ACTIVE_CLASS = "bg-background text-title ring-1 ring-border/70 dark:bg-chip"

const SEGMENTED_THUMB_IDLE_CLASS = "text-muted-foreground hover:text-title"

const TACTILE_PRESS_CLASS =
  "transition-transform duration-150 ease-out motion-safe:active:scale-[0.98]"

function formatAddress(address: ArbioUnit["address"]): string {
  if (typeof address === "string") return address
  const parts = [address.street, address.zipCode, address.city].filter(Boolean)
  return parts.join(", ") || "Address on file"
}

function formatBedrooms(bedrooms: number): string {
  return bedrooms === 0 ? "Studio" : `${bedrooms} BR`
}

function getLockCity(lock: SmartLockDevice, linkedUnits: ArbioUnit[]): string {
  if (linkedUnits[0]?.city) return linkedUnits[0].city
  const lower = lock.name.toLowerCase()
  if (lower.includes("hofgarten") || lower.includes("stadtbahn")) return "Vienna"
  return "Berlin"
}

function getJobStatusMeta(job: FieldJob): {
  label: string
  variant: "secondary" | "warning" | "destructive" | "success"
  barClass: string
} {
  if (job.status === "finished") {
    return {
      label: "Finished",
      variant: "success",
      barClass: "bg-success",
    }
  }
  if (job.status === "blocked") {
    return {
      label: "Blocked",
      variant: "destructive",
      barClass: "bg-destructive",
    }
  }
  if (job.status === "in_progress") {
    return {
      label: "In progress",
      variant: "warning",
      barClass: "bg-warning",
    }
  }
  return {
    label: "Not started",
    variant: "secondary",
    barClass: "bg-title",
  }
}

function getActiveReservationForUnit(
  unitId: string,
  reservations: Reservation[]
): Reservation | undefined {
  const unitRsvs = reservations.filter((r) => r.unitResourceId === unitId)
  const during = unitRsvs.find((r) => r.lifecycleState === "during_stay")
  if (during) return during
  const arriving = unitRsvs
    .filter((r) => r.lifecycleState !== "completed" && r.lifecycleState !== "post_checkout")
    .sort((a, b) => a.arrivalDate.localeCompare(b.arrivalDate))
  return arriving[0] ?? unitRsvs[0]
}

function getUnitStaySummary(reservation?: Reservation): {
  label: string
  toneClass: string
} {
  if (!reservation) {
    return { label: "Vacant", toneClass: "text-muted-foreground" }
  }
  if (reservation.lifecycleState === "during_stay") {
    return { label: "Occupied", toneClass: "text-title" }
  }
  if (reservation.lifecycleState === "pre_checkin" && reservation.arrivalDate === "2026-11-28") {
    return { label: "Arriving today", toneClass: "text-success" }
  }
  if (
    reservation.lifecycleState === "pre_checkin" ||
    reservation.lifecycleState === "confirmed" ||
    reservation.lifecycleState === "booked"
  ) {
    return { label: `In ${formatShortDate(reservation.arrivalDate)}`, toneClass: "text-title" }
  }
  return { label: "Vacant", toneClass: "text-muted-foreground" }
}

function getPrimaryActiveCase(
  unitId: string,
  cases: CaseRecord[]
): {
  primary?: CaseRecord
  total: number
} {
  const active = cases
    .filter((c) => c.status !== "resolved" && c.unitResourceIds.includes(unitId))
    .sort((a, b) => CASE_PRIORITY_META[a.priority].order - CASE_PRIORITY_META[b.priority].order)
  return { primary: active[0], total: active.length }
}

function findBatteryCaseForLock(
  lock: SmartLockDevice,
  linkedUnits: ArbioUnit[],
  cases: CaseRecord[]
): CaseRecord | undefined {
  const unitIds = new Set(linkedUnits.map((u) => u.resourceId))
  return cases.find(
    (c) =>
      c.status !== "resolved" &&
      (c.id === "CAS-02" && lock.resourceId === "sml-a8eb8ee4c426"
        ? true
        : c.unitResourceIds.some((id) => unitIds.has(id)) &&
          (c.title.toLowerCase().includes("battery") ||
            c.title.toLowerCase().includes("lock") ||
            c.summary.includes(lock.resourceId)))
  )
}

export function AdminOperationsPage() {
  const {
    units,
    smartLocks,
    accessCodes,
    reservations,
    jobs,
    cases,
    knowledge,
    createCase,
    triggerRemoteUnlock,
    toggleJobChecklist,
    completeJob,
    flagJobBlocker,
  } = useArbioStore()

  const [activeTab, setActiveTab] = React.useState<OperationsTab>("apartments")
  const [cityFilter, setCityFilter] = React.useState<CityFilter>("all")
  const [searchQuery, setSearchQuery] = React.useState("")

  // Apartment inspection sheet
  const [inspectedUnitId, setInspectedUnitId] = React.useState<string | null>(null)

  // Smart lock test feedback
  const [unlockFeedback, setUnlockFeedback] = React.useState<
    Record<string, { ok: boolean; message: string }>
  >({})

  // Field jobs sub-filters and inline blocker composer
  const [jobStatusFilter, setJobStatusFilter] = React.useState<JobStatusFilter>("open")
  const [jobDeptFilter, setJobDeptFilter] = React.useState<JobDeptFilter>("all")
  const [blockerJobId, setBlockerJobId] = React.useState<number | null>(null)
  const [blockerDraft, setBlockerDraft] = React.useState("")

  const normalizedQuery = searchQuery.trim().toLowerCase()

  const unitsById = React.useMemo(() => {
    const map = new Map<string, ArbioUnit>()
    for (const u of units) map.set(u.resourceId, u)
    return map
  }, [units])

  const criticalLocks = React.useMemo(
    () =>
      smartLocks
        .filter((l) => l.batteryLevel !== null && l.batteryLevel <= 15)
        .sort((a, b) => (a.batteryLevel ?? 100) - (b.batteryLevel ?? 100)),
    [smartLocks]
  )

  const criticalLockCount = criticalLocks.length

  const worstCriticalLock = criticalLocks[0]
  const worstCriticalLockUnit = React.useMemo(() => {
    if (!worstCriticalLock) return undefined
    return units.find((u) => u.lockIds.includes(worstCriticalLock.resourceId))
  }, [units, worstCriticalLock])

  const openJobs = React.useMemo(() => jobs.filter((j) => j.status !== "finished"), [jobs])

  const blockedJobCount = React.useMemo(
    () => openJobs.filter((j) => j.status === "blocked").length,
    [openJobs]
  )

  const inProgressJobCount = React.useMemo(
    () => openJobs.filter((j) => j.status === "in_progress").length,
    [openJobs]
  )

  const activeIssueStats = React.useMemo(() => {
    let unitCount = 0
    let oosCount = 0
    for (const unit of units) {
      const unitOos = unit.amenities.filter((a) => a.status !== "operational").length
      const hasOpenCase = cases.some(
        (c) => c.status !== "resolved" && c.unitResourceIds.includes(unit.resourceId)
      )
      oosCount += unitOos
      if (unitOos > 0 || hasOpenCase) unitCount += 1
    }
    const openCaseCount = cases.filter((c) => c.status !== "resolved").length
    return { unitCount, oosCount, openCaseCount }
  }, [units, cases])

  const filteredUnits = React.useMemo(() => {
    return units.filter((u) => {
      if (cityFilter !== "all" && u.city !== cityFilter) return false
      if (!normalizedQuery) return true
      return (
        u.name.toLowerCase().includes(normalizedQuery) ||
        u.headline.toLowerCase().includes(normalizedQuery) ||
        u.city.toLowerCase().includes(normalizedQuery) ||
        u.propertyName.toLowerCase().includes(normalizedQuery) ||
        u.sku.toLowerCase().includes(normalizedQuery) ||
        u.locationInBuilding.toLowerCase().includes(normalizedQuery) ||
        u.operationalNotes.toLowerCase().includes(normalizedQuery)
      )
    })
  }, [units, cityFilter, normalizedQuery])

  const filteredLocks = React.useMemo(() => {
    const matching = smartLocks.filter((lock) => {
      const linkedUnits = units.filter((u) => u.lockIds.includes(lock.resourceId))
      const city = getLockCity(lock, linkedUnits)
      if (cityFilter !== "all" && city !== cityFilter) return false
      if (!normalizedQuery) return true
      return (
        lock.name.toLowerCase().includes(normalizedQuery) ||
        lock.resourceId.toLowerCase().includes(normalizedQuery) ||
        lock.provider.toLowerCase().includes(normalizedQuery) ||
        lock.deviceKind.toLowerCase().includes(normalizedQuery) ||
        city.toLowerCase().includes(normalizedQuery) ||
        linkedUnits.some((u) => u.name.toLowerCase().includes(normalizedQuery))
      )
    })

    // Always sort critical low-battery locks (<= 15%) to the very top
    return [...matching].sort((a, b) => {
      const aCrit = a.batteryLevel !== null && a.batteryLevel <= 15 ? 0 : 1
      const bCrit = b.batteryLevel !== null && b.batteryLevel <= 15 ? 0 : 1
      if (aCrit !== bCrit) return aCrit - bCrit

      const aHasBat = a.batteryLevel !== null ? 0 : 1
      const bHasBat = b.batteryLevel !== null ? 0 : 1
      if (aHasBat !== bHasBat) return aHasBat - bHasBat

      if (a.batteryLevel !== null && b.batteryLevel !== null && a.batteryLevel !== b.batteryLevel) {
        return a.batteryLevel - b.batteryLevel
      }
      return a.name.localeCompare(b.name)
    })
  }, [smartLocks, units, cityFilter, normalizedQuery])

  const filteredJobs = React.useMemo(() => {
    const statusOrder: Record<string, number> = {
      blocked: 0,
      in_progress: 1,
      not_started: 2,
      finished: 3,
    }

    return jobs
      .filter((job) => {
        const unit = unitsById.get(job.unitResourceId)
        if (cityFilter !== "all" && unit?.city !== cityFilter) return false
        if (jobStatusFilter === "open" && job.status === "finished") return false
        if (jobStatusFilter === "finished" && job.status !== "finished") return false
        if (jobDeptFilter !== "all" && job.department !== jobDeptFilter) return false
        if (!normalizedQuery) return true
        return (
          job.name.toLowerCase().includes(normalizedQuery) ||
          String(job.jobId).includes(normalizedQuery) ||
          (unit?.name.toLowerCase().includes(normalizedQuery) ?? false) ||
          (unit?.city.toLowerCase().includes(normalizedQuery) ?? false) ||
          job.assignees.some((a) => a.toLowerCase().includes(normalizedQuery)) ||
          (job.notes?.toLowerCase().includes(normalizedQuery) ?? false)
        )
      })
      .sort((a, b) => {
        const sa = statusOrder[a.status] ?? 2
        const sb = statusOrder[b.status] ?? 2
        if (sa !== sb) return sa - sb
        const dateCmp = (a.scheduledDate ?? "9999").localeCompare(b.scheduledDate ?? "9999")
        if (dateCmp !== 0) return dateCmp
        return (a.scheduledTime ?? "99:99").localeCompare(b.scheduledTime ?? "99:99")
      })
  }, [jobs, unitsById, cityFilter, jobStatusFilter, jobDeptFilter, normalizedQuery])

  const inspectedUnit = inspectedUnitId ? (unitsById.get(inspectedUnitId) ?? null) : null
  const inspectedReservation = inspectedUnit
    ? getActiveReservationForUnit(inspectedUnit.resourceId, reservations)
    : undefined
  const inspectedAccessCode = inspectedReservation
    ? accessCodes.find(
        (c) =>
          c.reservationResourceId === inspectedReservation.resourceId && c.status !== "expired"
      )
    : undefined
  const inspectedWifiKnowledge = inspectedUnit
    ? knowledge.find(
        (k) =>
          k.links.some((l) => l.resourceId === inspectedUnit.resourceId) &&
          (k.title.toLowerCase().includes("wi-fi") ||
            k.title.toLowerCase().includes("wifi") ||
            k.title.toLowerCase().includes("internet") ||
            k.bodyMarkdown.toLowerCase().includes("router"))
      )
    : undefined

  const handleOpenUnitTask = (unit: ArbioUnit) => {
    const oos = unit.amenities.filter((a) => a.status !== "operational")
    const created = createCase({
      title:
        oos.length > 0
          ? `${unit.name}: Follow up on ${oos[0].name}`
          : `${unit.name}: Operational inspection & check`,
      summary:
        oos.length > 0
          ? `Opened from Operations for ${unit.name} (${unit.city}). Amenity flagged out of service: ${oos.map((a) => a.name).join(", ")}.`
          : `Unit-level operational task opened from Operations for ${unit.name} (${unit.city}, Floor ${unit.floor}).`,
      scope: "unit",
      priority: oos.length > 0 ? "high" : "medium",
      unitResourceId: unit.resourceId,
      ownerTeam: oos.length > 0 ? "Maintenance" : "Property Management",
    })
    setInspectedUnitId(null)
    navigate(`/admin/tasks#${created.id}`)
  }

  const handleTestUnlock = (lock: SmartLockDevice) => {
    const result = triggerRemoteUnlock(lock.resourceId)
    setUnlockFeedback((prev) => ({
      ...prev,
      [lock.resourceId]: result,
    }))
  }

  const handleDispatchBatterySwap = (lock: SmartLockDevice, linkedUnits: ArbioUnit[]) => {
    const existing = findBatteryCaseForLock(lock, linkedUnits, cases)
    if (existing) {
      navigate(`/admin/tasks#${existing.id}`)
      return
    }
    const primaryUnit = linkedUnits[0]
    const created = createCase({
      title: `Battery swap: ${lock.name} (${lock.batteryLevel ?? "low"}%)`,
      summary: `Smart lock ${lock.name} (${lock.resourceId}) reported critical battery (${lock.batteryLevel ?? "low"}%). Dispatch technician to replace 4x AA batteries and verify keypad read-back.`,
      scope: "unit",
      priority: "urgent",
      unitResourceId: primaryUnit?.resourceId ?? "",
      ownerTeam: "Maintenance",
    })
    navigate(`/admin/tasks#${created.id}`)
  }

  const handleSubmitBlocker = (jobId: number) => {
    if (!blockerDraft.trim()) return
    flagJobBlocker(jobId, blockerDraft)
    setBlockerDraft("")
    setBlockerJobId(null)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background">
      <AdminHeader activeTab="operations" title="Operations" />

      <div className="min-h-0 flex-1 overflow-y-auto bg-background py-7 sm:py-9">
        <div className="mx-auto max-w-6xl space-y-5 px-4 sm:px-6 lg:px-8">
          {/* Page heading */}
          <header className="space-y-1">
            <h1 className="text-2xl font-semibold tracking-tight text-balance text-title">
              Operations
            </h1>
            <p className="max-w-[56ch] text-base text-pretty text-muted-foreground sm:text-sm">
              Apartments, smart locks, and field partner jobs across Berlin &amp; Vienna.
            </p>
          </header>

          {/* Compact Operations Pulse Strip */}
          <section aria-label="Operations pulse" className="@container">
            <div
              className={cn(
                MONO_PANEL_CLASS,
                "grid grid-cols-1 divide-y divide-border/70 @md:grid-cols-3 @md:divide-x @md:divide-y-0"
              )}
            >
              {/* Metric 1: Active issues */}
              <button
                type="button"
                onClick={() => setActiveTab("apartments")}
                className={cn(
                  "flex min-w-0 flex-col gap-1 px-4 py-3.5 text-left outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset",
                  TACTILE_PRESS_CLASS
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-medium text-muted-foreground">
                    Active issues
                  </span>
                  {activeTab === "apartments" && (
                    <span className="shrink-0 font-mono text-[10px] font-medium text-faint uppercase">
                      Viewing
                    </span>
                  )}
                </div>
                <div className="flex items-baseline gap-2">
                  <span
                    className={cn(
                      "font-mono text-lg font-semibold tabular-nums",
                      activeIssueStats.unitCount > 0 ? "text-title" : "text-success"
                    )}
                  >
                    {activeIssueStats.unitCount}
                  </span>
                  <span className="truncate text-xs text-muted-foreground">
                    {activeIssueStats.unitCount > 0
                      ? `${activeIssueStats.openCaseCount} open ${activeIssueStats.openCaseCount === 1 ? "case" : "cases"} · ${activeIssueStats.oosCount} OOS`
                      : "All units clear"}
                  </span>
                </div>
              </button>

              {/* Metric 2: Critical batteries */}
              <button
                type="button"
                onClick={() => setActiveTab("locks")}
                className={cn(
                  "flex min-w-0 flex-col gap-1 px-4 py-3.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset",
                  criticalLockCount > 0 ? "bg-destructive-muted" : "hover:bg-chip",
                  TACTILE_PRESS_CLASS
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={cn(
                      "truncate text-xs font-medium",
                      criticalLockCount > 0 ? "text-destructive" : "text-muted-foreground"
                    )}
                  >
                    Critical batteries
                  </span>
                  {activeTab === "locks" && (
                    <span className="shrink-0 font-mono text-[10px] font-medium text-faint uppercase">
                      Viewing
                    </span>
                  )}
                </div>
                <div className="flex min-w-0 items-baseline gap-1.5">
                  <span
                    className={cn(
                      "shrink-0 font-mono text-lg font-semibold tabular-nums",
                      criticalLockCount > 0 ? "text-destructive" : "text-success"
                    )}
                  >
                    {criticalLockCount}
                  </span>
                  <span
                    className={cn(
                      "truncate text-xs",
                      criticalLockCount > 0
                        ? "font-medium text-destructive"
                        : "text-muted-foreground"
                    )}
                  >
                    {criticalLockCount > 0 && worstCriticalLock
                      ? `· ${worstCriticalLockUnit?.name ?? worstCriticalLock.name} ${worstCriticalLock.batteryLevel}%`
                      : "All smart locks healthy"}
                  </span>
                </div>
              </button>

              {/* Metric 3: Open field jobs */}
              <button
                type="button"
                onClick={() => {
                  setActiveTab("jobs")
                  if (jobStatusFilter === "finished") setJobStatusFilter("open")
                }}
                className={cn(
                  "flex min-w-0 flex-col gap-1 px-4 py-3.5 text-left outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset",
                  TACTILE_PRESS_CLASS
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-medium text-muted-foreground">
                    Open field jobs
                  </span>
                  {activeTab === "jobs" && (
                    <span className="shrink-0 font-mono text-[10px] font-medium text-faint uppercase">
                      Viewing
                    </span>
                  )}
                </div>
                <div className="flex min-w-0 items-baseline gap-2">
                  <span className="shrink-0 font-mono text-lg font-semibold text-title tabular-nums">
                    {openJobs.length}
                  </span>
                  <span className="truncate text-xs text-muted-foreground">
                    {blockedJobCount > 0 ? (
                      <>
                        <span className="font-semibold text-destructive">
                          {blockedJobCount} blocked
                        </span>
                        {inProgressJobCount > 0 ? ` · ${inProgressJobCount} active` : ""}
                      </>
                    ) : inProgressJobCount > 0 ? (
                      `${inProgressJobCount} in progress`
                    ) : (
                      "None blocked"
                    )}
                  </span>
                </div>
              </button>
            </div>
          </section>

          {/* Primary section tabs + City filter + Search bar */}
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            {/* Mono segmented bar for sections — fits cleanly in 3 equal columns on 390px mobile */}
            <div
              role="tablist"
              aria-label="Operations sections"
              className="w-full lg:w-auto"
            >
              <div className="grid w-full grid-cols-3 items-center gap-0.5 rounded-lg bg-panel p-1 lg:inline-flex lg:w-auto">
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "apartments"}
                  onClick={() => setActiveTab("apartments")}
                  className={cn(
                    "inline-flex min-h-8 shrink-0 items-center justify-center gap-1 px-2 py-1 text-xs font-medium whitespace-nowrap sm:gap-1.5 sm:px-3.5 sm:text-sm",
                    SEGMENTED_THUMB_BASE_CLASS,
                    TACTILE_PRESS_CLASS,
                    activeTab === "apartments"
                      ? SEGMENTED_THUMB_ACTIVE_CLASS
                      : SEGMENTED_THUMB_IDLE_CLASS
                  )}
                >
                  <HouseIcon className="hidden size-3.5 shrink-0 sm:block" />
                  <span>Apartments</span>
                  <span className="font-mono text-[11px] text-faint tabular-nums sm:text-xs">
                    {units.length}
                  </span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "locks"}
                  onClick={() => setActiveTab("locks")}
                  className={cn(
                    "inline-flex min-h-8 shrink-0 items-center justify-center gap-1 px-2 py-1 text-xs font-medium whitespace-nowrap sm:gap-1.5 sm:px-3.5 sm:text-sm",
                    SEGMENTED_THUMB_BASE_CLASS,
                    TACTILE_PRESS_CLASS,
                    activeTab === "locks"
                      ? SEGMENTED_THUMB_ACTIVE_CLASS
                      : SEGMENTED_THUMB_IDLE_CLASS
                  )}
                >
                  <BoltIcon className="hidden size-3.5 shrink-0 sm:block" />
                  <span className="sm:hidden">Locks</span>
                  <span className="hidden sm:inline">Smart Locks</span>
                  <span className="font-mono text-[11px] text-faint tabular-nums sm:text-xs">
                    {smartLocks.length}
                  </span>
                  {criticalLockCount > 0 && (
                    <span
                      title={`${criticalLockCount} lock battery critical`}
                      className="inline-flex min-w-4 items-center justify-center rounded-md bg-destructive-muted px-1 py-0.5 font-mono text-[10px] font-semibold text-destructive tabular-nums sm:min-w-4.5 sm:px-1.5 sm:text-[11px]"
                    >
                      {criticalLockCount}
                    </span>
                  )}
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "jobs"}
                  onClick={() => setActiveTab("jobs")}
                  className={cn(
                    "inline-flex min-h-8 shrink-0 items-center justify-center gap-1 px-2 py-1 text-xs font-medium whitespace-nowrap sm:gap-1.5 sm:px-3.5 sm:text-sm",
                    SEGMENTED_THUMB_BASE_CLASS,
                    TACTILE_PRESS_CLASS,
                    activeTab === "jobs"
                      ? SEGMENTED_THUMB_ACTIVE_CLASS
                      : SEGMENTED_THUMB_IDLE_CLASS
                  )}
                >
                  <ClipboardIcon className="hidden size-3.5 shrink-0 sm:block" />
                  <span className="sm:hidden">Jobs</span>
                  <span className="hidden sm:inline">Field Jobs</span>
                  <span className="font-mono text-[11px] text-faint tabular-nums sm:text-xs">
                    {openJobs.length}
                  </span>
                </button>
              </div>
            </div>

            {/* City segmented filter + compact search */}
            <div className="flex flex-wrap items-center gap-2.5 sm:flex-nowrap">
              <div
                role="group"
                aria-label="Filter by city"
                className={SEGMENTED_TRACK_CLASS}
              >
                {CITY_FILTERS.map((city) => (
                  <button
                    key={city.id}
                    type="button"
                    aria-pressed={cityFilter === city.id}
                    onClick={() => setCityFilter(city.id)}
                    className={cn(
                      "min-h-7 px-3 py-1 text-xs font-medium",
                      SEGMENTED_THUMB_BASE_CLASS,
                      TACTILE_PRESS_CLASS,
                      cityFilter === city.id
                        ? SEGMENTED_THUMB_ACTIVE_CLASS
                        : SEGMENTED_THUMB_IDLE_CLASS
                    )}
                  >
                    {city.label}
                  </button>
                ))}
              </div>

              <div className="relative min-w-0 flex-1 sm:w-56 sm:flex-none">
                <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-faint" />
                <Input
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={
                    activeTab === "apartments"
                      ? "Search units…"
                      : activeTab === "locks"
                        ? "Search locks…"
                        : "Search jobs…"
                  }
                  aria-label="Search operations"
                  enterKeyHint="search"
                  className="h-9 rounded-lg bg-panel pr-7 pl-8 text-base sm:text-sm dark:bg-panel"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery("")}
                    aria-label="Clear search"
                    className={cn(
                      "absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-0.5 text-faint hover:text-title",
                      TACTILE_PRESS_CLASS
                    )}
                  >
                    <XIcon className="size-3.5" />
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* TAB 1: APARTMENTS */}
          {activeTab === "apartments" && (
            <section aria-label="Apartments" className="space-y-4">
              {filteredUnits.length === 0 ? (
                <div className={cn(MONO_PANEL_CLASS, "p-8 text-center")}>
                  <p className="text-sm font-medium text-title">No matching apartments</p>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Try clearing the search query or switching the city filter.
                  </p>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {filteredUnits.map((unit) => {
                    const thumb = getUnitPhotos(unit.resourceId)[0]
                    const oosAmenities = unit.amenities.filter((a) => a.status !== "operational")
                    const activeReservation = getActiveReservationForUnit(
                      unit.resourceId,
                      reservations
                    )
                    const staySummary = getUnitStaySummary(activeReservation)
                    const { primary: activeCase, total: activeCaseCount } = getPrimaryActiveCase(
                      unit.resourceId,
                      cases
                    )
                    const unitLocks = smartLocks.filter((l) => unit.lockIds.includes(l.resourceId))
                    const batteryLock =
                      unitLocks.find((l) => l.batteryLevel !== null) ?? unitLocks[0]
                    const isLockCritical =
                      batteryLock?.batteryLevel !== null &&
                      batteryLock?.batteryLevel !== undefined &&
                      batteryLock.batteryLevel <= 15
                    const isLockWarning =
                      batteryLock?.batteryLevel !== null &&
                      batteryLock?.batteryLevel !== undefined &&
                      batteryLock.batteryLevel > 15 &&
                      batteryLock.batteryLevel <= 35

                    return (
                      <article
                        key={unit.resourceId}
                        className={cn(MONO_PANEL_CLASS, "flex flex-col justify-between")}
                      >
                        <div className="space-y-4 p-5">
                          {/* Top row: Thumbnail + title + city + rating badge */}
                          <div className="flex items-start gap-3.5">
                            <img
                              src={thumb}
                              alt=""
                              className="size-18 shrink-0 rounded-lg object-cover outline-1 -outline-offset-1 outline-border sm:size-20"
                            />
                            <div className="min-w-0 flex-1 space-y-1">
                              <div className="flex items-start justify-between gap-2">
                                <div className="min-w-0">
                                  <h2 className="truncate text-base font-semibold text-title">
                                    {unit.name}
                                  </h2>
                                  <p className="truncate text-xs text-muted-foreground">
                                    {unit.city} · {unit.propertyName}
                                  </p>
                                </div>
                                <span className="shrink-0 rounded-md bg-background px-2 py-0.5 font-mono text-xs font-medium text-title ring-1 ring-border/60 tabular-nums">
                                  ★ {unit.avgRating.toFixed(1)}
                                </span>
                              </div>
                              <p className="line-clamp-1 text-sm text-muted-foreground">
                                {unit.headline}
                              </p>
                              <p className="truncate text-xs text-faint tabular-nums">
                                Floor {unit.floor} · {unit.area} m² ·{" "}
                                {formatBedrooms(unit.bedrooms)} · Max {unit.maxOccupancy}
                              </p>
                            </div>
                          </div>

                          {/* Structured 3-cell solid status strip */}
                          <div className={cn(NESTED_WELL_CLASS, "grid grid-cols-3 gap-2 p-2.5")}>
                            {/* Cell 1: Stay */}
                            <div className="min-w-0 space-y-0.5 px-1">
                              <p className="truncate text-[11px] font-medium text-faint">Stay</p>
                              <p
                                className={cn(
                                  "truncate text-xs font-semibold",
                                  staySummary.toneClass
                                )}
                              >
                                {staySummary.label}
                              </p>
                            </div>

                            {/* Cell 2: Smart Lock */}
                            <div className="min-w-0 space-y-0.5 border-l border-border/60 pl-2.5">
                              <p className="truncate text-[11px] font-medium text-faint">
                                Smart Lock
                              </p>
                              <p
                                className={cn(
                                  "truncate font-mono text-xs font-semibold tabular-nums",
                                  isLockCritical
                                    ? "text-destructive"
                                    : isLockWarning
                                      ? "text-warning"
                                      : "text-title"
                                )}
                              >
                                {batteryLock
                                  ? batteryLock.batteryLevel !== null
                                    ? `${batteryLock.batteryLevel}%`
                                    : "Wired"
                                  : "—"}
                              </p>
                            </div>

                            {/* Cell 3: Cases */}
                            <div className="min-w-0 space-y-0.5 border-l border-border/60 pl-2.5">
                              <p className="truncate text-[11px] font-medium text-faint">Cases</p>
                              {activeCase ? (
                                <Link
                                  href={`/admin/tasks#${activeCase.id}`}
                                  className={cn(
                                    "inline-flex max-w-full items-center gap-1 font-mono text-xs font-semibold underline-offset-2 hover:underline tabular-nums",
                                    TACTILE_PRESS_CLASS,
                                    activeCase.priority === "urgent"
                                      ? "text-destructive"
                                      : activeCase.priority === "high"
                                        ? "text-warning"
                                        : "text-title"
                                  )}
                                >
                                  <span className="truncate">
                                    {activeCase.id}
                                    {activeCaseCount > 1 ? ` +${activeCaseCount - 1}` : ""}
                                  </span>
                                  <ArrowRightIcon className="size-3 shrink-0" />
                                </Link>
                              ) : (
                                <p className="truncate text-xs font-semibold text-success">
                                  All clear
                                </p>
                              )}
                            </div>
                          </div>

                          {/* Out-of-service amenity badge strip — ONLY when OOS */}
                          {oosAmenities.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              {oosAmenities.map((amenity) => (
                                <span
                                  key={amenity.name}
                                  className="inline-flex items-center gap-1.5 rounded-md bg-destructive-muted px-2.5 py-1 text-xs font-medium text-destructive ring-1 ring-destructive/20"
                                >
                                  <TriangleAlertIcon className="size-3 shrink-0" />
                                  <span>{amenity.name} · Out of service</span>
                                </span>
                              ))}
                            </div>
                          )}
                        </div>

                        {/* Clean, consistent card footer across all units */}
                        <div className="flex flex-col gap-2.5 border-t border-border/60 px-5 py-3">
                          <span className="truncate font-mono text-[11px] text-faint">
                            {unit.locationInBuilding}
                          </span>
                          <div className="flex items-center justify-end gap-1.5">
                            <Button
                              type="button"
                              variant="tactile-soft"
                              size="sm"
                              onClick={() => setInspectedUnitId(unit.resourceId)}
                            >
                              <EyeIcon className="size-3.5 shrink-0" />
                              Inspect unit
                            </Button>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => handleOpenUnitTask(unit)}
                            >
                              <PlusIcon className="size-3.5 shrink-0" />
                              Open Task
                            </Button>
                          </div>
                        </div>
                      </article>
                    )
                  })}
                </div>
              )}
            </section>
          )}

          {/* TAB 2: SMART LOCKS */}
          {activeTab === "locks" && (
            <section aria-label="Smart Locks" className="space-y-4">
              {filteredLocks.length === 0 ? (
                <div className={cn(MONO_PANEL_CLASS, "p-8 text-center")}>
                  <p className="text-sm font-medium text-title">No matching smart locks</p>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Adjust your city filter or search terms to see all smart access hardware.
                  </p>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {filteredLocks.map((lock) => {
                    const linkedUnits = units.filter((u) => u.lockIds.includes(lock.resourceId))
                    const city = getLockCity(lock, linkedUnits)
                    const isCritical = lock.batteryLevel !== null && lock.batteryLevel <= 15
                    const isLow =
                      lock.batteryLevel !== null &&
                      lock.batteryLevel > 15 &&
                      lock.batteryLevel <= 35
                    const isWired = lock.provider === "vendor_a" || lock.batteryLevel === null
                    const existingBatteryCase = isCritical
                      ? findBatteryCaseForLock(lock, linkedUnits, cases)
                      : undefined
                    const feedback = unlockFeedback[lock.resourceId]

                    const gaugeColorClass = isCritical
                      ? "bg-destructive"
                      : isLow
                        ? "bg-warning"
                        : "bg-success"

                    return (
                      <article
                        key={lock.resourceId}
                        className={cn(
                          "flex flex-col justify-between overflow-hidden rounded-xl bg-panel",
                          isCritical
                            ? "ring-1 ring-destructive/30 dark:ring-destructive/35"
                            : "dark:ring-1 dark:ring-white/6"
                        )}
                      >
                        <div>
                          {/* Header */}
                          <div
                            className={cn(
                              "flex items-start justify-between gap-3 px-5 pt-5 pb-3.5",
                              isCritical && "border-b border-destructive/15"
                            )}
                          >
                            <div className="min-w-0 space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <h2 className="truncate text-base font-semibold text-title">
                                  {lock.name}
                                </h2>
                                <Badge
                                  variant={
                                    isCritical ? "destructive" : isLow ? "warning" : "success"
                                  }
                                  className={cn(
                                    "shrink-0 rounded-md",
                                    isCritical && "ring-1 ring-destructive/25"
                                  )}
                                >
                                  {isCritical
                                    ? "Critical"
                                    : isLow
                                      ? "Low battery"
                                      : isWired
                                        ? "Wired · Online"
                                        : "Online"}
                                </Badge>
                              </div>
                              <p className="truncate text-xs text-muted-foreground">
                                {lock.deviceKind} · {lock.resourceId}
                              </p>
                            </div>

                            {lock.batteryLevel !== null ? (
                              <div className="shrink-0 text-right">
                                <span
                                  className={cn(
                                    "font-mono font-semibold tabular-nums",
                                    isCritical
                                      ? "text-2xl leading-none text-destructive"
                                      : isLow
                                        ? "text-xl leading-none text-warning"
                                        : "text-xl leading-none text-title"
                                  )}
                                >
                                  {lock.batteryLevel}%
                                </span>
                                <p className="mt-0.5 text-[10px] font-medium text-faint">Battery</p>
                              </div>
                            ) : (
                              <span className="shrink-0 rounded-md bg-background px-2.5 py-1 font-mono text-xs font-medium text-muted-foreground ring-1 ring-border/60">
                                Mains
                              </span>
                            )}
                          </div>

                          <div className="space-y-3.5 px-5 py-4">
                            {/* Color-coded squircle battery gauge bar or wired readout */}
                            {lock.batteryLevel !== null ? (
                              <div className="space-y-2">
                                <div
                                  role="progressbar"
                                  aria-label={`${lock.name} battery level`}
                                  aria-valuemin={0}
                                  aria-valuemax={100}
                                  aria-valuenow={lock.batteryLevel}
                                  className={cn(
                                    "h-2 w-full overflow-hidden rounded-md bg-background ring-1",
                                    isCritical ? "ring-destructive/20" : "ring-border/60"
                                  )}
                                >
                                  <div
                                    className={cn("h-full rounded-md", gaugeColorClass)}
                                    style={{
                                      width: `${Math.max(4, Math.min(100, lock.batteryLevel))}%`,
                                    }}
                                  />
                                </div>
                                {isCritical && (
                                  <p className="flex items-start gap-1.5 text-xs font-medium text-destructive">
                                    <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                                    <span>
                                      Replace 4× AA batteries immediately — keypad may lose lock
                                      sync before tonight&apos;s arrival.
                                    </span>
                                  </p>
                                )}
                              </div>
                            ) : (
                              <div
                                className={cn(
                                  NESTED_WELL_CLASS,
                                  "flex items-center justify-between px-3 py-2 text-xs text-muted-foreground"
                                )}
                              >
                                <span>Mains-powered wired entry keypad</span>
                                <span className="font-mono text-[11px] text-faint">No battery</span>
                              </div>
                            )}

                            {/* Structured 2-cell solid metadata strip */}
                            <div
                              className={cn(
                                "grid grid-cols-2 gap-2 rounded-lg bg-background p-2.5 ring-1",
                                isCritical ? "ring-destructive/20" : "ring-border/60"
                              )}
                            >
                              <div className="min-w-0 space-y-0.5 px-1">
                                <p className="truncate text-[11px] font-medium text-faint">
                                  Apartment &amp; City
                                </p>
                                <p className="truncate text-xs font-semibold text-title">
                                  {linkedUnits.length > 0
                                    ? linkedUnits.map((u) => u.name).join(", ")
                                    : "Common entrance"}
                                </p>
                                <p className="truncate text-[11px] text-muted-foreground">{city}</p>
                              </div>

                              <div className="min-w-0 space-y-0.5 border-l border-border/60 pl-2.5">
                                <p className="truncate text-[11px] font-medium text-faint">
                                  Provider &amp; Last Seen
                                </p>
                                <p className="truncate font-mono text-xs font-semibold text-title">
                                  {lock.provider}
                                </p>
                                <p className="truncate font-mono text-[11px] text-muted-foreground tabular-nums">
                                  Seen {formatTimeShort(lock.lastSeenAt)}
                                </p>
                              </div>
                            </div>

                            {/* Live test unlock feedback */}
                            {feedback && (
                              <div
                                className={cn(
                                  "flex items-start gap-2 rounded-lg px-3 py-2 text-xs ring-1",
                                  feedback.ok
                                    ? "bg-success-muted text-success ring-success/20"
                                    : isCritical
                                      ? "bg-background text-destructive ring-destructive/25"
                                      : "bg-destructive-muted text-destructive ring-destructive/20"
                                )}
                              >
                                {feedback.ok ? (
                                  <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0" />
                                ) : (
                                  <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                                )}
                                <span>{feedback.message}</span>
                              </div>
                            )}
                          </div>
                        </div>

                        {/* Footer: Actions */}
                        <div
                          className={cn(
                            "flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3",
                            isCritical ? "border-destructive/15" : "border-border/60"
                          )}
                        >
                          <Button
                            type="button"
                            variant="tactile-soft"
                            size="sm"
                            onClick={() => handleTestUnlock(lock)}
                          >
                            <BoltIcon className="size-3.5 shrink-0" />
                            Test Unlock
                          </Button>

                          {isCritical && (
                            <Button
                              type="button"
                              variant="brand"
                              size="sm"
                              onClick={() => handleDispatchBatterySwap(lock, linkedUnits)}
                            >
                              <TriangleAlertIcon className="size-3.5 shrink-0" />
                              {existingBatteryCase
                                ? `Dispatch Battery Swap (${existingBatteryCase.id})`
                                : "Dispatch Battery Swap"}
                            </Button>
                          )}
                        </div>
                      </article>
                    )
                  })}
                </div>
              )}
            </section>
          )}

          {/* TAB 3: FIELD JOBS */}
          {activeTab === "jobs" && (
            <section aria-label="Field Jobs" className="space-y-4">
              {/* Mono segmented sub-filter bars */}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2.5">
                  <div
                    role="group"
                    aria-label="Filter jobs by status"
                    className={SEGMENTED_TRACK_CLASS}
                  >
                    {JOB_STATUS_FILTERS.map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        aria-pressed={jobStatusFilter === opt.id}
                        onClick={() => setJobStatusFilter(opt.id)}
                        className={cn(
                          "min-h-7 px-3 py-1 text-xs font-medium",
                          SEGMENTED_THUMB_BASE_CLASS,
                          TACTILE_PRESS_CLASS,
                          jobStatusFilter === opt.id
                            ? SEGMENTED_THUMB_ACTIVE_CLASS
                            : SEGMENTED_THUMB_IDLE_CLASS
                        )}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>

                  <div
                    role="group"
                    aria-label="Filter jobs by department"
                    className={SEGMENTED_TRACK_CLASS}
                  >
                    {JOB_DEPT_FILTERS.map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        aria-pressed={jobDeptFilter === opt.id}
                        onClick={() => setJobDeptFilter(opt.id)}
                        className={cn(
                          "min-h-7 px-3 py-1 text-xs font-medium",
                          SEGMENTED_THUMB_BASE_CLASS,
                          TACTILE_PRESS_CLASS,
                          jobDeptFilter === opt.id
                            ? SEGMENTED_THUMB_ACTIVE_CLASS
                            : SEGMENTED_THUMB_IDLE_CLASS
                        )}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                <p className="font-mono text-xs text-faint tabular-nums">
                  Showing {filteredJobs.length} {filteredJobs.length === 1 ? "job" : "jobs"}
                </p>
              </div>

              {filteredJobs.length === 0 ? (
                <div className={cn(MONO_PANEL_CLASS, "p-8 text-center")}>
                  <p className="text-sm font-medium text-title">No jobs match these filters</p>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Switch status, department, or city filters to inspect other field partner jobs.
                  </p>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {filteredJobs.map((job) => {
                    const unit = unitsById.get(job.unitResourceId)
                    const statusMeta = getJobStatusMeta(job)
                    const isDone = job.status === "finished"
                    const checklist = job.checklist ?? []
                    const doneCount = checklist.filter((i) => i.done).length
                    const allChecked = checklist.length > 0 && doneCount === checklist.length
                    const progressPct =
                      checklist.length > 0 ? Math.round((doneCount / checklist.length) * 100) : 0

                    return (
                      <article
                        key={job.jobId}
                        className={cn(
                          MONO_PANEL_CLASS,
                          "flex flex-col justify-between",
                          job.status === "blocked" && "ring-1 ring-destructive/25"
                        )}
                      >
                        <div className="space-y-4 p-5">
                          {/* Crisp top metadata strip */}
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-mono text-xs font-medium text-faint tabular-nums">
                                #{job.jobId}
                              </span>
                              <Badge
                                variant={
                                  job.department === "maintenance" ? "brand" : "secondary"
                                }
                                className="rounded-md capitalize"
                              >
                                {job.department}
                              </Badge>
                              <Badge variant={statusMeta.variant} className="rounded-md">
                                {statusMeta.label}
                              </Badge>
                            </div>
                            <span className="inline-flex items-center rounded-md bg-background px-2 py-0.5 font-mono text-[11px] font-medium text-muted-foreground ring-1 ring-border/60 tabular-nums">
                              {job.scheduledDate ? formatShortDate(job.scheduledDate) : "Unscheduled"}
                              {job.scheduledTime ? ` · ${job.scheduledTime}` : ""}
                            </span>
                          </div>

                          {/* Title, apartment & assignees */}
                          <div className="space-y-1">
                            <h2 className="text-base font-semibold text-title">{job.name}</h2>
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                              <span className="font-medium text-foreground">
                                {unit?.name ?? job.listingExternalId}
                                {unit?.city ? ` · ${unit.city}` : ""}
                              </span>
                              {job.assignees.length > 0 && (
                                <span className="inline-flex items-center gap-1 text-muted-foreground">
                                  <span aria-hidden="true" className="text-faint">
                                    ·
                                  </span>
                                  <UsersIcon className="size-3 shrink-0 text-faint" />
                                  {job.assignees.join(", ")}
                                </span>
                              )}
                            </div>
                          </div>

                          {/* Solid brand-muted callout for Already checked before arrival */}
                          {job.alreadyChecked && job.alreadyChecked.length > 0 && (
                            <div className="space-y-1.5 rounded-lg bg-brand-muted p-3.5 ring-1 ring-border/60">
                              <div className="flex items-center gap-1.5 text-xs font-semibold text-title">
                                <InfoIcon className="size-3.5 shrink-0" />
                                <span>Already checked before arrival</span>
                              </div>
                              <ul className="space-y-1 text-xs leading-relaxed text-foreground">
                                {job.alreadyChecked.map((note, idx) => (
                                  <li key={idx} className="flex items-start gap-2">
                                    <span
                                      aria-hidden="true"
                                      className="mt-1.5 size-1.5 shrink-0 rounded-full bg-title/60"
                                    />
                                    <span>{note}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}

                          {/* Notes */}
                          {job.notes && (
                            <p
                              className={cn(
                                NESTED_WELL_CLASS,
                                "px-3 py-2 text-xs text-muted-foreground"
                              )}
                            >
                              {job.notes}
                            </p>
                          )}

                          {/* Blocker banner */}
                          {job.blocker && (
                            <div className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3.5 py-2.5 text-xs text-destructive ring-1 ring-destructive/20">
                              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                              <span>
                                <strong className="font-semibold">Blocker synced to case:</strong>{" "}
                                {job.blocker}
                              </span>
                            </div>
                          )}

                          {/* Visual Checklist Progress Bar + Solid checklist container */}
                          {checklist.length > 0 && (
                            <div className="space-y-2">
                              <div className="space-y-1.5">
                                <div className="flex items-center justify-between text-xs">
                                  <span className="font-medium text-muted-foreground">
                                    Checklist
                                  </span>
                                  <span
                                    className={cn(
                                      "font-mono font-medium tabular-nums",
                                      allChecked || isDone ? "text-success" : "text-title"
                                    )}
                                  >
                                    {doneCount}/{checklist.length} steps
                                  </span>
                                </div>
                                <div
                                  role="progressbar"
                                  aria-label={`${job.name} checklist progress`}
                                  aria-valuemin={0}
                                  aria-valuemax={checklist.length}
                                  aria-valuenow={doneCount}
                                  className="h-1.5 w-full overflow-hidden rounded-md bg-background ring-1 ring-border/60"
                                >
                                  <div
                                    className={cn(
                                      "h-full rounded-md",
                                      allChecked || isDone ? "bg-success" : statusMeta.barClass
                                    )}
                                    style={{ width: `${progressPct}%` }}
                                  />
                                </div>
                              </div>

                              <div className={cn(NESTED_WELL_CLASS, "space-y-1 p-2")}>
                                {checklist.map((item, idx) => (
                                  <label
                                    key={idx}
                                    className={cn(
                                      "flex items-start gap-2.5 rounded-md px-2.5 py-2 text-base sm:text-xs",
                                      !isDone && "cursor-pointer hover:bg-panel"
                                    )}
                                  >
                                    <Checkbox
                                      checked={item.done}
                                      disabled={isDone}
                                      onCheckedChange={() => toggleJobChecklist(job.jobId, idx)}
                                      className="mt-0.5"
                                    />
                                    <span
                                      className={cn(
                                        "flex-1 leading-snug text-foreground",
                                        item.done && "text-faint line-through"
                                      )}
                                    >
                                      {item.label}
                                    </span>
                                  </label>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>

                        {/* Grounded footer actions */}
                        <div className="border-t border-border/60 px-5 py-3.5">
                          {isDone ? (
                            <div className="flex items-center justify-between text-xs text-success">
                              <span className="inline-flex items-center gap-1.5 font-medium">
                                <CircleCheckIcon className="size-4 shrink-0" />
                                Completed &amp; synced
                              </span>
                              <span className="font-mono text-[11px] text-faint tabular-nums">
                                {job.finishedAt ? formatTimeShort(job.finishedAt) : "Done"}
                              </span>
                            </div>
                          ) : blockerJobId === job.jobId ? (
                            <div className="space-y-2">
                              <Input
                                value={blockerDraft}
                                onChange={(e) => setBlockerDraft(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") {
                                    e.preventDefault()
                                    handleSubmitBlocker(job.jobId)
                                  }
                                }}
                                placeholder="Describe blocker (syncs directly to linked case)…"
                                aria-label="Blocker details"
                                enterKeyHint="done"
                                className="h-9 bg-background text-base sm:h-8 sm:text-xs dark:bg-background"
                                autoFocus
                              />
                              <div className="flex items-center gap-2">
                                <Button
                                  type="button"
                                  variant="destructive"
                                  size="sm"
                                  className="flex-1"
                                  disabled={!blockerDraft.trim()}
                                  onClick={() => handleSubmitBlocker(job.jobId)}
                                >
                                  Flag Blocker
                                </Button>
                                <Button
                                  type="button"
                                  variant="tactile-soft"
                                  size="sm"
                                  onClick={() => {
                                    setBlockerJobId(null)
                                    setBlockerDraft("")
                                  }}
                                >
                                  Cancel
                                </Button>
                              </div>
                            </div>
                          ) : (
                            <div className="flex flex-wrap items-center gap-2">
                              <Button
                                type="button"
                                variant={allChecked ? "brand" : "tactile-soft"}
                                size="sm"
                                className="flex-1"
                                onClick={() => completeJob(job.jobId)}
                              >
                                <CheckIcon className="size-3.5 shrink-0" />
                                Mark Finished
                              </Button>
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                onClick={() => {
                                  setBlockerJobId(job.jobId)
                                  setBlockerDraft(job.blocker ?? "")
                                }}
                              >
                                <TriangleAlertIcon className="size-3.5 shrink-0 text-muted-foreground" />
                                Flag Blocker
                              </Button>
                            </div>
                          )}
                        </div>
                      </article>
                    )
                  })}
                </div>
              )}
            </section>
          )}
        </div>
      </div>

      {/* Inspect Unit Sheet */}
      <Sheet
        open={Boolean(inspectedUnit)}
        onOpenChange={(open) => {
          if (!open) setInspectedUnitId(null)
        }}
      >
        <SheetContent
          side="right"
          className="flex w-full flex-col gap-0 bg-background p-0 shadow-float ring-1 ring-foreground/10 sm:max-w-lg"
        >
          {inspectedUnit && (
            <>
              <SheetHeader className="border-b border-border/70 bg-background px-5 py-4 pr-12">
                <div className="flex items-center gap-2">
                  <Badge variant="secondary" className="rounded-md">
                    {inspectedUnit.city}
                  </Badge>
                  <span className="font-mono text-xs text-faint tabular-nums">
                    ★ {inspectedUnit.avgRating.toFixed(1)}
                  </span>
                  <span className="truncate font-mono text-[11px] text-faint">
                    {inspectedUnit.sku}
                  </span>
                </div>
                <SheetTitle className="mt-1 text-lg font-semibold text-title">
                  {inspectedUnit.name}
                </SheetTitle>
                <SheetDescription className="text-sm text-muted-foreground">
                  {inspectedUnit.propertyName} · {formatAddress(inspectedUnit.address)} ·{" "}
                  {inspectedUnit.locationInBuilding}
                </SheetDescription>
              </SheetHeader>

              <div className="min-h-0 flex-1 space-y-5 overflow-y-auto bg-background px-5 py-5">
                {/* Photo + specs */}
                <div className={MONO_PANEL_CLASS}>
                  <img
                    src={getUnitPhotos(inspectedUnit.resourceId)[0]}
                    alt=""
                    className="aspect-[16/9] w-full object-cover"
                  />
                  <div className="grid grid-cols-4 divide-x divide-border/70 border-t border-border/60 bg-panel px-2 py-2.5 text-center">
                    <div>
                      <p className="text-[11px] text-faint">Area</p>
                      <p className="text-xs font-semibold text-title tabular-nums">
                        {inspectedUnit.area} m²
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-faint">Floor</p>
                      <p className="text-xs font-semibold text-title tabular-nums">
                        {inspectedUnit.floor}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-faint">Layout</p>
                      <p className="text-xs font-semibold text-title tabular-nums">
                        {formatBedrooms(inspectedUnit.bedrooms)} / {inspectedUnit.bathrooms} BA
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-faint">Capacity</p>
                      <p className="text-xs font-semibold text-title tabular-nums">
                        Max {inspectedUnit.maxOccupancy}
                      </p>
                    </div>
                  </div>
                </div>

                {/* Active reservation */}
                <section className="space-y-2">
                  <h3 className="text-xs font-semibold tracking-wide text-faint uppercase">
                    Active reservation
                  </h3>
                  {inspectedReservation ? (
                    <div className={cn(MONO_PANEL_CLASS, "space-y-2.5 p-4")}>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-sm font-semibold text-title">
                          {inspectedReservation.guest.fullName}
                        </p>
                        <Badge
                          variant={
                            formatLifecycleLabel(
                              inspectedReservation.lifecycleState,
                              inspectedReservation.arrivalDate
                            ).tone
                          }
                          className="rounded-md"
                        >
                          {
                            formatLifecycleLabel(
                              inspectedReservation.lifecycleState,
                              inspectedReservation.arrivalDate
                            ).label
                          }
                        </Badge>
                      </div>
                      <p className="text-xs text-muted-foreground tabular-nums">
                        {formatDateRange(
                          inspectedReservation.arrivalDate,
                          inspectedReservation.departureDate
                        )}{" "}
                        · Check-in {inspectedReservation.checkInTime} / Out{" "}
                        {inspectedReservation.checkOutTime}
                      </p>
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                        <span>{formatGuestCount(inspectedReservation)}</span>
                        {inspectedAccessCode && (
                          <span className="rounded-md bg-background px-2 py-0.5 font-mono text-title ring-1 ring-border/60 tabular-nums">
                            Code {inspectedAccessCode.code}
                          </span>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div className={cn(MONO_PANEL_CLASS, "p-4 text-xs text-muted-foreground")}>
                      No active reservation found for this apartment.
                    </div>
                  )}
                </section>

                {/* Wi-Fi info */}
                <section className="space-y-2">
                  <h3 className="text-xs font-semibold tracking-wide text-faint uppercase">
                    Wi-Fi &amp; network
                  </h3>
                  <div className={cn(MONO_PANEL_CLASS, "p-4")}>
                    {inspectedUnit.wifi ? (
                      <div className="space-y-1 text-xs">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-muted-foreground">Network</span>
                          <span className="font-mono font-medium text-title">
                            {inspectedUnit.wifi.ssid ?? inspectedUnit.wifi.networkName ?? "—"}
                          </span>
                        </div>
                        {inspectedUnit.wifi.password && (
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-muted-foreground">Password</span>
                            <span className="font-mono font-medium text-title">
                              {inspectedUnit.wifi.password}
                            </span>
                          </div>
                        )}
                        {inspectedUnit.wifi.notes && (
                          <p className="pt-1 text-muted-foreground">{inspectedUnit.wifi.notes}</p>
                        )}
                      </div>
                    ) : inspectedWifiKnowledge ? (
                      <div className="space-y-1 text-xs">
                        <p className="font-medium text-title">{inspectedWifiKnowledge.title}</p>
                        <p className="line-clamp-3 whitespace-pre-line text-muted-foreground">
                          {inspectedWifiKnowledge.bodyMarkdown}
                        </p>
                      </div>
                    ) : (
                      <p className="text-xs text-muted-foreground">
                        Wi-Fi credentials are printed on the in-unit router card and guest welcome
                        guide.
                      </p>
                    )}
                  </div>
                </section>

                {/* Check-in steps */}
                <section className="space-y-2">
                  <h3 className="text-xs font-semibold tracking-wide text-faint uppercase">
                    Check-in steps
                  </h3>
                  <ol className={cn(MONO_PANEL_CLASS, "divide-y divide-border/70")}>
                    {inspectedUnit.checkInSteps.map((step, idx) => {
                      const linkedLock = step.smartLockResourceId
                        ? smartLocks.find((l) => l.resourceId === step.smartLockResourceId)
                        : undefined
                      return (
                        <li key={`${step.layer}-${step.title}-${idx}`} className="space-y-1 p-3.5">
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="inline-flex size-5 items-center justify-center rounded-md bg-background font-mono text-[11px] font-medium text-title ring-1 ring-border/60 tabular-nums">
                                {idx + 1}
                              </span>
                              <span className="text-sm font-medium text-title">{step.title}</span>
                            </div>
                            <Badge variant="outline" className="rounded-md text-[10px] capitalize">
                              {step.layer}
                            </Badge>
                          </div>
                          {step.instructions && (
                            <p className="pl-7 text-xs text-muted-foreground">
                              {step.instructions}
                            </p>
                          )}
                          {(linkedLock || step.code) && (
                            <div className="flex flex-wrap items-center gap-2 pt-0.5 pl-7 text-xs">
                              {linkedLock && (
                                <span
                                  className={cn(
                                    "font-mono text-[11px] tabular-nums",
                                    linkedLock.batteryLevel !== null &&
                                      linkedLock.batteryLevel <= 15
                                      ? "font-medium text-destructive"
                                      : "text-faint"
                                  )}
                                >
                                  {linkedLock.name}
                                  {linkedLock.batteryLevel !== null
                                    ? ` · ${linkedLock.batteryLevel}%`
                                    : " · Wired"}
                                </span>
                              )}
                              {step.code && (
                                <span className="rounded-md bg-background px-1.5 py-0.5 font-mono text-[11px] text-title ring-1 ring-border/60">
                                  Code {step.code}
                                </span>
                              )}
                            </div>
                          )}
                        </li>
                      )
                    })}
                  </ol>
                </section>

                {/* Amenities */}
                <section className="space-y-2">
                  <h3 className="text-xs font-semibold tracking-wide text-faint uppercase">
                    Amenities ({inspectedUnit.amenities.length})
                  </h3>
                  <div className="flex flex-wrap gap-1.5">
                    {inspectedUnit.amenities.map((amenity) => {
                      const isOos = amenity.status !== "operational"
                      return (
                        <Badge
                          key={amenity.name}
                          variant={isOos ? "destructive" : "secondary"}
                          className="rounded-md"
                        >
                          {isOos ? (
                            <TriangleAlertIcon className="size-3 shrink-0" />
                          ) : (
                            <CheckIcon className="size-3 shrink-0" />
                          )}
                          {amenity.name}
                          {isOos ? " (OOS)" : ""}
                        </Badge>
                      )
                    })}
                  </div>
                </section>

                {/* Operational notes */}
                <section className="space-y-2">
                  <h3 className="text-xs font-semibold tracking-wide text-faint uppercase">
                    Operational notes
                  </h3>
                  <div
                    className={cn(
                      MONO_PANEL_CLASS,
                      "whitespace-pre-line p-4 text-xs leading-relaxed text-foreground"
                    )}
                  >
                    {inspectedUnit.operationalNotes || "No special operational notes recorded."}
                  </div>
                </section>
              </div>

              <SheetFooter className="flex-row items-center justify-between gap-2 border-t border-border/70 bg-background px-5 py-3.5">
                <Button
                  type="button"
                  variant="tactile-soft"
                  onClick={() => setInspectedUnitId(null)}
                >
                  Close
                </Button>
                <Button
                  type="button"
                  variant="brand"
                  onClick={() => handleOpenUnitTask(inspectedUnit)}
                >
                  <PlusIcon className="size-3.5 shrink-0" />
                  Open Task
                </Button>
              </SheetFooter>
            </>
          )}
        </SheetContent>
      </Sheet>
    </div>
  )
}
