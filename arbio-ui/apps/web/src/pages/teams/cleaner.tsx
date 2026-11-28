import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  BellIcon,
  BoltIcon,
  CheckIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  ClipboardIcon,
  HouseIcon,
  InfoIcon,
  TriangleAlertIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@workspace/ui/components/sheet"
import { useSidebar } from "@workspace/ui/components/sidebar"
import { Textarea } from "@workspace/ui/components/textarea"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter } from "@/components/segmented-filter"
import { formatUnitAddress } from "@/components/teams/team-helpers"
import { TeamsShell } from "@/components/teams/teams-shell"
import { useArbioStore } from "@/data/store"
import type { ArbioUnit, FieldJob, Reservation } from "@/data/types"

type PartnerFilter = "all" | "Berlin" | "Vienna"
type StatusFilter = "to_clean" | "done"

interface CleanerAlert {
  id: string
  severity: "pest_hold" | "wait" | "priority"
  badge: string
  unitName: string
  unitResourceId: string
  city: "Berlin" | "Vienna"
  partnerLabel: string
  message: string
}

const PARTNER_OPTIONS = [
  { value: "all", label: "All" },
  { value: "Berlin", label: "Berlin · CleanCrew" },
  { value: "Vienna", label: "Vienna · Sauber & Co" },
] as const

const STATUS_OPTIONS = [
  { value: "to_clean", label: "To clean" },
  { value: "done", label: "Done" },
] as const

const PROBLEM_CHIPS = [
  "Guest still inside",
  "Missing towels / linen",
  "Damage or stain found",
  "Something broken in flat",
  "Backup key missing",
] as const

const LIVE_CLEANER_ALERTS: readonly CleanerAlert[] = [
  {
    id: "alert-pest-stadtbahn",
    severity: "pest_hold",
    badge: "DO NOT ENTER · Pest Hold",
    unitName: "Stadtbahn Studio",
    unitResourceId: "unt-cab3955b7c25",
    city: "Vienna",
    partnerLabel: "Sauber & Co · Dario Lukić",
    message:
      "Suspected bed bugs. Do NOT enter or move linens until specialist clears.",
  },
  {
    id: "alert-wait-kanalblick",
    severity: "wait",
    badge: "WAIT — Guest still inside",
    unitName: "Kanalblick Loft",
    unitResourceId: "unt-01c572fed84c",
    city: "Berlin",
    partnerLabel: "CleanCrew · Olena Shevchenko",
    message:
      "Previous guests checking out late around 12:30. Incoming group of 5 needs 5 towels + sofa bed made!",
  },
  {
    id: "alert-priority-hofgarten7",
    severity: "priority",
    badge: "PRIORITY TURNOVER",
    unitName: "Hofgarten Family 7",
    unitResourceId: "unt-7c8c5824772c",
    city: "Vienna",
    partnerLabel: "Sauber & Co · Dario Lukić",
    message:
      "Next family (Berger, 4yo + dog) is waiting at the station. Smoke detector in kids room is beeping — PM bringing spare.",
  },
] as const

const PEST_HOLD_UNIT_ID = "unt-cab3955b7c25"
const PEST_HOLD_DATE = "2026-11-29"
const WAIT_UNIT_ID = "unt-01c572fed84c"
const PRIORITY_UNIT_ID = "unt-7c8c5824772c"
const PENTHOUSE_UNIT_ID = "unt-f7264edf7620"
const STUDIO11_UNIT_ID = "unt-04d1cfc2733a"

