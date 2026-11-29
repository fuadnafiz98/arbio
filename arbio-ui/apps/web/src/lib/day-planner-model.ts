import type {
  ArbioUnit,
  CaseRecord,
  DevPersona,
  FieldJob,
  Reservation,
  SmartLockDevice,
} from "@/data/types"
import type {
  DependencyLink,
  OperationsPlanItem,
  OperationsPlanResponse,
  PlannerBuildingGroup,
  PlannerRoomRow,
  PlannerWorkSlot,
  PlannerWorkerSummary,
  ReadinessLevel,
  ServerTicketRecord,
  SlotDispatchStage,
  VacancyState,
} from "@/lib/peak-season-types"

export interface DayPlannerModelInput {
  units: ArbioUnit[]
  reservations: Reservation[]
  jobs: FieldJob[]
  cases: CaseRecord[]
  smartLocks: SmartLockDevice[]
  personas: DevPersona[]
  plan: OperationsPlanResponse | null
  serverTickets: ServerTicketRecord[]
  targetDate?: string
}

export interface DayPlannerStats {
  totalBuildings: number
  totalRooms: number
  sameDayTurnovers: number
  confirmedVacant: number
  plannedSlots: number
  releasedOrAssigned: number
  blockedOrAtRisk: number
  standaloneHandovers: number
  teamDecisions: number
}

export interface DayPlannerModel {
  targetDate: string
  buildings: PlannerBuildingGroup[]
  workers: PlannerWorkerSummary[]
  standaloneHandovers: ServerTicketRecord[]
  teamDecisions: ServerTicketRecord[]
  openServerTickets: ServerTicketRecord[]
  stats: DayPlannerStats
}

const SATISFIED_STATUSES = new Set([
  "complete",
  "completed",
  "proven",
  "closed",
  "finished",
])

const CLOSED_TICKET_STATUSES = new Set([
  "proven",
  "closed",
  "cancelled",
  "canceled",
])

const NON_OPEN_TICKET_STATUSES = new Set([
  "proven",
  "closed",
  "cancelled",
  "canceled",
  "complete",
  "completed",
  "resolved",
])

const CHECKED_OUT_STATES = new Set([
  "post_checkout",
  "checked_out",
  "completed",
  "departed",
])

const IN_HOUSE_STATES = new Set([
  "in_house",
  "during_stay",
  "checked_in",
])

const CANCELLED_RESERVATION_STATES = new Set([
  "cancelled",
  "canceled",
  "declined",
  "void",
])

const OFFLINE_LOCK_STATUSES = new Set([
  "offline",
  "disconnected",
  "unreachable",
  "error",
  "fault",
])

const WORKER_ASSIGNED_STAGES = new Set<SlotDispatchStage>([
  "released",
  "assigned",
  "pinned",
])

const SLOT_KIND_ORDER: Record<PlannerWorkSlot["kind"], number> = {
  repair: 0,
  turnover: 1,
  prearrival: 2,
  neglected_work: 3,
  handover: 4,
}

const READINESS_ORDER: Record<ReadinessLevel, number> = {
  blocked: 0,
  at_risk: 1,
  in_progress: 2,
  ready: 3,
  no_arrival: 4,
}

type UnitWithOptionalBuildingRefs = ArbioUnit & {
  parentPmsId?: string | null
  building_id?: string | null
}

function normalizeToken(value: string | null | undefined): string {
  return (value ?? "").trim().toLowerCase()
}

