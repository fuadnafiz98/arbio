import * as React from "react"
import { useParams, useSearchParams } from "react-router"
import { Avatar, AvatarFallback, AvatarImage } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  CalendarIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  ChevronUpIcon,
  CircleCheckIcon,
  ClipboardIcon,
  ClockIcon,
  CopyIcon,
  HouseIcon,
  InfoIcon,
  NumpadIcon,
  TriangleAlertIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { getUnitPhotos } from "@/components/guest/guest-helpers"
import {
  BottomTabBar,
  type BottomTabItem,
} from "@/components/bottom-tab-bar"
import { VendorCalendarView } from "@/components/vendor/vendor-calendar-view"
import {
  SwipeChecklistRow,
  VendorBottomDrawer,
} from "@/components/vendor/vendor-gestures"
import { VendorHeader } from "@/components/vendor/vendor-header"
import { VendorTicketDrawer } from "@/components/vendor/vendor-ticket-drawer"
import { VendorTimeOffCard } from "@/components/vendor/vendor-unavailability-actions"
import { resolveWorkerContext } from "@/components/vendor/vendor-workers"
import { useArbioStore } from "@/data/store"
import type {
  AccessCode,
  ArbioUnit,
  CaseRecord,
  DevActorClaims,
  FieldJob,
  Reservation,
  SmartLockDevice,
} from "@/data/types"

type CleanerTab = "today" | "calendar" | "upcoming" | "done"

const CLEANER_TABS = new Set<CleanerTab>(["today", "calendar", "upcoming", "done"])

function parseCleanerTab(raw: string | null): CleanerTab {
  if (raw && CLEANER_TABS.has(raw as CleanerTab)) {
    return raw as CleanerTab
  }
  return "today"
}

const QUICK_ISSUE_CHIPS = [
  "Guest still inside",
  "Damage or stain found",
  "Missing linen / towels",
  "Smart lock won't open",
  "Mould or pest alert",
] as const

const MONTHS = [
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
]
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

function formatShortCalendarDate(dateStr: string): string {
  const [y, m, d] = dateStr.slice(0, 10).split("-").map(Number)
  if (!y || !m || !d) return dateStr
  const date = new Date(Date.UTC(y, m - 1, d))
  return `${WEEKDAYS[date.getUTCDay()]} ${d} ${MONTHS[m - 1]}`
}

function formatDayHeading(dateStr: string | null, todayStr: string): string {
  if (!dateStr) return "Unscheduled"
  const [y, m, d] = dateStr.slice(0, 10).split("-").map(Number)
  if (!y || !m || !d) return dateStr
  const date = new Date(Date.UTC(y, m - 1, d))
  const short = `${WEEKDAYS[date.getUTCDay()]}, ${MONTHS[m - 1]} ${d}`
  if (dateStr === todayStr) return `Today · ${short}`

  const [ty, tm, td] = todayStr.slice(0, 10).split("-").map(Number)
  if (ty && tm && td) {
    const todayDate = new Date(Date.UTC(ty, tm - 1, td))
    const diffDays = Math.round(
      (date.getTime() - todayDate.getTime()) / (1000 * 60 * 60 * 24)
    )
    if (diffDays === 1) return `Tomorrow · ${short}`
  }
  return short
}

function formatShortDay(dateStr: string | null, todayStr: string): string {
  if (!dateStr) return "Unscheduled"
  if (dateStr === todayStr) return "Today"
  const [y, m, d] = dateStr.slice(0, 10).split("-").map(Number)
  if (!y || !m || !d) return dateStr
  const date = new Date(Date.UTC(y, m - 1, d))
  const [ty, tm, td] = todayStr.slice(0, 10).split("-").map(Number)
  if (ty && tm && td) {
    const todayDate = new Date(Date.UTC(ty, tm - 1, td))
    const diffDays = Math.round(
      (date.getTime() - todayDate.getTime()) / (1000 * 60 * 60 * 24)
    )
    if (diffDays === 1) return "Tomorrow"
  }
  return `${MONTHS[m - 1]} ${d}`
}

function formatUnitAddress(unit?: ArbioUnit): string {
  if (!unit) return ""
  if (typeof unit.address === "string") {
    return unit.address === unit.city
      ? `${unit.propertyName} · ${unit.city}`
      : unit.address
  }
  const parts = [unit.address.street, unit.address.zipCode, unit.address.city].filter(Boolean)
  return parts.join(", ") || unit.city
}

function formatUnitMeta(unit?: ArbioUnit): string {
  if (!unit) return ""
  const floor = unit.floor === 0 ? "Ground" : `Floor ${unit.floor}`
  const beds = unit.bedrooms === 0 ? "Studio" : `${unit.bedrooms} BR`
  return `${floor} · ${beds}`
}

function cleanOperationalNote(text: string): string {
  return text
    .replaceAll("out_of_order", "out of order")
    .replace(/\bsml-[a-z0-9]+\b/gi, "smart lock")
}

function formatGuestComposition(rsv: Reservation): string {
  const comp = rsv.guest.composition as Reservation["guest"]["composition"] & {
    pets?: number
  }
  const parts: string[] = []
  if (comp.adults > 0) parts.push(`${comp.adults} ${comp.adults === 1 ? "adult" : "adults"}`)
  if (comp.children > 0)
    parts.push(`${comp.children} ${comp.children === 1 ? "child" : "children"}`)
  if (comp.infants > 0)
    parts.push(`${comp.infants} ${comp.infants === 1 ? "infant" : "infants"}`)
  if (typeof comp.pets === "number" && comp.pets > 0) {
    parts.push(`${comp.pets} ${comp.pets === 1 ? "pet" : "pets"}`)
  }
  return parts.length > 0
    ? `${comp.numberOfGuests} guests (${parts.join(", ")})`
    : `${comp.numberOfGuests} guests`
}

interface ResolvedAccess {
  code: string | null
  label: string
}

function resolveUnitAccess(
  unit: ArbioUnit | undefined,
  job: FieldJob,
  arrivingRsv: Reservation | undefined,
  accessCodes: AccessCode[]
): ResolvedAccess {
  if (!unit) return { code: null, label: "Room info" }

  if (unit.lockIds.length > 0) {
    const unitCodes = accessCodes.filter(
      (c) => unit.lockIds.includes(c.smartLockResourceId) && !c.code.startsWith("vault:")
    )
    const activeForJob = unitCodes.find(
      (c) => c.status === "active" && c.reservationResourceId === job.reservationResourceId
    )
    const activeAny = unitCodes.find((c) => c.status === "active")
    const scheduledForArrival = unitCodes.find(
      (c) => c.reservationResourceId === arrivingRsv?.resourceId
    )
    const picked = activeForJob ?? activeAny ?? scheduledForArrival ?? unitCodes[0]
    if (picked) {
      return { code: picked.code, label: picked.code }
    }
  }

  const hasKeybox = unit.checkInSteps.some((s) => s.title.toLowerCase().includes("key box"))
  return { code: null, label: hasKeybox ? "Key box" : "Partner key" }
}

interface RoomAlertInfo {
  tone: "destructive" | "warning" | "brand"
  heading: string
  items: string[]
}

