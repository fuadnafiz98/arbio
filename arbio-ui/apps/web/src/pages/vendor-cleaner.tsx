import * as React from "react"
import { useSearchParams } from "react-router"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  CalendarIcon,
  CheckIcon,
  ChevronRightIcon,
  CircleCheckIcon,
  ClipboardIcon,
  ClockIcon,
  CopyIcon,
  HouseIcon,
  InfoIcon,
  NumpadIcon,
  PenIcon,
  TriangleAlertIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { getUnitPhotos } from "@/components/guest/guest-helpers"
import {
  VendorBottomTabBar,
  type VendorBottomTabItem,
} from "@/components/vendor/vendor-bottom-tabs"
import { VendorCalendarView } from "@/components/vendor/vendor-calendar-view"
import {
  SwipeChecklistRow,
  VendorBottomDrawer,
} from "@/components/vendor/vendor-gestures"
import { VendorHeader } from "@/components/vendor/vendor-header"
import { VendorTicketDrawer } from "@/components/vendor/vendor-ticket-drawer"
import { VendorTimeOffCard } from "@/components/vendor/vendor-unavailability-actions"
import { useArbioStore } from "@/data/store"
import type {
  AccessCode,
  ArbioUnit,
  CaseRecord,
  DevActorClaims,
  DevPersona,
  FieldJob,
  Reservation,
  SmartLockDevice,
} from "@/data/types"

type CityFilter = "all" | "Berlin" | "Vienna"
type CleanerTab = "today" | "calendar" | "upcoming" | "alerts" | "done"

const CLEANER_TABS = new Set<CleanerTab>(["today", "calendar", "upcoming", "alerts", "done"])

function parseCleanerTab(raw: string | null): CleanerTab {
  if (raw && CLEANER_TABS.has(raw as CleanerTab)) {
    return raw as CleanerTab
  }
  return "today"
}

const CITY_OPTIONS: readonly { value: CityFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
]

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
  return `${WEEKDAYS[date.getUTCDay()]}, ${MONTHS[m - 1]} ${d}`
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
  const parts = [unit.address.street, unit.address.zipCode, unit.address.city].filter(
    Boolean
  )
  return parts.join(", ") || unit.city
}

function formatUnitMeta(unit?: ArbioUnit): string {
  if (!unit) return ""
  const floor = unit.floor === 0 ? "Ground" : `Floor ${unit.floor}`
  const beds = unit.bedrooms === 0 ? "Studio" : `${unit.bedrooms} BR`
  return `${unit.city} · ${floor} · ${beds}`
}

function getPartnerLabel(city?: string): string {
  return city === "Vienna" ? "Sauber & Co Wien" : "CleanCrew Berlin"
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
  detail: string
}

function resolveUnitAccess(
  unit: ArbioUnit | undefined,
  job: FieldJob,
  arrivingRsv: Reservation | undefined,
  accessCodes: AccessCode[]
): ResolvedAccess {
  if (!unit) {
    return { code: null, label: "Room info", detail: "See room access instructions" }
  }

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
      return {
        code: picked.code,
        label: picked.code,
        detail:
          picked.status === "active"
            ? "Active keypad PIN — tap to copy"
            : "Scheduled arrival PIN — tap to copy",
      }
    }
  }

  const hasKeybox = unit.checkInSteps.some((s) =>
    s.title.toLowerCase().includes("key box")
  )
  if (hasKeybox) {
    return {
      code: null,
      label: "Key box",
      detail: "Building entrance key box — open Room Info",
    }
  }

  return {
    code: null,
    label: "Partner key",
    detail: "Cleaning partner key on ring — open Room Info",
  }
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
  let heading = "Room alert · Do not repeat"

  const pestCase = activeCases.find((c) => c.id === "CAS-11")
  const mouldCase = activeCases.find((c) => c.id === "CAS-03")
  const clashCase = activeCases.find((c) => c.id === "CAS-06")
  const partyCase = activeCases.find((c) => c.id === "CAS-10")

  if (pestCase && job.scheduledDate && job.scheduledDate <= "2026-11-30") {
    tone = "destructive"
    heading = "Do not enter · Pest hold (CAS-11)"
    items.push(
      "Suspected bed bugs reported. Hold cleaning & do not move linens until specialist clears."
    )
  } else if (mouldCase) {
    tone = "destructive"
    heading = "Mould inspection hold (CAS-03)"
    items.push(
      "Black mould reported in bathroom — coordinate with Property Management before turnover."
    )
  }

  if (clashCase && job.scheduledDate === todayStr) {
    tone = tone === "destructive" ? "destructive" : "warning"
    heading = "Turnover clash · Same-day family waiting"
    items.push(
      "Hoffmann requested 13:00 checkout while Berger (4yo + dog) waits from night train."
    )
  }

  if (partyCase && job.scheduledDate === "2026-11-29") {
    tone = tone === "destructive" ? "destructive" : "warning"
    heading = "Post-stay inspection required (CAS-10)"
    items.push("Photo-check roof terrace & living room after overnight noise complaint.")
  }

  if (job.alreadyChecked && job.alreadyChecked.length > 0) {
    for (const raw of job.alreadyChecked) {
      const cleaned = cleanOperationalNote(raw)
      if (!items.includes(cleaned)) {
        items.push(cleaned)
      }
    }
    if (tone === "brand" && items.some((n) => n.toLowerCase().includes("out of order"))) {
      tone = "warning"
    }
  }

  if (items.length === 0) return null
  return { tone, heading, items }
}

interface UrgencyBadge {
  label: string
  variant: "brand" | "warning" | "destructive" | "success" | "secondary"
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
  if (isCleanerJobDone(job)) {
    return { label: "Ready", variant: "success" }
  }
  if (job.status === "blocked" || job.rawStatus === "blocked") {
    return { label: "Blocked", variant: "destructive" }
  }
  if (job.rawStatus === "done_claimed") {
    return { label: "Awaiting proof", variant: "warning" }
  }
  if (job.startedAt || job.rawStatus === "in_progress") {
    return { label: "In progress", variant: "warning" }
  }
  if (
    activeCases.some((c) => c.id === "CAS-11") &&
    job.scheduledDate &&
    job.scheduledDate <= "2026-11-30"
  ) {
    return { label: "Pest hold", variant: "destructive" }
  }
  if (activeCases.some((c) => c.id === "CAS-03")) {
    return { label: "Mould alert", variant: "destructive" }
  }
  if (activeCases.some((c) => c.id === "CAS-06") && job.scheduledDate === todayStr) {
    return { label: "Turnover clash", variant: "warning" }
  }
  if (activeCases.some((c) => c.id === "CAS-10") && job.scheduledDate === "2026-11-29") {
    return { label: "Inspect terrace", variant: "warning" }
  }
  if (arrivingRsv && job.scheduledDate && arrivingRsv.arrivalDate === job.scheduledDate) {
    return { label: `Check-in ${arrivingRsv.checkInTime}`, variant: "brand" }
  }
  if (job.status === "in_progress") {
    return { label: "In progress", variant: "warning" }
  }
  return { label: "Scheduled", variant: "secondary" }
}