function readNonEmptyString(value: unknown): string | null {
  if (typeof value !== "string") return null
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

function synthesizeUnitFromPlanItems(
  unitId: string,
  items: OperationsPlanItem[],
): ArbioUnit {
  const unitName =
    items
      .map((item) => readNonEmptyString(item.unit_name))
      .find((value): value is string => value !== null) ?? unitId
  const city =
    items
      .map((item) => readNonEmptyString(item.city))
      .find((value): value is string => value !== null) ?? ""

  return {
    resourceId: unitId,
    name: unitName,
    headline: "",
    sku: "",
    city,
    propertyName: "",
    buildingName: "",
    address: city,
    bedrooms: 0,
    bathrooms: 0,
    maxOccupancy: 0,
    avgRating: 0,
    floor: 0,
    area: 0,
    locationInBuilding: "",
    maxPetsAllowed: 0,
    wifi: null,
    checkInSteps: [],
    lockIds: [],
    amenities: [],
    houseRules: {},
    operationalNotes: "",
  }
}

function isSatisfiedStatus(status: string | null | undefined): boolean {
  return SATISFIED_STATUSES.has(normalizeToken(status))
}

function isCancelledReservation(reservation: Reservation): boolean {
  return CANCELLED_RESERVATION_STATES.has(normalizeToken(reservation.lifecycleState))
}

function isCheckedOutState(lifecycleState: string | null | undefined): boolean {
  return CHECKED_OUT_STATES.has(normalizeToken(lifecycleState))
}

function isInHouseState(lifecycleState: string | null | undefined): boolean {
  return IN_HOUSE_STATES.has(normalizeToken(lifecycleState))
}

function datePart(value: string | null | undefined): string {
  return (value ?? "").trim().slice(0, 10)
}

function proofEntriesSatisfyType(proof: unknown, proofType: string | null | undefined): boolean {
  if (proof == null) return false
  const required = normalizeToken(proofType)
  if (typeof proof === "boolean") return proof
  if (typeof proof === "string") {
    if (required === "photo") return /\/api\/v1\/(uploads|ui\/media)\/|^https?:\/\//i.test(proof.trim())
    return proof.trim().length > 0
  }
  const entries: unknown[] = Array.isArray(proof) ? proof : [proof]
  if (entries.length === 0) return false
  for (const entry of entries) {
    if (entry == null) continue
    if (typeof entry === "string") {
      if (required === "photo") {
        if (/\/api\/v1\/(uploads|ui\/media)\/|^https?:\/\//i.test(entry.trim())) return true
      } else if (entry.trim().length > 0) {
        return true
      }
      continue
    }
    if (typeof entry !== "object") continue
    const rec = entry as Record<string, unknown>
    const kind = normalizeToken(typeof rec.kind === "string" ? rec.kind : "")
    if (required === "photo") {
      const hasUrl = typeof rec.url === "string" && rec.url.trim().length > 0
      const hasUrls =
        Array.isArray(rec.urls) &&
        rec.urls.some((u) => typeof u === "string" && u.trim().length > 0)
      if ((kind === "photo" || kind === "" || kind === "image") && (hasUrl || hasUrls)) {
        return true
      }
    } else if (required === "staff_note") {
      const note =
        typeof rec.note === "string"
          ? rec.note.trim()
          : typeof rec.text === "string"
            ? rec.text.trim()
            : ""
      if (note.length > 0 && (kind === "staff_note" || kind === "" || kind === "note")) {
        return true
      }
    } else if (required === "reading" || required === "device_reading") {
      if (kind === "reading" || kind === "device_reading" || rec.value != null || rec.matched === true) {
        return true
      }
    } else if (Object.keys(rec).length > 0) {
      return true
    }
  }
  return false
}

function hasVerifiedProofForSlot(params: {
  stage: SlotDispatchStage
  ticketStatus: string | null | undefined
  proofType: string | null | undefined
  proof: unknown
  proofLogs?: FieldJob["proofLogs"]
}): boolean {
  const statusToken = normalizeToken(params.ticketStatus)
  const serverCompleted =
    params.stage === "completed" ||
    statusToken === "proven" ||
    statusToken === "closed" ||
    statusToken === "complete"
  if (!serverCompleted) return false

  if (proofEntriesSatisfyType(params.proof, params.proofType)) {
    return true
  }

  const required = normalizeToken(params.proofType)
  const logs = params.proofLogs ?? []
  if (required === "photo") {
    return logs.some((log) =>
      (log.attachments ?? []).some((att) => att.kind === "image" && Boolean(att.url?.trim())),
    )
  }
  if (required === "staff_note") {
    return logs.some((log) => Boolean(log.text?.trim()))
  }
  if (!required) {
    return logs.length > 0
  }
  return false
}

function extractTimeLabel(value: string | null | undefined): string | null {
  const raw = (value ?? "").trim()
  if (!raw) return null
  const isoMatch = raw.match(/T(\d{2}:\d{2})/)
  if (isoMatch?.[1]) return isoMatch[1]
  const clockMatch = raw.match(/^(\d{1,2}:\d{2})/)
  if (clockMatch?.[1]) return clockMatch[1]
  return raw
}

function resolveRawStage(normalized: string): SlotDispatchStage | null {
  switch (normalized) {
    case "pending":
    case "planned":
    case "not_started":
      return "planned_slot"
    case "offered":
    case "released":
      return "released"
    case "accepted":
    case "assigned":
      return "assigned"
    case "in_progress":
    case "started":
    case "pinned":
      return "pinned"
    case "awaiting_proof":
    case "done_claimed":
      return "awaiting_proof"
    case "complete":
    case "completed":
    case "proven":
    case "closed":
    case "finished":
      return "completed"
    case "blocked":
    case "declined":
    case "escalated":
      return "blocked"
    default:
      return null
  }
}

/**
 * Maps an authoritative server plan item status (and optional ticket status)
 * into a UI dispatch stage, keeping "pending" strictly distinct as "planned_slot".
 */
export function mapPlanStatusToStage(
  status: string,
  ticketStatus?: string | null,
): SlotDispatchStage {
  const primary = normalizeToken(status)
  const secondary = normalizeToken(ticketStatus)

  const primaryStage = resolveRawStage(primary)
  if (primaryStage) {
    // Never upgrade a "pending" planned_slot into released/assigned.
    if (
      primaryStage !== "planned_slot" &&
      primaryStage !== "blocked" &&
      primaryStage !== "completed"
    ) {
      if (secondary === "awaiting_proof" || secondary === "done_claimed") {
        return "awaiting_proof"
      }
      if (secondary === "proven" || secondary === "closed" || secondary === "complete") {
        return "completed"
      }
      if (secondary === "blocked") {
        return "blocked"
      }
    }
    return primaryStage
  }

  const secondaryStage = resolveRawStage(secondary)
  if (secondaryStage) {
    return secondaryStage
  }

  return "planned_slot"
}

function mapSlotKindFromPlanItem(
  item: OperationsPlanItem,
  matchingTicket?: ServerTicketRecord,
  matchingJob?: FieldJob,
): PlannerWorkSlot["kind"] {
  const kind = normalizeToken(item.kind)
  if (kind === "repair" || kind === "maintenance") return "repair"
  if (kind === "turnover" || kind === "clean" || kind === "cleaning") return "turnover"
  if (kind === "prearrival" || kind === "pre_arrival" || kind === "pre-arrival") {
    return "prearrival"
  }
  if (kind === "neglected_work" || kind === "neglected") return "neglected_work"
  if (kind === "handover") return "handover"

  if (normalizeToken(matchingTicket?.type) === "handover") return "handover"
  if (normalizeToken(matchingJob?.department) === "maintenance") return "repair"
  return "turnover"
}

function mapSlotKindFromJob(
  job: FieldJob,
  hasDeparture: boolean,
  matchingTicket?: ServerTicketRecord,
): PlannerWorkSlot["kind"] {
  if (normalizeToken(matchingTicket?.type) === "handover") return "handover"
  const ticketKind = normalizeToken(matchingTicket?.kind)
  if (ticketKind === "neglected_work" || ticketKind === "neglected") return "neglected_work"
  if (ticketKind === "prearrival" || ticketKind === "pre_arrival") return "prearrival"
  if (ticketKind === "turnover") return "turnover"
  if (ticketKind === "repair" || ticketKind === "maintenance") return "repair"

  const department = normalizeToken(job.department)
  if (department === "maintenance") return "repair"
  if (department === "housekeeping") return hasDeparture ? "turnover" : "prearrival"
  return "turnover"
}

function mapDependencyKind(
  planItem?: OperationsPlanItem,
  ticket?: ServerTicketRecord,
  job?: FieldJob,
): DependencyLink["kind"] {
  const ticketType = normalizeToken(ticket?.type)
  if (ticketType === "decision") return "decision"
  if (ticketType === "handover") return "handover"

  const planKind = normalizeToken(planItem?.kind)
  if (planKind === "repair" || planKind === "maintenance") return "repair"
  if (
    planKind === "turnover" ||
    planKind === "prearrival" ||
    planKind === "pre_arrival" ||
    planKind === "clean" ||
    planKind === "cleaning"
  ) {
    return "clean"
  }
  if (planKind === "handover") return "handover"

  const ticketKind = normalizeToken(ticket?.kind)
  if (ticketKind === "repair" || ticketKind === "maintenance") return "repair"
  if (
    ticketKind === "turnover" ||
    ticketKind === "prearrival" ||
    ticketKind === "clean" ||
    ticketKind === "cleaning" ||
    ticketKind === "housekeeping"
  ) {
    return "clean"
  }

  const department = normalizeToken(job?.department)
  if (department === "maintenance") return "repair"
  if (department === "housekeeping") return "clean"

  return "other"
}

function resolveDependencyLinks(
  depIds: number[],
  selfTicketId: number | null,
  planItemByTicketId: Map<number, OperationsPlanItem>,
  ticketById: Map<number, ServerTicketRecord>,
  jobByTicketId: Map<number, FieldJob>,
): DependencyLink[] {
  const seen = new Set<number>()
  const links: DependencyLink[] = []

  for (const depId of depIds) {
    if (depId === selfTicketId || seen.has(depId)) continue
    seen.add(depId)

    const planItem = planItemByTicketId.get(depId)
    const ticket = ticketById.get(depId)
    const job = jobByTicketId.get(depId)

    const status =
      planItem?.status ??
      ticket?.status ??
      job?.rawStatus ??
      job?.status ??
      "unknown"

    const satisfied =
      isSatisfiedStatus(status) ||
      isSatisfiedStatus(planItem?.ticket_status) ||
      isSatisfiedStatus(ticket?.status) ||
      isSatisfiedStatus(job?.rawStatus) ||
      isSatisfiedStatus(job?.status)

    const title = planItem?.title || ticket?.title || job?.name || `Ticket #${depId}`
    const kind = mapDependencyKind(planItem, ticket, job)

    links.push({
      ticketId: depId,
      title,
      kind,
      status,
      satisfied,
    })
  }

  return links
}

function slotTimeSortKey(slot: PlannerWorkSlot): string {
  return slot.plannedStart ?? slot.windowStart ?? slot.plannedEnd ?? slot.windowEnd ?? ""
}

function compareSlotsBase(a: PlannerWorkSlot, b: PlannerWorkSlot): number {
  const kindDiff = SLOT_KIND_ORDER[a.kind] - SLOT_KIND_ORDER[b.kind]
  if (kindDiff !== 0) return kindDiff

  const timeA = slotTimeSortKey(a)
  const timeB = slotTimeSortKey(b)
  if (timeA && timeB && timeA !== timeB) {
    return timeA.localeCompare(timeB)
  }
  if (timeA && !timeB) return -1
  if (!timeA && timeB) return 1

  const ticketA = a.ticketId ?? Number.MAX_SAFE_INTEGER
  const ticketB = b.ticketId ?? Number.MAX_SAFE_INTEGER
  if (ticketA !== ticketB) return ticketA - ticketB

  return a.id.localeCompare(b.id)
}

function sortSlotsInDependencyOrder(slots: PlannerWorkSlot[]): PlannerWorkSlot[] {
  if (slots.length <= 1) return [...slots]

  const hasPlan = slots.some((slot) => slot.sourcePlanItem)
  const priority = (slot: PlannerWorkSlot) => {
    if (slot.stage === "blocked") return 3
    if (slot.stage === "completed") return 2
    return slot.isArrivalCritical ? 0 : 1
  }
  const compareSlots = (a: PlannerWorkSlot, b: PlannerWorkSlot) =>
    (hasPlan ? priority(a) - priority(b) : 0) || compareSlotsBase(a, b)

  const byTicketId = new Map<number, PlannerWorkSlot>()
  for (const slot of slots) {
    if (slot.ticketId != null) {
      byTicketId.set(slot.ticketId, slot)
    }
  }

  const dependents = new Map<string, string[]>()
  const inDegree = new Map<string, number>()
  const slotById = new Map<string, PlannerWorkSlot>()

  for (const slot of slots) {
    slotById.set(slot.id, slot)
    dependents.set(slot.id, [])
    inDegree.set(slot.id, 0)
  }

  for (const slot of slots) {
    const addedParents = new Set<string>()
    for (const dep of slot.dependsOn) {
      const parentSlot = byTicketId.get(dep.ticketId)
      if (!parentSlot || parentSlot.id === slot.id || addedParents.has(parentSlot.id)) {
        continue
      }
      addedParents.add(parentSlot.id)
      dependents.get(parentSlot.id)?.push(slot.id)
      inDegree.set(slot.id, (inDegree.get(slot.id) ?? 0) + 1)
    }
  }

  const ready: PlannerWorkSlot[] = []
  for (const slot of slots) {
    if ((inDegree.get(slot.id) ?? 0) === 0) {
      ready.push(slot)
    }
  }
  ready.sort(compareSlots)

  const ordered: PlannerWorkSlot[] = []
  const visited = new Set<string>()

  while (ready.length > 0) {
    const current = ready.shift()
    if (!current || visited.has(current.id)) continue
    visited.add(current.id)
    ordered.push(current)

    const children = dependents.get(current.id) ?? []
    for (const childId of children) {
      const nextDegree = (inDegree.get(childId) ?? 1) - 1
      inDegree.set(childId, nextDegree)
      if (nextDegree === 0) {
        const childSlot = slotById.get(childId)
        if (childSlot && !visited.has(childSlot.id)) {
          ready.push(childSlot)
        }
      }
    }
    ready.sort(compareSlots)
  }

  // Defensive fallback if any cyclic dependency exists on server data.
  if (ordered.length < slots.length) {
    const remaining = slots
      .filter((s) => !visited.has(s.id))
      .sort(compareSlots)
    ordered.push(...remaining)
  }

  return ordered
}

function inferWorkerRoleFromText(
  ...parts: (string | null | undefined)[]
): PlannerWorkerSummary["role"] {
  const haystack = parts
    .filter((p): p is string => Boolean(p))
    .join(" ")
    .toLowerCase()

  if (
    haystack.includes("clean") ||
    haystack.includes("housekeep") ||
    haystack.includes("turnover")
  ) {
    return "cleaner"
  }
  if (
    haystack.includes("tech") ||
    haystack.includes("maint") ||
    haystack.includes("repair") ||
    haystack.includes("handyman") ||
    haystack.includes("plumb") ||
    haystack.includes("electr")
  ) {
    return "technician"
  }
  return "vendor"
}

function inferWorkerRoleFromSlot(slot: PlannerWorkSlot): PlannerWorkerSummary["role"] {
  if (slot.kind === "repair") return "technician"
  if (slot.kind === "turnover" || slot.kind === "prearrival") return "cleaner"
  return inferWorkerRoleFromText(slot.vendorName, slot.workerLabel)
}

function sortServerTickets(tickets: ServerTicketRecord[]): ServerTicketRecord[] {
  return [...tickets].sort((a, b) => {
    const bandA = a.rank_band ?? Number.MAX_SAFE_INTEGER
    const bandB = b.rank_band ?? Number.MAX_SAFE_INTEGER
    if (bandA !== bandB) return bandA - bandB

    const scoreA = a.rank_score ?? -1
    const scoreB = b.rank_score ?? -1
    if (scoreA !== scoreB) return scoreB - scoreA

    const dueA = a.due_at ?? ""
    const dueB = b.due_at ?? ""
    if (dueA && dueB && dueA !== dueB) return dueA.localeCompare(dueB)
    if (dueA && !dueB) return -1
    if (!dueA && dueB) return 1

    return a.id - b.id
  })
}

function buildReadinessSummary(params: {
  readiness: ReadinessLevel
  arrival: Reservation | null
  departure: Reservation | null
  vacancyState: VacancyState
  checkInDeadlineLabel: string | null
  slots: PlannerWorkSlot[]
  sensorAlerts: string[]
  hasOfflineLock: boolean
  hasRepairBeforeCleanDependency: boolean
  hasUnmetDependency: boolean
}): string {
  const {
    readiness,
    arrival,
    departure,
    vacancyState,
    checkInDeadlineLabel,
    slots,
    sensorAlerts,
    hasOfflineLock,
    hasRepairBeforeCleanDependency,
    hasUnmetDependency,
  } = params

  if (readiness === "blocked") {
    const blockedSlot = slots.find((s) => s.stage === "blocked")
    if (blockedSlot) {
      return blockedSlot.reason
        ? `${blockedSlot.title} blocked: ${blockedSlot.reason}`
        : `${blockedSlot.title} blocked`
    }
    if (hasOfflineLock) {
      return sensorAlerts[0] ?? "Smart lock offline ahead of arrival"
    }
    return "Blocked"
  }

  if (readiness === "at_risk") {
    const reasons: string[] = []
    if (vacancyState === "checkout_due") {
      reasons.push("Awaiting checkout")
    } else if (vacancyState === "occupied") {
      reasons.push("Unit currently occupied")
    }
    if (hasUnmetDependency) {
      reasons.push(
        hasRepairBeforeCleanDependency
          ? "Repair-before-clean dependency unmet"
          : "Unmet work dependency",
      )
    }
    const pendingCriticalCount = slots.filter(
      (s) =>
        s.isArrivalCritical &&
        (s.stage === "planned_slot" || s.stage === "released"),
    ).length
    if (pendingCriticalCount > 0) {
      reasons.push(
        pendingCriticalCount === 1
          ? "1 critical slot not yet accepted"
          : `${pendingCriticalCount} critical slots not yet accepted`,
      )
    }
    if (sensorAlerts.length > 0 && reasons.length === 0) {
      reasons.push(sensorAlerts[0] ?? "Lock alert")
    }
    return reasons.join(" · ") || "Arrival at risk"
  }

  if (readiness === "in_progress") {
    const activeSlots = slots.filter(
      (s) =>
        s.stage === "pinned" ||
        s.stage === "awaiting_proof" ||
        s.stage === "assigned",
    )
    if (activeSlots.length === 1 && activeSlots[0]) {
      const slot = activeSlots[0]
      if (slot.stage === "awaiting_proof") return `${slot.title} awaiting proof`
      if (slot.stage === "pinned") return `${slot.title} in progress`
      return `${slot.title} assigned`
    }
    return `${activeSlots.length} slots active`
  }

  if (readiness === "ready") {
    if (arrival && checkInDeadlineLabel) {
      return `Ready for ${checkInDeadlineLabel} check-in`
    }
    return "Ready for arrival"
  }

  if (vacancyState === "occupied") return "Occupied (mid-stay)"
  if (departure && vacancyState === "checkout_due") return "Checkout due · no arrival"
  if (departure && vacancyState === "confirmed_vacant") return "Checked out · no arrival"
  return "No same-day arrival"
}

/**
 * Design note: the planner view is computed by this one function from the records
 * passed in, with no fetching or component state, so its labels can be tested directly.
 * The grid is only as fresh as the records the caller last loaded.
 */
export function buildDayPlannerModel(input: DayPlannerModelInput): DayPlannerModel {
  const units = Array.isArray(input?.units) ? input.units : []
  const reservations = Array.isArray(input?.reservations) ? input.reservations : []
  const jobs = Array.isArray(input?.jobs) ? input.jobs : []
  const cases = Array.isArray(input?.cases) ? input.cases : []
  const smartLocks = Array.isArray(input?.smartLocks) ? input.smartLocks : []
  const personas = Array.isArray(input?.personas) ? input.personas : []
  const serverTickets = Array.isArray(input?.serverTickets) ? input.serverTickets : []
  const planItems = Array.isArray(input?.plan?.items) ? input.plan.items : []
  const hasAuthoritativePlan = planItems.length > 0 || (input?.plan?.runs?.length ?? 0) > 0

  const targetDate =
    (input?.targetDate && input.targetDate.trim().slice(0, 10)) ||
    input?.plan?.as_of?.slice(0, 10) ||
    new Date().toISOString().slice(0, 10)

  // Authoritative lookup indexes
  const reservationById = new Map<string, Reservation>()
  const reservationsByUnit = new Map<string, Reservation[]>()
  for (const reservation of reservations) {
    reservationById.set(reservation.resourceId, reservation)
    const list = reservationsByUnit.get(reservation.unitResourceId) ?? []
    list.push(reservation)
    reservationsByUnit.set(reservation.unitResourceId, list)
  }

  const lockById = new Map<string, SmartLockDevice>()
  for (const lock of smartLocks) {
    lockById.set(lock.resourceId, lock)
  }

  const ticketById = new Map<number, ServerTicketRecord>()
  for (const ticket of serverTickets) {
    ticketById.set(ticket.id, ticket)
  }

  const planItemByTicketId = new Map<number, OperationsPlanItem>()
  const planItemsByUnit = new Map<string, OperationsPlanItem[]>()
  for (const item of planItems) {
    planItemByTicketId.set(item.ticket_id, item)
    if (!item.unit_id) continue
    const list = planItemsByUnit.get(item.unit_id) ?? []
    list.push(item)
    planItemsByUnit.set(item.unit_id, list)
  }

  const jobByTicketId = new Map<number, FieldJob>()
  const jobsByUnit = new Map<string, FieldJob[]>()
  for (const job of jobs) {
    if (job.ticketId != null) {
      jobByTicketId.set(job.ticketId, job)
    }
    const list = jobsByUnit.get(job.unitResourceId) ?? []
    list.push(job)
    jobsByUnit.set(job.unitResourceId, list)
  }

  const casesByUnit = new Map<string, CaseRecord[]>()
  const casesByReservation = new Map<string, CaseRecord[]>()
  for (const caseRecord of cases) {
    const unitResourceIds = Array.isArray(caseRecord.unitResourceIds)
      ? caseRecord.unitResourceIds
      : []
    for (const unitId of unitResourceIds) {
      const list = casesByUnit.get(unitId) ?? []
      list.push(caseRecord)
      casesByUnit.set(unitId, list)
    }
    const reservationResourceIds = Array.isArray(caseRecord.reservationResourceIds)
      ? caseRecord.reservationResourceIds
      : []
    for (const reservationId of reservationResourceIds) {
      const list = casesByReservation.get(reservationId) ?? []
      list.push(caseRecord)
      casesByReservation.set(reservationId, list)
    }
  }

  // Ensure server-delivered plan rooms are never dropped even if not yet present in `units`
  const knownUnitIds = new Set<string>()
  const effectiveUnits: ArbioUnit[] = []
  for (const unit of units) {
    if (!unit?.resourceId || knownUnitIds.has(unit.resourceId)) continue
    knownUnitIds.add(unit.resourceId)
    effectiveUnits.push(unit)
  }
  for (const [unitId, unitItems] of planItemsByUnit.entries()) {
    if (!unitId || knownUnitIds.has(unitId)) continue
    knownUnitIds.add(unitId)
    effectiveUnits.push(synthesizeUnitFromPlanItems(unitId, unitItems))
  }

  const allSlots: PlannerWorkSlot[] = []
  const buildingRoomsMap = new Map<
    string,
    { buildingKey: string; buildingName: string; city: string; rooms: PlannerRoomRow[] }
  >()

  for (const unit of effectiveUnits) {
    const unitPlanItems = planItemsByUnit.get(unit.resourceId) ?? []
    const unitReservations = reservationsByUnit.get(unit.resourceId) ?? []
    const activeReservations = unitReservations.filter((r) => !isCancelledReservation(r))

    // 1. Identify same-day departure (preferring reservations belonging to this unit departing on targetDate;
    // never letting an earlier-reservation or other-unit row replace a current targetDate stay)
    let departure: Reservation | null = null
    for (const item of unitPlanItems) {
      if (item.departure_reservation_id) {
        const matched = reservationById.get(item.departure_reservation_id)
        if (
          matched &&
          matched.unitResourceId === unit.resourceId &&
          !isCancelledReservation(matched) &&
          datePart(matched.departureDate) === targetDate
        ) {
          departure = matched
          break
        }
      }
    }
    if (!departure) {
      departure =
        activeReservations.find((r) => datePart(r.departureDate) === targetDate) ?? null
    }
    if (!departure) {
      for (const item of unitPlanItems) {
        if (item.departure_reservation_id) {
          const matched = reservationById.get(item.departure_reservation_id)
          if (
            matched &&
            matched.unitResourceId === unit.resourceId &&
            !isCancelledReservation(matched) &&
            (datePart(matched.departureDate) ?? "") >= targetDate
          ) {
            departure = matched
            break
          }
        }
      }
    }

    // 2. Identify same-day / current arrival (strictly belonging to this unit, preferring targetDate
    // arrivals first, then upcoming >= targetDate; never letting an earlier or other-unit row replace it)
    let arrival: Reservation | null = null
    for (const item of unitPlanItems) {
      if (item.arrival_reservation_id) {
        const matched = reservationById.get(item.arrival_reservation_id)
        if (
          matched &&
          matched.unitResourceId === unit.resourceId &&
          !isCancelledReservation(matched) &&
          datePart(matched.arrivalDate) === targetDate
        ) {
          arrival = matched
          break
        }
      }
    }
    if (!arrival) {
      arrival =
        activeReservations.find((r) => datePart(r.arrivalDate) === targetDate) ?? null
    }
    if (!arrival) {
      let bestFutureArrival: Reservation | null = null
      for (const item of unitPlanItems) {
        if (item.arrival_reservation_id) {
          const matched = reservationById.get(item.arrival_reservation_id)
          const matchedDate = matched ? datePart(matched.arrivalDate) : null
          if (
            matched &&
            matched.unitResourceId === unit.resourceId &&
            !isCancelledReservation(matched) &&
            matchedDate !== null &&
            matchedDate >= targetDate
          ) {
            if (
              !bestFutureArrival ||
              matchedDate < (datePart(bestFutureArrival.arrivalDate) ?? "9999-99-99")
            ) {
              bestFutureArrival = matched
            }
          }
        }
      }
      arrival = bestFutureArrival
    }

    // Check for mid-stay guest in house without same-day departure
    const midStayReservation =
      activeReservations.find((r) => {
        if (r.resourceId === departure?.resourceId || r.resourceId === arrival?.resourceId) {
          return false
        }
        const arr = datePart(r.arrivalDate)
        const dep = datePart(r.departureDate)
        if (arr && dep && arr < targetDate && dep > targetDate) return true
        return isInHouseState(r.lifecycleState)
      }) ?? null

    // 3. Build work slots (preferring authoritative plan.items, falling back to unrepresented jobs)
    const representedTicketIds = new Set<number>()
    const rawSlots: PlannerWorkSlot[] = []

    for (const item of unitPlanItems) {
      representedTicketIds.add(item.ticket_id)
      const matchingJob = jobByTicketId.get(item.ticket_id)
      const matchingTicket = ticketById.get(item.ticket_id)
      const kind = mapSlotKindFromPlanItem(item, matchingTicket, matchingJob)
      const stage = mapPlanStatusToStage(
        item.status,
        item.ticket_status || matchingTicket?.status || null,
      )

      const depIds = [
        ...(Array.isArray(item.dependencies) ? item.dependencies : []),
        ...(Array.isArray(matchingTicket?.depends_on) ? matchingTicket.depends_on : []),
        ...(Array.isArray(matchingTicket?.blocked_by) ? matchingTicket.blocked_by : []),
      ]
      const dependsOn = resolveDependencyLinks(
        depIds,
        item.ticket_id,
        planItemByTicketId,
        ticketById,
        jobByTicketId,
      )
      const blockedByIds = dependsOn
        .filter((link) => !link.satisfied)
        .map((link) => link.ticketId)

      const caseId =
        matchingJob?.caseId ??
        (matchingTicket?.case_id != null ? String(matchingTicket.case_id) : null)

      const firstMatchingJobAssignee = Array.isArray(matchingJob?.assignees)
        ? matchingJob.assignees[0]
        : undefined
      const workerLabel =
        item.worker_name ||
        item.vendor_name ||
        matchingTicket?.owner_name ||
        firstMatchingJobAssignee ||
        null

      const isNeglectedWork = kind === "neglected_work"
      const isArrivalCritical =
        Boolean(item.arrival_reservation_id) ||
        (arrival !== null &&
          (kind === "turnover" || kind === "prearrival" || kind === "repair"))

      rawSlots.push({
        id: `plan-${item.ticket_id}`,
        ticketId: item.ticket_id,
        jobId: matchingJob?.jobId ?? null,
        caseId,
        unitId: unit.resourceId,
        kind,
        title: item.title,
        stage,
        planStatus: item.status,
        ticketStatus: item.ticket_status || matchingTicket?.status || item.status,
        windowStart: item.window_start,
        windowEnd: item.window_end,
        plannedStart: item.planned_start,
        plannedEnd: item.planned_end,
        durationMinutes: item.duration_minutes,
        workerLabel,
        vendorName: item.vendor_name ?? null,
        vendorId: item.vendor_id ?? matchingJob?.vendorId ?? null,
        workerId: item.worker_id ?? null,
        dependsOn,
        blockedByIds,
        reason: item.reason ?? null,
        reasonCode: item.reason_code ?? null,
        isArrivalCritical,
        isNeglectedWork,
        proofType: item.proof_type ?? matchingJob?.proofType ?? null,
        hasProof: hasVerifiedProofForSlot({
          stage,
          ticketStatus: item.ticket_status || matchingTicket?.status || item.status,
          proofType: item.proof_type ?? matchingJob?.proofType ?? null,
          proof: item.proof,
          proofLogs: matchingJob?.proofLogs,
        }),
        offerGeneration: item.offer_generation ?? matchingJob?.offerGeneration ?? null,
        readyAt: item.ready_at ?? null,
        model: item.model ?? null,
        updatedAt: item.updated_at ?? matchingTicket?.updated_at ?? null,
        sourcePlanItem: item,
        sourceJob: matchingJob,
        sourceTicket: matchingTicket,
      })
    }

    const unitJobs = jobsByUnit.get(unit.resourceId) ?? []
    if (!hasAuthoritativePlan) {
      for (const job of unitJobs) {
        if (job.ticketId != null && representedTicketIds.has(job.ticketId)) {
          continue
        }

        const matchingTicket = job.ticketId != null ? ticketById.get(job.ticketId) : undefined
        const jobDate = datePart(job.scheduledDate)
        const jobStatusToken = job.rawStatus || matchingTicket?.status || job.status
        // Skip historical jobs from other days; only surface targetDate fallback jobs when no plan exists.
        if (jobDate && jobDate !== targetDate) {
          continue
        }

        const kind = mapSlotKindFromJob(job, departure !== null, matchingTicket)
        const stage = mapPlanStatusToStage(jobStatusToken, matchingTicket?.status ?? null)
        const depIds = [
          ...(Array.isArray(matchingTicket?.depends_on) ? matchingTicket.depends_on : []),
          ...(Array.isArray(matchingTicket?.blocked_by) ? matchingTicket.blocked_by : []),
        ]
        const dependsOn = resolveDependencyLinks(
          depIds,
          job.ticketId ?? null,
          planItemByTicketId,
          ticketById,
          jobByTicketId,
        )
        const blockedByIds = dependsOn
          .filter((link) => !link.satisfied)
          .map((link) => link.ticketId)

        const plannedStart =
          matchingTicket?.planned_at ??
          (jobDate && job.scheduledTime ? `${jobDate}T${job.scheduledTime}` : null)

        const isNeglectedWork = kind === "neglected_work"
        const isArrivalCritical =
          arrival !== null &&
          (kind === "turnover" || kind === "prearrival")

        const firstJobAssignee = Array.isArray(job.assignees) ? job.assignees[0] : undefined

        rawSlots.push({
          id: job.ticketId != null ? `ticket-${job.ticketId}` : `job-${job.jobId}`,
          ticketId: job.ticketId ?? null,
          jobId: job.jobId,
          caseId:
            job.caseId ??
            (matchingTicket?.case_id != null ? String(matchingTicket.case_id) : null),
          unitId: unit.resourceId,
          kind,
          title: job.name,
          stage,
          planStatus: jobStatusToken,
          ticketStatus: matchingTicket?.status ?? job.rawStatus ?? job.status,
          windowStart: null,
          windowEnd: matchingTicket?.due_at ?? null,
          plannedStart,
          plannedEnd: job.finishedAt,
          durationMinutes: null,
          workerLabel: matchingTicket?.owner_name ?? firstJobAssignee ?? null,
          vendorName: null,
          vendorId: job.vendorId ?? null,
          workerId: null,
          dependsOn,
          blockedByIds,
          reason: job.blocker ?? matchingTicket?.vendor_reason ?? null,
          reasonCode: null,
          isArrivalCritical,
          isNeglectedWork,
          proofType: job.proofType ?? null,
          hasProof: hasVerifiedProofForSlot({
            stage,
            ticketStatus: matchingTicket?.status ?? job.rawStatus ?? job.status,
            proofType: job.proofType ?? null,
            proof: undefined,
            proofLogs: job.proofLogs,
          }),
          offerGeneration: job.offerGeneration ?? null,
          readyAt: null,
          model: null,
          updatedAt: matchingTicket?.updated_at ?? job.finishedAt ?? null,
          sourceJob: job,
          sourceTicket: matchingTicket,
        })
      }
    }

    // Scope arrival-critical slots strictly to the current arrival's authoritative prearrival
    // & arrival-linked turnover items plus any slots explicitly referenced in their dependency chain.
    // Whenever explicit arrival_reservation_id is supplied, prefer it strictly over generic reservation_id.
    const planItemMatchesArrival = (
      planItem: OperationsPlanItem | null | undefined,
      arrivalId: string,
    ): boolean => {
      if (!planItem) return false
      const explicitArrivalId = readNonEmptyString(planItem.arrival_reservation_id)
      if (explicitArrivalId !== null) {
        return explicitArrivalId === arrivalId
      }
      return readNonEmptyString(planItem.reservation_id) === arrivalId
    }

    const directArrivalSlotIds = new Set<string>()
    const arrivalDependencyIds = new Set<number>()
    if (arrival !== null) {
      for (const slot of rawSlots) {
        const planItem = slot.sourcePlanItem
        const isPrearrivalOrTurnover =
          slot.kind === "prearrival" || slot.kind === "turnover"
        if (!isPrearrivalOrTurnover) continue
        const matchesCurrentArrival = planItem
          ? planItemMatchesArrival(planItem, arrival.resourceId)
          : slot.sourceJob?.reservationResourceId === arrival.resourceId
        if (matchesCurrentArrival) {
          directArrivalSlotIds.add(slot.id)
          for (const dep of slot.dependsOn) {
            arrivalDependencyIds.add(dep.ticketId)
          }
        }
      }
      // Transitive closure of explicitly linked dependencies for the current arrival
      let grew = true
      while (grew) {
        grew = false
        for (const slot of rawSlots) {
          if (slot.ticketId != null && arrivalDependencyIds.has(slot.ticketId)) {
            if (!directArrivalSlotIds.has(slot.id)) {
              directArrivalSlotIds.add(slot.id)
              grew = true
            }
            for (const dep of slot.dependsOn) {
              if (!arrivalDependencyIds.has(dep.ticketId)) {
                arrivalDependencyIds.add(dep.ticketId)
                grew = true
              }
            }
          }
        }
      }
    }
    for (const slot of rawSlots) {
      slot.isArrivalCritical =
        arrival !== null &&
        (directArrivalSlotIds.has(slot.id) ||
          (slot.ticketId != null && arrivalDependencyIds.has(slot.ticketId)))
    }

    const slots = sortSlotsInDependencyOrder(rawSlots)
    allSlots.push(...slots)

    // 4. Derive vacancy state strictly from authoritative server fields
    const authoritativeCheckoutConfirmedAt =
      unitPlanItems
        .map((item) => readNonEmptyString(item.checkout_confirmed_at))
        .find((value): value is string => value !== null) ?? null

    const hasAuthoritativePlanVacancy = unitPlanItems.some(
      (item) =>
        item.vacancy_confirmed === true ||
        Boolean(readNonEmptyString(item.checkout_confirmed_at)),
    )

    const hasAuthoritativeDepartureCheckout =
      departure !== null && isCheckedOutState(departure.lifecycleState)

    let vacancyState: VacancyState
    if (hasAuthoritativePlanVacancy || hasAuthoritativeDepartureCheckout) {
      vacancyState = "confirmed_vacant"
    } else if (departure) {
      vacancyState = "checkout_due"
    } else if (
      midStayReservation != null ||
      (arrival != null && isInHouseState(arrival.lifecycleState))
    ) {
      vacancyState = "occupied"
    } else {
      vacancyState = "empty_unit"
    }

    const vacancyConfirmedAt =
      vacancyState === "confirmed_vacant" ? authoritativeCheckoutConfirmedAt : null

    const arrivalDeadlineFallback =
      slots.find((s) => s.isArrivalCritical && s.windowEnd)?.windowEnd ?? null
    const checkInDeadlineLabel = arrival
      ? extractTimeLabel(arrival.checkInTime) ?? extractTimeLabel(arrivalDeadlineFallback)
      : null

    // 5. Locks & sensor alerts
    const lockIdSet = new Set<string>(Array.isArray(unit.lockIds) ? unit.lockIds : [])
    const checkInSteps = Array.isArray(unit.checkInSteps) ? unit.checkInSteps : []
    for (const step of checkInSteps) {
      if (step.smartLockResourceId) {
        lockIdSet.add(step.smartLockResourceId)
      }
    }
    const locks: SmartLockDevice[] = []
    for (const lockId of lockIdSet) {
      const lock = lockById.get(lockId)
      if (lock) locks.push(lock)
    }

    const sensorAlerts: string[] = []
    let hasOfflineLock = false
    for (const lock of locks) {
      const lockStatus = normalizeToken(lock.status)
      const label = lock.name || lock.resourceId
      if (OFFLINE_LOCK_STATUSES.has(lockStatus)) {
        hasOfflineLock = true
        sensorAlerts.push(`${label} offline`)
      }
      if (lock.batteryLevel != null && lock.batteryLevel <= 15) {
        sensorAlerts.push(`${label} low battery (${lock.batteryLevel}%)`)
      }
    }

    // 6. Dependency & readiness flags
    const repairTicketIdsOnUnit = new Set<number>()
    for (const slot of slots) {
      if (slot.kind === "repair" && slot.ticketId != null) {
        repairTicketIdsOnUnit.add(slot.ticketId)
      }
    }

    const hasRepairBeforeCleanDependency = slots.some(
      (slot) =>
        (slot.kind === "turnover" || slot.kind === "prearrival") &&
        slot.dependsOn.some(
          (dep) => dep.kind === "repair" || repairTicketIdsOnUnit.has(dep.ticketId),
        ),
    )

    const hasUnmetDependency = slots.some(
      (slot) =>
        slot.stage !== "completed" &&
        (slot.blockedByIds.length > 0 || slot.dependsOn.some((dep) => !dep.satisfied)),
    )

    // Linked cases for unit + departure/arrival reservations
    const linkedCasesMap = new Map<string, CaseRecord>()
    for (const c of casesByUnit.get(unit.resourceId) ?? []) {
      linkedCasesMap.set(c.id, c)
    }
    if (departure) {
      for (const c of casesByReservation.get(departure.resourceId) ?? []) {
        linkedCasesMap.set(c.id, c)
      }
    }
    if (arrival) {
      for (const c of casesByReservation.get(arrival.resourceId) ?? []) {
        linkedCasesMap.set(c.id, c)
      }
    }
    const linkedCases = Array.from(linkedCasesMap.values())

    // Readiness calculation (strictly scoped to current arrival's authoritative matching prearrival
    // & explicit dependencies; never let historical jobs, unlinked rows, or unrelated optional/
    // parts-wait work unlock or veto readiness, and NEVER infer Ready from [].every!)
    const arrivalCriticalSlots = slots.filter((s) => s.isArrivalCritical)
    const arrivalPrearrivalSlots = arrivalCriticalSlots.filter((s) => s.kind === "prearrival")
    const primaryPrearrivalSlot =
      arrival !== null
        ? (arrivalPrearrivalSlots.find((s) =>
            planItemMatchesArrival(s.sourcePlanItem, arrival.resourceId),
          ) ?? null)
        : null

    const hasArrivalBlockedSlot = arrivalCriticalSlots.some((s) => s.stage === "blocked")
    const hasArrivalUnmetDependency = arrivalCriticalSlots.some(
      (s) =>
        s.stage !== "completed" &&
        (s.blockedByIds.length > 0 || s.dependsOn.some((dep) => !dep.satisfied)),
    )
    const hasPendingOrOfferedCriticalSlot = arrivalCriticalSlots.some(
      (s) => s.stage === "planned_slot" || s.stage === "released",
    )
    const hasActiveCriticalWork = arrivalCriticalSlots.some(
      (s) =>
        s.stage === "pinned" ||
        s.stage === "awaiting_proof" ||
        s.stage === "assigned",
    )
    const arrivalAlreadyCheckedIn = arrival != null && isInHouseState(arrival.lifecycleState)
    const hasUnconfirmedVacancyForArrival =
      arrival !== null &&
      !arrivalAlreadyCheckedIn &&
      (vacancyState === "checkout_due" || vacancyState === "occupied")
    const hasProvenPrearrival = Boolean(
      primaryPrearrivalSlot &&
        primaryPrearrivalSlot.stage === "completed" &&
        readNonEmptyString(primaryPrearrivalSlot.readyAt),
    )
    const allCriticalSlotsComplete =
      arrivalCriticalSlots.length > 0 &&
      arrivalCriticalSlots.every((s) => s.stage === "completed")

    let readiness: ReadinessLevel
    if (arrival !== null) {
      if (hasArrivalBlockedSlot || hasOfflineLock) {
        readiness = "blocked"
      } else if (
        hasProvenPrearrival &&
        !hasArrivalUnmetDependency &&
        !hasUnconfirmedVacancyForArrival &&
        allCriticalSlotsComplete
      ) {
        readiness = "ready"
      } else if (
        hasArrivalUnmetDependency ||
        hasUnconfirmedVacancyForArrival ||
        hasPendingOrOfferedCriticalSlot
      ) {
        readiness = "at_risk"
      } else if (hasActiveCriticalWork) {
        readiness = "in_progress"
      } else {
        readiness = "at_risk"
      }
    } else if (slots.some((s) => s.stage === "blocked")) {
      readiness = "blocked"
    } else if (slots.some((s) => s.stage === "pinned" || s.stage === "awaiting_proof")) {
      readiness = "in_progress"
    } else {
      readiness = "no_arrival"
    }

    // Suppress readyAt whenever room is not proven ready (e.g. blocked dependency or missing proof)
    const effectiveReadyAt =
      readiness === "ready" &&
      primaryPrearrivalSlot &&
      primaryPrearrivalSlot.stage === "completed"
        ? readNonEmptyString(primaryPrearrivalSlot.readyAt)
        : null

    const readinessSummary = buildReadinessSummary({
      readiness,
      arrival,
      departure,
      vacancyState,
      checkInDeadlineLabel,
      slots: arrival !== null ? arrivalCriticalSlots : slots,
      sensorAlerts,
      hasOfflineLock,
      hasRepairBeforeCleanDependency,
      hasUnmetDependency: arrival !== null ? hasArrivalUnmetDependency : hasUnmetDependency,
    })

    const unitWithRefs = unit as UnitWithOptionalBuildingRefs
    const planBuildingId =
      unitPlanItems
        .map((item) => readNonEmptyString(item.building_id))
        .find((value): value is string => value !== null) ?? null
    const unitBuildingId =
      readNonEmptyString(unitWithRefs.buildingId) ??
      readNonEmptyString(unitWithRefs.building_id) ??
      readNonEmptyString(unitWithRefs.parentPmsId)
    const buildingId = planBuildingId ?? unitBuildingId ?? null

    const planCity =
      unitPlanItems
        .map((item) => readNonEmptyString(item.city))
        .find((value): value is string => value !== null) ?? null
    const city = readNonEmptyString(unit.city) ?? planCity ?? ""

    const buildingName =
      readNonEmptyString(unit.buildingName) ??
      readNonEmptyString(unit.propertyName) ??
      buildingId ??
      readNonEmptyString(city) ??
      "Unassigned Building"
    const buildingKey = buildingId ?? buildingName.toLowerCase().replace(/\s+/g, " ")

    const roomRow: PlannerRoomRow = {
      unit,
      buildingKey,
      buildingId,
      buildingName,
      city,
      departure,
      arrival,
      vacancyState,
      vacancyConfirmedAt,
      readyAt: effectiveReadyAt,
      checkInDeadlineLabel,
      readiness,
      readinessSummary,
      sensorAlerts,
      locks,
      slots,
      linkedCases,
      hasRepairBeforeCleanDependency,
      hasUnmetDependency,
    }

    const existingBuilding = buildingRoomsMap.get(buildingKey)
    if (existingBuilding) {
      existingBuilding.rooms.push(roomRow)
      if (!existingBuilding.city && city) {
        existingBuilding.city = city
      }
      if (
        existingBuilding.buildingName === existingBuilding.buildingKey &&
        buildingName !== buildingKey
      ) {
        existingBuilding.buildingName = buildingName
      }
    } else {
      buildingRoomsMap.set(buildingKey, {
        buildingKey,
        buildingName,
        city,
        rooms: [roomRow],
      })
    }
  }

  // 7. Assemble and sort building groups
  const buildings: PlannerBuildingGroup[] = Array.from(buildingRoomsMap.values()).map(
    (group) => {
      const rooms = [...group.rooms].sort((a, b) => {
        const readinessDiff = READINESS_ORDER[a.readiness] - READINESS_ORDER[b.readiness]
        if (readinessDiff !== 0) return readinessDiff

        const aTurnover =
          (a.departure && a.arrival) || a.slots.some((s) => s.kind === "turnover") ? 1 : 0
        const bTurnover =
          (b.departure && b.arrival) || b.slots.some((s) => s.kind === "turnover") ? 1 : 0
        if (aTurnover !== bTurnover) return bTurnover - aTurnover

        if (a.slots.length !== b.slots.length) return b.slots.length - a.slots.length

        return a.unit.name.localeCompare(b.unit.name, undefined, { numeric: true })
      })

      let sameDayTurnovers = 0
      let confirmedVacantCount = 0
      let readyForArrivalCount = 0
      let atRiskCount = 0
      let plannedSlotCount = 0
      let releasedOrAssignedCount = 0

      for (const room of rooms) {
        if (
          (room.departure !== null && room.arrival !== null) ||
          room.slots.some((s) => s.kind === "turnover")
        ) {
          sameDayTurnovers += 1
        }
        if (room.vacancyState === "confirmed_vacant") {
          confirmedVacantCount += 1
        }
        if (room.readiness === "ready") {
          readyForArrivalCount += 1
        }
        if (room.readiness === "at_risk" || room.readiness === "blocked") {
          atRiskCount += 1
        }
        for (const slot of room.slots) {
          if (slot.stage === "planned_slot") {
            plannedSlotCount += 1
          } else if (WORKER_ASSIGNED_STAGES.has(slot.stage)) {
            releasedOrAssignedCount += 1
          }
        }
      }

      return {
        buildingKey: group.buildingKey,
        buildingName: group.buildingName,
        city: group.city,
        rooms,
        sameDayTurnovers,
        confirmedVacantCount,
        readyForArrivalCount,
        atRiskCount,
        plannedSlotCount,
        releasedOrAssignedCount,
      }
    },
  )

  buildings.sort((a, b) => {
    const aHasPlanWork = a.plannedSlotCount + a.releasedOrAssignedCount > 0 ? 1 : 0
    const bHasPlanWork = b.plannedSlotCount + b.releasedOrAssignedCount > 0 ? 1 : 0
    const aPriority = a.sameDayTurnovers > 0 ? 2 : aHasPlanWork
    const bPriority = b.sameDayTurnovers > 0 ? 2 : bHasPlanWork
    if (aPriority !== bPriority) return bPriority - aPriority

    if (a.atRiskCount !== b.atRiskCount) return b.atRiskCount - a.atRiskCount
    if (a.sameDayTurnovers !== b.sameDayTurnovers) {
      return b.sameDayTurnovers - a.sameDayTurnovers
    }

    const aActiveSlots = a.plannedSlotCount + a.releasedOrAssignedCount
    const bActiveSlots = b.plannedSlotCount + b.releasedOrAssignedCount
    if (aActiveSlots !== bActiveSlots) return bActiveSlots - aActiveSlots

    return a.buildingName.localeCompare(b.buildingName, undefined, { numeric: true })
  })

  // 8. Build worker summaries from personas + slots
  const workersByKey = new Map<string, PlannerWorkerSummary>()
  const workerKeyByWorkerId = new Map<number, string>()
  const vendorOnlyKeyByVendorId = new Map<number, string>()
  const workerKeyByName = new Map<string, string>()

  const registerWorker = (summary: PlannerWorkerSummary): void => {
    workersByKey.set(summary.key, summary)
    if (summary.workerId != null) {
      workerKeyByWorkerId.set(summary.workerId, summary.key)
    } else if (summary.vendorId != null) {
      vendorOnlyKeyByVendorId.set(summary.vendorId, summary.key)
    }
    const normalizedName = normalizeToken(summary.name)
    if (normalizedName && !workerKeyByName.has(normalizedName)) {
      workerKeyByName.set(normalizedName, summary.key)
    }
  }

  for (const persona of personas) {
    if (!persona?.claims) continue
    const { claims } = persona
    const isWorkerOrVendor =
      claims.role === "vendor" ||
      claims.worker_id != null ||
      claims.vendor_id != null
    if (!isWorkerOrVendor) continue

    const workerId = claims.worker_id ?? null
    const vendorId = claims.vendor_id ?? null
    const key =
      workerId != null
        ? `worker:${workerId}`
        : vendorId != null
          ? `vendor:${vendorId}`
          : `persona:${claims.sub}`

    if (workersByKey.has(key)) continue

    const name = (claims.name || persona.label || claims.sub).trim()
    registerWorker({
      key,
      name,
      vendorName: workerId == null ? name : null,
      role: inferWorkerRoleFromText(persona.label, claims.team, claims.name, claims.sub),
      vendorId,
      workerId,
      actorClaims: claims,
      assignedSlots: [],
      plannedSlots: [],
      completedCount: 0,
      blockedCount: 0,
      unavailableReason: null,
    })
  }

  for (const slot of allSlots) {
    if (
      slot.workerId == null &&
      slot.vendorId == null &&
      !slot.workerLabel &&
      !slot.vendorName
    ) {
      continue
    }

    let existingKey: string | undefined
    if (slot.workerId != null) {
      existingKey = workerKeyByWorkerId.get(slot.workerId)
    } else if (slot.vendorId != null) {
      existingKey = vendorOnlyKeyByVendorId.get(slot.vendorId)
    }
    if (!existingKey && slot.workerLabel) {
      const nameCandidate = workerKeyByName.get(normalizeToken(slot.workerLabel))
      if (nameCandidate) {
        const candidateWorker = workersByKey.get(nameCandidate)
        // Avoid merging two distinct workerIds that happen to share a name
        if (
          candidateWorker &&
          (slot.workerId == null ||
            candidateWorker.workerId == null ||
            candidateWorker.workerId === slot.workerId)
        ) {
          existingKey = nameCandidate
        }
      }
    }

    let summary = existingKey ? workersByKey.get(existingKey) : undefined
    if (!summary) {
      const key =
        slot.workerId != null
          ? `worker:${slot.workerId}`
          : slot.vendorId != null
            ? `vendor:${slot.vendorId}`
            : `name:${normalizeToken(slot.workerLabel || slot.vendorName)}`
      const name =
        slot.workerLabel ||
        slot.vendorName ||
        (slot.workerId != null
          ? `Worker #${slot.workerId}`
          : `Vendor #${slot.vendorId}`)

      summary = {
        key,
        name,
        vendorName: slot.vendorName,
        role: inferWorkerRoleFromSlot(slot),
        vendorId: slot.vendorId,
        workerId: slot.workerId,
        assignedSlots: [],
        plannedSlots: [],
        completedCount: 0,
        blockedCount: 0,
        unavailableReason: null,
      }
      registerWorker(summary)
    } else {
      if (!summary.vendorName && slot.vendorName) {
        summary.vendorName = slot.vendorName
      }
      if (summary.vendorId == null && slot.vendorId != null) {
        summary.vendorId = slot.vendorId
      }
      if (summary.role === "vendor") {
        const inferred = inferWorkerRoleFromSlot(slot)
        if (inferred !== "vendor") {
          summary.role = inferred
        }
      }
    }

    if (WORKER_ASSIGNED_STAGES.has(slot.stage)) {
      summary.assignedSlots.push(slot)
    } else if (slot.stage === "planned_slot") {
      summary.plannedSlots.push(slot)
    } else if (slot.stage === "completed") {
      summary.completedCount += 1
    } else if (slot.stage === "blocked") {
      summary.blockedCount += 1
    }

    if (
      !summary.unavailableReason &&
      slot.reasonCode &&
      ["worker_unavailable", "time_off", "unavailable", "sick"].includes(
        normalizeToken(slot.reasonCode),
      )
    ) {
      summary.unavailableReason = slot.reason ?? slot.reasonCode
    }
  }

  const workers = Array.from(workersByKey.values())
  for (const worker of workers) {
    worker.assignedSlots.sort(compareSlotsBase)
    worker.plannedSlots.sort(compareSlotsBase)
  }
  workers.sort((a, b) => {
    const aAssigned = a.assignedSlots.length
    const bAssigned = b.assignedSlots.length
    if (aAssigned !== bAssigned) return bAssigned - aAssigned

    const aPlanned = a.plannedSlots.length
    const bPlanned = b.plannedSlots.length
    if (aPlanned !== bPlanned) return bPlanned - aPlanned

    if (a.blockedCount !== b.blockedCount) return b.blockedCount - a.blockedCount

    return a.name.localeCompare(b.name, undefined, { numeric: true })
  })

  // 9. Filter authoritative server tickets
  const standaloneHandovers = sortServerTickets(
    serverTickets.filter(
      (t) =>
        t.type === "handover" &&
        t.case_id == null &&
        !CLOSED_TICKET_STATUSES.has(normalizeToken(t.status)),
    ),
  )

  const teamDecisions = sortServerTickets(
    serverTickets.filter(
      (t) =>
        t.type === "decision" &&
        t.kind !== "guest_consent" &&
        normalizeToken(t.status) === "open",
    ),
  )

  const openServerTickets = sortServerTickets(
    serverTickets.filter(
      (t) => !NON_OPEN_TICKET_STATUSES.has(normalizeToken(t.status)),
    ),
  )

  // 10. Aggregate top-level stats
  let totalRooms = 0
  let sameDayTurnovers = 0
  let confirmedVacant = 0
  let plannedSlots = 0
  let releasedOrAssigned = 0
  let blockedOrAtRisk = 0

  for (const building of buildings) {
    totalRooms += building.rooms.length
    sameDayTurnovers += building.sameDayTurnovers
    confirmedVacant += building.confirmedVacantCount
    plannedSlots += building.plannedSlotCount
    releasedOrAssigned += building.releasedOrAssignedCount
    blockedOrAtRisk += building.atRiskCount
  }

  return {
    targetDate,
    buildings,
    workers,
    standaloneHandovers,
    teamDecisions,
    openServerTickets,
    stats: {
      totalBuildings: buildings.length,
      totalRooms,
      sameDayTurnovers,
      confirmedVacant,
      plannedSlots,
      releasedOrAssigned,
      blockedOrAtRisk,
      standaloneHandovers: standaloneHandovers.length,
      teamDecisions: teamDecisions.length,
    },
  }
}