function buildRoomAlerts(
  job: FieldJob,
  activeCases: CaseRecord[],
  todayStr: string
): RoomAlertInfo | null {
  const items: string[] = []
  let tone: RoomAlertInfo["tone"] = "brand"
  let heading = "Room note"

  const pestCase = activeCases.find((c) => c.id === "CAS-11")
  const mouldCase = activeCases.find((c) => c.id === "CAS-03")
  const clashCase = activeCases.find((c) => c.id === "CAS-06")
  const partyCase = activeCases.find((c) => c.id === "CAS-10")

  if (pestCase && job.scheduledDate && job.scheduledDate <= "2026-11-30") {
    tone = "destructive"
    heading = "Do not enter · Pest hold"
    items.push("Suspected bed bugs reported. Hold cleaning until specialist clears.")
  } else if (mouldCase) {
    tone = "destructive"
    heading = "Mould inspection hold"
    items.push("Black mould reported in bathroom — wait for Property Management.")
  }

  if (clashCase && job.scheduledDate === todayStr) {
    tone = tone === "destructive" ? "destructive" : "warning"
    heading = "Turnover clash · Same-day arrival"
    items.push("Late checkout requested while next family arrives early.")
  }

  if (partyCase && job.scheduledDate === "2026-11-29") {
    tone = tone === "destructive" ? "destructive" : "warning"
    heading = "Post-stay inspection required"
    items.push("Photo-check roof terrace & living room after overnight noise report.")
  }

  if (job.alreadyChecked && job.alreadyChecked.length > 0) {
    for (const raw of job.alreadyChecked) {
      const cleaned = cleanOperationalNote(raw)
      if (!items.includes(cleaned)) items.push(cleaned)
    }
    if (tone === "brand" && items.some((n) => n.toLowerCase().includes("out of order"))) {
      tone = "warning"
    }
  }

  if (items.length === 0) return null
  return { tone, heading, items }
}

type CleanerBadgeIcon = "check" | "alert" | "clock" | "live" | "calendar"

interface UrgencyBadge {
  label: string
  variant: "brand" | "warning" | "destructive" | "success" | "secondary"
  icon: CleanerBadgeIcon
}

function isCleaningDepartment(department?: string | null): boolean {
  return department === "housekeeping" || department === "cleaning"
}

function isCleanerJobDone(job: FieldJob): boolean {
  if (job.ticketId != null) {
    return job.rawStatus === "proven" || job.rawStatus === "closed"
  }
  return job.status === "finished"
}

function hasCleanerPhotoProof(job: FieldJob): boolean {
  return (job.proofLogs ?? []).some((log) =>
    (log.attachments ?? []).some((att) => att.kind === "image" && Boolean(att.url))
  )
}