export function VendorCleanerPage() {
  const {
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

  const todayStr = snapshotAt.slice(0, 10) || "2026-11-28"

  const [searchParams, setSearchParams] = useSearchParams()
  const activeTab: CleanerTab = parseCleanerTab(searchParams.get("tab"))

  const setActiveTab = React.useCallback(
    (tab: CleanerTab) => {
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

  const [cityFilter, setCityFilter] = React.useState<CityFilter>("all")
  const [selectedCleanerSub, setSelectedCleanerSub] = React.useState<string>("")
  const [acceptingJobId, setAcceptingJobId] = React.useState<number | null>(null)
  const [copiedCodeKey, setCopiedCodeKey] = React.useState<string | null>(null)
  const copyTimerRef = React.useRef<number | null>(null)

  const housekeepingVendorIds = React.useMemo(() => {
    const ids = new Set<number>()
    for (const job of jobs) {
      if (isCleaningDepartment(job.department) && job.vendorId != null) {
        ids.add(job.vendorId)
      }
    }
    return ids
  }, [jobs])

  const cleanerPersonas = React.useMemo(() => {
    const vendorOnly = personas.filter((p) => p.claims.role === "vendor")
    const CLEANER_RE = /clean|sauber|housekeep|turnover|maid|reinigung/i
    const score = (persona: DevPersona): number => {
      const text = `${persona.label} ${persona.claims.name ?? ""} ${persona.claims.sub}`
      let pts = 0
      if (
        persona.claims.vendor_id != null &&
        housekeepingVendorIds.has(persona.claims.vendor_id)
      ) {
        pts += 4
      }
      if (CLEANER_RE.test(text)) pts += 2
      if (persona.claims.worker_id != null) pts += 1
      return pts
    }
    return [...vendorOnly].sort((a, b) => score(b) - score(a))
  }, [personas, housekeepingVendorIds])

  const defaultCleanerPersona = cleanerPersonas[0]

  const activeCleanerPersona = React.useMemo(
    () =>
      (selectedCleanerSub
        ? cleanerPersonas.find((p) => p.claims.sub === selectedCleanerSub)
        : undefined) ?? defaultCleanerPersona,
    [selectedCleanerSub, cleanerPersonas, defaultCleanerPersona]
  )

  const selectedCleanerActor: DevActorClaims | undefined = activeCleanerPersona?.claims
  const actingCleanerLabel =
    activeCleanerPersona?.label ?? activeCleanerPersona?.claims.name ?? "CleanCrew Berlin"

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

  // Bottom drawer state
  const [roomDrawerJobId, setRoomDrawerJobId] = React.useState<number | null>(null)
  const [issueDrawerJobId, setIssueDrawerJobId] = React.useState<number | null>(null)
  const [ticketJobId, setTicketJobId] = React.useState<number | null>(null)
  const [selectedIssueChip, setSelectedIssueChip] = React.useState<string>("")
  const [issueNote, setIssueNote] = React.useState<string>("")

  React.useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current)
      }
    }
  }, [])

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
        if (cityFilter === "all") return true
        return unitById.get(j.unitResourceId)?.city === cityFilter
      })
      .sort((a, b) => {
        const da = a.scheduledDate ?? "9999-99-99"
        const db = b.scheduledDate ?? "9999-99-99"
        if (da !== db) return da.localeCompare(db)
        const ta = a.scheduledTime ?? "99:99"
        const tb = b.scheduledTime ?? "99:99"
        return ta.localeCompare(tb)
      })
  }, [jobs, selectedCleanerActor, cityFilter, unitById])

  const todayAllJobs = React.useMemo(
    () =>
      housekeepingJobs.filter(
        (j) =>
          j.scheduledDate === todayStr ||
          (j.ticketId != null &&
            (!j.scheduledDate || j.scheduledDate <= todayStr))
      ),
    [housekeepingJobs, todayStr]
  )

  const todayOpenJobs = React.useMemo(
    () => todayAllJobs.filter((j) => !isCleanerJobDone(j)),
    [todayAllJobs]
  )

  const todayFinishedJobs = React.useMemo(
    () => todayAllJobs.filter((j) => isCleanerJobDone(j)),
    [todayAllJobs]
  )

  const upcomingJobs = React.useMemo(
    () =>
      housekeepingJobs.filter(
        (j) =>
          !isCleanerJobDone(j) &&
          Boolean(j.scheduledDate) &&
          j.scheduledDate! > todayStr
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

  // Active room alerts across the active city filter (mobile Alerts tab + desktop rail)
  const roomAlerts = React.useMemo(() => {
    const list: { job: FieldJob; alert: RoomAlertInfo; unit?: ArbioUnit }[] = []
    const seenUnits = new Set<string>()
    for (const job of [...todayOpenJobs, ...upcomingJobs]) {
      if (seenUnits.has(job.unitResourceId)) continue
      const activeCases = getScopedCasesForJob(job)
      const alert = buildRoomAlerts(job, activeCases, todayStr)
      if (alert) {
        seenUnits.add(job.unitResourceId)
        list.push({ job, alert, unit: unitById.get(job.unitResourceId) })
      }
    }
    return list
  }, [todayOpenJobs, upcomingJobs, getScopedCasesForJob, todayStr, unitById])

  const priorityAlertJobs = React.useMemo(() => roomAlerts.slice(0, 4), [roomAlerts])

  const todayOpenCount = todayOpenJobs.length
  const readyTodayCount = todayFinishedJobs.length
  const totalTodayCount = todayAllJobs.length
  const allTodayReady = totalTodayCount > 0 && readyTodayCount === totalTodayCount
  const todayProgressPct =
    totalTodayCount > 0 ? Math.round((readyTodayCount / totalTodayCount) * 100) : 0

  const blockedOpenCount = React.useMemo(
    () => housekeepingJobs.filter((j) => j.status === "blocked" || j.rawStatus === "blocked").length,
    [housekeepingJobs]
  )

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

  const getJobProofCommentCount = React.useCallback(
    (job: FieldJob): number => {
      const linkedCase = getLinkedCaseForJob(job)
      const seenIds: string[] = []
      let count = 0
      if (linkedCase) {
        for (const item of linkedCase.timeline) {
          if (item.kind === "comment" || (item.attachments && item.attachments.length > 0)) {
            seenIds.push(item.id)
            count += 1
          }
        }
      }
      if (job.proofLogs) {
        for (const log of job.proofLogs) {
          if (!seenIds.some((id) => id.startsWith(log.id))) {
            seenIds.push(log.id)
            count += 1
          }
        }
      }
      return count
    },
    [getLinkedCaseForJob]
  )

  const handleCopyCode = React.useCallback((code: string, unitName: string, key: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(code).catch(() => {
        // Clipboard permission fallback
      })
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
      description: `${unitName} keypad PIN copied to clipboard.`,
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

  const handleQuickCompleteCleanerJob = React.useCallback(
    async (job: FieldJob): Promise<boolean> => {
      if (job.ticketId != null && job.proofType === "photo" && !hasCleanerPhotoProof(job)) {
        toast.add({
          title: `Photo proof required for Ticket #${job.ticketId}`,
          description: "Attach a completion photo in the proof drawer before marking ready.",
          type: "warning",
        })
        openTicketDrawer(job.jobId)
        return false
      }
      if (job.ticketId != null && job.proofType === "staff_note") {
        toast.add({
          title: `Observation note required for Ticket #${job.ticketId}`,
          description: "Enter what you observed on site in the proof drawer before marking ready.",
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
    () =>
      roomDrawerJobId !== null
        ? jobs.find((j) => j.jobId === roomDrawerJobId) ?? null
        : null,
    [jobs, roomDrawerJobId]
  )

  const activeIssueJob = React.useMemo(
    () =>
      issueDrawerJobId !== null
        ? jobs.find((j) => j.jobId === issueDrawerJobId) ?? null
        : null,
    [jobs, issueDrawerJobId]
  )

  const activeTicketJob = React.useMemo(
    () =>
      ticketJobId !== null
        ? jobs.find((j) => j.jobId === ticketJobId) ?? null
        : null,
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
      matches.find((l) => l.deviceKind === "lock" || l.batteryLevel !== null) ??
      matches[0]
    )
  }, [activeTicketUnit, lockById])

  const bottomTabs = React.useMemo<readonly VendorBottomTabItem<CleanerTab>[]>(
    () => [
      {
        id: "today",
        label: "Today",
        icon: ClipboardIcon,
        badge: todayOpenCount,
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
        badge: upcomingJobs.length,
        badgeTone: "neutral",
      },
      {
        id: "alerts",
        label: "Alerts",
        icon: TriangleAlertIcon,
        badge: roomAlerts.length,
        badgeTone: "warning",
      },
      {
        id: "done",
        label: "Done",
        icon: CircleCheckIcon,
        badge: doneJobs.length,
        badgeTone: "neutral",
      },
    ],
    [todayOpenCount, upcomingJobs.length, roomAlerts.length, doneJobs.length]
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

  const activeIssueUnit = activeIssueJob
    ? unitById.get(activeIssueJob.unitResourceId)
    : undefined

  const renderTodayCard = (job: FieldJob, index: number) => {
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
    const checklistPct = totalSteps > 0 ? Math.round((doneSteps / totalSteps) * 100) : 0
    const assignee = job.assignees[0] ?? getPartnerLabel(unit?.city)
    const copyKey = `card-${job.jobId}`
    const isCopied = copiedCodeKey === copyKey
    const proofCommentCount = getJobProofCommentCount(job)

    const arrivalLabel = arrivingRsv
      ? arrivingRsv.arrivalDate === job.scheduledDate
        ? `${arrivingRsv.checkInTime} · ${arrivingRsv.guest.composition.numberOfGuests}g`
        : `${formatShortDay(arrivingRsv.arrivalDate, todayStr)} · ${arrivingRsv.guest.composition.numberOfGuests}g`
      : "No arrival"

    return (
      <article
        key={job.jobId}
        className="min-w-0 space-y-3.5 rounded-xl bg-panel p-4 sm:p-5"
      >
        {/* Top Row: Time + Ticket + Urgency + Assignee */}
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-1.5">
            <span className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md bg-background px-2 font-mono text-xs font-semibold text-title tabular-nums ring-1 ring-border/60">
              <ClockIcon className="size-3 shrink-0 text-muted-foreground" />
              {job.scheduledTime ?? "11:00"}
            </span>
            {job.ticketId != null && (
              <Badge
                variant="brand"
                className="h-6 rounded-md px-2 font-mono text-[11px] font-semibold tabular-nums"
              >
                Ticket #{job.ticketId}
              </Badge>
            )}
            <Badge
              variant={urgencyBadge.variant}
              className="h-6 rounded-md px-2 text-xs font-semibold"
            >
              {urgencyBadge.label}
            </Badge>
          </div>
          <span className="min-w-0 truncate text-xs font-medium text-muted-foreground">
            {assignee}
          </span>
        </div>

        {/* Unit Anchor: 1-tap Ticket & Proof on Unit Title + 1-tap Room Info */}
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            onClick={() => openTicketDrawer(job.jobId)}
            className="group flex min-h-13 min-w-0 flex-1 items-center gap-3 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
          >
            <img
              src={photoUrl}
              alt={unitName}
              className="size-13 shrink-0 rounded-lg bg-chip object-cover"
            />
            <div className="min-w-0 flex-1">
              <h2 className="truncate text-base font-semibold text-title group-hover:underline">
                {unitName}
              </h2>
              {job.name.trim() && (
                <p className="mt-0.5 line-clamp-2 text-xs font-medium text-pretty text-foreground">
                  {job.name}
                </p>
              )}
              <p className="mt-0.5 truncate text-xs text-muted-foreground">
                {formatUnitMeta(unit)}
              </p>
            </div>
          </button>
          <Button
            type="button"
            variant="tactile-soft"
            size="sm"
            onClick={() => openRoomDrawer(job.jobId)}
            className="min-h-11 shrink-0 px-3 text-xs font-medium sm:min-h-9"
          >
            <InfoIcon className="size-3.5 shrink-0" />
            Room Info
          </Button>
        </div>

        {/* Structured 3-Cell Prep Strip */}
        <div className="grid grid-cols-3 divide-x divide-border/60 rounded-lg bg-background ring-1 ring-border/60">
          <div className="min-w-0 px-2.5 py-2">
            <div className="truncate text-[11px] text-muted-foreground">Next arrival</div>
            <div className="mt-0.5 truncate text-xs font-semibold text-title tabular-nums">
              {arrivalLabel}
            </div>
          </div>

          {access.code ? (
            <button
              type="button"
              onClick={() => handleCopyCode(access.code!, unitName, copyKey)}
              aria-label={`Copy door code ${access.code} for ${unitName}`}
              className="min-h-12 min-w-0 px-2.5 py-2 text-left outline-none active:bg-panel/80 focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
            >
              <div className="truncate text-[11px] text-muted-foreground">Door code</div>
              <div className="mt-0.5 inline-flex max-w-full items-center gap-1 font-mono text-xs font-semibold text-title tabular-nums">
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
              className="min-h-12 min-w-0 px-2.5 py-2 text-left outline-none active:bg-panel/80 focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
            >
              <div className="truncate text-[11px] text-muted-foreground">Door code</div>
              <div className="mt-0.5 inline-flex max-w-full items-center gap-1 text-xs font-semibold text-title">
                <span className="truncate">{access.label}</span>
                <ChevronRightIcon className="size-3 shrink-0 text-muted-foreground" />
              </div>
            </button>
          )}

          <div className="min-w-0 px-2.5 py-2">
            <div className="truncate text-[11px] text-muted-foreground">Checklist</div>
            <div
              className={cn(
                "mt-0.5 truncate font-mono text-xs font-semibold tabular-nums",
                allChecked ? "text-success" : "text-title"
              )}
            >
              {doneSteps}/{totalSteps} {allChecked ? "ready" : "done"}
            </div>
          </div>
        </div>

        {/* Room Alert / Do Not Repeat Callout */}
        {roomAlert && (
          <div
            role={roomAlert.tone === "destructive" ? "alert" : "status"}
            className={cn(
              "space-y-1 rounded-lg px-3 py-2.5",
              roomAlert.tone === "destructive"
                ? "bg-destructive-muted text-destructive"
                : roomAlert.tone === "warning"
                  ? "bg-warning-muted text-warning"
                  : "bg-brand-muted text-title"
            )}
          >
            <div className="flex items-center gap-1.5 text-xs font-semibold">
              {roomAlert.tone === "destructive" || roomAlert.tone === "warning" ? (
                <TriangleAlertIcon className="size-3.5 shrink-0" />
              ) : (
                <InfoIcon className="size-3.5 shrink-0" />
              )}
              <span className="min-w-0 truncate">{roomAlert.heading}</span>
            </div>
            <ul className="space-y-0.5 text-xs leading-snug text-pretty text-foreground">
              {roomAlert.items.map((note, idx) => (
                <li key={idx}>• {note}</li>
              ))}
            </ul>
          </div>
        )}

        {/* Blocker Banner (only if flagged) */}
        {job.blocker && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2.5 text-xs text-destructive"
          >
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
            <div className="min-w-0 flex-1 text-pretty">
              <span className="font-semibold">Blocker reported: </span>
              <span>{job.blocker}</span>
            </div>
          </div>
        )}

        {/* Updated Instructions / Task Notes Callout */}
        {job.notes?.trim() && (
          <div
            role="status"
            className="space-y-1 rounded-lg bg-brand-muted px-3 py-2.5 ring-1 ring-brand/25"
          >
            <div className="flex items-center gap-1.5 text-xs font-semibold text-title">
              <InfoIcon className="size-3.5 shrink-0 text-brand" />
              <span>Updated instructions</span>
            </div>
            <p className="whitespace-pre-wrap text-xs leading-snug text-pretty text-foreground">
              {job.notes.trim()}
            </p>
          </div>
        )}

        {/* Direct 1-Tap OR Swipe-Right Checklist */}
        {checklist.length > 0 && (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-muted-foreground">
                {index === 0 ? "Tap or swipe right to check off" : "Turnover checklist"}
              </span>
              <span className="font-mono text-[11px] text-faint tabular-nums">
                {checklistPct}%
              </span>
            </div>

            <div
              aria-hidden="true"
              className="h-1.5 w-full overflow-hidden rounded-md bg-chip"
            >
              <div
                style={{ width: `${checklistPct}%` }}
                className={cn(
                  "h-full rounded-md transition-[width] duration-200 ease-out",
                  allChecked ? "bg-success" : "bg-title dark:bg-brand"
                )}
              />
            </div>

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
          </div>
        )}

        {/* Fewest-Click Action Bar — Symmetrical mobile grid (Row 1: Accept / Mark Ready; Row 2: Proof & Notes | Report Issue) */}
        <div className="grid grid-cols-2 gap-2 pt-0.5 sm:flex sm:items-center">
          {job.ticketId != null &&
          (job.rawStatus === "offered" || job.rawStatus === "open") ? (
            <Button
              type="button"
              variant="brand"
              disabled={acceptingJobId === job.jobId}
              onClick={() => void handleAcceptCleanerJob(job)}
              className="col-span-2 min-h-11 text-sm font-semibold sm:min-h-9 sm:flex-1"
            >
              <CheckIcon className="size-4 shrink-0" />
              {acceptingJobId === job.jobId ? "Accepting…" : "Accept Job"}
            </Button>
          ) : (
            <Button
              type="button"
              variant={allChecked ? "brand" : "tactile-soft"}
              onClick={() => void handleQuickCompleteCleanerJob(job)}
              className="col-span-2 min-h-11 text-sm font-semibold sm:min-h-9 sm:flex-1"
            >
              <CheckIcon className="size-4 shrink-0" />
              Mark Ready
            </Button>
          )}
          <Button
            type="button"
            variant="tactile-soft"
            onClick={() => openTicketDrawer(job.jobId)}
            className="min-h-11 min-w-0 justify-center gap-1.5 px-3 text-sm font-medium sm:min-h-9 sm:shrink-0 sm:px-3.5"
          >
            <PenIcon className="size-3.5 shrink-0" />
            <span className="truncate">Proof &amp; Notes</span>
            {proofCommentCount > 0 && (
              <span className="inline-flex min-w-4.5 shrink-0 items-center justify-center rounded-md bg-brand px-1 font-mono text-[10px] font-semibold text-brand-foreground tabular-nums">
                {proofCommentCount}
              </span>
            )}
          </Button>
          <Button
            type="button"
            variant={job.blocker ? "destructive" : "tactile-soft"}
            onClick={() => openIssueDrawer(job.jobId)}
            className="min-h-11 min-w-0 justify-center gap-1.5 px-3 text-sm font-medium sm:min-h-9 sm:shrink-0 sm:px-3.5"
          >
            <TriangleAlertIcon className="size-3.5 shrink-0" />
            <span className="truncate">Report Issue</span>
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
    const assignee = job.assignees[0] ?? getPartnerLabel(unit?.city)
    const proofCommentCount = getJobProofCommentCount(job)

    return (
      <button
        key={job.jobId}
        type="button"
        onClick={() => openTicketDrawer(job.jobId)}
        className="flex min-h-15 w-full min-w-0 items-center gap-3 px-3.5 py-2.5 text-left transition-colors duration-150 ease-out outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
      >
        <img
          src={photoUrl}
          alt={unitName}
          className="size-10 shrink-0 rounded-lg bg-chip object-cover"
        />

        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-center gap-1.5">
            <span className="truncate text-sm font-semibold text-title">{unitName}</span>
            {job.ticketId != null && (
              <span className="shrink-0 font-mono text-[10px] font-semibold text-brand tabular-nums">
                #{job.ticketId}
              </span>
            )}
          </div>
          {job.name.trim() && (
            <div className="mt-0.5 truncate text-xs font-medium text-foreground">
              {job.name}
            </div>
          )}
          <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
            <span className="shrink-0 font-mono text-[11px] text-title tabular-nums">
              {showDate ? `${formatShortDay(job.scheduledDate, todayStr)} · ` : ""}
              {job.scheduledTime ?? "11:00"}
            </span>
            <span aria-hidden="true">·</span>
            <span className="truncate">
              {unit?.city ?? ""} · {assignee}
            </span>
          </div>
          {job.notes?.trim() && (
            <p className="mt-0.5 truncate text-xs text-muted-foreground">
              {job.notes.trim()}
            </p>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {proofCommentCount > 0 && (
            <span className="inline-flex h-5 items-center gap-1 rounded-md bg-brand-muted px-1.5 font-mono text-[10px] font-semibold text-title tabular-nums">
              <PenIcon className="size-2.5 shrink-0" />
              {proofCommentCount}
            </span>
          )}
          {badge.label !== "Scheduled" && (
            <Badge
              variant={badge.variant}
              className="h-5 rounded-md px-1.5 text-[11px] font-semibold"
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
      <VendorHeader activeRole="cleaner" />

      {/* Compact Shift Filter Bar — aligned to 16px/24px page grid */}
      <div className="shrink-0 border-b border-border/60 bg-background px-4 py-2 sm:px-6">
        <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-2">
          {/* Desktop Quick View Pills: Today | Upcoming | Done (hidden on < lg where native bottom tabs take over) */}
          <div
            role="tablist"
            aria-label="Filter cleaning schedule by shift window"
            className="hidden min-w-0 items-center gap-0.5 rounded-lg bg-panel p-1 lg:inline-flex"
          >
            {(
              [
                { value: "today", label: "Today", count: todayOpenCount },
                { value: "calendar", label: "Calendar", count: null },
                { value: "upcoming", label: "Upcoming", count: upcomingJobs.length },
                { value: "done", label: "Done", count: doneJobs.length },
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
                    "inline-flex min-h-8 shrink-0 items-center justify-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1 text-xs font-medium whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
                    active
                      ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                      : "text-muted-foreground hover:text-title"
                  )}
                >
                  <span>{tab.label}</span>
                  {tab.count !== null && (
                    <span
                      className={cn(
                        "inline-flex min-w-4.5 items-center justify-center rounded-md px-1 font-mono text-[10px] font-semibold tabular-nums",
                        active && tab.value === "today" && tab.count > 0
                          ? "bg-brand text-brand-foreground"
                          : active
                            ? "bg-panel text-title dark:bg-background"
                            : "bg-chip text-muted-foreground"
                      )}
                    >
                      {tab.count}
                    </span>
                  )}
                </button>
              )
            })}
          </div>

          {/* City Segmented Filter + Ready Today Pill + Acting Cleaner Selector */}
          <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2 lg:flex-initial lg:justify-end">
            <div
              role="tablist"
              aria-label="Filter by city"
              className="inline-flex min-w-0 items-center gap-0.5 rounded-lg bg-panel p-1"
            >
              {CITY_OPTIONS.map((opt) => {
                const active = cityFilter === opt.value
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setCityFilter(opt.value)}
                    className={cn(
                      "min-h-7 shrink-0 rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-0.5 text-xs font-medium whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
                      active
                        ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                        : "text-muted-foreground hover:text-title"
                    )}
                  >
                    {opt.label}
                  </button>
                )
              })}
            </div>

            <div
              className={cn(
                "inline-flex min-h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold tabular-nums",
                allTodayReady
                  ? "bg-success-muted text-success"
                  : "bg-brand-muted text-title"
              )}
            >
              <span
                aria-hidden="true"
                className={cn(
                  "size-1.5 shrink-0 rounded-full",
                  allTodayReady ? "bg-success" : "bg-title dark:bg-brand"
                )}
              />
              <span>
                {readyTodayCount}/{totalTodayCount} ready today
              </span>
            </div>

            {cleanerPersonas.length > 0 && (
              <div className="flex w-full min-w-0 items-center gap-2 sm:w-auto sm:max-w-72">
                <label
                  htmlFor="acting-cleaner-select"
                  className="shrink-0 font-mono text-[10px] font-semibold tracking-wide text-faint uppercase"
                >
                  Acting cleaner
                </label>
                <NativeSelect
                  id="acting-cleaner-select"
                  size="sm"
                  aria-label="Acting cleaner or worker"
                  value={activeCleanerPersona?.claims.sub ?? ""}
                  onChange={(e) => setSelectedCleanerSub(e.target.value)}
                  className="w-full min-w-0 flex-1 sm:w-52 sm:flex-none"
                >
                  {cleanerPersonas.map((persona) => (
                    <NativeSelectOption
                      key={persona.claims.sub}
                      value={persona.claims.sub}
                    >
                      {persona.label}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Main Content Area */}
      {activeTab === "calendar" ? (
        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <VendorCalendarView
            role="cleaner"
            cityFilter={cityFilter}
            vendorActor={selectedCleanerActor}
            onOpenTicket={(target) => {
              if (target.kind === "job") {
                openTicketDrawer(target.jobId)
              } else {
                const targetCase = cases.find((c) => c.id === target.caseId)
                const matchedJob = housekeepingJobs.find(
                  (j) => targetCase?.unitResourceIds.includes(j.unitResourceId)
                )
                if (matchedJob) openTicketDrawer(matchedJob.jobId)
              }
            }}
          />
        </main>
      ) : (
      <main className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain px-4 pt-3.5 pb-6 sm:px-6 sm:py-5 lg:pb-[max(1.75rem,env(safe-area-inset-bottom))]">
        <div className="mx-auto w-full max-w-6xl">
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 lg:items-start">
            {/* LEFT / MAIN CANVAS */}
            <div className="min-w-0 space-y-5 lg:col-span-7 xl:col-span-8">
              {activeTab === "today" && (
                <>
                  {/* Cleaner Sick / Unavailability Reporting */}
                  <VendorTimeOffCard
                    key={activeCleanerPersona?.claims.sub ?? "default"}
                    workerLabel={actingCleanerLabel}
                    defaultDate={todayStr}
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

                  {/* PRIORITY 1: TODAY'S TURNOVERS */}
                  <section aria-label="Today's turnovers" className="min-w-0 space-y-3">
                    <div className="flex min-w-0 items-center justify-between gap-2">
                      <div className="flex min-w-0 items-baseline gap-2">
                        <h1 className="truncate text-base font-semibold text-title sm:text-lg">
                          Today&apos;s turnovers
                        </h1>
                        <span className="shrink-0 font-mono text-xs text-faint">
                          {formatShortCalendarDate(todayStr)}
                        </span>
                      </div>
                      <span className="shrink-0 text-xs font-medium text-muted-foreground tabular-nums">
                        {todayOpenJobs.length > 0
                          ? `${todayOpenJobs.length} same-day`
                          : "All ready"}
                      </span>
                    </div>

                    {todayOpenJobs.length > 0 ? (
                      <div className="space-y-3.5">
                        {todayOpenJobs.map((job, idx) => renderTodayCard(job, idx))}
                      </div>
                    ) : (
                      <div className="flex flex-col items-center gap-2.5 rounded-xl bg-panel px-5 py-8 text-center">
                        <span className="inline-flex size-10 items-center justify-center rounded-lg bg-success-muted text-success">
                          <CircleCheckIcon className="size-5" />
                        </span>
                        <div className="space-y-0.5">
                          <h2 className="text-base font-semibold text-title">
                            Today&apos;s turnovers are ready
                          </h2>
                          <p className="text-sm text-pretty text-muted-foreground">
                            Every same-day apartment in this filter is synced to Operations.
                          </p>
                        </div>
                        <Button
                          type="button"
                          variant="tactile-soft"
                          onClick={() => setActiveTab("upcoming")}
                          className="mt-1 min-h-11 px-4 text-sm sm:min-h-9"
                        >
                          View upcoming schedule ({upcomingJobs.length})
                        </Button>
                      </div>
                    )}
                  </section>

                  {/* Completed Today Quiet Confirmation List */}
                  {todayFinishedJobs.length > 0 && (
                    <section aria-label="Completed today" className="min-w-0 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <h2 className="text-sm font-semibold text-title">
                          Completed today
                        </h2>
                        <span className="text-xs font-medium text-success tabular-nums">
                          {todayFinishedJobs.length} synced to Ops
                        </span>
                      </div>
                      <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                        {todayFinishedJobs.map((job) => {
                          const unit = unitById.get(job.unitResourceId)
                          const unitName =
                            unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")
                          const proofCommentCount = getJobProofCommentCount(job)
                          return (
                            <button
                              key={job.jobId}
                              type="button"
                              onClick={() => openTicketDrawer(job.jobId)}
                              className="flex min-h-13 w-full min-w-0 items-center gap-3 px-3.5 py-2.5 text-left transition-colors duration-150 ease-out hover:bg-chip"
                            >
                              <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-md bg-success-muted text-success">
                                <CircleCheckIcon className="size-4" />
                              </span>
                              <div className="min-w-0 flex-1">
                                <div className="truncate text-sm font-medium text-title">
                                  {unitName}
                                </div>
                                <div className="truncate text-xs text-muted-foreground">
                                  {unit?.city} · {job.assignees[0] ?? getPartnerLabel(unit?.city)}
                                </div>
                              </div>
                              <div className="flex shrink-0 items-center gap-1.5">
                                {proofCommentCount > 0 && (
                                  <span className="inline-flex h-5 items-center gap-1 rounded-md bg-brand-muted px-1.5 font-mono text-[10px] font-semibold text-title tabular-nums">
                                    <PenIcon className="size-2.5 shrink-0" />
                                    {proofCommentCount}
                                  </span>
                                )}
                                <span className="font-mono text-xs text-success tabular-nums">
                                  {job.finishedAt ? job.finishedAt.slice(11, 16) : "Ready"}
                                </span>
                              </div>
                            </button>
                          )
                        })}
                      </div>
                    </section>
                  )}

                  {/* Mobile-only Compact "Next up tomorrow" Preview */}
                  {tomorrowJobs.length > 0 && (
                    <section
                      aria-label="Next up tomorrow"
                      className="min-w-0 space-y-2 lg:hidden"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <h2 className="text-sm font-semibold text-title">
                          Next up tomorrow
                        </h2>
                        <button
                          type="button"
                          onClick={() => setActiveTab("upcoming")}
                          className="text-xs font-medium text-muted-foreground hover:text-title"
                        >
                          All {upcomingJobs.length} upcoming →
                        </button>
                      </div>
                      <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                        {tomorrowJobs.map((job) => renderCompactJobRow(job, false))}
                      </div>
                    </section>
                  )}
                </>
              )}

              {/* PRIORITY 2: UPCOMING SCHEDULE (GROUPED BY DATE) */}
              {activeTab === "upcoming" && (
                <section aria-label="Upcoming cleanings" className="min-w-0 space-y-4">
                  <div className="flex min-w-0 items-center justify-between gap-2">
                    <h1 className="truncate text-base font-semibold text-title sm:text-lg">
                      Upcoming schedule
                    </h1>
                    <span className="shrink-0 text-xs font-medium text-muted-foreground tabular-nums">
                      {upcomingJobs.length} scheduled
                    </span>
                  </div>

                  {groupedUpcoming.length === 0 ? (
                    <div className="flex flex-col items-center gap-2 rounded-xl bg-panel px-5 py-10 text-center">
                      <CalendarIcon className="size-5 text-faint" />
                      <div className="text-sm font-semibold text-title">
                        No upcoming turnovers
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Switch city filter to inspect other scheduled cleanings.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-4">
                      {groupedUpcoming.map((group) => (
                        <div key={group.date} className="min-w-0 space-y-1.5">
                          <div className="flex items-center justify-between gap-2 px-0.5">
                            <h2 className="text-xs font-semibold text-muted-foreground">
                              {group.label}
                            </h2>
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

              {/* PRIORITY 3: ROOM ALERTS WATCHLIST (MOBILE BOTTOM TAB + DIRECT LINK) */}
              {activeTab === "alerts" && (
                <section aria-label="Room alerts watchlist" className="min-w-0 space-y-3">
                  <div className="flex min-w-0 items-center justify-between gap-2">
                    <h1 className="truncate text-base font-semibold text-title sm:text-lg">
                      Room alerts
                    </h1>
                    <span className="shrink-0 text-xs font-medium text-muted-foreground tabular-nums">
                      {roomAlerts.length} active
                    </span>
                  </div>

                  {roomAlerts.length === 0 ? (
                    <div className="flex flex-col items-center gap-2.5 rounded-xl bg-panel px-5 py-10 text-center">
                      <span className="inline-flex size-10 items-center justify-center rounded-lg bg-success-muted text-success">
                        <CircleCheckIcon className="size-5" />
                      </span>
                      <div className="space-y-0.5">
                        <h2 className="text-base font-semibold text-title">
                          No active room alerts
                        </h2>
                        <p className="text-sm text-pretty text-muted-foreground">
                          All scheduled apartments in this filter are clear for standard turnover.
                        </p>
                      </div>
                      <Button
                        type="button"
                        variant="tactile-soft"
                        onClick={() => setActiveTab("today")}
                        className="mt-1 min-h-11 px-4 text-sm sm:min-h-9"
                      >
                        Back to today&apos;s turnovers
                      </Button>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {roomAlerts.map(({ job, alert, unit }) => {
                        const unitName =
                          unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")
                        const photoUrl = getUnitPhotos(unit?.resourceId)[0]
                        const proofCommentCount = getJobProofCommentCount(job)
                        return (
                          <article
                            key={job.jobId}
                            className="min-w-0 space-y-3 rounded-xl bg-panel p-4"
                          >
                            <button
                              type="button"
                              onClick={() => openTicketDrawer(job.jobId)}
                              className="group block w-full min-w-0 space-y-2.5 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
                            >
                              <div className="flex min-w-0 items-center gap-3">
                                <img
                                  src={photoUrl}
                                  alt={unitName}
                                  className="size-11 shrink-0 rounded-lg bg-chip object-cover"
                                />
                                <div className="min-w-0 flex-1">
                                  <div className="flex min-w-0 items-center justify-between gap-2">
                                    <h2 className="truncate text-sm font-semibold text-title group-hover:underline">
                                      {unitName}
                                    </h2>
                                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground tabular-nums">
                                      {formatShortDay(job.scheduledDate, todayStr)} ·{" "}
                                      {job.scheduledTime ?? "11:00"}
                                    </span>
                                  </div>
                                  <p className="mt-0.5 truncate text-xs text-muted-foreground">
                                    {formatUnitMeta(unit)}
                                  </p>
                                </div>
                              </div>

                              <div
                                className={cn(
                                  "space-y-1 rounded-lg px-3 py-2.5",
                                  alert.tone === "destructive"
                                    ? "bg-destructive-muted text-destructive"
                                    : alert.tone === "warning"
                                      ? "bg-warning-muted text-warning"
                                      : "bg-brand-muted text-title"
                                )}
                              >
                                <div className="flex items-center gap-1.5 text-xs font-semibold">
                                  {alert.tone === "destructive" ||
                                  alert.tone === "warning" ? (
                                    <TriangleAlertIcon className="size-3.5 shrink-0" />
                                  ) : (
                                    <InfoIcon className="size-3.5 shrink-0" />
                                  )}
                                  <span className="min-w-0 truncate">{alert.heading}</span>
                                </div>
                                <ul className="space-y-0.5 text-xs leading-snug text-pretty text-foreground">
                                  {alert.items.map((item, idx) => (
                                    <li key={idx}>• {item}</li>
                                  ))}
                                </ul>
                              </div>
                            </button>

                            <div className="grid grid-cols-2 gap-2">
                              <Button
                                type="button"
                                variant="tactile-soft"
                                onClick={() => openTicketDrawer(job.jobId)}
                                className="min-h-11 min-w-0 justify-center gap-1.5 px-3 text-sm font-medium sm:min-h-9"
                              >
                                <PenIcon className="size-3.5 shrink-0" />
                                <span className="truncate">Proof &amp; Notes</span>
                                {proofCommentCount > 0 && (
                                  <span className="inline-flex min-w-4.5 shrink-0 items-center justify-center rounded-md bg-brand px-1 font-mono text-[10px] font-semibold text-brand-foreground tabular-nums">
                                    {proofCommentCount}
                                  </span>
                                )}
                              </Button>
                              <Button
                                type="button"
                                variant="tactile-soft"
                                onClick={() => openRoomDrawer(job.jobId)}
                                className="min-h-11 min-w-0 justify-center gap-1.5 px-3 text-sm font-medium sm:min-h-9"
                              >
                                <InfoIcon className="size-3.5 shrink-0" />
                                <span className="truncate">Room Info</span>
                              </Button>
                            </div>
                          </article>
                        )
                      })}
                    </div>
                  )}
                </section>
              )}

              {/* PRIORITY 4: COMPLETED */}
              {activeTab === "done" && (
                <section aria-label="Completed cleanings" className="min-w-0 space-y-3">
                  <div className="flex min-w-0 items-center justify-between gap-2">
                    <h1 className="truncate text-base font-semibold text-title sm:text-lg">
                      Completed turnovers
                    </h1>
                    <span className="shrink-0 text-xs font-medium text-success tabular-nums">
                      {doneJobs.length} ready for guest
                    </span>
                  </div>

                  {doneJobs.length === 0 ? (
                    <div className="flex flex-col items-center gap-2.5 rounded-xl bg-panel px-5 py-10 text-center">
                      <span className="inline-flex size-10 items-center justify-center rounded-lg bg-background text-muted-foreground ring-1 ring-border/60">
                        <ClipboardIcon className="size-5" />
                      </span>
                      <div className="space-y-0.5">
                        <h2 className="text-base font-semibold text-title">
                          No apartments marked ready yet
                        </h2>
                        <p className="text-sm text-pretty text-muted-foreground">
                          Tap Mark Ready on any turnover to sync instantly with Operations.
                        </p>
                      </div>
                      <Button
                        type="button"
                        variant="tactile-soft"
                        onClick={() => setActiveTab("today")}
                        className="mt-1 min-h-11 px-4 text-sm sm:min-h-9"
                      >
                        Back to today&apos;s turnovers
                      </Button>
                    </div>
                  ) : (
                    <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                      {doneJobs.map((job) => {
                        const unit = unitById.get(job.unitResourceId)
                        const unitName =
                          unit?.name ?? job.name.replace(/^Departure clean\s+/i, "")
                        const photoUrl = getUnitPhotos(unit?.resourceId)[0]
                        const proofCommentCount = getJobProofCommentCount(job)
                        return (
                          <button
                            key={job.jobId}
                            type="button"
                            onClick={() => openTicketDrawer(job.jobId)}
                            className="flex min-h-15 w-full min-w-0 items-center gap-3 px-3.5 py-3 text-left transition-colors duration-150 ease-out hover:bg-chip"
                          >
                            <img
                              src={photoUrl}
                              alt={unitName}
                              className="size-10 shrink-0 rounded-lg bg-chip object-cover"
                            />
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-1.5">
                                <CircleCheckIcon className="size-3.5 shrink-0 text-success" />
                                <span className="truncate text-sm font-semibold text-title">
                                  {unitName}
                                </span>
                              </div>
                              <div className="mt-0.5 truncate text-xs text-muted-foreground">
                                {unit?.city} · {job.assignees[0] ?? getPartnerLabel(unit?.city)} ·
                                Synced to Operations
                              </div>
                            </div>
                            <div className="flex shrink-0 items-center gap-1.5">
                              {proofCommentCount > 0 && (
                                <span className="inline-flex h-5 items-center gap-1 rounded-md bg-brand-muted px-1.5 font-mono text-[10px] font-semibold text-title tabular-nums">
                                  <PenIcon className="size-2.5 shrink-0" />
                                  {proofCommentCount}
                                </span>
                              )}
                              <span className="font-mono text-xs text-success tabular-nums">
                                {job.finishedAt ? job.finishedAt.slice(11, 16) : "Ready"}
                              </span>
                            </div>
                          </button>
                        )
                      })}
                    </div>
                  )}
                </section>
              )}
            </div>

            {/* DESKTOP RIGHT RAIL: Shift Progress + Next Up Tomorrow + Room Alerts */}
            <aside
              aria-label="Shift progress and upcoming preview"
              className="hidden min-w-0 flex-col gap-4 lg:sticky lg:top-0 lg:col-span-5 lg:flex xl:col-span-4"
            >
              {/* Shift Progress Panel */}
              <div className="min-w-0 space-y-3 rounded-xl bg-panel p-4">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold text-title">Shift progress</h2>
                  <Badge
                    variant={allTodayReady ? "success" : "brand"}
                    className="h-5 rounded-md px-2 text-[11px] font-semibold"
                  >
                    {allTodayReady ? "Shift complete" : "Live sync"}
                  </Badge>
                </div>

                <div className="space-y-1.5">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-2xl font-semibold tracking-tight text-title tabular-nums">
                      {readyTodayCount}/{totalTodayCount}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      same-day turnovers ready
                    </span>
                  </div>
                  <div
                    aria-hidden="true"
                    className="h-1.5 w-full overflow-hidden rounded-md bg-chip"
                  >
                    <div
                      style={{ width: `${todayProgressPct}%` }}
                      className={cn(
                        "h-full rounded-md transition-[width] duration-200 ease-out",
                        allTodayReady ? "bg-success" : "bg-title dark:bg-brand"
                      )}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 divide-x divide-border/60 rounded-lg bg-background ring-1 ring-border/60">
                  <div className="min-w-0 px-2.5 py-2">
                    <div className="truncate text-[11px] text-muted-foreground">Today</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-title tabular-nums">
                      {todayOpenJobs.length}
                    </div>
                  </div>
                  <div className="min-w-0 px-2.5 py-2">
                    <div className="truncate text-[11px] text-muted-foreground">Upcoming</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-title tabular-nums">
                      {upcomingJobs.length}
                    </div>
                  </div>
                  <div className="min-w-0 px-2.5 py-2">
                    <div className="truncate text-[11px] text-muted-foreground">Blocked</div>
                    <div
                      className={cn(
                        "mt-0.5 font-mono text-sm font-semibold tabular-nums",
                        blockedOpenCount > 0 ? "text-destructive" : "text-title"
                      )}
                    >
                      {blockedOpenCount}
                    </div>
                  </div>
                </div>
              </div>

              {/* Next Up Tomorrow Panel */}
              {tomorrowJobs.length > 0 && (
                <div className="min-w-0 overflow-hidden rounded-xl bg-panel">
                  <div className="flex items-center justify-between gap-2 border-b border-border/60 px-4 py-3">
                    <div className="min-w-0">
                      <h2 className="truncate text-sm font-semibold text-title">
                        Next up tomorrow
                      </h2>
                      <p className="text-xs text-muted-foreground">
                        {formatDayHeading(tomorrowJobs[0]?.scheduledDate ?? null, todayStr)}
                      </p>
                    </div>
                    <Button
                      type="button"
                      variant="tactile-soft"
                      size="xs"
                      onClick={() => setActiveTab("upcoming")}
                    >
                      All {upcomingJobs.length}
                    </Button>
                  </div>
                  <div className="divide-y divide-border/60">
                    {tomorrowJobs.map((job) => renderCompactJobRow(job, false))}
                  </div>
                </div>
              )}

              {/* Active Room Holds & Watchlist */}
              {priorityAlertJobs.length > 0 && (
                <div className="min-w-0 space-y-2.5 rounded-xl bg-panel p-4">
                  <h2 className="text-sm font-semibold text-title">Room alerts</h2>
                  <div className="space-y-2">
                    {priorityAlertJobs.map(({ job, alert, unit }) => {
                      const proofCommentCount = getJobProofCommentCount(job)
                      return (
                        <button
                          key={job.jobId}
                          type="button"
                          onClick={() => openTicketDrawer(job.jobId)}
                          className={cn(
                            "flex w-full min-w-0 flex-col gap-1 rounded-lg px-3 py-2.5 text-left transition-colors duration-150 ease-out outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                            alert.tone === "destructive"
                              ? "bg-destructive-muted"
                              : alert.tone === "warning"
                                ? "bg-warning-muted"
                                : "bg-brand-muted"
                          )}
                        >
                          <div className="flex w-full min-w-0 items-center justify-between gap-2">
                            <span
                              className={cn(
                                "truncate text-xs font-semibold",
                                alert.tone === "destructive"
                                  ? "text-destructive"
                                  : alert.tone === "warning"
                                    ? "text-warning"
                                    : "text-title"
                              )}
                            >
                              {unit?.name ?? job.name}
                            </span>
                            <div className="flex shrink-0 items-center gap-1.5">
                              {proofCommentCount > 0 && (
                                <span className="inline-flex items-center gap-0.5 rounded-md bg-background/80 px-1 py-0.5 font-mono text-[10px] font-semibold text-title tabular-nums">
                                  <PenIcon className="size-2.5 shrink-0" />
                                  {proofCommentCount}
                                </span>
                              )}
                              <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                                {formatShortDay(job.scheduledDate, todayStr)}
                              </span>
                            </div>
                          </div>
                          <p className="line-clamp-2 text-xs leading-snug text-pretty text-foreground">
                            {alert.items[0]}
                          </p>
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}
            </aside>
          </div>
        </div>
      </main>
      )}

      {/* ROOM INFO & JOB EXECUTION BOTTOM DRAWER */}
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
            ? `${activeRoomJob.ticketId != null ? `Ticket #${activeRoomJob.ticketId}` : `#${activeRoomJob.jobId}`} · ${formatShortDay(activeRoomJob.scheduledDate, todayStr)} ${activeRoomJob.scheduledTime ?? "11:00"} · ${activeRoomJob.assignees[0] ?? getPartnerLabel(activeRoomUnit?.city)}`
            : undefined
        }
        footer={
          activeRoomJob && !isCleanerJobDone(activeRoomJob) ? (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant={
                  activeRoomJob.checklist?.every((c) => c.done)
                    ? "brand"
                    : "tactile-soft"
                }
                onClick={() => {
                  const target = activeRoomJob
                  setRoomDrawerJobId(null)
                  void handleQuickCompleteCleanerJob(target)
                }}
                className="min-h-11 flex-1 text-sm font-semibold sm:min-h-9"
              >
                <CheckIcon className="size-4 shrink-0" />
                Mark Ready
              </Button>
              <Button
                type="button"
                variant={activeRoomJob.blocker ? "destructive" : "tactile-soft"}
                onClick={() => openIssueDrawer(activeRoomJob.jobId)}
                className="min-h-11 shrink-0 px-3.5 text-sm font-medium sm:min-h-9"
              >
                <TriangleAlertIcon className="size-3.5 shrink-0" />
                Report Issue
              </Button>
            </div>
          ) : activeRoomJob ? (
            <div className="flex items-center justify-between gap-2 text-xs text-success">
              <span className="inline-flex items-center gap-1.5 font-semibold">
                <CircleCheckIcon className="size-4 shrink-0" />
                Marked ready &amp; synced to Operations
              </span>
              <span className="font-mono text-faint tabular-nums">
                {activeRoomJob.finishedAt?.slice(11, 16) ?? "Done"}
              </span>
            </div>
          ) : undefined
        }
      >
        {activeRoomJob && (
          <div className="space-y-4">
            {/* Task Title & Updated Instructions (distinct from static apartment prep notes) */}
            {(activeRoomJob.name.trim() || activeRoomJob.notes?.trim()) && (
              <div className="space-y-2 rounded-xl bg-brand-muted p-3.5 ring-1 ring-brand/25">
                {activeRoomJob.name.trim() && (
                  <div className="space-y-0.5">
                    <div className="font-mono text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                      Task
                    </div>
                    <div className="text-sm font-semibold text-pretty text-title">
                      {activeRoomJob.name}
                    </div>
                  </div>
                )}
                {activeRoomJob.notes?.trim() && (
                  <div
                    className={cn(
                      "space-y-0.5",
                      activeRoomJob.name.trim() && "border-t border-brand/15 pt-2"
                    )}
                  >
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-title">
                      <InfoIcon className="size-3.5 shrink-0 text-brand" />
                      <span>Updated instructions</span>
                    </div>
                    <p className="whitespace-pre-wrap text-xs leading-snug text-pretty text-foreground">
                      {activeRoomJob.notes.trim()}
                    </p>
                  </div>
                )}
              </div>
            )}

            {/* Unit Photo & Location */}
            {activeRoomUnit && (
              <div className="flex min-w-0 items-center gap-3 rounded-xl bg-panel p-3">
                <img
                  src={getUnitPhotos(activeRoomUnit.resourceId)[0]}
                  alt={activeRoomUnit.name}
                  className="size-16 shrink-0 rounded-lg bg-chip object-cover"
                />
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-title">
                    <HouseIcon className="size-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate">{formatUnitAddress(activeRoomUnit)}</span>
                  </div>
                  <p className="text-xs leading-snug text-pretty text-foreground">
                    {activeRoomUnit.locationInBuilding}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {activeRoomUnit.bedrooms === 0
                      ? "Studio"
                      : `${activeRoomUnit.bedrooms} bedroom${activeRoomUnit.bedrooms === 1 ? "" : "s"}`}{" "}
                    · Max {activeRoomUnit.maxOccupancy} guests · {activeRoomUnit.area} m²
                  </p>
                </div>
              </div>
            )}

            {/* Active Room Alert */}
            {activeRoomAlert && (
              <div
                role={activeRoomAlert.tone === "destructive" ? "alert" : "status"}
                className={cn(
                  "space-y-1 rounded-lg px-3 py-2.5",
                  activeRoomAlert.tone === "destructive"
                    ? "bg-destructive-muted text-destructive"
                    : activeRoomAlert.tone === "warning"
                      ? "bg-warning-muted text-warning"
                      : "bg-brand-muted text-title"
                )}
              >
                <div className="flex items-center gap-1.5 text-xs font-semibold">
                  <TriangleAlertIcon className="size-3.5 shrink-0" />
                  <span>{activeRoomAlert.heading}</span>
                </div>
                <ul className="space-y-0.5 text-xs leading-snug text-pretty text-foreground">
                  {activeRoomAlert.items.map((item, idx) => (
                    <li key={idx}>• {item}</li>
                  ))}
                </ul>
              </div>
            )}

            {/* Blocker Banner */}
            {activeRoomJob.blocker && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2.5 text-xs text-destructive"
              >
                <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                <div className="min-w-0 flex-1 text-pretty">
                  <span className="font-semibold">Active blocker: </span>
                  <span>{activeRoomJob.blocker}</span>
                </div>
              </div>
            )}

            {/* Door Code & Smart Lock Controls */}
            <div className="space-y-2">
              <h3 className="text-xs font-semibold text-muted-foreground">
                Access &amp; Smart Locks
              </h3>

              {activeRoomAccess?.code && (
                <div className="flex items-center justify-between gap-3 rounded-lg bg-panel px-3.5 py-2.5">
                  <div className="min-w-0">
                    <div className="text-[11px] text-muted-foreground">
                      Keypad door code
                    </div>
                    <div className="font-mono text-base font-semibold text-title tabular-nums">
                      {activeRoomAccess.code}
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="tactile-soft"
                    size="sm"
                    onClick={() =>
                      handleCopyCode(
                        activeRoomAccess.code!,
                        activeRoomUnit?.name ?? activeRoomJob.name,
                        `drawer-${activeRoomJob.jobId}`
                      )
                    }
                    className="min-h-10 shrink-0 px-3 sm:min-h-8"
                  >
                    {copiedCodeKey === `drawer-${activeRoomJob.jobId}` ? (
                      <>
                        <CheckIcon className="size-3.5 text-success" />
                        Copied
                      </>
                    ) : (
                      <>
                        <CopyIcon className="size-3.5" />
                        Copy PIN
                      </>
                    )}
                  </Button>
                </div>
              )}

              {activeRoomLocks.length > 0 && (
                <div className="space-y-1.5">
                  {activeRoomLocks.map((lock) => {
                    const lowBattery =
                      lock.batteryLevel !== null && lock.batteryLevel <= 15
                    return (
                      <div
                        key={lock.resourceId}
                        className="flex items-center justify-between gap-2 rounded-lg bg-panel px-3.5 py-2.5"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <NumpadIcon className="size-3.5 shrink-0 text-muted-foreground" />
                            <span className="truncate text-sm font-medium text-title">
                              {lock.name}
                            </span>
                          </div>
                          <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                            <span className="capitalize">{lock.status}</span>
                            {lock.batteryLevel !== null && (
                              <span
                                className={cn(
                                  "font-mono tabular-nums",
                                  lowBattery ? "font-semibold text-destructive" : ""
                                )}
                              >
                                · {lock.batteryLevel}% battery
                              </span>
                            )}
                          </div>
                        </div>
                        <Button
                          type="button"
                          variant="tactile-soft"
                          size="sm"
                          onClick={() => triggerRemoteUnlock(lock.resourceId)}
                          className="min-h-10 shrink-0 px-3 sm:min-h-8"
                        >
                          Test Unlock
                        </Button>
                      </div>
                    )
                  })}
                </div>
              )}

              {activeRoomUnit && activeRoomUnit.checkInSteps.length > 0 && (
                <div className="space-y-1.5 rounded-lg bg-panel p-3">
                  <div className="text-xs font-semibold text-title">Entrance steps</div>
                  <ol className="space-y-1.5 text-xs text-foreground">
                    {activeRoomUnit.checkInSteps.map((step, idx) => (
                      <li key={idx} className="flex items-start gap-2">
                        <span className="inline-flex size-4.5 shrink-0 items-center justify-center rounded-md bg-background font-mono text-[10px] font-semibold text-title ring-1 ring-border/60">
                          {idx + 1}
                        </span>
                        <div className="min-w-0 flex-1 text-pretty">
                          <span className="font-medium text-title">{step.title}</span>
                          {step.instructions ? (
                            <span className="text-muted-foreground">
                              {" "}
                              — {step.instructions}
                            </span>
                          ) : null}
                        </div>
                      </li>
                    ))}
                  </ol>
                </div>
              )}

              {activeRoomUnit?.operationalNotes && (
                <div className="rounded-lg bg-panel p-3 text-xs leading-snug text-pretty text-foreground">
                  <div className="mb-1 font-semibold text-title">Apartment prep notes</div>
                  {cleanOperationalNote(activeRoomUnit.operationalNotes)}
                </div>
              )}
            </div>

            {/* Guest Handover Details */}
            {(activeRoomArriving || activeRoomDeparting) && (
              <div className="space-y-2">
                <h3 className="text-xs font-semibold text-muted-foreground">
                  Guest handover
                </h3>
                <div className="space-y-1.5 rounded-lg bg-panel p-3 text-xs">
                  {activeRoomArriving && (
                    <div className="flex items-start gap-2">
                      <UsersIcon className="mt-0.5 size-3.5 shrink-0 text-title" />
                      <div className="min-w-0 flex-1">
                        <div className="font-semibold text-title">
                          Arriving {formatShortDay(activeRoomArriving.arrivalDate, todayStr)}{" "}
                          at {activeRoomArriving.checkInTime} · {activeRoomArriving.guest.fullName}
                        </div>
                        <div className="text-muted-foreground">
                          {formatGuestComposition(activeRoomArriving)}
                        </div>
                      </div>
                    </div>
                  )}
                  {activeRoomDeparting && (
                    <div className="flex items-start gap-2 border-t border-border/60 pt-2">
                      <ClockIcon className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
                      <div className="min-w-0 flex-1 text-muted-foreground">
                        Departing at {activeRoomDeparting.checkOutTime} ·{" "}
                        {activeRoomDeparting.guest.fullName}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Direct Checklist inside Drawer (for Upcoming / Detailed execution) */}
            {activeRoomJob.checklist && activeRoomJob.checklist.length > 0 && (
              <div className="space-y-2 border-t border-border/60 pt-4">
                <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Turnover checklist
                </h3>
                <div className="space-y-1.5 rounded-xl bg-panel p-2">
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

      {/* 2-TAP REPORT ISSUE BOTTOM DRAWER */}
      <VendorBottomDrawer
        open={Boolean(activeIssueJob)}
        onOpenChange={(open) => {
          if (!open) closeIssueDrawer()
        }}
        title="Report room issue"
        description={
          activeIssueJob
            ? `${activeIssueUnit?.name ?? activeIssueJob.name} · #${activeIssueJob.jobId} · Alerts Ops & linked case`
            : undefined
        }
      >
        <form onSubmit={handleSubmitIssue} className="space-y-4">
          <div className="space-y-2">
            <div className="text-xs font-semibold text-muted-foreground">
              Quick issue (1 tap)
            </div>
            <div className="flex flex-wrap gap-2">
              {QUICK_ISSUE_CHIPS.map((chip) => {
                const selected = selectedIssueChip === chip
                return (
                  <button
                    key={chip}
                    type="button"
                    aria-pressed={selected}
                    onClick={() =>
                      setSelectedIssueChip((prev) => (prev === chip ? "" : chip))
                    }
                    className={cn(
                      "min-h-11 rounded-lg px-3 py-2 text-sm font-medium transition-colors duration-150 ease-out outline-none focus-visible:ring-2 focus-visible:ring-ring/30 sm:min-h-9",
                      selected
                        ? "bg-destructive-muted text-destructive ring-1 ring-destructive/40"
                        : "bg-panel text-foreground hover:bg-chip"
                    )}
                  >
                    {chip}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="text-xs font-semibold text-muted-foreground">
              Optional note (no typing needed if chip selected)
            </div>
            <textarea
              name="cleaner-issue-note"
              aria-label="Optional issue details for operations"
              rows={3}
              value={issueNote}
              onChange={(e) => setIssueNote(e.target.value)}
              placeholder="Add room details, timing, or missing items…"
              className="w-full resize-none rounded-lg bg-panel px-3.5 py-2.5 text-base text-title placeholder:text-faint ring-1 ring-border/70 outline-none focus-visible:ring-2 focus-visible:ring-ring/30 sm:text-sm"
            />
          </div>

          <div className="flex items-center gap-2 pt-1">
            <Button
              type="button"
              variant="tactile-soft"
              onClick={closeIssueDrawer}
              className="min-h-11 px-4 text-sm sm:min-h-9"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="destructive"
              disabled={!selectedIssueChip && !issueNote.trim()}
              className="min-h-11 flex-1 text-sm font-semibold sm:min-h-9"
            >
              <TriangleAlertIcon className="size-4 shrink-0" />
              Send Blocker Alert
            </Button>
          </div>
        </form>
      </VendorBottomDrawer>
      {/* 1-TAP TICKET & MULTIMEDIA PROOF DRAWER */}
      <VendorTicketDrawer
        open={Boolean(activeTicketJob)}
        onOpenChange={(open) => {
          if (!open) setTicketJobId(null)
        }}
        role="cleaner"
        authorName={
          activeCleanerPersona?.claims.name ??
          activeTicketJob?.assignees[0] ??
          "Dario Lukić"
        }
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

      {/* NATIVE MOBILE BOTTOM TAB BAR */}
      <VendorBottomTabBar
        ariaLabel="Cleaner schedule sections"
        tabs={bottomTabs}
        activeTab={activeTab}
        onSelect={setActiveTab}
      />
    </div>
  )
}