function formatFriendlyDate(dateStr: string | null, todayStr: string): string {
  if (!dateStr) return "Unscheduled"
  if (dateStr === todayStr) return "Today"

  const today = new Date(`${todayStr}T12:00:00Z`)
  const target = new Date(`${dateStr}T12:00:00Z`)
  if (Number.isNaN(target.getTime())) return dateStr

  const diffDays = Math.round(
    (target.getTime() - today.getTime()) / (1000 * 60 * 60 * 24)
  )
  if (diffDays === 1) return "Tomorrow"

  return new Intl.DateTimeFormat("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(target)
}

function formatFloorLabel(unit?: ArbioUnit): string {
  if (!unit) return ""
  const floorText =
    unit.floor === 0
      ? "Ground floor"
      : unit.floor === 1
        ? "1st floor"
        : unit.floor === 2
          ? "2nd floor"
          : unit.floor === 3
            ? "3rd floor"
            : `${unit.floor}th floor`
  return unit.locationInBuilding
    ? `${floorText} · ${unit.locationInBuilding}`
    : floorText
}

function getPartnerLabel(city?: string): string {
  return city === "Vienna" ? "Sauber & Co" : "CleanCrew"
}

function cleanCleanerNote(note: string): string {
  return note
    .replaceAll("out_of_order", "out of order")
    .replace(/\bsml-[a-z0-9]+\b/gi, "smart lock")
}

function hasPetGuest(rsv?: Reservation): boolean {
  if (!rsv) return false
  const comp = rsv.guest.composition as Reservation["guest"]["composition"] & {
    pets?: number
  }
  if (typeof comp.pets === "number" && comp.pets > 0) return true
  return rsv.resourceId === "rsv-a461f8854adb"
}

interface PrepPill {
  label: string
  tone: "default" | "warning" | "brand" | "destructive"
}

function buildSpecialPrepPills(params: {
  job: FieldJob
  arrivingRsv?: Reservation
  isSameDayArrival: boolean
  isPestHold: boolean
  todayStr: string
}): PrepPill[] {
  const { job, arrivingRsv, isSameDayArrival, isPestHold, todayStr } = params
  const pills: PrepPill[] = []

  if (isPestHold) {
    pills.push({ label: "Do not enter · Pest hold", tone: "destructive" })
    return pills
  }

  if (isSameDayArrival) {
    pills.push({ label: "Same-day arrival", tone: "brand" })
  }

  const guestCount = arrivingRsv?.guest.composition.numberOfGuests ?? 0
  const notesText = (job.alreadyChecked ?? []).join(" ").toLowerCase()

  if (guestCount >= 3) {
    pills.push({ label: `${guestCount} towels needed`, tone: "default" })
  }

  if (guestCount >= 3 || notesText.includes("sofa bed")) {
    pills.push({ label: "Make sofa bed", tone: "default" })
  }

  if (hasPetGuest(arrivingRsv)) {
    pills.push({ label: "Pet-friendly setup", tone: "default" })
  }

  if (notesText.includes("smoke detector")) {
    pills.push({ label: "Check smoke detector", tone: "warning" })
  }

  if (notesText.includes("washing machine")) {
    pills.push({ label: "Leave washer notice", tone: "warning" })
  }

  if (
    job.unitResourceId === PENTHOUSE_UNIT_ID &&
    job.scheduledDate === "2026-11-29"
  ) {
    pills.push({ label: "Check terrace & photos", tone: "warning" })
  }

  if (
    isSameDayArrival ||
    job.unitResourceId === STUDIO11_UNIT_ID ||
    job.scheduledDate === todayStr
  ) {
    pills.push({ label: "Check backup key", tone: "default" })
  }

  return pills
}

export function TeamCleanerPage() {
  const {
    snapshotAt,
    jobs,
    units,
    reservations,
    acknowledgedCleanerAlertIds,
    toggleCleanerAlertAcknowledged,
    toggleJobChecklist,
    completeJob,
    flagJobBlocker,
  } = useArbioStore()
  const { isMobile } = useSidebar()

  const todayStr = snapshotAt.slice(0, 10) || "2026-11-28"

  const [partnerFilter, setPartnerFilter] =
    React.useState<PartnerFilter>("all")
  const [statusFilter, setStatusFilter] =
    React.useState<StatusFilter>("to_clean")
  const acknowledgedAlertIds = React.useMemo(
    () => new Set(acknowledgedCleanerAlertIds),
    [acknowledgedCleanerAlertIds]
  )
  const [showAllUpcoming, setShowAllUpcoming] = React.useState(false)

  // Report Problem sheet state
  const [reportJob, setReportJob] = React.useState<FieldJob | null>(null)
  const [selectedProblem, setSelectedProblem] = React.useState<string>("")
  const [problemNote, setProblemNote] = React.useState("")

  const unitById = React.useMemo(() => {
    const map = new Map<string, ArbioUnit>()
    for (const u of units) map.set(u.resourceId, u)
    return map
  }, [units])

  const reservationById = React.useMemo(() => {
    const map = new Map<string, Reservation>()
    for (const r of reservations) map.set(r.resourceId, r)
    return map
  }, [reservations])

  // Find the next arriving non-cancelled reservation for a unit on/after a cleaning date
  const findNextArrival = React.useCallback(
    (unitResourceId: string, scheduledDate: string | null): Reservation | undefined => {
      const candidates = reservations
        .filter(
          (r) =>
            r.unitResourceId === unitResourceId &&
            r.lifecycleState !== "cancelled" &&
            (!scheduledDate || r.arrivalDate >= scheduledDate)
        )
        .sort((a, b) => a.arrivalDate.localeCompare(b.arrivalDate))
      return candidates[0]
    },
    [reservations]
  )

  const visibleAlerts = React.useMemo(() => {
    return LIVE_CLEANER_ALERTS.filter(
      (alert) => partnerFilter === "all" || alert.city === partnerFilter
    )
  }, [partnerFilter])

  const unacknowledgedAlertsCount = React.useMemo(() => {
    return visibleAlerts.filter((a) => !acknowledgedAlertIds.has(a.id)).length
  }, [visibleAlerts, acknowledgedAlertIds])

  const allHousekeepingJobs = React.useMemo(() => {
    return jobs
      .filter((j) => j.department === "housekeeping")
      .filter((j) => {
        if (partnerFilter === "all") return true
        const unit = unitById.get(j.unitResourceId)
        return unit?.city === partnerFilter
      })
      .sort((a, b) => {
        // Blocked items surface near top within same day, otherwise chronological
        const dateA = a.scheduledDate ?? "9999-99-99"
        const dateB = b.scheduledDate ?? "9999-99-99"
        if (dateA !== dateB) return dateA.localeCompare(dateB)
        const timeA = a.scheduledTime ?? "99:99"
        const timeB = b.scheduledTime ?? "99:99"
        return timeA.localeCompare(timeB)
      })
  }, [jobs, partnerFilter, unitById])

  const openJobs = React.useMemo(
    () => allHousekeepingJobs.filter((j) => j.status !== "finished"),
    [allHousekeepingJobs]
  )

  const doneJobs = React.useMemo(
    () => allHousekeepingJobs.filter((j) => j.status === "finished"),
    [allHousekeepingJobs]
  )

  const filteredJobs = statusFilter === "to_clean" ? openJobs : doneJobs

  // Show the immediate 6 turnovers by default when viewing "To clean" so the phone stays calm & fast
  const INITIAL_VISIBLE_LIMIT = 6
  const displayedJobs =
    statusFilter === "to_clean" && !showAllUpcoming
      ? filteredJobs.slice(0, INITIAL_VISIBLE_LIMIT)
      : filteredJobs
  const hiddenCount =
    statusFilter === "to_clean" && !showAllUpcoming
      ? Math.max(0, filteredJobs.length - INITIAL_VISIBLE_LIMIT)
      : 0

  // Top active (non-pest-hold, non-blocked) card gets the calm primary brand CTA
  const topActiveJobId = React.useMemo(() => {
    if (statusFilter !== "to_clean") return null
    const firstReady = displayedJobs.find((j) => {
      const pestHold =
        j.unitResourceId === PEST_HOLD_UNIT_ID &&
        j.scheduledDate === PEST_HOLD_DATE
      return !pestHold && j.status !== "blocked" && j.status !== "finished"
    })
    return firstReady?.jobId ?? null
  }, [displayedJobs, statusFilter])

  // Live header summary counts
  const readyNowCount = React.useMemo(() => {
    return openJobs.filter((j) => {
      const pestHold =
        j.unitResourceId === PEST_HOLD_UNIT_ID &&
        j.scheduledDate === PEST_HOLD_DATE
      return (
        !pestHold &&
        j.status !== "blocked" &&
        (j.scheduledDate === todayStr || j.scheduledDate === "2026-11-29")
      )
    }).length
  }, [openJobs, todayStr])

  const waitAlertsCount = React.useMemo(() => {
    const unackedWaitOrHold = visibleAlerts.filter(
      (a) =>
        (a.severity === "wait" || a.severity === "pest_hold") &&
        !acknowledgedAlertIds.has(a.id)
    ).length
    const blockedJobsCount = openJobs.filter((j) => j.status === "blocked").length
    return unackedWaitOrHold + blockedJobsCount
  }, [visibleAlerts, acknowledgedAlertIds, openJobs])

  const handleToggleAcknowledge = (alertId: string) => {
    toggleCleanerAlertAcknowledged(alertId)
  }

  const handleOpenReportSheet = (job: FieldJob) => {
    setReportJob(job)
    setSelectedProblem("")
    setProblemNote("")
  }

  const handleCloseReportSheet = () => {
    setReportJob(null)
    setSelectedProblem("")
    setProblemNote("")
  }

  const handleSubmitProblem = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!reportJob) return
    const trimmedNote = problemNote.trim()
    const reason = selectedProblem
      ? trimmedNote
        ? `${selectedProblem} — ${trimmedNote}`
        : selectedProblem
      : trimmedNote
    if (!reason) return

    flagJobBlocker(reportJob.jobId, reason)
    handleCloseReportSheet()
  }

  const reportJobUnit = reportJob
    ? unitById.get(reportJob.unitResourceId)
    : undefined

  return (
    <TeamsShell activeTab="cleaner" title="Cleaner">
      <div className="mx-auto w-full max-w-5xl space-y-4 px-4 pt-3.5 pb-[max(2rem,env(safe-area-inset-bottom))] sm:space-y-6 sm:px-6 md:py-7">
        {/* Simple Top Bar */}
        <section aria-label="Cleaner overview and filters" className="space-y-3 sm:space-y-4">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <div className="min-w-0 space-y-0.5 sm:space-y-1">
              <h1 className="text-xl font-semibold tracking-tight text-title sm:text-3xl">
                Today&apos;s Turnovers
              </h1>
              <p className="text-sm text-muted-foreground">
                <span className="font-medium text-title tabular-nums">
                  {readyNowCount} ready to clean
                </span>
                {" · "}
                {waitAlertsCount > 0 ? (
                  <span className="font-medium text-destructive tabular-nums">
                    {waitAlertsCount}{" "}
                    {waitAlertsCount === 1 ? "wait alert" : "wait alerts"}
                  </span>
                ) : (
                  <span className="font-medium text-success">
                    All alerts seen
                  </span>
                )}
                {doneJobs.length > 0 && (
                  <>
                    {" · "}
                    <span className="text-success tabular-nums">
                      {doneJobs.length} ready for guest
                    </span>
                  </>
                )}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <SegmentedFilter
              ariaLabel="Switch city and cleaning partner"
              value={partnerFilter}
              onChange={(next) => {
                setPartnerFilter(next)
                setShowAllUpcoming(false)
              }}
              options={PARTNER_OPTIONS}
              compact
            />
            <SegmentedFilter
              ariaLabel="Filter turnovers by status"
              value={statusFilter}
              onChange={setStatusFilter}
              options={STATUS_OPTIONS}
              compact
            />
          </div>
        </section>

        {/* LIVE SCHEDULE ALERTS — Impossible-to-miss top stack */}
        {visibleAlerts.length > 0 && (
          <section aria-label="Live schedule alerts" className="space-y-2.5 sm:space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <BellIcon className="size-4 shrink-0 text-title" />
                <h2 className="truncate text-sm font-semibold text-title sm:text-base">
                  Live Schedule Alerts
                </h2>
              </div>
              {unacknowledgedAlertsCount > 0 ? (
                <Badge
                  variant="destructive"
                  className="h-6 rounded-full px-2.5 text-xs font-medium"
                >
                  {unacknowledgedAlertsCount} to confirm
                </Badge>
              ) : (
                <Badge
                  variant="success"
                  className="h-6 rounded-full px-2.5 text-xs font-medium"
                >
                  <CheckIcon className="size-3 shrink-0" />
                  All confirmed
                </Badge>
              )}
            </div>

            <div className="space-y-2 sm:space-y-2.5">
              {visibleAlerts.map((alert) => {
                const acknowledged = acknowledgedAlertIds.has(alert.id)
                const isPestHold = alert.severity === "pest_hold"
                const isWait = alert.severity === "wait"

                const surfaceClass = acknowledged
                  ? isPestHold
                    ? "bg-destructive-muted/60 ring-1 ring-destructive/25"
                    : "bg-panel/80 ring-1 ring-border/70"
                  : isPestHold
                    ? "bg-destructive-muted ring-1 ring-destructive/35"
                    : isWait
                      ? "bg-warning-muted ring-1 ring-warning/35"
                      : "bg-brand-muted ring-1 ring-border"

                return (
                  <div
                    key={alert.id}
                    role={isPestHold ? "alert" : "status"}
                    className={cn(
                      "rounded-2xl p-3 transition-colors sm:p-4",
                      surfaceClass
                    )}
                  >
                    <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-3">
                      <div className="flex min-w-0 flex-1 items-start gap-2.5 sm:gap-3">
                        <span className="mt-0.5 shrink-0">
                          {isPestHold ? (
                            <TriangleAlertIcon className="size-4 text-destructive sm:size-5" />
                          ) : isWait ? (
                            <CircleAlertIcon className="size-4 text-warning sm:size-5" />
                          ) : (
                            <BoltIcon className="size-4 text-title sm:size-5" />
                          )}
                        </span>

                        <div className="min-w-0 flex-1 space-y-1 sm:space-y-1.5">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                            <Badge
                              variant={
                                isPestHold
                                  ? "destructive"
                                  : isWait
                                    ? "warning"
                                    : "brand"
                              }
                              className="h-5 rounded-full px-2 text-[11px] font-semibold sm:h-6 sm:px-2.5 sm:text-xs"
                            >
                              {alert.badge}
                            </Badge>
                            <span className="text-sm font-semibold text-title">
                              {alert.unitName}
                            </span>
                            <span className="text-xs text-muted-foreground">
                              {alert.city} · {alert.partnerLabel}
                            </span>
                          </div>

                          <p
                            className={cn(
                              "text-sm leading-snug text-pretty",
                              acknowledged && !isPestHold
                                ? "text-muted-foreground"
                                : isPestHold
                                  ? "font-medium text-destructive"
                                  : "text-foreground"
                            )}
                          >
                            {alert.message}
                          </p>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center sm:pt-0.5">
                        {acknowledged ? (
                          <Button
                            type="button"
                            variant="ghost"
                            size="default"
                            onClick={() => handleToggleAcknowledge(alert.id)}
                            aria-label={`Seen alert for ${alert.unitName}. Tap to mark unread.`}
                            className="min-h-9 w-full rounded-xl bg-background/80 px-3 text-sm font-medium text-success hover:bg-background sm:w-auto"
                          >
                            <CircleCheckIcon className="size-4 shrink-0" />
                            Got it · Seen
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant={isPestHold ? "destructive" : "tactile-soft"}
                            size="default"
                            onClick={() => handleToggleAcknowledge(alert.id)}
                            className="min-h-9 w-full rounded-xl px-3.5 text-sm font-semibold sm:w-auto"
                          >
                            <CheckIcon className="size-4 shrink-0" />
                            Got it
                          </Button>
                        )}
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        )}

        {/* Cleaner Turnover Cards — 1-col on mobile, 2-col on lg */}
        <section aria-label="Apartment turnovers" className="space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-title">
              {statusFilter === "to_clean"
                ? "Apartments to Clean"
                : "Ready Apartments"}
            </h2>
            <span className="text-sm text-muted-foreground tabular-nums">
              {filteredJobs.length}{" "}
              {filteredJobs.length === 1 ? "apartment" : "apartments"}
            </span>
          </div>

          {displayedJobs.length === 0 ? (
            <div className="flex flex-col items-center gap-3 rounded-2xl bg-panel px-6 py-12 text-center dark:ring-1 dark:ring-white/5">
              <div className="flex size-12 items-center justify-center rounded-2xl bg-background text-muted-foreground">
                {statusFilter === "done" ? (
                  <ClipboardIcon className="size-6" />
                ) : (
                  <CircleCheckIcon className="size-6 text-success" />
                )}
              </div>
              <div className="space-y-1">
                <h3 className="text-lg font-semibold text-title">
                  {statusFilter === "done"
                    ? "No finished apartments yet"
                    : "All turnovers are done!"}
                </h3>
                <p className="max-w-sm text-base text-pretty text-muted-foreground sm:text-sm">
                  {statusFilter === "done"
                    ? "Tap Apartment Ready on any clean flat and it will appear here right away."
                    : "Every apartment in this view is marked ready and synced with Ops."}
                </p>
              </div>
              <Button
                type="button"
                variant="tactile-soft"
                className="mt-1 min-h-11 px-4 text-base sm:min-h-9 sm:text-sm"
                onClick={() =>
                  setStatusFilter(statusFilter === "done" ? "to_clean" : "done")
                }
              >
                {statusFilter === "done"
                  ? "View apartments to clean"
                  : "View completed apartments"}
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {displayedJobs.map((job) => {
                const unit = unitById.get(job.unitResourceId)
                const departingRsv = job.reservationResourceId
                  ? reservationById.get(job.reservationResourceId)
                  : undefined
                const arrivingRsv = findNextArrival(
                  job.unitResourceId,
                  job.scheduledDate
                )
                const isSameDayArrival = Boolean(
                  arrivingRsv &&
                    job.scheduledDate &&
                    arrivingRsv.arrivalDate === job.scheduledDate
                )

                const isPestHold =
                  job.unitResourceId === PEST_HOLD_UNIT_ID &&
                  job.scheduledDate === PEST_HOLD_DATE
                const isLateCheckoutWait =
                  job.unitResourceId === WAIT_UNIT_ID &&
                  job.scheduledDate === todayStr
                const isPriority =
                  job.unitResourceId === PRIORITY_UNIT_ID &&
                  job.scheduledDate === todayStr

                const isDone = job.status === "finished"
                const isBlocked = job.status === "blocked" || isPestHold
                const isInProgress = job.status === "in_progress"

                const checklist = job.checklist ?? []
                const doneCount = checklist.filter((c) => c.done).length
                const totalSteps = checklist.length
                const allChecked =
                  totalSteps > 0 && doneCount === totalSteps
                const progressPct =
                  totalSteps > 0 ? Math.round((doneCount / totalSteps) * 100) : 0

                const isTopActive = job.jobId === topActiveJobId
                const prepPills = buildSpecialPrepPills({
                  job,
                  arrivingRsv,
                  isSameDayArrival,
                  isPestHold,
                  todayStr,
                })

                const partnerName = getPartnerLabel(unit?.city)
                const assigneeName = job.assignees[0] ?? partnerName
                const addressLine = formatUnitAddress(unit)
                const floorLine = formatFloorLabel(unit)
                const friendlyDay = formatFriendlyDate(
                  job.scheduledDate,
                  todayStr
                )

                const statusBadge = isDone
                  ? { label: "Apartment Ready", variant: "success" as const }
                  : isPestHold
                    ? { label: "Blocked · Pest Hold", variant: "destructive" as const }
                    : isBlocked
                      ? { label: "Blocked", variant: "destructive" as const }
                      : isInProgress
                        ? { label: "In progress", variant: "warning" as const }
                        : { label: "Ready to clean", variant: "secondary" as const }

                const nextGuestCount =
                  arrivingRsv?.guest.composition.numberOfGuests ?? 0
                const nextGuestHasDog = hasPetGuest(arrivingRsv)

                return (
                  <article
                    key={job.jobId}
                    className={cn(
                      "flex flex-col justify-between gap-4 rounded-2xl bg-panel p-5 dark:ring-1 dark:ring-white/5",
                      isPestHold && "ring-1 ring-destructive/35",
                      !isPestHold &&
                        isTopActive &&
                        "ring-1 ring-border dark:ring-white/15"
                    )}
                  >
                    <div className="space-y-4">
                      {/* Status & Time Header */}
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-baseline gap-2">
                            <span className="text-2xl font-semibold leading-none tracking-tight text-title tabular-nums">
                              {job.scheduledTime ?? "11:00"}
                            </span>
                            <span className="text-base font-medium text-muted-foreground sm:text-sm">
                              {friendlyDay}
                            </span>
                            {isPriority && !isDone && (
                              <Badge
                                variant="brand"
                                className="h-5 rounded-full px-2 text-xs font-semibold"
                              >
                                Priority
                              </Badge>
                            )}
                          </div>
                          <p className="mt-1 truncate text-base text-muted-foreground sm:text-sm">
                            {assigneeName} · {partnerName}
                          </p>
                        </div>

                        <Badge
                          variant={statusBadge.variant}
                          className="h-7 shrink-0 rounded-full px-3 text-xs font-semibold"
                        >
                          {statusBadge.label}
                        </Badge>
                      </div>

                      {/* Apartment Name + Floor + Address */}
                      <div className="space-y-1.5 rounded-xl bg-background p-3.5">
                        <div className="flex items-center gap-2">
                          <HouseIcon className="size-4 shrink-0 text-muted-foreground" />
                          <h3 className="min-w-0 flex-1 truncate text-lg font-semibold text-title">
                            {unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")}
                          </h3>
                        </div>

                        {floorLine && (
                          <p className="text-base font-medium text-foreground sm:text-sm">
                            {floorLine}
                          </p>
                        )}
                        {addressLine && (
                          <p className="text-base text-muted-foreground sm:text-sm">
                            {addressLine}
                          </p>
                        )}

                        {/* Next guest arrival info */}
                        {arrivingRsv && (
                          <div className="mt-2 flex items-center gap-2 border-t border-border/60 pt-2.5 text-base sm:text-sm">
                            <UsersIcon className="size-4 shrink-0 text-muted-foreground" />
                            <span className="min-w-0 flex-1 text-foreground">
                              {isSameDayArrival ? (
                                <>
                                  <span className="font-semibold text-title">
                                    Next: {nextGuestCount}{" "}
                                    {nextGuestCount === 1 ? "guest" : "guests"}
                                    {nextGuestHasDog ? " + dog" : ""} at{" "}
                                    {arrivingRsv.checkInTime}
                                  </span>
                                </>
                              ) : (
                                <>
                                  Next arrival:{" "}
                                  <span className="font-medium text-title">
                                    {nextGuestCount}{" "}
                                    {nextGuestCount === 1 ? "guest" : "guests"}
                                  </span>{" "}
                                  on{" "}
                                  {formatFriendlyDate(
                                    arrivingRsv.arrivalDate,
                                    todayStr
                                  )}{" "}
                                  at {arrivingRsv.checkInTime}
                                </>
                              )}
                            </span>
                          </div>
                        )}
                        {!arrivingRsv && departingRsv && (
                          <div className="mt-2 flex items-center gap-2 border-t border-border/60 pt-2.5 text-base text-muted-foreground sm:text-sm">
                            <UsersIcon className="size-4 shrink-0" />
                            <span>
                              Checkout at {departingRsv.checkOutTime} · No
                              same-day arrival
                            </span>
                          </div>
                        )}
                      </div>

                      {/* Special Prep Pills */}
                      {prepPills.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {prepPills.map((pill) => (
                            <span
                              key={pill.label}
                              className={cn(
                                "inline-flex items-center rounded-full px-3 py-1 text-sm font-medium sm:text-xs",
                                pill.tone === "destructive" &&
                                  "bg-destructive-muted text-destructive",
                                pill.tone === "warning" &&
                                  "bg-warning-muted text-warning",
                                pill.tone === "brand" &&
                                  "bg-brand text-brand-foreground",
                                pill.tone === "default" &&
                                  "bg-background text-title ring-1 ring-border/70"
                              )}
                            >
                              {pill.label}
                            </span>
                          ))}
                        </div>
                      )}

                      {/* Wait / Pest Hold / Blocker Alert inside Card */}
                      {isPestHold && (
                        <div className="flex items-start gap-2.5 rounded-xl bg-destructive-muted p-3.5 text-base text-destructive sm:text-sm">
                          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                          <div className="min-w-0 flex-1">
                            <p className="font-semibold">
                              Do NOT enter or touch linens
                            </p>
                            <p className="mt-0.5 text-pretty">
                              Suspected bed bugs. Wait until pest specialist
                              clears the apartment.
                            </p>
                          </div>
                        </div>
                      )}

                      {!isPestHold && isLateCheckoutWait && !isDone && !job.blocker && (
                        <div className="flex items-start gap-2.5 rounded-xl bg-warning-muted p-3.5 text-base text-warning sm:text-sm">
                          <CircleAlertIcon className="mt-0.5 size-4 shrink-0" />
                          <p className="min-w-0 flex-1 text-pretty">
                            Guest still inside until ~12:30. Wait for knock/all
                            clear before entering.
                          </p>
                        </div>
                      )}

                      {job.blocker && (
                        <div className="flex items-start gap-2.5 rounded-xl bg-destructive-muted p-3.5 text-base text-destructive sm:text-sm">
                          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                          <div className="min-w-0 flex-1">
                            <p className="font-semibold">
                              Problem reported to Ops
                            </p>
                            <p className="mt-0.5 text-pretty">{job.blocker}</p>
                          </div>
                        </div>
                      )}

                      {/* Helpful Pre-arrival Notes (plain language) */}
                      {!isPestHold &&
                        job.alreadyChecked &&
                        job.alreadyChecked.length > 0 && (
                          <div className="space-y-1.5 rounded-xl bg-brand-muted/70 p-3.5">
                            <div className="flex items-center gap-1.5 text-sm font-semibold text-title sm:text-xs">
                              <InfoIcon className="size-4 shrink-0" />
                              Good to know
                            </div>
                            <ul className="space-y-1 text-base text-foreground sm:text-sm">
                              {job.alreadyChecked.map((note, idx) => (
                                <li key={idx} className="leading-snug">
                                  • {cleanCleanerNote(note)}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}

                      {/* Big Touch-Friendly Checklist */}
                      {!isPestHold && totalSteps > 0 && (
                        <div className="space-y-2.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-base font-semibold text-title sm:text-sm">
                              Cleaning checklist
                            </span>
                            <span
                              className={cn(
                                "text-base font-medium tabular-nums sm:text-sm",
                                allChecked
                                  ? "text-success"
                                  : "text-muted-foreground"
                              )}
                            >
                              {doneCount} of {totalSteps} done
                            </span>
                          </div>

                          <div
                            className="h-1.5 w-full overflow-hidden rounded-full bg-secondary"
                            aria-hidden="true"
                          >
                            <div
                              className={cn(
                                "h-full rounded-full transition-[width] duration-200 ease-out",
                                allChecked ? "bg-success" : "bg-title"
                              )}
                              style={{ width: `${progressPct}%` }}
                            />
                          </div>

                          <div className="space-y-2 pt-0.5">
                            {checklist.map((item, idx) => (
                              <label
                                key={idx}
                                className={cn(
                                  "flex min-h-12 cursor-pointer items-center gap-3.5 rounded-xl bg-background px-3.5 py-2.5 transition-colors active:bg-panel/80",
                                  item.done && "bg-background/70",
                                  isDone && "cursor-default"
                                )}
                              >
                                <Checkbox
                                  checked={item.done}
                                  disabled={isDone}
                                  onCheckedChange={() =>
                                    toggleJobChecklist(job.jobId, idx)
                                  }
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
                      )}
                    </div>

                    {/* Simple Card Footer */}
                    {isDone ? (
                      <div className="flex items-center justify-between gap-3 border-t border-border/60 pt-4">
                        <div className="flex min-w-0 items-center gap-2 text-success">
                          <CircleCheckIcon className="size-5 shrink-0" />
                          <div className="min-w-0">
                            <p className="text-base font-semibold sm:text-sm">
                              Apartment Ready
                            </p>
                            <p className="truncate text-sm text-muted-foreground sm:text-xs">
                              Synced with Ops &amp; guest early check-in
                            </p>
                          </div>
                        </div>
                        <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                          {job.finishedAt?.slice(11, 16) ?? "Done"}
                        </span>
                      </div>
                    ) : isPestHold ? (
                      <div className="flex flex-col gap-2 border-t border-border/60 pt-4 sm:flex-row">
                        <Button
                          type="button"
                          variant="outline"
                          className="min-h-12 w-full rounded-xl text-base font-medium text-destructive sm:min-h-10 sm:text-sm"
                          onClick={() => handleOpenReportSheet(job)}
                        >
                          <TriangleAlertIcon className="size-4 shrink-0" />
                          Send Update to Ops
                        </Button>
                      </div>
                    ) : (
                      <div className="flex flex-col gap-2.5 border-t border-border/60 pt-4 sm:flex-row sm:items-center">
                        <Button
                          type="button"
                          variant={
                            isTopActive || allChecked
                              ? "brand"
                              : "tactile-soft"
                          }
                          className="min-h-12 flex-1 rounded-xl px-4 text-base font-semibold sm:min-h-10 sm:text-sm"
                          onClick={() =>
                            completeJob(
                              job.jobId,
                              "Apartment Ready — synced with Ops & guest early check-in notification"
                            )
                          }
                        >
                          <CheckIcon className="size-4 shrink-0" />
                          Apartment Ready
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          className="min-h-12 shrink-0 rounded-xl px-4 text-base font-medium sm:min-h-10 sm:text-sm"
                          onClick={() => handleOpenReportSheet(job)}
                        >
                          <TriangleAlertIcon className="size-4 shrink-0" />
                          Report Problem
                        </Button>
                      </div>
                    )}
                  </article>
                )
              })}
            </div>
          )}

          {/* Expand remaining scheduled turnovers cleanly */}
          {hiddenCount > 0 && (
            <div className="flex justify-center pt-1">
              <Button
                type="button"
                variant="tactile-soft"
                className="min-h-11 rounded-xl px-5 text-base sm:min-h-9 sm:text-sm"
                onClick={() => setShowAllUpcoming(true)}
              >
                Show {hiddenCount} more upcoming turnovers
              </Button>
            </div>
          )}
          {showAllUpcoming &&
            statusFilter === "to_clean" &&
            filteredJobs.length > INITIAL_VISIBLE_LIMIT && (
              <div className="flex justify-center pt-1">
                <Button
                  type="button"
                  variant="ghost"
                  className="min-h-11 rounded-xl px-4 text-base text-muted-foreground sm:min-h-9 sm:text-sm"
                  onClick={() => setShowAllUpcoming(false)}
                >
                  Show fewer turnovers
                </Button>
              </div>
            )}
        </section>
      </div>

      {/* Super-fast 1-tap Report Problem Sheet */}
      <Sheet
        open={reportJob !== null}
        onOpenChange={(open) => {
          if (!open) handleCloseReportSheet()
        }}
      >
        <SheetContent
          side={isMobile ? "bottom" : "right"}
          className={cn(
            "flex max-h-[90dvh] flex-col gap-0 p-0",
            isMobile
              ? "rounded-t-2xl"
              : "w-full sm:max-w-md"
          )}
        >
          <SheetHeader className="shrink-0 border-b border-border/70 px-5 py-4 pr-12 text-left">
            <SheetTitle className="text-lg font-semibold text-title">
              Report Problem
            </SheetTitle>
            <SheetDescription className="text-base text-muted-foreground sm:text-sm">
              {reportJobUnit?.name ?? reportJob?.name ?? "Apartment"} · Alerts
              Ops &amp; updates the Task Board immediately.
            </SheetDescription>
          </SheetHeader>

          <form
            onSubmit={handleSubmitProblem}
            className="flex min-h-0 flex-1 flex-col"
          >
            <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-5 py-4">
              <div className="space-y-2.5">
                <p className="text-base font-semibold text-title sm:text-sm">
                  Tap what happened
                </p>
                <div className="grid grid-cols-1 gap-2">
                  {PROBLEM_CHIPS.map((chip) => {
                    const active = selectedProblem === chip
                    return (
                      <button
                        key={chip}
                        type="button"
                        aria-pressed={active}
                        onClick={() =>
                          setSelectedProblem(active ? "" : chip)
                        }
                        className={cn(
                          "flex min-h-12 w-full items-center justify-between gap-3 rounded-xl px-4 py-3 text-left text-base font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/30 sm:text-sm",
                          active
                            ? "bg-destructive-muted text-destructive ring-1 ring-destructive/40"
                            : "bg-panel text-title hover:bg-panel/80"
                        )}
                      >
                        <span className="min-w-0 flex-1">{chip}</span>
                        {active && (
                          <CheckIcon className="size-4 shrink-0 text-destructive" />
                        )}
                      </button>
                    )
                  })}
                </div>
              </div>

              <div className="space-y-2">
                <label
                  htmlFor="cleaner-problem-note"
                  className="block text-base font-semibold text-title sm:text-sm"
                >
                  Short note{" "}
                  <span className="font-normal text-muted-foreground">
                    (optional)
                  </span>
                </label>
                <Textarea
                  id="cleaner-problem-note"
                  name="problemNote"
                  aria-label="Optional short note for operations team"
                  value={problemNote}
                  onChange={(e) => setProblemNote(e.target.value)}
                  placeholder="e.g., Guest packing up, needs 20 more minutes…"
                  className="min-h-20 bg-background max-sm:text-base"
                />
              </div>
            </div>

            <SheetFooter className="shrink-0 flex-col gap-2 border-t border-border/70 px-5 pt-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:flex-row">
              <Button
                type="button"
                variant="tactile-soft"
                className="min-h-12 w-full rounded-xl text-base sm:min-h-10 sm:w-auto sm:text-sm"
                onClick={handleCloseReportSheet}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                variant="destructive"
                disabled={!selectedProblem && !problemNote.trim()}
                className="min-h-12 w-full flex-1 rounded-xl text-base font-semibold sm:min-h-10 sm:text-sm"
              >
                <TriangleAlertIcon className="size-4 shrink-0" />
                Send Alert to Ops
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>
    </TeamsShell>
  )
}
