import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  BellIcon,
  BoltIcon,
  CheckIcon,
  ChevronRightIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CopyIcon,
  HouseIcon,
  InfoIcon,
  Loader2Icon,
  PenIcon,
  RefreshIcon,
  SearchIcon,
  ShareIcon,
  TriangleAlertIcon,
  UsersIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { getUnitPhotos } from "@/components/guest/guest-helpers"
import { VendorBottomDrawer } from "@/components/vendor/vendor-gestures"
import { VendorHeader } from "@/components/vendor/vendor-header"
import { VendorTicketDrawer } from "@/components/vendor/vendor-ticket-drawer"
import { VendorTimeOffCard } from "@/components/vendor/vendor-unavailability-actions"
import { useArbioStore } from "@/data/store"
import type {
  ArbioUnit,
  CaseRecord,
  DevActorClaims,
  DevPersona,
  FieldJob,
  PersonRecord,
  SmartLockDevice,
} from "@/data/types"
import { Link } from "@/lib/router"

export type PagerRole = "technician" | "cleaner"

interface PagerOffer {
  id: string
  kind: "case" | "job"
  caseRecord?: CaseRecord
  job?: FieldJob
  unit?: ArbioUnit
  primaryLock?: SmartLockDevice
  refCode: string
  urgencyLabel: string
  urgencyVariant: "destructive" | "warning" | "brand"
  title: string
  locationLine: string
  arrivalLine?: string
  guardrail?: string
  payoutLabel: string
  payoutSublabel: string
  slaLabel: string
  etaLabel: string
  distanceLabel: string
  doorCode?: string
}

interface DivertContact {
  id: string
  name: string
  role: string
  city: string
  availability: string
  availableNow: boolean
  etaLabel: string
  specialtyTag: string
}

interface OfferOutcome {
  offer: PagerOffer
  action: "accepted" | "diverted" | "declined" | "skipped"
  divertedTo?: string
  divertNote?: string
  handedTo?: string
  declineReason?: string
  at: string
}

const OFFER_TIMER_SECONDS = 30
const DECLINE_REASON_CHIPS = [
  "Sick / unwell",
  "Overrun on previous flat",
  "Missing parts / tools",
  "Schedule conflict",
] as const
const TECH_KEYWORD_RE = /boiler|heating|lock|smoke|internet|washing|repair|mould/i
const NON_TECH_RE = /compensation|refund|extension|double booking/i

function getInitials(name: string): string {
  return name
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase()
}

function nowTimeLabel(): string {
  const now = new Date()
  return `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`
}

function isJobDone(job: FieldJob): boolean {
  if (job.ticketId != null) {
    return job.rawStatus === "proven" || job.rawStatus === "closed"
  }
  return job.status === "finished"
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
    return { label: job.assessmentOnly ? "Assessment only" : "Estimate required", variant: "warning" }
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

function buildDivertContacts(role: PagerRole, people: PersonRecord[]): DivertContact[] {
  const curated: DivertContact[] = []
  const seen = new Set<string>()

  const preferred = people.filter((p) => {
    if (role === "technician") {
      return (
        p.type === "Technician" ||
        p.name === "Sophie Wendt" ||
        p.name === "Katharina Gruber" ||
        p.name === "Stefan Huber" ||
        p.name === "Jonas Albrecht"
      )
    }
    return (
      p.type === "Cleaner" ||
      p.name === "CleanCrew Berlin" ||
      p.name === "Sauber & Co Wien"
    )
  })

  for (const person of preferred) {
    if (seen.has(person.name)) continue
    seen.add(person.name)
    const rawCity = typeof person.attributes?.city === "string" ? person.attributes.city : "Berlin"
    const city = rawCity === "Wien" ? "Vienna" : rawCity
    const avail =
      typeof person.attributes?.availability === "string"
        ? person.attributes.availability
        : "Available on roster"
    const lowerAvail = avail.toLowerCase()
    const availableNow =
      !lowerAvail.includes("not reachable") &&
      (lowerAvail.includes("weekend") ||
        lowerAvail.includes("sat") ||
        lowerAvail.includes("every day") ||
        lowerAvail.includes("on call") ||
        lowerAvail.includes("thu to mon"))

    curated.push({
      id: person._id,
      name: person.name,
      role: person.description ?? person.type,
      city,
      availability: avail,
      availableNow,
      etaLabel: availableNow ? "6–14 min" : "Next slot",
      specialtyTag:
        person.type === "Technician"
          ? "Partner Tech"
          : person.type === "Cleaner"
            ? "Trusted Cleaner"
            : person.type === "Team"
              ? "Dispatch Team"
              : "On-Call Ops",
    })
  }

  return curated.sort((a, b) => Number(b.availableNow) - Number(a.availableNow))
}

let sharedPagerAudioCtx: AudioContext | null = null

function playPagerChime() {
  if (typeof window === "undefined") return
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AudioCtx) return
    if (!sharedPagerAudioCtx || sharedPagerAudioCtx.state === "closed") {
      sharedPagerAudioCtx = new AudioCtx()
    }
    const ctx = sharedPagerAudioCtx
    if (ctx.state === "suspended") {
      void ctx.resume().catch(() => undefined)
    }
    const now = ctx.currentTime
    ;[880, 1174.66].forEach((freq, i) => {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = "sine"
      osc.frequency.setValueAtTime(freq, now + i * 0.11)
      gain.gain.setValueAtTime(0.001, now + i * 0.11)
      gain.gain.exponentialRampToValueAtTime(0.06, now + i * 0.11 + 0.02)
      gain.gain.exponentialRampToValueAtTime(0.0001, now + i * 0.11 + 0.18)
      osc.connect(gain)
      gain.connect(ctx.destination)
      osc.start(now + i * 0.11)
      osc.stop(now + i * 0.11 + 0.2)
    })
  } catch {
    // Ignore autoplay restriction
  }
}