function matchesCleanerScope(job: FieldJob, actor?: DevActorClaims): boolean {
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

function getUrgencyBadge(
  job: FieldJob,
  arrivingRsv: Reservation | undefined,
  activeCases: CaseRecord[],
  todayStr: string
): UrgencyBadge {
  if (isCleanerJobDone(job)) return { label: "Ready", variant: "success", icon: "check" }
  if (job.status === "blocked" || job.rawStatus === "blocked") {
    return { label: "Blocked", variant: "destructive", icon: "alert" }
  }
  if (job.rawStatus === "done_claimed") {
    return { label: "Proof needed", variant: "warning", icon: "clock" }
  }
  if (job.startedAt || job.rawStatus === "in_progress") {
    return { label: "In progress", variant: "success", icon: "live" }
  }
  if (job.rawStatus === "offered") {
    return { label: "New offer", variant: "warning", icon: "clock" }
  }
  if (
    activeCases.some((c) => c.id === "CAS-11") &&
    job.scheduledDate &&
    job.scheduledDate <= "2026-11-30"
  ) {
    return { label: "Pest hold", variant: "destructive", icon: "alert" }
  }
  if (activeCases.some((c) => c.id === "CAS-03")) {
    return { label: "Mould alert", variant: "destructive", icon: "alert" }
  }
  if (activeCases.some((c) => c.id === "CAS-06") && job.scheduledDate === todayStr) {
    return { label: "Turnover clash", variant: "warning", icon: "alert" }
  }
  if (arrivingRsv && job.scheduledDate && arrivingRsv.arrivalDate === job.scheduledDate) {
    return { label: `Check-in ${arrivingRsv.checkInTime}`, variant: "brand", icon: "clock" }
  }
  return { label: "Scheduled", variant: "secondary", icon: "calendar" }
}

function CleanerStatusIcon({ kind }: { kind: CleanerBadgeIcon }) {
  switch (kind) {
    case "live":
      return <span className="size-1.5 shrink-0 rounded-full bg-success" aria-hidden="true" />
    case "check":
      return <CircleCheckIcon className="size-3.5 shrink-0" aria-hidden="true" />
    case "alert":
      return <TriangleAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
    case "clock":
      return <ClockIcon className="size-3.5 shrink-0" aria-hidden="true" />
    default:
      return <CalendarIcon className="size-3.5 shrink-0" aria-hidden="true" />
  }
}

export function VendorCleanerPage() {
  const {
    bootstrapLoaded: backendConnected,
    snapshotAt,
    personas,
    jobs,
    units,
    reservations,
    accessCodes,
    cases,
    smartLocks,
    toggleJobChecklist,
    acceptVendorJob,
    reportVendorTimeOff,
    completeJob,
    flagJobBlocker,
    triggerRemoteUnlock,
  } = useArbioStore()

  const { workerId } = useParams<{ workerId?: string }>()
  const todayStr = snapshotAt.slice(0, 10) || "2026-11-28"

  const [searchParams, setSearchParams] = useSearchParams()
  const activeTab: CleanerTab = parseCleanerTab(searchParams.get("tab"))

  const setActiveTab = React.useCallback(
    (tab: CleanerTab) => {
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
    persona: activeCleanerPersona,
    curatedOptions,
  } = React.useMemo(
    () => resolveWorkerContext("cleaner", workerId, personas),
    [workerId, personas]
  )

  const workerCity = worker.city
  const selectedCleanerActor: DevActorClaims | undefined = activeCleanerPersona?.claims

  const [acceptingJobId, setAcceptingJobId] = React.useState<number | null>(null)
  const [copiedCodeKey, setCopiedCodeKey] = React.useState<string | null>(null)
  const [expandedChecklistIds, setExpandedChecklistIds] = React.useState<Record<number, boolean>>(
    {}
  )
  const [timeOffOpen, setTimeOffOpen] = React.useState(false)
  const [roomDrawerJobId, setRoomDrawerJobId] = React.useState<number | null>(null)
  const [issueDrawerJobId, setIssueDrawerJobId] = React.useState<number | null>(null)
  const [ticketJobId, setTicketJobId] = React.useState<number | null>(null)
  const [selectedIssueChip, setSelectedIssueChip] = React.useState<string>("")
  const [issueNote, setIssueNote] = React.useState<string>("")
  const copyTimerRef = React.useRef<number | null>(null)

  React.useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current)
      }
    }
  }, [])

  const handleAcceptCleanerJob = React.useCallback(
    async (job: FieldJob) => {
      if (acceptingJobId !== null) return
      setAcceptingJobId(job.jobId)
      const renderedOfferGeneration = job.plannerManaged
        ? (job.offerGeneration ?? null)
        : undefined
      try {
        await acceptVendorJob(job.jobId, selectedCleanerActor, {
          ...(renderedOfferGeneration !== undefined
            ? { offerGeneration: renderedOfferGeneration }
            : {}),
        })
      } finally {
        setAcceptingJobId((prev) => (prev === job.jobId ? null : prev))
      }
    },
    [acceptVendorJob, acceptingJobId, selectedCleanerActor]
  )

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

  const lockById = React.useMemo(() => {
    const map = new Map<string, SmartLockDevice>()
    for (const l of smartLocks) map.set(l.resourceId, l)
    return map
  }, [smartLocks])

  const unresolvedCasesByUnit = React.useMemo(() => {
    const map = new Map<string, CaseRecord[]>()
    for (const cs of cases) {
      if (cs.status === "resolved") continue
      for (const uid of cs.unitResourceIds) {
        const list = map.get(uid) ?? []
        list.push(cs)
        map.set(uid, list)
      }
    }
    return map
  }, [cases])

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

  const housekeepingJobs = React.useMemo(() => {
    return jobs
      .filter((j) => isCleaningDepartment(j.department))
      .filter((j) => matchesCleanerScope(j, selectedCleanerActor))
      .filter((j) => {
        const unit = unitById.get(j.unitResourceId)
        return !unit || unit.city === workerCity
      })
      .sort((a, b) => {
        const da = a.scheduledDate ?? "9999-99-99"
        const db = b.scheduledDate ?? "9999-99-99"
        if (da !== db) return da.localeCompare(db)
        const ta = a.scheduledTime ?? "99:99"
        const tb = b.scheduledTime ?? "99:99"
        return ta.localeCompare(tb)
      })
  }, [jobs, selectedCleanerActor, unitById, workerCity])

  const todayOpenJobs = React.useMemo(
    () =>
      housekeepingJobs.filter(
        (j) =>
          !isCleanerJobDone(j) &&
          (j.scheduledDate === todayStr ||
            (j.ticketId != null && (!j.scheduledDate || j.scheduledDate <= todayStr)))
      ),
    [housekeepingJobs, todayStr]
  )

  const todayFinishedJobs = React.useMemo(
    () =>
      housekeepingJobs.filter(
        (j) =>
          isCleanerJobDone(j) &&
          (j.scheduledDate === todayStr || Boolean(j.finishedAt?.startsWith(todayStr)))
      ),
    [housekeepingJobs, todayStr]
  )

  const todayAllJobs = React.useMemo(
    () => [...todayOpenJobs, ...todayFinishedJobs],
    [todayOpenJobs, todayFinishedJobs]
  )

  const upcomingJobs = React.useMemo(
    () =>
      housekeepingJobs.filter(
        (j) => !isCleanerJobDone(j) && Boolean(j.scheduledDate) && j.scheduledDate! > todayStr
      ),
    [housekeepingJobs, todayStr]
  )

  const doneJobs = React.useMemo(
    () => housekeepingJobs.filter((j) => isCleanerJobDone(j)),
    [housekeepingJobs]
  )

  const tomorrowJobs = React.useMemo(() => {
    const firstUpcomingDate = upcomingJobs[0]?.scheduledDate
    if (!firstUpcomingDate) return []
    return upcomingJobs.filter((j) => j.scheduledDate === firstUpcomingDate)
  }, [upcomingJobs])

  const groupedUpcoming = React.useMemo(() => {
    const groups: { date: string; label: string; jobs: FieldJob[] }[] = []
    for (const job of upcomingJobs) {
      const key = job.scheduledDate ?? "unscheduled"
      const last = groups[groups.length - 1]
      if (last && last.date === key) {
        last.jobs.push(job)
      } else {
        groups.push({
          date: key,
          label: formatDayHeading(job.scheduledDate, todayStr),
          jobs: [job],
        })
      }
    }
    return groups
  }, [upcomingJobs, todayStr])

  const getScopedCasesForJob = React.useCallback(
    (job: FieldJob): CaseRecord[] => {
      if (job.ticketId != null) {
        if (!job.caseId) return []
        const exact = cases.find((c) => c.id === job.caseId)
        return exact ? [exact] : []
      }
      return unresolvedCasesByUnit.get(job.unitResourceId) ?? []
    },
    [cases, unresolvedCasesByUnit]
  )

  const getScopedArrivalForJob = React.useCallback(
    (job: FieldJob): Reservation | undefined => {
      if (job.ticketId != null) {
        if (!job.reservationResourceId) return undefined
        const exact = reservationById.get(job.reservationResourceId)
        return exact && exact.unitResourceId === job.unitResourceId ? exact : undefined
      }
      return findNextArrival(job.unitResourceId, job.scheduledDate)
    },
    [findNextArrival, reservationById]
  )

  const todayOpenCount = todayOpenJobs.length
  const readyTodayCount = todayFinishedJobs.length
  const totalTodayCount = todayAllJobs.length
  const allTodayReady = totalTodayCount > 0 && readyTodayCount === totalTodayCount
  const todayProgressPct =
    totalTodayCount > 0 ? Math.round((readyTodayCount / totalTodayCount) * 100) : 0

  const getLinkedCaseForJob = React.useCallback(
    (job: FieldJob): CaseRecord | undefined => {
      if (job.ticketId != null) {
        return job.caseId ? cases.find((c) => c.id === job.caseId) : undefined
      }
      const unitCases = unresolvedCasesByUnit.get(job.unitResourceId) ?? []
      if (unitCases.length === 0) return undefined
      return (
        unitCases.find(
          (c) =>
            Boolean(job.reservationResourceId) &&
            c.reservationResourceIds.includes(job.reservationResourceId!)
        ) ??
        unitCases.find((c) => c.ownerTeam === "Cleaning Partner") ??
        unitCases[0]
      )
    },
    [cases, unresolvedCasesByUnit]
  )

  const handleCopyCode = React.useCallback((code: string, unitName: string, key: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(code).catch(() => {})
    }
    setCopiedCodeKey(key)
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current)
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopiedCodeKey((prev) => (prev === key ? null : prev))
    }, 1800)

    toast.add({
      title: `Door code copied · ${code}`,
      description: `${unitName} keypad PIN copied.`,
      type: "success",
    })
  }, [])

  const openRoomDrawer = React.useCallback((jobId: number) => {
    setTicketJobId(null)
    setIssueDrawerJobId(null)
    setRoomDrawerJobId(jobId)
  }, [])

  const openTicketDrawer = React.useCallback((jobId: number) => {
    setRoomDrawerJobId(null)
    setIssueDrawerJobId(null)
    setTicketJobId(jobId)
  }, [])

  const openIssueDrawer = React.useCallback((jobId: number) => {
    setRoomDrawerJobId(null)
    setTicketJobId(null)
    setIssueDrawerJobId(jobId)
    setSelectedIssueChip("")
    setIssueNote("")
  }, [])

  const closeIssueDrawer = React.useCallback(() => {
    setIssueDrawerJobId(null)
    setSelectedIssueChip("")
    setIssueNote("")
  }, [])

  const handleQuickCompleteCleanerJob = React.useCallback(
    async (job: FieldJob): Promise<boolean> => {
      if (job.ticketId != null && job.proofType === "photo" && !hasCleanerPhotoProof(job)) {
        toast.add({
          title: `Photo proof required for #${job.ticketId}`,
          description: "Attach a completion photo before marking ready.",
          type: "warning",
        })
        openTicketDrawer(job.jobId)
        return false
      }
      if (job.ticketId != null && job.proofType === "staff_note") {
        toast.add({
          title: `Note required for #${job.ticketId}`,
          description: "Enter what you observed on site before marking ready.",
          type: "warning",
        })
        openTicketDrawer(job.jobId)
        return false
      }
      const renderedOfferGeneration = job.plannerManaged
        ? (job.offerGeneration ?? null)
        : undefined
      return await completeJob(job.jobId, undefined, {
        actorOverride: selectedCleanerActor,
        ...(renderedOfferGeneration !== undefined
          ? { offerGeneration: renderedOfferGeneration }
          : {}),
        startedAt: job.startedAt ?? null,
      })
    },
    [completeJob, openTicketDrawer, selectedCleanerActor]
  )

  const handleSubmitIssue = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (issueDrawerJobId === null) return
    const trimmed = issueNote.trim()
    const payload = selectedIssueChip
      ? trimmed
        ? `${selectedIssueChip} — ${trimmed}`
        : selectedIssueChip
      : trimmed
    if (!payload) return
    flagJobBlocker(issueDrawerJobId, payload, selectedCleanerActor)
    closeIssueDrawer()
  }

  const activeRoomJob = React.useMemo(
    () => (roomDrawerJobId !== null ? jobs.find((j) => j.jobId === roomDrawerJobId) ?? null : null),
    [jobs, roomDrawerJobId]
  )
  const activeIssueJob = React.useMemo(
    () =>
      issueDrawerJobId !== null ? jobs.find((j) => j.jobId === issueDrawerJobId) ?? null : null,
    [jobs, issueDrawerJobId]
  )
  const activeTicketJob = React.useMemo(
    () => (ticketJobId !== null ? jobs.find((j) => j.jobId === ticketJobId) ?? null : null),
    [jobs, ticketJobId]
  )

  const activeTicketUnit = activeTicketJob
    ? unitById.get(activeTicketJob.unitResourceId)
    : undefined
  const linkedCaseForJob = React.useMemo(
    () => (activeTicketJob ? getLinkedCaseForJob(activeTicketJob) : undefined),
    [activeTicketJob, getLinkedCaseForJob]
  )
  const activeTicketPrimaryLock = React.useMemo(() => {
    if (!activeTicketUnit) return undefined
    const matches = activeTicketUnit.lockIds
      .map((id) => lockById.get(id))
      .filter((l): l is SmartLockDevice => Boolean(l))
    return (
      matches.find((l) => l.deviceKind === "lock" || l.batteryLevel !== null) ?? matches[0]
    )
  }, [activeTicketUnit, lockById])

  const bottomTabs = React.useMemo<readonly BottomTabItem<CleanerTab>[]>(
    () => [
      {
        id: "today",
        label: "Today",
        icon: ClipboardIcon,
        badge: backendConnected ? todayOpenCount : 0,
        badgeTone: "brand",
      },
      {
        id: "calendar",
        label: "Calendar",
        icon: CalendarIcon,
      },
      {
        id: "upcoming",
        label: "Upcoming",
        icon: ClockIcon,
        badge: backendConnected ? upcomingJobs.length : 0,
        badgeTone: "neutral",
      },
      {
        id: "done",
        label: "Done",
        icon: CircleCheckIcon,
        badge: backendConnected ? doneJobs.length : 0,
        badgeTone: "neutral",
      },
    ],
    [backendConnected, todayOpenCount, upcomingJobs.length, doneJobs.length]
  )

  const activeRoomUnit = activeRoomJob ? unitById.get(activeRoomJob.unitResourceId) : undefined
  const activeRoomArriving = activeRoomJob ? getScopedArrivalForJob(activeRoomJob) : undefined
  const activeRoomDeparting =
    activeRoomJob?.reservationResourceId && activeRoomJob.ticketId == null
      ? reservationById.get(activeRoomJob.reservationResourceId)
      : undefined
  const activeRoomCases = activeRoomJob ? getScopedCasesForJob(activeRoomJob) : []
  const activeRoomLocks = activeRoomUnit
    ? activeRoomUnit.lockIds
        .map((id) => lockById.get(id))
        .filter((l): l is SmartLockDevice => Boolean(l))
    : []
  const activeRoomAccess = activeRoomJob
    ? resolveUnitAccess(activeRoomUnit, activeRoomJob, activeRoomArriving, accessCodes)
    : null
  const activeRoomAlert = activeRoomJob
    ? buildRoomAlerts(activeRoomJob, activeRoomCases, todayStr)
    : null
  const activeIssueUnit = activeIssueJob ? unitById.get(activeIssueJob.unitResourceId) : undefined

  const renderTodayCard = (job: FieldJob) => {
    const unit = unitById.get(job.unitResourceId)
    const unitName = unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")
    const photoUrl = getUnitPhotos(unit?.resourceId)[0]
    const arrivingRsv = getScopedArrivalForJob(job)
    const activeCases = getScopedCasesForJob(job)
    const access = resolveUnitAccess(unit, job, arrivingRsv, accessCodes)
    const roomAlert = buildRoomAlerts(job, activeCases, todayStr)
    const urgencyBadge = getUrgencyBadge(job, arrivingRsv, activeCases, todayStr)
    const checklist = job.checklist ?? []
    const doneSteps = checklist.filter((item) => item.done).length
    const totalSteps = checklist.length
    const allChecked = totalSteps > 0 && doneSteps === totalSteps
    const checklistExpanded = Boolean(expandedChecklistIds[job.jobId])
    const copyKey = `card-${job.jobId}`
    const isCopied = copiedCodeKey === copyKey

    const arrivalLabel = arrivingRsv
      ? arrivingRsv.arrivalDate === job.scheduledDate
        ? `${arrivingRsv.checkInTime} · ${arrivingRsv.guest.composition.numberOfGuests}g`
        : `${formatShortDay(arrivingRsv.arrivalDate, todayStr)} · ${arrivingRsv.guest.composition.numberOfGuests}g`
      : "No arrival"

    const isOffered =
      job.ticketId != null && (job.rawStatus === "offered" || job.rawStatus === "open")

    return (
      <article
        key={job.jobId}
        className="min-w-0 space-y-3 rounded-xl bg-panel p-4 ring-1 ring-border/50"
      >
        {/* Top Row: semantic status badge with icon + clean scheduled time (no raw IDs) */}
        <div className="flex items-center justify-between gap-2">
          <Badge
            variant={urgencyBadge.variant}
            className="gap-1.5 rounded-full py-1 pr-2.5 pl-1.5 text-[11px] font-medium"
          >
            <CleanerStatusIcon kind={urgencyBadge.icon} />
            <span>{urgencyBadge.label}</span>
          </Badge>
          <span className="inline-flex shrink-0 items-center gap-1 font-mono text-xs font-medium text-title tabular-nums">
            <ClockIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
            <span>{job.scheduledTime ?? "11:00"}</span>
          </span>
        </div>

        {/* Unit Anchor */}
        <button
          type="button"
          onClick={() => openTicketDrawer(job.jobId)}
          className="group flex w-full min-w-0 items-center gap-3 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
        >
          <img
            src={photoUrl}
            alt={unitName}
            className="size-12 shrink-0 rounded-lg bg-chip object-cover"
          />
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-[15px] font-semibold text-title group-hover:underline">
              {unitName}
            </h2>
            <p className="mt-0.5 truncate text-xs text-muted-foreground">
              {job.name.trim() && job.name.trim() !== `Departure clean ${unitName}`
                ? job.name.trim()
                : formatUnitMeta(unit)}
            </p>
          </div>
        </button>

        {/* Quiet Prep Strip (2 cells if no checklist, 3 cells with interactive checklist toggle) */}
        <div
          className={cn(
            "grid divide-x divide-border/60 rounded-lg bg-background ring-1 ring-border/50",
            totalSteps > 0 ? "grid-cols-3" : "grid-cols-2"
          )}
        >
          <div className="min-w-0 px-2.5 py-2">
            <div className="truncate text-[11px] text-muted-foreground">Arrival</div>
            <div className="mt-0.5 truncate text-xs font-medium text-title tabular-nums">
              {arrivalLabel}
            </div>
          </div>

          {access.code ? (
            <button
              type="button"
              onClick={() => handleCopyCode(access.code!, unitName, copyKey)}
              aria-label={`Copy door code ${access.code} for ${unitName}`}
              className="min-w-0 px-2.5 py-2 text-left outline-none active:bg-panel/80 focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
            >
              <div className="truncate text-[11px] text-muted-foreground">Door code</div>
              <div className="mt-0.5 inline-flex max-w-full items-center gap-1 font-mono text-xs font-medium text-title tabular-nums">
                <span className="truncate">{isCopied ? "Copied" : access.code}</span>
                {isCopied ? (
                  <CheckIcon className="size-3 shrink-0 text-success" />
                ) : (
                  <CopyIcon className="size-3 shrink-0 text-muted-foreground" />
                )}
              </div>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => openRoomDrawer(job.jobId)}
              className="min-w-0 px-2.5 py-2 text-left outline-none active:bg-panel/80 focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
            >
              <div className="truncate text-[11px] text-muted-foreground">Access</div>
              <div className="mt-0.5 inline-flex max-w-full items-center gap-1 text-xs font-medium text-title">
                <span className="truncate">{access.label}</span>
                <ChevronRightIcon className="size-3 shrink-0 text-muted-foreground" />
              </div>
            </button>
          )}

          {totalSteps > 0 && (
            <button
              type="button"
              onClick={() =>
                setExpandedChecklistIds((prev) => ({
                  ...prev,
                  [job.jobId]: !prev[job.jobId],
                }))
              }
              className="min-w-0 px-2.5 py-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
            >
              <div className="truncate text-[11px] text-muted-foreground">Checklist</div>
              <div
                className={cn(
                  "mt-0.5 inline-flex max-w-full items-center gap-1 font-mono text-xs font-medium tabular-nums",
                  allChecked ? "text-success" : "text-title"
                )}
              >
                <span className="truncate">
                  {doneSteps}/{totalSteps}
                </span>
                {checklistExpanded ? (
                  <ChevronUpIcon className="size-3 shrink-0 text-muted-foreground" />
                ) : (
                  <ChevronDownIcon className="size-3 shrink-0 text-muted-foreground" />
                )}
              </div>
            </button>
          )}
        </div>

        {/* Room Alert / Blocker / Updated Instructions */}
        {roomAlert && (
          <div
            role={roomAlert.tone === "destructive" ? "alert" : "status"}
            className={cn(
              "space-y-1 rounded-lg px-3 py-2 text-xs",
              roomAlert.tone === "destructive"
                ? "bg-destructive-muted text-destructive"
                : roomAlert.tone === "warning"
                  ? "bg-warning-muted text-warning"
                  : "bg-brand-muted text-title"
            )}
          >
            <div className="flex items-center gap-1.5 font-medium">
              <TriangleAlertIcon className="size-3.5 shrink-0" />
              <span className="truncate">{roomAlert.heading}</span>
            </div>
            <p className="leading-snug text-pretty text-foreground">{roomAlert.items[0]}</p>
          </div>
        )}

        {job.blocker && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive"
          >
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
            <span className="min-w-0 flex-1">{job.blocker}</span>
          </div>
        )}

        {job.notes?.trim() && (
          <div
            role="status"
            className="space-y-0.5 rounded-lg bg-brand-muted px-3 py-2 text-xs ring-1 ring-brand/20"
          >
            <p className="font-medium text-title">Updated instructions</p>
            <p className="whitespace-pre-wrap leading-snug text-pretty text-foreground">
              {job.notes.trim()}
            </p>
          </div>
        )}

        {/* Collapsible Inline Checklist */}
        {checklistExpanded && checklist.length > 0 && (
          <div className="space-y-1.5 pt-0.5">
            {checklist.map((step, idx) => (
              <SwipeChecklistRow
                key={idx}
                label={step.label}
                checked={step.done}
                onToggle={() => toggleJobChecklist(job.jobId, idx)}
              />
            ))}
          </div>
        )}

        {/* Clean Single-Row Action Bar */}
        <div className="flex items-center gap-2 pt-0.5">
          {isOffered ? (
            <Button
              type="button"
              variant="brand"
              disabled={acceptingJobId === job.jobId}
              onClick={() => void handleAcceptCleanerJob(job)}
              className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
            >
              <CheckIcon className="size-3.5 shrink-0" />
              <span>{acceptingJobId === job.jobId ? "Accepting…" : "Accept Job"}</span>
            </Button>
          ) : (
            <Button
              type="button"
              variant={allChecked ? "brand" : "default"}
              onClick={() => void handleQuickCompleteCleanerJob(job)}
              className="min-h-10 flex-1 gap-1.5 px-3 text-sm sm:min-h-9 sm:flex-initial"
            >
              <CheckIcon className="size-3.5 shrink-0" />
              <span>Mark Ready</span>
            </Button>
          )}
          <Button
            type="button"
            variant="secondary"
            onClick={() => openTicketDrawer(job.jobId)}
            className="min-h-10 bg-background px-3 text-sm font-medium text-title hover:bg-chip sm:min-h-9"
          >
            Details
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`Room info and access for ${unitName}`}
            onClick={() => openRoomDrawer(job.jobId)}
            className="size-10 shrink-0 rounded-lg bg-background text-muted-foreground hover:bg-chip hover:text-title sm:size-9"
          >
            <InfoIcon className="size-4" />
          </Button>
        </div>
      </article>
    )
  }

  const renderCompactJobRow = (job: FieldJob, showDate = false) => {
    const unit = unitById.get(job.unitResourceId)
    const unitName = unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")
    const photoUrl = getUnitPhotos(unit?.resourceId)[0]
    const arrivingRsv = getScopedArrivalForJob(job)
    const activeCases = getScopedCasesForJob(job)
    const badge = getUrgencyBadge(job, arrivingRsv, activeCases, todayStr)

    return (
      <button
        key={job.jobId}
        type="button"
        onClick={() => openTicketDrawer(job.jobId)}
        className="flex min-h-14 w-full min-w-0 items-center gap-3 px-3.5 py-2.5 text-left transition-colors duration-150 ease-out outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
      >
        <img
          src={photoUrl}
          alt={unitName}
          className="size-9 shrink-0 rounded-lg bg-chip object-cover"
        />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-title">{unitName}</p>
          <p className="mt-0.5 truncate font-mono text-xs text-muted-foreground tabular-nums">
            {showDate ? `${formatShortDay(job.scheduledDate, todayStr)} · ` : ""}
            {job.scheduledTime ?? "11:00"}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {badge.label !== "Scheduled" && (
            <Badge
              variant={badge.variant}
              className="rounded-md px-1.5 py-0 text-[11px] font-medium"
            >
              {badge.label}
            </Badge>
          )}
          <ChevronRightIcon className="size-4 shrink-0 text-faint" />
        </div>
      </button>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background">
      <VendorHeader
        activeRole="cleaner"
        worker={worker}
        workerOptions={curatedOptions}
        onOpenTimeOff={() => setTimeOffOpen(true)}
        rightSlot={
          <div
            role="tablist"
            aria-label="Filter cleaning schedule"
            className="hidden items-center gap-0.5 rounded-lg bg-panel p-0.5 lg:inline-flex"
          >
            {(
              [
                { value: "today", label: "Today" },
                { value: "calendar", label: "Calendar" },
                { value: "upcoming", label: "Upcoming" },
                { value: "done", label: "Done" },
              ] as const
            ).map((tab) => {
              const active = activeTab === tab.value
              return (
                <button
                  key={tab.value}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setActiveTab(tab.value)}
                  className={cn(
                    "min-h-7 shrink-0 rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
                    active
                      ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                      : "text-muted-foreground hover:text-title"
                  )}
                >
                  {tab.label}
                </button>
              )
            })}
          </div>
        }
      />

      {activeTab === "calendar" ? (
        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <VendorCalendarView
            role="cleaner"
            cityFilter={workerCity}
            vendorActor={selectedCleanerActor}
            onOpenTicket={(target) => {
              if (target.kind === "job") {
                openTicketDrawer(target.jobId)
              } else {
                const targetCase = cases.find((c) => c.id === target.caseId)
                const matchedJob = housekeepingJobs.find((j) =>
                  targetCase?.unitResourceIds.includes(j.unitResourceId)
                )
                if (matchedJob) openTicketDrawer(matchedJob.jobId)
              }
            }}
          />
        </main>
      ) : (
        <main className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain px-4 pt-4 pb-6 sm:px-6 lg:pb-[max(2rem,env(safe-area-inset-bottom))]">
          <div className="mx-auto w-full max-w-5xl space-y-5">
            {/* Calm Single-Worker Shift Header */}
            <div className="flex items-baseline justify-between gap-3">
              <div className="min-w-0">
                <h1 className="truncate text-lg font-semibold tracking-tight text-title sm:text-xl">
                  {worker.name}
                </h1>
                <p className="mt-0.5 truncate text-xs text-muted-foreground">
                  {worker.subtitle} · {formatShortCalendarDate(todayStr)}
                </p>
              </div>
              <span
                className={cn(
                  "shrink-0 font-mono text-xs tabular-nums",
                  allTodayReady ? "font-medium text-success" : "text-muted-foreground"
                )}
              >
                {!backendConnected ? (
                  <span className="inline-block h-3.5 w-16 animate-pulse rounded bg-panel align-middle" />
                ) : (
                  `${readyTodayCount}/${totalTodayCount} ready`
                )}
              </span>
            </div>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 lg:items-start">
              {/* MAIN CANVAS */}
              <div className="min-w-0 space-y-5 lg:col-span-7 xl:col-span-8">
                {activeTab === "today" && (
                  <>
                    <section aria-label="Today's turnovers" className="min-w-0 space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                          Today&apos;s turnovers
                        </h2>
                        <span className="font-mono text-xs text-faint tabular-nums">
                          {todayOpenJobs.length}
                        </span>
                      </div>

                      {!backendConnected ? (
                        <div className="space-y-3" aria-busy="true" aria-label="Loading turnovers">
                          {[0, 1].map((i) => (
                            <div
                              key={i}
                              className="h-44 animate-pulse rounded-xl bg-panel ring-1 ring-border/40"
                            />
                          ))}
                        </div>
                      ) : todayOpenJobs.length > 0 ? (
                        <div className="space-y-3">
                          {todayOpenJobs.map((job) => renderTodayCard(job))}
                        </div>
                      ) : (
                        <div className="flex flex-col items-center gap-2 rounded-xl bg-panel px-6 py-10 text-center">
                          <span className="inline-flex size-10 items-center justify-center rounded-full bg-success-muted text-success">
                            <CircleCheckIcon className="size-5" />
                          </span>
                          <p className="text-sm font-semibold text-title">
                            Today&apos;s turnovers are ready
                          </p>
                          <p className="max-w-xs text-xs text-pretty text-muted-foreground">
                            All scheduled rooms for {worker.name} are synced with Operations.
                          </p>
                          {upcomingJobs.length > 0 && (
                            <Button
                              type="button"
                              variant="secondary"
                              size="sm"
                              onClick={() => setActiveTab("upcoming")}
                              className="mt-1 bg-background text-title hover:bg-chip"
                            >
                              View upcoming ({upcomingJobs.length})
                            </Button>
                          )}
                        </div>
                      )}
                    </section>

                    {todayFinishedJobs.length > 0 && (
                      <section aria-label="Completed today" className="min-w-0 space-y-2">
                        <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                          Completed today
                        </h2>
                        <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                          {todayFinishedJobs.map((job) => {
                            const unit = unitById.get(job.unitResourceId)
                            const unitName =
                              unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")
                            return (
                              <button
                                key={job.jobId}
                                type="button"
                                onClick={() => openTicketDrawer(job.jobId)}
                                className="flex min-h-12 w-full items-center justify-between gap-3 px-4 py-2.5 text-left transition-colors hover:bg-chip"
                              >
                                <div className="flex min-w-0 items-center gap-2.5">
                                  <CircleCheckIcon className="size-4 shrink-0 text-success" />
                                  <span className="truncate text-sm font-medium text-title">
                                    {unitName}
                                  </span>
                                </div>
                                <span className="shrink-0 font-mono text-xs text-success tabular-nums">
                                  {job.finishedAt ? job.finishedAt.slice(11, 16) : "Ready"}
                                </span>
                              </button>
                            )
                          })}
                        </div>
                      </section>
                    )}
                  </>
                )}

                {activeTab === "upcoming" && (
                  <section aria-label="Upcoming turnovers" className="min-w-0 space-y-4">
                    <div className="flex items-center justify-between gap-2">
                      <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                        Upcoming schedule
                      </h2>
                      <span className="font-mono text-xs text-faint tabular-nums">
                        {upcomingJobs.length}
                      </span>
                    </div>

                    {groupedUpcoming.length === 0 ? (
                      <div className="flex flex-col items-center gap-2 rounded-xl bg-panel px-5 py-10 text-center">
                        <CalendarIcon className="size-5 text-faint" />
                        <p className="text-sm font-medium text-title">No upcoming turnovers</p>
                      </div>
                    ) : (
                      <div className="space-y-4">
                        {groupedUpcoming.map((group) => (
                          <div key={group.date} className="min-w-0 space-y-1.5">
                            <div className="flex items-center justify-between gap-2 px-0.5">
                              <h3 className="text-xs font-medium text-muted-foreground">
                                {group.label}
                              </h3>
                              <span className="font-mono text-[11px] text-faint tabular-nums">
                                {group.jobs.length}
                              </span>
                            </div>
                            <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                              {group.jobs.map((job) => renderCompactJobRow(job, false))}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>
                )}

                {activeTab === "done" && (
                  <section aria-label="Completed turnovers" className="min-w-0 space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                        Completed turnovers
                      </h2>
                      <span className="font-mono text-xs text-faint tabular-nums">
                        {doneJobs.length}
                      </span>
                    </div>

                    {doneJobs.length === 0 ? (
                      <div className="rounded-xl bg-panel px-5 py-8 text-center text-xs text-muted-foreground">
                        Completed rooms will appear here once marked ready.
                      </div>
                    ) : (
                      <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                        {doneJobs.map((job) => {
                          const unit = unitById.get(job.unitResourceId)
                          const unitName =
                            unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")
                          return (
                            <button
                              key={job.jobId}
                              type="button"
                              onClick={() => openTicketDrawer(job.jobId)}
                              className="flex min-h-13 w-full items-center justify-between gap-3 px-4 py-2.5 text-left transition-colors hover:bg-chip"
                            >
                              <div className="flex min-w-0 items-center gap-2.5">
                                <CircleCheckIcon className="size-4 shrink-0 text-success" />
                                <span className="truncate text-sm font-medium text-title">
                                  {unitName}
                                </span>
                              </div>
                              <span className="shrink-0 font-mono text-xs text-success tabular-nums">
                                {job.finishedAt ? job.finishedAt.slice(11, 16) : "Ready"}
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </section>
                )}
              </div>

              {/* DESKTOP RIGHT RAIL: Quiet Shift Summary + Next Up Tomorrow */}
              <aside
                aria-label="Shift progress and tomorrow preview"
                className="hidden min-w-0 flex-col gap-4 lg:sticky lg:top-0 lg:col-span-5 lg:flex xl:col-span-4"
              >
                <div className="min-w-0 space-y-3 rounded-xl bg-panel p-4 ring-1 ring-border/50">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                      Shift progress
                    </h2>
                    <span className="font-mono text-xs text-muted-foreground tabular-nums">
                      {todayProgressPct}%
                    </span>
                  </div>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-2xl font-semibold tracking-tight text-title tabular-nums">
                      {readyTodayCount}/{totalTodayCount}
                    </span>
                    <span className="text-xs text-muted-foreground">turnovers ready</span>
                  </div>
                  <div aria-hidden="true" className="h-1.5 w-full overflow-hidden rounded-full bg-chip">
                    <div
                      style={{ width: `${todayProgressPct}%` }}
                      className={cn(
                        "h-full rounded-full transition-[width] duration-200 ease-out",
                        allTodayReady ? "bg-success" : "bg-title dark:bg-brand"
                      )}
                    />
                  </div>
                </div>

                {tomorrowJobs.length > 0 && (
                  <div className="min-w-0 overflow-hidden rounded-xl bg-panel ring-1 ring-border/50">
                    <div className="flex items-center justify-between gap-2 border-b border-border/60 px-4 py-3">
                      <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                        Tomorrow ({tomorrowJobs.length})
                      </h2>
                      <button
                        type="button"
                        onClick={() => setActiveTab("upcoming")}
                        className="text-xs font-medium text-muted-foreground hover:text-title"
                      >
                        All {upcomingJobs.length}
                      </button>
                    </div>
                    <div className="divide-y divide-border/60">
                      {tomorrowJobs.slice(0, 4).map((job) => renderCompactJobRow(job, false))}
                    </div>
                  </div>
                )}
              </aside>
            </div>
          </div>
        </main>
      )}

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
              <p className="truncate text-sm font-semibold text-title">{worker.name}</p>
              <p className="mt-0.5 truncate text-xs text-muted-foreground">{worker.subtitle}</p>
            </div>
          </div>

          <div className="space-y-2.5">
            <div>
              <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                Report sick or unavailable
              </h3>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Arbio will find coverage for any cleaning jobs that overlap this time.
              </p>
            </div>
            <VendorTimeOffCard
              key={worker.id}
              embedded
              defaultOpen
              workerLabel={worker.name}
              defaultDate={todayStr}
              onClose={() => setTimeOffOpen(false)}
              onSubmitTimeOff={({ from, to, reason }) =>
                reportVendorTimeOff(
                  {
                    from,
                    to,
                    reason,
                    workerId: selectedCleanerActor?.worker_id ?? undefined,
                  },
                  selectedCleanerActor
                )
              }
            />
          </div>
        </div>
      </VendorBottomDrawer>

      {/* ROOM INFO DRAWER */}
      <VendorBottomDrawer
        open={Boolean(activeRoomJob)}
        onOpenChange={(open) => {
          if (!open) setRoomDrawerJobId(null)
        }}
        title={
          activeRoomUnit?.name ??
          activeRoomJob?.name.replace(/^Departure clean\s+/i, "") ??
          "Room Info"
        }
        description={
          activeRoomJob
            ? `${formatShortDay(activeRoomJob.scheduledDate, todayStr)} · ${activeRoomJob.scheduledTime ?? "11:00"}`
            : undefined
        }
        footer={
          activeRoomJob && !isCleanerJobDone(activeRoomJob) ? (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="brand"
                onClick={() => {
                  const target = activeRoomJob
                  setRoomDrawerJobId(null)
                  void handleQuickCompleteCleanerJob(target)
                }}
                className="min-h-10 flex-1 text-sm font-medium sm:min-h-9"
              >
                <CheckIcon className="size-4 shrink-0" />
                Mark Ready
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={() => openIssueDrawer(activeRoomJob.jobId)}
                className="min-h-10 shrink-0 px-3 text-sm font-medium sm:min-h-9"
              >
                Report Issue
              </Button>
            </div>
          ) : undefined
        }
      >
        {activeRoomJob && (
          <div className="space-y-4">
            {activeRoomUnit && (
              <div className="flex min-w-0 items-center gap-3 rounded-xl bg-panel p-3">
                <img
                  src={getUnitPhotos(activeRoomUnit.resourceId)[0]}
                  alt={activeRoomUnit.name}
                  className="size-14 shrink-0 rounded-lg bg-chip object-cover"
                />
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex items-center gap-1.5 text-xs font-medium text-title">
                    <HouseIcon className="size-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate">{formatUnitAddress(activeRoomUnit)}</span>
                  </div>
                  <p className="text-xs text-pretty text-muted-foreground">
                    {activeRoomUnit.locationInBuilding}
                  </p>
                </div>
              </div>
            )}

            {activeRoomAlert && (
              <div
                role={activeRoomAlert.tone === "destructive" ? "alert" : "status"}
                className={cn(
                  "space-y-1 rounded-lg px-3 py-2.5 text-xs",
                  activeRoomAlert.tone === "destructive"
                    ? "bg-destructive-muted text-destructive"
                    : activeRoomAlert.tone === "warning"
                      ? "bg-warning-muted text-warning"
                      : "bg-brand-muted text-title"
                )}
              >
                <div className="flex items-center gap-1.5 font-medium">
                  <TriangleAlertIcon className="size-3.5 shrink-0" />
                  <span>{activeRoomAlert.heading}</span>
                </div>
                <ul className="space-y-0.5 text-foreground">
                  {activeRoomAlert.items.map((item, idx) => (
                    <li key={idx}>• {item}</li>
                  ))}
                </ul>
              </div>
            )}

            <div className="space-y-2">
              <h3 className="text-xs font-medium text-muted-foreground">Access &amp; Smart Locks</h3>

              {activeRoomAccess?.code && (
                <div className="flex items-center justify-between gap-3 rounded-lg bg-panel px-3.5 py-2.5">
                  <div>
                    <div className="text-[11px] text-muted-foreground">Keypad door code</div>
                    <div className="font-mono text-base font-semibold text-title tabular-nums">
                      {activeRoomAccess.code}
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() =>
                      handleCopyCode(
                        activeRoomAccess.code!,
                        activeRoomUnit?.name ?? activeRoomJob.name,
                        `drawer-${activeRoomJob.jobId}`
                      )
                    }
                    className="bg-background text-title hover:bg-chip"
                  >
                    {copiedCodeKey === `drawer-${activeRoomJob.jobId}` ? "Copied" : "Copy PIN"}
                  </Button>
                </div>
              )}

              {activeRoomLocks.map((lock) => (
                <div
                  key={lock.resourceId}
                  className="flex items-center justify-between gap-2 rounded-lg bg-panel px-3.5 py-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <NumpadIcon className="size-3.5 shrink-0 text-muted-foreground" />
                      <span className="truncate text-sm font-medium text-title">{lock.name}</span>
                    </div>
                    {lock.batteryLevel !== null && (
                      <p className="mt-0.5 font-mono text-xs text-muted-foreground tabular-nums">
                        {lock.batteryLevel}% battery
                      </p>
                    )}
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() => triggerRemoteUnlock(lock.resourceId)}
                    className="bg-background text-title hover:bg-chip"
                  >
                    Test Unlock
                  </Button>
                </div>
              ))}
            </div>

            {(activeRoomArriving || activeRoomDeparting) && (
              <div className="space-y-1.5 rounded-lg bg-panel p-3 text-xs">
                {activeRoomArriving && (
                  <div className="flex items-start gap-2">
                    <UsersIcon className="mt-0.5 size-3.5 shrink-0 text-title" />
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-title">
                        Arriving {formatShortDay(activeRoomArriving.arrivalDate, todayStr)} at{" "}
                        {activeRoomArriving.checkInTime} · {activeRoomArriving.guest.fullName}
                      </p>
                      <p className="text-muted-foreground">
                        {formatGuestComposition(activeRoomArriving)}
                      </p>
                    </div>
                  </div>
                )}
                {activeRoomDeparting && (
                  <p className="text-muted-foreground">
                    Departing {activeRoomDeparting.checkOutTime} ·{" "}
                    {activeRoomDeparting.guest.fullName}
                  </p>
                )}
              </div>
            )}

            {activeRoomJob.checklist && activeRoomJob.checklist.length > 0 && (
              <div className="space-y-2 border-t border-border/60 pt-3">
                <h3 className="text-xs font-medium text-muted-foreground">Turnover checklist</h3>
                <div className="space-y-1.5">
                  {activeRoomJob.checklist.map((step, idx) => (
                    <SwipeChecklistRow
                      key={idx}
                      label={step.label}
                      checked={step.done}
                      disabled={isCleanerJobDone(activeRoomJob)}
                      onToggle={() => toggleJobChecklist(activeRoomJob.jobId, idx)}
                    />
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </VendorBottomDrawer>

      {/* REPORT ISSUE DRAWER */}
      <VendorBottomDrawer
        open={Boolean(activeIssueJob)}
        onOpenChange={(open) => {
          if (!open) closeIssueDrawer()
        }}
        title="Report room issue"
        description={activeIssueUnit?.name ?? activeIssueJob?.name}
      >
        <form onSubmit={handleSubmitIssue} className="space-y-4">
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">Quick issue</p>
            <div className="flex flex-wrap gap-2">
              {QUICK_ISSUE_CHIPS.map((chip) => {
                const selected = selectedIssueChip === chip
                return (
                  <button
                    key={chip}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => setSelectedIssueChip((prev) => (prev === chip ? "" : chip))}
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
            <label htmlFor="cleaner-issue-note" className="text-xs font-medium text-muted-foreground">
              Optional note
            </label>
            <textarea
              id="cleaner-issue-note"
              name="cleaner-issue-note"
              rows={3}
              value={issueNote}
              onChange={(e) => setIssueNote(e.target.value)}
              placeholder="Add room details, timing, or missing items…"
              className="w-full resize-none rounded-xl bg-panel px-3.5 py-2.5 text-sm text-title placeholder:text-faint outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
            />
          </div>

          <div className="flex items-center gap-2 pt-1">
            <Button
              type="button"
              variant="secondary"
              onClick={closeIssueDrawer}
              className="min-h-10 px-4 text-sm sm:min-h-9"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="destructive"
              disabled={!selectedIssueChip && !issueNote.trim()}
              className="min-h-10 flex-1 text-sm font-medium sm:min-h-9"
            >
              Send Blocker Alert
            </Button>
          </div>
        </form>
      </VendorBottomDrawer>

      {/* TICKET & PROOF DRAWER */}
      <VendorTicketDrawer
        open={Boolean(activeTicketJob)}
        onOpenChange={(open) => {
          if (!open) setTicketJobId(null)
        }}
        role="cleaner"
        authorName={activeCleanerPersona?.claims.name ?? worker.name}
        vendorActor={selectedCleanerActor}
        job={activeTicketJob ?? undefined}
        caseRecord={linkedCaseForJob}
        unit={activeTicketUnit}
        primaryLock={activeTicketPrimaryLock}
        onPrimaryComplete={
          activeTicketJob && !isCleanerJobDone(activeTicketJob)
            ? (payload) => {
                const renderedOfferGeneration =
                  payload?.offerGeneration !== undefined
                    ? payload.offerGeneration
                    : activeTicketJob.plannerManaged
                      ? (activeTicketJob.offerGeneration ?? null)
                      : undefined
                return completeJob(activeTicketJob.jobId, payload?.note, {
                  files: payload?.files,
                  actorOverride: selectedCleanerActor,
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
            : undefined
        }
        primaryCompleteLabel="Mark Ready"
        onOpenBlocker={
          activeTicketJob ? () => openIssueDrawer(activeTicketJob.jobId) : undefined
        }
      />

      {/* CLEAN 4-TAB MOBILE BOTTOM BAR */}
      <BottomTabBar
        ariaLabel="Cleaner schedule sections"
        tabs={bottomTabs}
        activeTab={activeTab}
        onSelect={setActiveTab}
      />
    </div>
  )
}