export function VendorDispatchPager({ role }: { role: PagerRole }) {
  const {
    backendConnected,
    cases,
    jobs,
    units,
    smartLocks,
    accessCodes,
    reservations,
    people,
    personas,
    recordCaseDecision,
    addCaseComment,
    addJobComment,
    updateCaseStatus,
    acceptVendorJob,
    declineVendorJob,
    reportVendorTimeOff,
    completeJob,
  } = useArbioStore()

  const declinePanelId = React.useId()
  const declineReasonInputId = React.useId()

  const [online, setOnline] = React.useState(true)
  const [selectedVendorKey, setSelectedVendorKey] = React.useState<string>("")
  const [handledIds, setHandledIds] = React.useState<Set<string>>(() => new Set())
  const [outcomes, setOutcomes] = React.useState<OfferOutcome[]>([])
  const [acceptedSpotlight, setAcceptedSpotlight] = React.useState<PagerOffer | null>(null)
  const [isAcceptingOffer, setIsAcceptingOffer] = React.useState(false)
  const [acceptError, setAcceptError] = React.useState<string | null>(null)
  const [declineOpenOfferId, setDeclineOpenOfferId] = React.useState<string | null>(null)
  const [declineDraft, setDeclineDraft] = React.useState<{
    offerId: string | null
    reason: string
    error: string | null
  }>({ offerId: null, reason: "", error: null })
  const [isDecliningOffer, setIsDecliningOffer] = React.useState(false)
  const [reallocationNotice, setReallocationNotice] = React.useState<{
    refCode: string
    handedTo: string
  } | null>(null)
  const [secondsLeft, setSecondsLeft] = React.useState<number>(OFFER_TIMER_SECONDS)
  const [offerTransitionKey, setOfferTransitionKey] = React.useState(0)

  const declineInFlightRef = React.useRef(false)
  const mountedRef = React.useRef(true)

  React.useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  // Details & Divert bottom drawer states
  const [detailsOpen, setDetailsOpen] = React.useState(false)
  const [divertOpen, setDivertOpen] = React.useState(false)
  const [divertSearch, setDivertSearch] = React.useState("")
  const [divertNote, setDivertNote] = React.useState("")

  // Ticket & Proof drawer for accepted offer
  const [ticketTarget, setTicketTarget] = React.useState<
    { kind: "case"; caseId: string } | { kind: "job"; jobId: number } | null
  >(null)

  const unitsById = React.useMemo(() => {
    const map = new Map<string, ArbioUnit>()
    for (const u of units) map.set(u.resourceId, u)
    return map
  }, [units])

  const getDoorCode = React.useCallback(
    (unit?: ArbioUnit): string | undefined => {
      if (!unit) return undefined
      const match = accessCodes.find(
        (c) =>
          unit.lockIds.includes(c.smartLockResourceId) &&
          c.status !== "expired" &&
          !c.code.startsWith("vault:")
      )
      return match?.code
    },
    [accessCodes]
  )

  const getArrivalLine = React.useCallback(
    (unit?: ArbioUnit): string | undefined => {
      if (!unit) return undefined
      const match = reservations.find(
        (r) =>
          r.unitResourceId === unit.resourceId &&
          r.arrivalDate === "2026-11-28" &&
          r.lifecycleState !== "completed"
      )
      if (!match) return undefined
      const lateTime = match.guestNotes?.match(/\b2\d:\d\d\b/)?.[0] ?? match.checkInTime
      return `${match.guest.fullName} · ${lateTime} arrival`
    },
    [reservations]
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
    if (role === "technician") {
      return (
        vendorPersonas.find((p) => p.claims.name === "Lukas Wendt") ??
        vendorPersonas.find((p) =>
          `${p.label} ${p.claims.name ?? ""}`.toLowerCase().includes("kowalczyk")
        ) ?? vendorPersonas[0]
      )
    }
    return vendorPersonas[0]
  }, [vendorPersonas, role])

  const activeVendorPersona = React.useMemo(
    () =>
      (selectedVendorKey
        ? vendorPersonas.find((p) => getVendorPersonaKey(p) === selectedVendorKey)
        : undefined) ?? defaultVendorPersona,
    [vendorPersonas, selectedVendorKey, defaultVendorPersona, getVendorPersonaKey]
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
  const activeVendorAuthorName =
    activeVendorPersona?.claims.name ?? (role === "technician" ? "Sophie Wendt" : "Dario Lukić")

  const allOffers = React.useMemo<PagerOffer[]>(() => {
    const matchesActorScope = (job: FieldJob): boolean => {
      if (!selectedVendorActor || job.ticketId == null) return true
      const selectedVendorId = selectedVendorActor.vendor_id ?? null
      if (selectedVendorId != null && job.vendorId != null && job.vendorId !== selectedVendorId) {
        return false
      }
      const selectedWorkerId = selectedVendorActor.worker_id ?? null
      const jobWorkerId = job.workerId ?? null
      if (selectedWorkerId != null && jobWorkerId != null && jobWorkerId !== selectedWorkerId) {
        return false
      }
      return true
    }

    if (role === "technician") {
      const selectedVendorId = selectedVendorActor?.vendor_id ?? null
      const openRepairJobs = jobs
        .filter((j) => {
          if (j.department === "housekeeping" || j.department === "cleaning") return false
          if (isJobDone(j) || j.rawStatus === "cancelled") return false
          if (j.assessmentOnly && j.vendorId == null) return false
          return matchesActorScope(j)
        })
        .sort((a, b) => {
          const aBackend = a.ticketId != null ? 0 : 1
          const bBackend = b.ticketId != null ? 0 : 1
          if (aBackend !== bBackend) return aBackend - bBackend
          const aOffered = a.rawStatus === "offered" ? 0 : 1
          const bOffered = b.rawStatus === "offered" ? 0 : 1
          if (aOffered !== bOffered) return aOffered - bOffered
          return (b.ticketId ?? b.jobId) - (a.ticketId ?? a.jobId)
        })

      const jobCoveredCaseIds = new Set(
        openRepairJobs.map((j) => j.caseId).filter((id): id is string => Boolean(id))
      )

      const repairJobOffers: PagerOffer[] = openRepairJobs
        .filter((j) => j.ticketId != null)
        .map((job) => {
          const unit = unitsById.get(job.unitResourceId)
          const linkedCase = job.caseId
            ? cases.find((c) => c.id === job.caseId)
            : undefined
          const primaryLock = unit
            ? smartLocks.find(
                (l) => unit.lockIds.includes(l.resourceId) && l.batteryLevel !== null && l.batteryLevel <= 35
              ) ?? smartLocks.find((l) => unit.lockIds.includes(l.resourceId))
            : undefined
          const floorText = unit ? (unit.floor === 0 ? "Ground floor" : `Floor ${unit.floor}`) : ""
          const statusLabel =
            job.rawStatus === "done_claimed"
              ? "Awaiting proof"
              : job.rawStatus === "on_hold"
                ? "On hold"
                : job.startedAt || job.rawStatus === "in_progress"
                  ? "In progress"
                  : job.rawStatus
                    ? job.rawStatus.replace(/_/g, " ")
                    : job.department
          const payoutLabel =
            job.costEstimateEur != null
              ? formatEurCompact(job.costEstimateEur)
              : job.quoteRequired
                ? "Estimate"
                : "Assigned"
          const payoutSublabel =
            job.rawStatus === "on_hold"
              ? "On hold"
              : job.assessmentOnly
                ? "Assessment only"
              : job.quoteRequired && job.costEstimateEur == null
                ? "Estimate requested"
                : job.rawStatus === "offered"
                  ? "Live offer"
                  : job.rawStatus === "done_claimed"
                    ? "Awaiting proof"
                    : job.startedAt || job.rawStatus === "in_progress"
                      ? "In progress"
                      : "Server ticket"
          return {
            id: `job-${job.jobId}`,
            kind: "job",
            job,
            caseRecord: linkedCase,
            unit,
            primaryLock,
            refCode: job.ticketId != null ? `Ticket #${job.ticketId}` : `#${job.jobId}`,
            urgencyLabel: `${job.department} · ${statusLabel}`,
            urgencyVariant:
              job.rawStatus === "offered"
                ? "destructive"
                : job.rawStatus === "done_claimed" ||
                    job.rawStatus === "on_hold" ||
                    needsEstimate(job)
                  ? "warning"
                  : "brand",
            title: job.name,
            locationLine: [
              unit?.name ?? job.listingExternalId,
              floorText,
              unit?.city ?? linkedCase?.city,
            ]
              .filter(Boolean)
              .join(" · "),
            arrivalLine: job.caseId
              ? `Case #${job.caseId}`
              : job.scheduledDate
                ? `${job.scheduledDate}${job.scheduledTime ? ` · ${job.scheduledTime}` : ""}`
                : "No visit scheduled",
            guardrail:
              job.notes ??
              linkedCase?.contradiction ??
              linkedCase?.safetyChecks[0] ??
              (job.quoteRequired
                ? "Submit a cost estimate before starting paid repair work."
                : job.proofType === "staff_note"
                  ? "Enter an on-site observation note before marking finished."
                  : "Upload repair photo proof before marking finished."),
            payoutLabel,
            payoutSublabel,
            slaLabel: job.scheduledTime ? `Slot ${job.scheduledTime}` : "No visit yet",
            etaLabel: job.scheduledTime ? `Slot ${job.scheduledTime}` : "Live ticket",
            distanceLabel: unit?.city ?? "On site",
            doorCode: job.assessmentOnly || job.entryRequired ? undefined : getDoorCode(unit),
          }
        })

      // In live backend mode with a selected vendor persona, show only that vendor's assigned work
      if (backendConnected && selectedVendorId != null) {
        return repairJobOffers
      }

      const urgentTechCases = cases
        .filter((cs) => {
          if (jobCoveredCaseIds.has(cs.id)) return false
          if (cs.status === "resolved") return false
          if (cs.priority !== "urgent") return false
          if (cs.ownerTeam === "Maintenance") return true
          if (NON_TECH_RE.test(cs.title)) return false
          return TECH_KEYWORD_RE.test(cs.title)
        })
        .sort((a, b) => {
          const aUnit = unitsById.get(a.unitResourceIds[0] ?? "")
          const bUnit = unitsById.get(b.unitResourceIds[0] ?? "")
          const aCrit = smartLocks.some(
            (l) => aUnit?.lockIds.includes(l.resourceId) && l.batteryLevel !== null && l.batteryLevel <= 15
          )
            ? 0
            : 1
          const bCrit = smartLocks.some(
            (l) => bUnit?.lockIds.includes(l.resourceId) && l.batteryLevel !== null && l.batteryLevel <= 15
          )
            ? 0
            : 1
          if (aCrit !== bCrit) return aCrit - bCrit
          return a.id.localeCompare(b.id)
        })

      const caseOffers: PagerOffer[] = urgentTechCases.map((cs, idx) => {
        const unit = unitsById.get(cs.unitResourceIds[0] ?? "")
        const primaryLock = unit
          ? smartLocks.find(
              (l) => unit.lockIds.includes(l.resourceId) && l.batteryLevel !== null && l.batteryLevel <= 35
            ) ?? smartLocks.find((l) => unit.lockIds.includes(l.resourceId))
          : undefined
        const isCritLock = Boolean(
          primaryLock && primaryLock.batteryLevel !== null && primaryLock.batteryLevel <= 15
        )
        const floorText = unit ? (unit.floor === 0 ? "Ground floor" : `Floor ${unit.floor}`) : ""
        const distances = ["1.4 km · 6 min", "2.1 km · 9 min", "3.4 km · 12 min", "1.9 km · 8 min"]
        const payouts = isCritLock
          ? { label: "€95", sub: "Lock bonus" }
          : cs.id === "CAS-01"
            ? { label: "€180", sub: "Emergency" }
            : { label: "€120", sub: "Same-day" }

        const compactSla = cs.slaLabel
          .replace(/^Before\s+/i, "By ")
          .replace(/\s+today$/i, "")
          .replace(/^Urgent\s*·\s*/i, "")

        return {
          id: cs.id,
          kind: "case",
          caseRecord: cs,
          unit,
          primaryLock,
          refCode: cs.id,
          urgencyLabel: isCritLock ? `${primaryLock?.batteryLevel}% Battery` : "Urgent Dispatch",
          urgencyVariant: "destructive",
          title: cs.title,
          locationLine: [unit?.name ?? cs.city, floorText, cs.city].filter(Boolean).join(" · "),
          arrivalLine: getArrivalLine(unit),
          guardrail: cs.contradiction ?? cs.safetyChecks[0] ?? cs.aiNextMove,
          payoutLabel: payouts.label,
          payoutSublabel: payouts.sub,
          slaLabel: compactSla,
          etaLabel: "~40 min job",
          distanceLabel: distances[idx % distances.length] ?? "2.0 km · 8 min",
          doorCode: getDoorCode(unit),
        }
      })

      return [...repairJobOffers, ...caseOffers]
    }

    // Cleaner urgent turnovers & clash dispatches
    const openCleanJobs = jobs
      .filter(
        (j) =>
          (j.department === "housekeeping" || j.department === "cleaning") &&
          !isJobDone(j) &&
          j.rawStatus !== "cancelled" &&
          matchesActorScope(j)
      )
      .sort((a, b) => {
        const da = a.scheduledDate ?? "9999-99-99"
        const db = b.scheduledDate ?? "9999-99-99"
        if (da !== db) return da.localeCompare(db)
        return (a.scheduledTime ?? "99:99").localeCompare(b.scheduledTime ?? "99:99")
      })
      .slice(0, 5)

    return openCleanJobs.map((job) => {
      const unit = unitsById.get(job.unitResourceId)
      const linkedCase =
        job.ticketId != null
          ? job.caseId
            ? cases.find((c) => c.id === job.caseId)
            : undefined
          : cases.find(
              (c) => c.status !== "resolved" && c.unitResourceIds.includes(job.unitResourceId)
            )
      const isHold = linkedCase?.id === "CAS-11" || linkedCase?.id === "CAS-03"
      const isClash = linkedCase?.id === "CAS-06"
      const floorText = unit ? (unit.floor === 0 ? "Ground floor" : `Floor ${unit.floor}`) : ""
      const statusLabel =
        job.rawStatus === "done_claimed"
          ? "Awaiting proof"
          : job.startedAt || job.rawStatus === "in_progress"
            ? "In progress"
            : job.rawStatus
              ? job.rawStatus.replace(/_/g, " ")
              : "Turnover"

      return {
        id: `job-${job.jobId}`,
        kind: "job",
        job,
        caseRecord: linkedCase,
        unit,
        refCode: job.ticketId != null ? `Ticket #${job.ticketId}` : `#${job.jobId}`,
        urgencyLabel: isHold
          ? "Safety Hold"
          : isClash
            ? "Turnover Clash"
            : `${job.department} · ${statusLabel}`,
        urgencyVariant: isHold ? "destructive" : isClash ? "warning" : "brand",
        title: job.ticketId != null ? job.name : `Turnover clean · ${unit?.name ?? job.listingExternalId}`,
        locationLine: [
          unit?.propertyName ?? unit?.city,
          floorText,
          unit?.bedrooms === 0 ? "Studio" : unit ? `${unit.bedrooms} BR` : "",
          unit?.city,
        ]
          .filter(Boolean)
          .join(" · "),
        arrivalLine:
          job.ticketId != null
            ? job.scheduledDate
              ? `${job.scheduledDate}${job.scheduledTime ? ` · ${job.scheduledTime}` : ""}`
              : "Live cleaning ticket"
            : getArrivalLine(unit) ?? `${job.scheduledDate ?? "Today"} · ${job.scheduledTime ?? "11:00"}`,
        guardrail:
          job.notes ??
          linkedCase?.aiNextMove ??
          job.alreadyChecked?.[0] ??
          (job.proofType === "staff_note"
            ? "Enter an on-site observation note before marking ready."
            : "Upload completion photo proof before marking ready."),
        payoutLabel: job.ticketId != null ? statusLabel : "Turnover",
        payoutSublabel: job.ticketId != null ? "Server ticket" : "Scheduled",
        slaLabel: job.scheduledTime ? `Start ${job.scheduledTime}` : "Today",
        etaLabel: job.scheduledTime ? `Slot ${job.scheduledTime}` : "Live ticket",
        distanceLabel: unit?.city ?? "On site",
        doorCode: getDoorCode(unit),
      }
    })
  }, [
    role,
    backendConnected,
    selectedVendorActor,
    cases,
    jobs,
    unitsById,
    smartLocks,
    getArrivalLine,
    getDoorCode,
  ])

  const pendingOffers = React.useMemo(
    () => allOffers.filter((o) => !handledIds.has(o.id)),
    [allOffers, handledIds]
  )

  const currentOffer = pendingOffers[0] ?? null
  const isLiveAssessment = currentOffer?.job?.assessmentOnly === true
  const assessmentOfferId =
    currentOffer?.job?.assessmentOnly && currentOffer.job.rawStatus === "offered"
      ? currentOffer.id
      : null
  const announcedAssessments = React.useRef(new Set<string>())

  React.useEffect(() => {
    if (!online || !assessmentOfferId || announcedAssessments.current.has(assessmentOfferId)) return
    announcedAssessments.current.add(assessmentOfferId)
    playPagerChime()
    toast.add({ title: "New leak assessment", description: "A guest reported an active water leak." })
  }, [assessmentOfferId, online])

  const divertContacts = React.useMemo(() => {
    const list = buildDivertContacts(role, people)
    const q = divertSearch.trim().toLowerCase()
    if (!q) return list
    return list.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.role.toLowerCase().includes(q) ||
        c.city.toLowerCase().includes(q)
    )
  }, [role, people, divertSearch])

  const secondsLeftRef = React.useRef(OFFER_TIMER_SECONDS)

  const handleSkip = React.useCallback(
    (offer: PagerOffer, autoTimedOut = false) => {
      setHandledIds((prev) => new Set(prev).add(offer.id))
      setOutcomes((prev) => [
        { offer, action: "skipped", at: nowTimeLabel() },
        ...prev,
      ])
      secondsLeftRef.current = OFFER_TIMER_SECONDS
      setSecondsLeft(OFFER_TIMER_SECONDS)
      setOfferTransitionKey((k) => k + 1)
      toast.add({
        title: autoTimedOut ? `Offer timed out · ${offer.refCode}` : `Skipped · ${offer.refCode}`,
        description: "Routed back to dispatch pool — showing next urgent request.",
      })
    },
    []
  )

  const currentOfferId = currentOffer?.id ?? null
  const declineOpen = currentOfferId !== null && declineOpenOfferId === currentOfferId
  const declineReason = declineDraft.offerId === currentOfferId ? declineDraft.reason : ""
  const declineError = declineDraft.offerId === currentOfferId ? declineDraft.error : null

  const setDeclineReasonForCurrent = React.useCallback(
    (nextReason: string) => {
      setDeclineDraft((prev) => ({
        offerId: currentOfferId,
        reason: nextReason,
        error: prev.offerId === currentOfferId ? null : null,
      }))
    },
    [currentOfferId]
  )

  const setDeclineErrorForCurrent = React.useCallback(
    (nextError: string | null) => {
      setDeclineDraft((prev) => ({
        offerId: currentOfferId,
        reason: prev.offerId === currentOfferId ? prev.reason : "",
        error: nextError,
      }))
    },
    [currentOfferId]
  )

  const clearDeclineState = React.useCallback(() => {
    setDeclineOpenOfferId(null)
    setDeclineDraft({ offerId: null, reason: "", error: null })
  }, [])

  // Live Uber-style countdown timer (pauses cleanly when offline, inspecting details, diverting, declining, or spotlight open)
  React.useEffect(() => {
    if (
      !online ||
      !currentOffer ||
      isLiveAssessment ||
      detailsOpen ||
      divertOpen ||
      declineOpen ||
      isDecliningOffer ||
      isAcceptingOffer ||
      acceptedSpotlight
    ) {
      return
    }
    const timer = window.setInterval(() => {
      const next = secondsLeftRef.current - 1
      if (next <= 0) {
        handleSkip(currentOffer, true)
      } else {
        secondsLeftRef.current = next
        setSecondsLeft(next)
      }
    }, 1000)
    return () => window.clearInterval(timer)
  }, [
    online,
    currentOffer,
    isLiveAssessment,
    detailsOpen,
    divertOpen,
    declineOpen,
    isDecliningOffer,
    isAcceptingOffer,
    acceptedSpotlight,
    handleSkip,
  ])

  const handleDeclineServerOffer = async (
    offer: PagerOffer,
    event: React.FormEvent<HTMLFormElement>
  ) => {
    event.preventDefault()
    const serverJob = offer.job?.ticketId != null ? offer.job : undefined
    if (
      !serverJob ||
      isDecliningOffer ||
      isAcceptingOffer ||
      declineInFlightRef.current
    ) {
      return
    }
    const trimmedReason = declineReason.trim()
    if (!trimmedReason) {
      setDeclineErrorForCurrent("Choose a quick reason or type why you can't take this job.")
      return
    }

    declineInFlightRef.current = true
    setIsDecliningOffer(true)
    setDeclineErrorForCurrent(null)
    setAcceptError(null)
    try {
      const renderedOfferGeneration = serverJob.plannerManaged
        ? (serverJob.offerGeneration ?? null)
        : undefined
      const res = await declineVendorJob(serverJob.jobId, trimmedReason, selectedVendorActor, {
        ...(renderedOfferGeneration !== undefined
          ? { offerGeneration: renderedOfferGeneration }
          : {}),
      })
      if (!mountedRef.current) return
      if (res.ok) {
        const handedTo = res.handedTo?.trim() || "operations"
        setReallocationNotice({ refCode: offer.refCode, handedTo })
        setHandledIds((prev) => new Set(prev).add(offer.id))
        setOutcomes((prev) => [
          {
            offer,
            action: "declined",
            handedTo,
            declineReason: trimmedReason,
            at: nowTimeLabel(),
          },
          ...prev,
        ])
        clearDeclineState()
        setDetailsOpen(false)
        setDivertOpen(false)
        secondsLeftRef.current = OFFER_TIMER_SECONDS
        setSecondsLeft(OFFER_TIMER_SECONDS)
        setOfferTransitionKey((k) => k + 1)
      } else {
        setDeclineErrorForCurrent(
          res.error?.trim() || "Could not decline and reassign this job."
        )
      }
    } catch (cause) {
      if (!mountedRef.current) return
      setDeclineErrorForCurrent(
        cause instanceof Error && cause.message.trim()
          ? cause.message
          : "Could not decline and reassign this job."
      )
    } finally {
      declineInFlightRef.current = false
      if (mountedRef.current) {
        setIsDecliningOffer(false)
      }
    }
  }

  const handleAccept = async (offer: PagerOffer) => {
    if (isAcceptingOffer || isDecliningOffer) return
    setAcceptError(null)
    setDeclineErrorForCurrent(null)
    const linkedJob =
      offer.job ??
      (offer.caseRecord
        ? jobs.find(
            (j) =>
              j.caseId === offer.caseRecord!.id &&
              j.ticketId != null &&
              !isJobDone(j)
          )
        : undefined)

    if (linkedJob?.ticketId != null) {
      if (linkedJob.rawStatus === "offered") {
        setIsAcceptingOffer(true)
        const renderedOfferGeneration = linkedJob.plannerManaged
          ? (linkedJob.offerGeneration ?? null)
          : undefined
        try {
          const ok = await acceptVendorJob(linkedJob.jobId, selectedVendorActor, {
            ...(renderedOfferGeneration !== undefined
              ? { offerGeneration: renderedOfferGeneration }
              : {}),
            onError: (msg) => setAcceptError(msg),
          })
          if (!ok) return
        } finally {
          setIsAcceptingOffer(false)
        }
      }
      if (isQuoteOrHoldBlocked(linkedJob) || linkedJob.rawStatus === "accepted") {
        setHandledIds((prev) => new Set(prev).add(offer.id))
        setOutcomes((prev) => [{ offer, action: "accepted", at: nowTimeLabel() }, ...prev])
        setDetailsOpen(false)
        setDivertOpen(false)
        setAcceptedSpotlight(offer)
        setTicketTarget({ kind: "job", jobId: linkedJob.jobId })
        secondsLeftRef.current = OFFER_TIMER_SECONDS
        setSecondsLeft(OFFER_TIMER_SECONDS)
        return
      }
    } else {
      if (offer.caseRecord) {
        recordCaseDecision(
          offer.caseRecord.id,
          `Accepted urgent pager dispatch (${offer.payoutLabel}) — en route (${offer.distanceLabel})`,
          activeVendorAuthorName,
          { silent: true }
        )
        if (offer.caseRecord.status === "open") {
          updateCaseStatus(offer.caseRecord.id, "waiting_team")
        }
      }
      if (offer.job) {
        void addJobComment(
          offer.job.jobId,
          `Accepted urgent pager dispatch (${offer.payoutLabel}) — heading to unit now.`,
          activeVendorAuthorName,
          { role, actorOverride: selectedVendorActor }
        )
      }
      toast.add({
        title: `Dispatch accepted · ${offer.refCode}`,
        description: `${offer.unit?.name ?? offer.locationLine} locked to you & synced with Ops.`,
        type: "success",
      })
    }

    setHandledIds((prev) => new Set(prev).add(offer.id))
    setOutcomes((prev) => [{ offer, action: "accepted", at: nowTimeLabel() }, ...prev])
    setDetailsOpen(false)
    setDivertOpen(false)
    setAcceptedSpotlight(offer)
    secondsLeftRef.current = OFFER_TIMER_SECONDS
    setSecondsLeft(OFFER_TIMER_SECONDS)
  }

  const handleDivertToContact = (contact: DivertContact) => {
    if (!currentOffer) return
    const noteText = divertNote.trim()
    const summary = noteText
      ? `Diverted ${currentOffer.refCode} to ${contact.name} (${contact.city}): "${noteText}"`
      : `Diverted ${currentOffer.refCode} to ${contact.name} (${contact.city}) via Pager`

    if (currentOffer.job?.ticketId != null) {
      addJobComment(currentOffer.job.jobId, summary, activeVendorAuthorName, {
        role,
        actorOverride: selectedVendorActor,
      })
    } else if (currentOffer.caseRecord) {
      addCaseComment(currentOffer.caseRecord.id, summary, activeVendorAuthorName, { role })
    } else if (currentOffer.job) {
      addJobComment(currentOffer.job.jobId, summary, activeVendorAuthorName, {
        role,
        actorOverride: selectedVendorActor,
      })
    }

    setHandledIds((prev) => new Set(prev).add(currentOffer.id))
    setOutcomes((prev) => [
      {
        offer: currentOffer,
        action: "diverted",
        divertedTo: contact.name,
        divertNote: noteText || undefined,
        at: nowTimeLabel(),
      },
      ...prev,
    ])
    setDivertOpen(false)
    setDivertSearch("")
    setDivertNote("")
    secondsLeftRef.current = OFFER_TIMER_SECONDS
    setSecondsLeft(OFFER_TIMER_SECONDS)
    setOfferTransitionKey((k) => k + 1)

    toast.add({
      title: `Diverted to ${contact.name}`,
      description: `${currentOffer.refCode} ping sent to ${contact.name} (${contact.city}).`,
      type: "success",
    })
  }

  const handleResetDemoQueue = () => {
    setHandledIds(new Set())
    setOutcomes([])
    setDetailsOpen(false)
    clearDeclineState()
    setReallocationNotice(null)
    setAcceptedSpotlight(null)
    secondsLeftRef.current = OFFER_TIMER_SECONDS
    setSecondsLeft(OFFER_TIMER_SECONDS)
    setOfferTransitionKey((k) => k + 1)
    setOnline(true)
    playPagerChime()
    toast.add({
      title: "Incoming urgent ping",
      description: `${allOffers.length} priority dispatches ready in your pager queue.`,
    })
  }

  const handleCopyCode = (code: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(code).catch(() => {})
    }
    toast.add({ title: `Door code copied · ${code}`, type: "success" })
  }

  const progressRatio = isLiveAssessment
    ? 1
    : Math.max(0, Math.min(1, secondsLeft / OFFER_TIMER_SECONDS))
  const isTimerLow = !isLiveAssessment && secondsLeft <= 10
  const acceptedCount = outcomes.filter((o) => o.action === "accepted").length
  const divertedCount = outcomes.filter((o) => o.action === "diverted").length
  const declinedCount = outcomes.filter((o) => o.action === "declined").length
  const skippedCount = outcomes.filter((o) => o.action === "skipped").length
  const passedCount = declinedCount + skippedCount
  const isCurrentServerJobOffer = currentOffer?.job?.ticketId != null
  const backHref = role === "technician" ? "/vendor/technician" : "/vendor/cleaner"
  const backLabel = role === "technician" ? "Dispatch Queue" : "Turnover List"

  const activeTicketCase =
    ticketTarget?.kind === "case"
      ? cases.find((c) => c.id === ticketTarget.caseId)
      : undefined
  const activeTicketJob =
    ticketTarget?.kind === "job"
      ? jobs.find((j) => j.jobId === ticketTarget.jobId)
      : undefined
  const activeTicketLinkedJob = React.useMemo(() => {
    if (activeTicketJob) return activeTicketJob
    if (!activeTicketCase) return undefined
    return (
      jobs.find(
        (j) => j.caseId === activeTicketCase.id && j.ticketId != null && !isJobDone(j)
      ) ?? jobs.find((j) => j.caseId === activeTicketCase.id && j.ticketId != null)
    )
  }, [activeTicketJob, activeTicketCase, jobs])
  const activeTicketUnit = activeTicketCase
    ? unitsById.get(activeTicketCase.unitResourceIds[0] ?? "")
    : activeTicketLinkedJob
      ? unitsById.get(activeTicketLinkedJob.unitResourceId)
      : undefined

  const spotlightLiveJob = acceptedSpotlight?.job
    ? jobs.find((j) => j.jobId === acceptedSpotlight.job!.jobId) ?? acceptedSpotlight.job
    : undefined
  const currentOfferEstimateBadge = currentOffer?.job
    ? getJobEstimateBadge(currentOffer.job)
    : null
  const currentOfferAcceptLabel = (() => {
    if (!currentOffer) return ""
    const job = currentOffer.job
    if (job && needsEstimate(job) && job.rawStatus === "offered") {
      return job.assessmentOnly ? "Accept Assessment" : "Accept to Quote"
    }
    if (job && needsEstimate(job)) {
      return "Give Estimate"
    }
    if (job?.rawStatus === "on_hold") {
      return "View Estimate"
    }
    if (job?.rawStatus === "offered" && job.scheduledTime) {
      return `Accept Assignment · ${job.scheduledTime}`
    }
    if (job?.entryRequired && job.rawStatus === "accepted") {
      return "Request Guest Entry"
    }
    if (job?.ticketId != null && job.rawStatus === "accepted") {
      return "Open Ticket & Proof"
    }
    if (job?.ticketId != null && job.costEstimateEur == null) {
      return "Accept Dispatch"
    }
    return `Accept Dispatch · ${currentOffer.payoutLabel}`
  })()

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background text-foreground">
      <VendorHeader
        activeRole={role}
        pageTitle={role === "technician" ? "Technician Pager" : "Cleaner Pager"}
        rightSlot={
          <button
            type="button"
            onClick={() => setOnline((prev) => !prev)}
            className={cn(
              "inline-flex min-h-8 items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition-transform duration-150 ease-out select-none motion-safe:active:scale-[0.97]",
              online
                ? "bg-success-muted text-success ring-1 ring-success/25"
                : "bg-panel text-muted-foreground ring-1 ring-border/70"
            )}
          >
            <span
              aria-hidden="true"
              className={cn(
                "size-1.5 rounded-full",
                online ? "animate-pulse bg-success" : "bg-faint"
              )}
            />
            <span>{online ? "On Call" : "Paused"}</span>
          </button>
        }
      />

      {/* Main Centered Pager Viewport (mobile-first, 16px grid, clean desktop frame) */}
      <main className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-y-contain">
        <div className="mx-auto flex w-full max-w-lg flex-1 flex-col px-4 pt-3.5 pb-5 sm:px-6 sm:pt-5">
          {/* Top Status Strip: Back link + Pinned Vendor Selector + Queue Progress + Demo Ping button */}
          <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
            <Link
              href={backHref}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg px-2 -ml-2 text-xs font-medium text-muted-foreground hover:bg-panel hover:text-title"
            >
              <span>← {backLabel}</span>
            </Link>

            <div className="flex flex-wrap items-center gap-2">
              {vendorPersonas.length > 0 && (
                <label className="inline-flex min-h-8 items-center gap-1.5 rounded-lg bg-panel px-2 py-0.5 text-xs ring-1 ring-border/70">
                  <span className="font-mono text-[10px] font-semibold tracking-wide text-faint uppercase">
                    Vendor
                  </span>
                  <select
                    aria-label="Select active vendor persona"
                    value={activeVendorPersonaKey}
                    onChange={(e) => {
                      setSelectedVendorKey(e.target.value)
                      setAcceptedSpotlight(null)
                      setDetailsOpen(false)
                      setDivertOpen(false)
                      clearDeclineState()
                      setReallocationNotice(null)
                      setTicketTarget(null)
                      setAcceptError(null)
                    }}
                    className="max-w-40 truncate bg-transparent py-0.5 text-xs font-medium text-title outline-none"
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
              {pendingOffers.length > 0 && (
                <span className="font-mono text-xs text-muted-foreground tabular-nums">
                  {pendingOffers.length} urgent {pendingOffers.length === 1 ? "ping" : "pings"}
                </span>
              )}
              <Button
                type="button"
                variant="tactile-soft"
                size="xs"
                onClick={handleResetDemoQueue}
                className="gap-1 text-xs"
              >
                <BellIcon className="size-3 shrink-0" />
                <span>Simulate Ping</span>
              </Button>
            </div>
          </div>

          {/* Compact Collapsible Sick / Unavailable Control */}
          <div className="mb-3 min-w-0 max-w-full">
            <VendorTimeOffCard
              key={activeVendorPersonaKey || "default"}
              workerLabel={activeVendorPersona?.label ?? activeVendorAuthorName}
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

          {reallocationNotice && (
            <div
              role="status"
              className="mb-3 flex min-w-0 max-w-full items-start justify-between gap-2 rounded-xl border border-success/25 bg-success-muted px-3.5 py-2.5 text-xs font-medium text-success"
            >
              <div className="flex min-w-0 items-start gap-2">
                <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
                <p className="min-w-0 break-words leading-snug">
                  {reallocationNotice.refCode} · Returned to {reallocationNotice.handedTo} for
                  reallocation
                </p>
              </div>
              <button
                type="button"
                aria-label="Dismiss reallocation notice"
                onClick={() => setReallocationNotice(null)}
                className="shrink-0 rounded-md p-0.5 text-success/80 hover:bg-success/10 hover:text-success"
              >
                <XIcon className="size-3.5" />
              </button>
            </div>
          )}

          {/* Accepted dispatch */}
          {acceptedSpotlight ? (
            <section
              aria-label="Accepted dispatch"
              className="flex flex-1 flex-col justify-between gap-4"
            >
              <div className="space-y-4 rounded-xl bg-panel p-4 ring-1 ring-success/35">
                <div className="flex items-center justify-between gap-2">
                  <Badge variant="success" className="gap-1 rounded-md py-0.5 pr-2 pl-1.5 text-xs font-semibold">
                    <CircleCheckIcon className="size-3.5 shrink-0" />
                    <span>Dispatch accepted</span>
                  </Badge>
                  <span className="font-mono text-xs text-faint tabular-nums">
                    {acceptedSpotlight.refCode}
                  </span>
                </div>

                <div className="space-y-1">
                  <h1 className="text-lg font-semibold tracking-tight text-balance text-title">
                    {acceptedSpotlight.title}
                  </h1>
                  <p className="text-xs text-muted-foreground">{acceptedSpotlight.locationLine}</p>
                  {acceptedSpotlight.arrivalLine && (
                    <p className="text-xs font-medium text-title tabular-nums">
                      {acceptedSpotlight.arrivalLine}
                    </p>
                  )}
                </div>

                {/* Quick Access & Payout Confirmation Strip */}
                <div className="grid grid-cols-2 divide-x divide-border/60 rounded-lg bg-background ring-1 ring-border/60">
                  <div className="px-3.5 py-2.5">
                    <p className="font-mono text-[10px] tracking-wide text-faint uppercase">
                      {spotlightLiveJob?.ticketId == null
                        ? "Confirmed Rate"
                        : spotlightLiveJob.quoteRequired
                          ? "Estimate"
                          : "Assignment"}
                    </p>
                    <p className="mt-0.5 font-mono text-base font-semibold text-title tabular-nums">
                      {spotlightLiveJob?.costEstimateEur != null
                        ? formatEurCompact(spotlightLiveJob.costEstimateEur)
                        : acceptedSpotlight.payoutLabel}
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {spotlightLiveJob?.rawStatus === "on_hold"
                        ? "Waiting for approval"
                        : spotlightLiveJob?.assessmentOnly
                          ? "Assessment only"
                        : spotlightLiveJob?.entryRequired
                          ? "Guest entry required"
                          : spotlightLiveJob?.costEstimateEur == null && spotlightLiveJob?.quoteRequired
                            ? "Estimate requested"
                            : acceptedSpotlight.payoutSublabel}
                    </p>
                  </div>
                  <div className="px-3.5 py-2.5">
                    <p className="font-mono text-[10px] tracking-wide text-faint uppercase">
                      {acceptedSpotlight.doorCode ? "Access PIN" : "Access"}
                    </p>
                    {acceptedSpotlight.doorCode ? (
                      <button
                        type="button"
                        onClick={() => handleCopyCode(acceptedSpotlight.doorCode!)}
                        className="mt-0.5 inline-flex items-center gap-1.5 font-mono text-base font-semibold text-title tabular-nums hover:underline"
                      >
                        <span>{acceptedSpotlight.doorCode}</span>
                        <CopyIcon className="size-3.5 text-muted-foreground" />
                      </button>
                    ) : (
                      <p className="mt-0.5 text-sm font-semibold text-title">
                        {spotlightLiveJob?.ticketId != null ? "See ticket details" : "Key box / Partner key"}
                      </p>
                    )}
                    <p className="text-[11px] text-muted-foreground">
                      {acceptedSpotlight.distanceLabel}
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <Button
                    type="button"
                    variant="default"
                    onClick={() => {
                      if (acceptedSpotlight.job) {
                        setTicketTarget({ kind: "job", jobId: acceptedSpotlight.job.jobId })
                      } else if (acceptedSpotlight.caseRecord) {
                        setTicketTarget({ kind: "case", caseId: acceptedSpotlight.caseRecord.id })
                      }
                    }}
                    className="min-h-11 gap-1.5"
                  >
                    <PenIcon className="size-4 shrink-0" />
                    <span>
                      {spotlightLiveJob && needsEstimate(spotlightLiveJob)
                        ? "Give Estimate"
                        : spotlightLiveJob?.rawStatus === "on_hold"
                          ? "View Estimate"
                          : spotlightLiveJob?.entryRequired
                            ? "Request Guest Entry"
                            : "Open Ticket & Proof"}
                    </span>
                  </Button>
                  <Button
                    type="button"
                    variant="tactile-soft"
                    onClick={() => {
                      setAcceptedSpotlight(null)
                      setOfferTransitionKey((k) => k + 1)
                    }}
                    className="min-h-11 gap-1.5"
                  >
                    <span>
                      {pendingOffers.length > 0
                        ? `Next Ping (${pendingOffers.length})`
                        : "View Shift Summary"}
                    </span>
                    <ArrowRightIcon className="size-4 shrink-0" />
                  </Button>
                </div>
              </div>
            </section>
          ) : !online ? (
            /* STATE 2: PAUSED / OFFLINE */
            <section
              aria-label="Pager paused"
              className="flex flex-1 flex-col items-center justify-center rounded-xl bg-panel px-6 py-12 text-center"
            >
              <span className="inline-flex size-12 items-center justify-center rounded-xl bg-background text-muted-foreground ring-1 ring-border/70">
                <BellIcon className="size-5" />
              </span>
              <h1 className="mt-4 text-lg font-semibold text-title">Pager paused</h1>
              <p className="mt-1 max-w-xs text-sm text-pretty text-muted-foreground">
                You won&apos;t receive urgent dispatch pings while paused. Go back on call to accept
                or divert incoming jobs.
              </p>
              <Button
                type="button"
                variant="brand"
                onClick={() => setOnline(true)}
                className="mt-5 min-h-11 px-5"
              >
                Go Back On Call
              </Button>
            </section>
          ) : currentOffer ? (
            /* STATE 3: ACTIVE INCOMING UBER-STYLE URGENT OFFER */
            <section
              key={offerTransitionKey}
              aria-label="Incoming urgent dispatch offer"
              className="flex flex-1 flex-col justify-between gap-4"
            >
              <article className="overflow-hidden rounded-xl border border-border bg-panel">
                {/* Clickable Uber-clean First View — tap anywhere on the offer card for full brief, access & steps */}
                <button
                  type="button"
                  onClick={() => setDetailsOpen(true)}
                  className="group block w-full text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30 focus-visible:ring-inset"
                >
                {/* Unit Visual Header — photo sits flush to squircle corners, live crimson beacon & radial timer */}
                <div className="relative h-44 w-full bg-chip sm:h-48">
                  <img
                    src={getUnitPhotos(currentOffer.unit?.resourceId)[0]}
                    alt={currentOffer.unit?.name ?? currentOffer.title}
                    className="size-full object-cover"
                  />
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/85 via-black/15 to-black/25"
                  />

                  {/* Top overlay: High-Contrast Crimson Beacon + Crimson Radial SVG Countdown Pill */}
                  <div className="absolute inset-x-3 top-3 flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-2 rounded-lg bg-[#dc2626] px-2.5 py-1 text-[11px] font-semibold tracking-wide text-white">
                      <span className="relative flex size-2 shrink-0 items-center justify-center">
                        <span className="absolute inline-flex size-full animate-ping rounded-full bg-white opacity-75" />
                        <span className="relative inline-flex size-1.5 rounded-full bg-white" />
                      </span>
                      <span>URGENT ALERT</span>
                    </span>
                    <span
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-mono text-xs font-semibold tabular-nums backdrop-blur-xs",
                        isTimerLow
                          ? "bg-[#dc2626] text-white"
                          : "bg-black/75 text-white ring-1 ring-white/15"
                      )}
                    >
                      {isLiveAssessment ? (
                        <span>Live assignment</span>
                      ) : (
                        <>
                          <svg
                            viewBox="0 0 16 16"
                            className="size-3.5 shrink-0 -rotate-90"
                            aria-hidden="true"
                          >
                            <circle
                              cx="8"
                              cy="8"
                              r="6"
                              fill="none"
                              stroke="currentColor"
                              strokeOpacity="0.25"
                              strokeWidth="2"
                            />
                            <circle
                              cx="8"
                              cy="8"
                              r="6"
                              fill="none"
                              stroke={isTimerLow ? "#ffffff" : "#ff5f65"}
                              strokeWidth="2"
                              strokeLinecap="round"
                              strokeDasharray={2 * Math.PI * 6}
                              strokeDashoffset={2 * Math.PI * 6 * (1 - progressRatio)}
                              className="transition-[stroke-dashoffset] duration-1000 ease-linear"
                            />
                          </svg>
                          <span>{secondsLeft}s</span>
                        </>
                      )}
                    </span>
                  </div>

                  {/* Bottom overlay: Unit & Distance */}
                  <div className="absolute inset-x-3 bottom-3 flex items-end justify-between gap-2 text-white">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold">
                        {currentOffer.unit?.name ?? currentOffer.locationLine}
                      </p>
                      <p className="truncate text-xs text-white/80">
                        {currentOffer.distanceLabel} · {currentOffer.etaLabel}
                      </p>
                    </div>
                    <span className="shrink-0 rounded-md bg-black/65 px-2 py-0.5 font-mono text-[11px] font-semibold text-white tabular-nums">
                      {currentOffer.refCode}
                    </span>
                  </div>
                </div>

                {/* Minimal First-View Offer Body (zero wall of text!) */}
                <div className="space-y-3.5 p-4">
                  {/* Uber-style 3-Metric Glanceable Strip */}
                  <div className={cn(
                    "grid divide-x divide-border/60 rounded-lg bg-background ring-1 ring-border/60",
                    currentOffer.job?.ticketId != null ? "grid-cols-2" : "grid-cols-3"
                  )}>
                    <div className="min-w-0 px-3 py-2">
                      <p className="truncate font-mono text-[10px] tracking-wide text-faint uppercase">
                        {currentOffer.job?.ticketId != null && currentOffer.job.costEstimateEur == null
                          ? "Assignment"
                          : "Payout"}
                      </p>
                      <p className="mt-0.5 truncate font-mono text-base font-semibold text-title tabular-nums">
                        {currentOffer.payoutLabel}
                      </p>
                      <p className="truncate text-[10px] text-muted-foreground">
                        {currentOffer.payoutSublabel}
                      </p>
                    </div>
                    <div className="min-w-0 px-3 py-2">
                      <p className="truncate font-mono text-[10px] tracking-wide text-faint uppercase">
                        Deadline
                      </p>
                      <p className="mt-0.5 truncate text-xs font-semibold text-destructive tabular-nums">
                        {currentOffer.slaLabel}
                      </p>
                      <p className="truncate text-[10px] text-muted-foreground">Priority SLA</p>
                    </div>
                    {currentOffer.job?.ticketId == null && (
                      <div className="min-w-0 px-3 py-2">
                        <p className="truncate font-mono text-[10px] tracking-wide text-faint uppercase">
                          Travel
                        </p>
                        <p className="mt-0.5 truncate font-mono text-xs font-semibold text-title tabular-nums">
                          {currentOffer.distanceLabel.split(" · ")[1] ?? "—"}
                        </p>
                        <p className="truncate text-[10px] text-muted-foreground">
                          {currentOffer.distanceLabel.split(" · ")[0]}
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Badge + Headline + Location */}
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge
                        variant={currentOffer.urgencyVariant}
                        className="rounded-md py-0.5 pr-2 pl-1.5 font-mono text-[11px] font-semibold ring-1 ring-current/20 tabular-nums"
                      >
                        <BoltIcon className="size-3 shrink-0" />
                        <span>{currentOffer.urgencyLabel}</span>
                      </Badge>
                      {currentOfferEstimateBadge && (
                        <Badge
                          variant={currentOfferEstimateBadge.variant}
                          className="rounded-md font-mono text-[11px] tabular-nums"
                        >
                          {currentOfferEstimateBadge.label}
                        </Badge>
                      )}
                      {currentOffer.job?.ticketId != null &&
                        currentOffer.job.vendorId != null &&
                        selectedVendorActor?.vendor_id !== currentOffer.job.vendorId && (
                          <Badge variant="warning" className="rounded-md text-[11px]">
                            Assigned to{" "}
                            {currentOffer.job.assignees[0] ??
                              `vendor #${currentOffer.job.vendorId}`}
                          </Badge>
                        )}
                      {currentOffer.arrivalLine && (
                        <span className="truncate text-xs font-medium text-muted-foreground tabular-nums">
                          {currentOffer.arrivalLine}
                        </span>
                      )}
                    </div>

                    <h1 className="text-lg font-semibold tracking-tight text-balance text-title">
                      {currentOffer.title}
                    </h1>

                    <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <HouseIcon className="size-3.5 shrink-0 text-faint" />
                      <span className="truncate">{currentOffer.locationLine}</span>
                    </p>
                  </div>

                  {/* Compact Progressive-Disclosure Trigger */}
                  <div className="flex items-center justify-between gap-2 rounded-lg bg-background px-3.5 py-2.5 text-xs font-medium text-title ring-1 ring-border/60 transition-colors group-hover:bg-chip/40">
                    <span className="inline-flex min-w-0 items-center gap-2">
                      <InfoIcon className="size-3.5 shrink-0 text-muted-foreground" />
                      <span className="truncate">View brief, access &amp; steps</span>
                    </span>
                    <span className="inline-flex shrink-0 items-center gap-1 font-mono text-[11px] text-muted-foreground tabular-nums">
                      <span>
                        {currentOffer.job?.ticketId != null ? "Details" :
                          (currentOffer.caseRecord?.tasks.length ?? currentOffer.job?.checklist?.length ?? 0) > 0
                            ? `${currentOffer.caseRecord?.tasks.length ?? currentOffer.job?.checklist?.length} steps`
                            : "Details"}
                      </span>
                      <ChevronRightIcon className="size-3.5 shrink-0 text-faint" />
                    </span>
                  </div>
                </div>
                </button>
              </article>

              {/* THUMB-ZONE UBER ACTION DOCK: Live Countdown Accept + Divert / Skip */}
              <div className="space-y-2.5 pt-1 pb-[env(safe-area-inset-bottom,0px)]">
                {acceptError && (
                  <p
                    role="alert"
                    className="rounded-xl bg-destructive-muted px-3.5 py-2.5 text-xs font-medium text-destructive ring-1 ring-destructive/25"
                  >
                    {acceptError}
                  </p>
                )}
                <Button
                  type="button"
                  variant="brand"
                  disabled={isAcceptingOffer || isDecliningOffer}
                  onClick={() => void handleAccept(currentOffer)}
                  className="relative min-h-14 w-full overflow-hidden rounded-xl bg-brand/75 text-base font-semibold text-brand-foreground hover:bg-brand/85 transition-transform duration-150 ease-out motion-safe:active:scale-[0.98]"
                >
                  {/* Uber-style GPU-only live countdown sweep inside Accept CTA */}
                  <span
                    aria-hidden="true"
                    className="pointer-events-none absolute inset-0 origin-left bg-brand transition-transform duration-1000 ease-linear"
                    style={{ transform: `scaleX(${progressRatio})` }}
                  />
                  <span className="relative z-10 inline-flex items-center gap-2">
                    <CheckIcon className="size-5 shrink-0" />
                    <span>{isAcceptingOffer ? "Accepting…" : currentOfferAcceptLabel}</span>
                  </span>
                </Button>

                <div className="grid grid-cols-2 gap-2.5">
                  <Button
                    type="button"
                    variant="tactile-soft"
                    disabled={isAcceptingOffer || isDecliningOffer}
                    onClick={() => {
                      setDeclineOpenOfferId(null)
                      setDeclineErrorForCurrent(null)
                      setDivertSearch("")
                      setDivertNote("")
                      setDivertOpen(true)
                    }}
                    className="min-h-12 min-w-0 gap-2 rounded-xl text-sm font-semibold text-title transition-transform duration-150 ease-out motion-safe:active:scale-[0.97]"
                  >
                    <UsersIcon className="size-4 shrink-0" />
                    <span className="truncate">Divert</span>
                  </Button>

                  {isCurrentServerJobOffer ? (
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={isAcceptingOffer || isDecliningOffer}
                      aria-expanded={declineOpen}
                      aria-controls={declinePanelId}
                      onClick={() => {
                        setDeclineOpenOfferId((prev) =>
                          prev === currentOffer.id ? null : currentOffer.id
                        )
                        setDeclineErrorForCurrent(null)
                      }}
                      className={cn(
                        "min-h-12 min-w-0 gap-2 rounded-xl text-sm font-semibold transition-transform duration-150 ease-out motion-safe:active:scale-[0.97]",
                        declineOpen
                          ? "bg-panel text-title ring-1 ring-foreground/25"
                          : "text-muted-foreground hover:text-title"
                      )}
                    >
                      <XIcon className="size-4 shrink-0" />
                      <span className="truncate">Can&apos;t Take</span>
                    </Button>
                  ) : (
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={isAcceptingOffer}
                      onClick={() => handleSkip(currentOffer, false)}
                      className="min-h-12 min-w-0 gap-2 rounded-xl text-sm font-medium text-muted-foreground hover:text-title transition-transform duration-150 ease-out motion-safe:active:scale-[0.97]"
                    >
                      <XIcon className="size-4 shrink-0" />
                      <span className="truncate">Skip</span>
                    </Button>
                  )}
                </div>

                {isCurrentServerJobOffer && declineOpen && (
                  <form
                    id={declinePanelId}
                    onSubmit={(event) => void handleDeclineServerOffer(currentOffer, event)}
                    className="min-w-0 max-w-full space-y-3 rounded-xl border border-border bg-panel p-3.5"
                    aria-label="Can't take job — decline and return for reallocation"
                  >
                    <div className="flex min-w-0 items-center justify-between gap-2">
                      <p className="min-w-0 truncate text-sm font-semibold text-title">
                        Can&apos;t Take / Decline Job
                      </p>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        disabled={isDecliningOffer}
                        aria-label="Close decline panel"
                        onClick={() => {
                          setDeclineOpenOfferId(null)
                          setDeclineErrorForCurrent(null)
                        }}
                      >
                        <XIcon className="size-3.5" />
                      </Button>
                    </div>

                    <div
                      className="flex min-w-0 flex-wrap gap-1.5"
                      role="group"
                      aria-label="Quick decline reasons"
                    >
                      {DECLINE_REASON_CHIPS.map((chip) => {
                        const selected = declineReason.trim() === chip
                        return (
                          <button
                            key={chip}
                            type="button"
                            disabled={isDecliningOffer}
                            aria-pressed={selected}
                            onClick={() => setDeclineReasonForCurrent(chip)}
                            className={cn(
                              "min-h-8 max-w-full rounded-lg px-2.5 py-1 text-left text-xs font-medium whitespace-normal transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:pointer-events-none disabled:opacity-50",
                              selected
                                ? "bg-primary text-primary-foreground"
                                : "bg-background text-foreground ring-1 ring-border hover:bg-chip"
                            )}
                          >
                            {chip}
                          </button>
                        )
                      })}
                    </div>

                    <div className="min-w-0 space-y-1.5">
                      <label
                        htmlFor={declineReasonInputId}
                        className="block text-xs font-medium text-muted-foreground"
                      >
                        Reason
                      </label>
                      <Input
                        id={declineReasonInputId}
                        type="text"
                        value={declineReason}
                        disabled={isDecliningOffer}
                        maxLength={500}
                        placeholder="Briefly explain why you can't take this job…"
                        className="h-10 w-full min-w-0 bg-background text-base sm:text-sm"
                        onChange={(event) => setDeclineReasonForCurrent(event.target.value)}
                      />
                    </div>

                    {declineError && (
                      <div
                        role="alert"
                        className="flex min-w-0 items-start gap-2 rounded-lg border border-destructive/25 bg-destructive-muted px-3 py-2 text-xs text-destructive"
                      >
                        <CircleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                        <p className="min-w-0 break-words leading-snug">{declineError}</p>
                      </div>
                    )}

                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      <Button
                        type="submit"
                        variant="destructive"
                        size="lg"
                        disabled={isDecliningOffer || isAcceptingOffer}
                        className="min-h-10 min-w-0 flex-1 whitespace-normal text-center"
                      >
                        {isDecliningOffer ? (
                          <>
                            <Loader2Icon className="size-4 shrink-0 animate-spin" />
                            <span>Declining…</span>
                          </>
                        ) : (
                          <span>Confirm Decline &amp; Reassign</span>
                        )}
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="lg"
                        disabled={isDecliningOffer}
                        onClick={() => {
                          setDeclineOpenOfferId(null)
                          setDeclineErrorForCurrent(null)
                        }}
                        className="min-h-10 shrink-0"
                      >
                        Cancel
                      </Button>
                    </div>
                  </form>
                )}
              </div>
            </section>
          ) : (
            /* STATE 4: QUEUE CLEARED — SHIFT SUMMARY & REPLAY */
            <section aria-label="All pager pings handled" className="space-y-4">
              <div className="flex flex-col items-center rounded-xl bg-panel px-5 py-8 text-center">
                <span className="inline-flex size-11 items-center justify-center rounded-xl bg-success-muted text-success">
                  <CircleCheckIcon className="size-5" />
                </span>
                <h1 className="mt-3 text-lg font-semibold text-title">All urgent pings handled</h1>
                <p className="mt-1 max-w-xs text-sm text-pretty text-muted-foreground">
                  You&apos;re caught up. Standing by on call for the next urgent dispatch.
                </p>

                <div className="mt-5 grid w-full grid-cols-3 divide-x divide-border/60 rounded-lg bg-background ring-1 ring-border/60">
                  <div className="px-2 py-2.5">
                    <p className="font-mono text-base font-semibold text-success tabular-nums">
                      {acceptedCount}
                    </p>
                    <p className="text-[11px] text-muted-foreground">Accepted</p>
                  </div>
                  <div className="px-2 py-2.5">
                    <p className="font-mono text-base font-semibold text-title tabular-nums">
                      {divertedCount}
                    </p>
                    <p className="text-[11px] text-muted-foreground">Diverted</p>
                  </div>
                  <div className="px-2 py-2.5">
                    <p className="font-mono text-base font-semibold text-muted-foreground tabular-nums">
                      {passedCount}
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {declinedCount > 0 && skippedCount === 0
                        ? "Declined"
                        : declinedCount > 0
                          ? "Declined / Skipped"
                          : "Skipped"}
                    </p>
                  </div>
                </div>

                <div className="mt-4 flex w-full gap-2">
                  <Button
                    type="button"
                    variant="tactile-soft"
                    onClick={handleResetDemoQueue}
                    className="min-h-11 flex-1 gap-1.5"
                  >
                    <RefreshIcon className="size-4 shrink-0" />
                    <span>Replay Pings</span>
                  </Button>
                  <Button
                    type="button"
                    variant="brand"
                    render={<Link href={backHref} />}
                    className="min-h-11 flex-1 gap-1.5"
                  >
                    <span>Open {backLabel}</span>
                    <ArrowRightIcon className="size-4 shrink-0" />
                  </Button>
                </div>
              </div>

              {outcomes.length > 0 && (
                <div className="space-y-2">
                  <h2 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                    Recent Pager Log
                  </h2>
                  <ul role="list" className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel">
                    {outcomes.map((item) => (
                      <li
                        key={`${item.offer.id}-${item.at}`}
                        className="flex items-center justify-between gap-3 px-4 py-3"
                      >
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-medium text-title">
                            {item.offer.title}
                          </p>
                          <p className="truncate text-xs text-muted-foreground">
                            {item.action === "diverted"
                              ? `Diverted to ${item.divertedTo}${item.divertNote ? ` · "${item.divertNote}"` : ""}`
                              : item.action === "accepted"
                                ? `Accepted · ${item.offer.payoutLabel}`
                                : item.action === "declined"
                                  ? `Returned to ${item.handedTo ?? "operations"} for reallocation`
                                  : "Skipped back to pool"}
                          </p>
                        </div>
                        <Badge
                          variant={
                            item.action === "accepted"
                              ? "success"
                              : item.action === "diverted" || item.action === "declined"
                                ? "warning"
                                : "secondary"
                          }
                          className="shrink-0 rounded-md capitalize"
                        >
                          {item.action}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}
        </div>
      </main>

      {/* FULL OFFER BRIEF, ACCESS & STEPS DRAWER (Opened on card tap — timer paused) */}
      <VendorBottomDrawer
        open={Boolean(detailsOpen && currentOffer)}
        onOpenChange={setDetailsOpen}
        title={currentOffer?.title ?? "Dispatch Details"}
        description={
          currentOffer
            ? `${currentOffer.refCode} · ${currentOffer.locationLine}${isLiveAssessment ? "" : " · Timer paused"}`
            : undefined
        }
        footer={
          currentOffer ? (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="brand"
                disabled={isAcceptingOffer || isDecliningOffer}
                onClick={() => void handleAccept(currentOffer)}
                className="min-h-11 flex-1 gap-1.5 font-semibold sm:min-h-9"
              >
                <CheckIcon className="size-4 shrink-0" />
                <span>{isAcceptingOffer ? "Accepting…" : currentOfferAcceptLabel}</span>
              </Button>
              <Button
                type="button"
                variant="tactile-soft"
                onClick={() => {
                  setDetailsOpen(false)
                  setDivertSearch("")
                  setDivertNote("")
                  setDivertOpen(true)
                }}
                className="min-h-11 gap-1.5 px-4 sm:min-h-9"
              >
                <UsersIcon className="size-4 shrink-0" />
                <span>Divert</span>
              </Button>
            </div>
          ) : undefined
        }
      >
        {currentOffer && (
          <div className="space-y-5">
            {/* Critical Guardrail / Already Checked */}
            {currentOffer.guardrail && (
              <div className="flex items-start gap-2.5 rounded-xl bg-destructive-muted px-3.5 py-3 text-xs text-pretty ring-1 ring-destructive/20">
                <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-destructive" />
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="font-semibold text-destructive">Important before arrival</p>
                  <p className="leading-relaxed text-foreground">{currentOffer.guardrail}</p>
                </div>
              </div>
            )}

            {/* Situation Brief */}
            {(currentOffer.caseRecord?.summary || currentOffer.job?.notes) && (
              <section className="space-y-1.5">
                <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Brief
                </h3>
                <p className="text-sm leading-relaxed text-pretty text-foreground">
                  {currentOffer.caseRecord?.summary ?? currentOffer.job?.notes}
                </p>
              </section>
            )}

            {/* Unit Access & Arrival Details */}
            <section className="space-y-2 border-t border-border/60 pt-4">
              <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                Location &amp; Access
              </h3>
              <div className="divide-y divide-border/60 overflow-hidden rounded-xl bg-panel text-xs">
                <div className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                  <span className="text-muted-foreground">Unit</span>
                  <span className="font-medium text-title">
                    {currentOffer.unit?.name ?? currentOffer.locationLine}
                  </span>
                </div>
                {currentOffer.unit?.locationInBuilding && (
                  <div className="flex items-start justify-between gap-3 px-3.5 py-2.5">
                    <span className="shrink-0 text-muted-foreground">In building</span>
                    <span className="text-right font-medium text-title">
                      {currentOffer.unit.locationInBuilding}
                    </span>
                  </div>
                )}
                {currentOffer.arrivalLine && (
                  <div className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                    <span className="text-muted-foreground">Guest / Window</span>
                    <span className="font-medium text-title tabular-nums">
                      {currentOffer.arrivalLine}
                    </span>
                  </div>
                )}
                <div className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                  <span className="text-muted-foreground">Entry access</span>
                  <span className="font-mono font-semibold text-title tabular-nums">
                    {currentOffer.doorCode ?? "Key box / Partner key"}
                  </span>
                </div>
                {currentOffer.primaryLock && (
                  <div className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                    <span className="text-muted-foreground">Smart lock</span>
                    <span className="font-mono font-semibold text-destructive tabular-nums">
                      {currentOffer.primaryLock.name}
                      {currentOffer.primaryLock.batteryLevel !== null
                        ? ` · ${currentOffer.primaryLock.batteryLevel}%`
                        : ""}
                    </span>
                  </div>
                )}
              </div>
            </section>

            {/* Scope / Action Steps Preview */}
            {((currentOffer.caseRecord?.tasks.length ?? 0) > 0 ||
              (currentOffer.job?.checklist?.length ?? 0) > 0) && (
              <section className="space-y-2 border-t border-border/60 pt-4">
                <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Expected Steps On Site
                </h3>
                <ol className="space-y-1.5 rounded-xl bg-panel p-2">
                  {(
                    currentOffer.caseRecord?.tasks.map((t) => ({
                      id: t.id,
                      label: t.title,
                      meta: `${t.team} · Due ${t.dueLabel}`,
                    })) ??
                    currentOffer.job?.checklist?.map((c, idx) => ({
                      id: String(idx),
                      label: c.label,
                      meta: undefined,
                    })) ??
                    []
                  ).map((step, idx) => (
                    <li
                      key={step.id}
                      className="flex items-start gap-2.5 rounded-lg bg-background px-3.5 py-2.5 ring-1 ring-border/60"
                    >
                      <span className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-md bg-panel font-mono text-[11px] font-semibold text-title tabular-nums">
                        {idx + 1}
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm leading-snug font-medium text-pretty text-title">
                          {step.label}
                        </p>
                        {step.meta && (
                          <p className="mt-0.5 text-xs text-muted-foreground">{step.meta}</p>
                        )}
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            )}
          </div>
        )}
      </VendorBottomDrawer>

      {/* DIVERT TO KNOWN COLLEAGUE / PARTNER POPUP DRAWER */}
      <VendorBottomDrawer
        open={divertOpen}
        onOpenChange={setDivertOpen}
        title="Divert to someone you know"
        description={
          currentOffer
            ? `${currentOffer.refCode} · ${currentOffer.unit?.name ?? currentOffer.locationLine}${isLiveAssessment ? "" : " · Timer paused"}`
            : undefined
        }
      >
        <div className="space-y-4">
          {/* Quick search + optional handoff note */}
          <div className="space-y-2.5">
            <div className="relative">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-faint" />
              <Input
                value={divertSearch}
                onChange={(e) => setDivertSearch(e.target.value)}
                placeholder={
                  role === "technician"
                    ? "Search technicians or on-call field ops…"
                    : "Search trusted cleaners or partners…"
                }
                aria-label="Search person to divert task to"
                className="h-11 rounded-xl bg-panel pl-9 text-base sm:h-9 sm:text-sm dark:bg-panel"
              />
            </div>

            <Input
              value={divertNote}
              onChange={(e) => setDivertNote(e.target.value)}
              placeholder="Optional handoff note…"
              aria-label="Optional handoff note"
              className="h-11 rounded-xl bg-panel text-base sm:h-9 sm:text-sm dark:bg-panel"
            />
          </div>

          {/* Trusted Colleague & Partner Roster */}
          <div className="space-y-2">
            <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
              {role === "technician" ? "Known Technicians & Field Ops" : "Known Cleaners & Partners"}
            </h3>

            {divertContacts.length === 0 ? (
              <p className="rounded-xl bg-panel px-4 py-6 text-center text-xs text-muted-foreground">
                No matching colleagues found. Try clearing your search.
              </p>
            ) : (
              <ul role="list" className="space-y-2 rounded-xl bg-panel p-2">
                {divertContacts.map((contact) => (
                  <li key={contact.id}>
                    <button
                      type="button"
                      onClick={() => handleDivertToContact(contact)}
                      className="flex min-h-14 w-full items-center gap-3 rounded-lg bg-background px-3.5 py-2.5 text-left ring-1 ring-border/60 transition-transform duration-150 ease-out outline-none hover:bg-panel/80 focus-visible:ring-2 focus-visible:ring-ring/30 motion-safe:active:scale-[0.99]"
                    >
                      <span
                        className={cn(
                          "relative inline-flex size-9 shrink-0 items-center justify-center rounded-lg font-mono text-xs font-semibold",
                          contact.availableNow
                            ? "bg-brand-muted text-title"
                            : "bg-panel text-muted-foreground"
                        )}
                      >
                        {getInitials(contact.name)}
                        <span
                          aria-hidden="true"
                          className={cn(
                            "absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full ring-2 ring-background",
                            contact.availableNow ? "bg-success" : "bg-faint"
                          )}
                        />
                      </span>

                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-sm font-semibold text-title">
                            {contact.name}
                          </span>
                          <Badge variant="secondary" className="h-4 shrink-0 rounded-md px-1.5 text-[10px]">
                            {contact.city}
                          </Badge>
                        </div>
                        <p className="mt-0.5 truncate text-xs text-muted-foreground">
                          {contact.role}
                        </p>
                        <p className="mt-0.5 truncate font-mono text-[11px] text-faint">
                          {contact.availableNow ? `Online · ${contact.etaLabel}` : contact.availability}
                        </p>
                      </div>

                      <span className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-panel px-2.5 py-1.5 text-xs font-semibold text-title">
                        <ShareIcon className="size-3.5 shrink-0" />
                        <span>Send</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </VendorBottomDrawer>

      {/* ACCEPTED TICKET & MULTIMEDIA PROOF DRAWER */}
      <VendorTicketDrawer
        open={Boolean(ticketTarget)}
        onOpenChange={(open) => {
          if (!open) setTicketTarget(null)
        }}
        role={role}
        authorName={activeVendorAuthorName}
        vendorActor={selectedVendorActor}
        caseRecord={activeTicketCase}
        job={activeTicketLinkedJob}
        unit={activeTicketUnit}
        onPrimaryComplete={
          activeTicketLinkedJob
            ? !isJobDone(activeTicketLinkedJob) && !isQuoteOrHoldBlocked(activeTicketLinkedJob)
              ? async (payload) => {
                  const renderedOfferGeneration =
                    payload?.offerGeneration !== undefined
                      ? payload.offerGeneration
                      : activeTicketLinkedJob.plannerManaged
                        ? (activeTicketLinkedJob.offerGeneration ?? null)
                        : undefined
                  const ok = await completeJob(activeTicketLinkedJob.jobId, payload?.note, {
                    files: payload?.files,
                    actorOverride: selectedVendorActor,
                    ...(renderedOfferGeneration !== undefined
                      ? { offerGeneration: renderedOfferGeneration }
                      : {}),
                    startedAt:
                      payload && "startedAt" in payload
                        ? payload.startedAt
                        : (activeTicketLinkedJob.startedAt ?? null),
                    onResult: payload?.onResult,
                  })
                  if (ok) {
                    setAcceptedSpotlight(null)
                    setOfferTransitionKey((k) => k + 1)
                  }
                  return ok
                }
              : undefined
            : activeTicketCase
              ? () => {
                  updateCaseStatus(activeTicketCase.id, "resolved")
                  setAcceptedSpotlight(null)
                  setOfferTransitionKey((k) => k + 1)
                }
              : undefined
        }
      />
    </div>
  )
}
