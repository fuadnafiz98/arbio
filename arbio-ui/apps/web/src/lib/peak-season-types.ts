import type {
  ArbioUnit,
  CaseRecord,
  DevActorClaims,
  FieldJob,
  Reservation,
  SmartLockDevice,
} from "@/data/types"

/**
 * Authoritative server allocation / dispatch stage for a unit's work slot.
 *
 * UI MUST visually distinguish:
 * - "planned_slot" (server status "pending"): preplanned upcoming window awaiting vacancy/release (dashed / tentative)
 * - "released" (server status "offered"): released & offered to a worker, awaiting acceptance
 * - "assigned" (server status "accepted"): accepted by worker, committed
 * - "pinned" (server status "in_progress"): started on-site (vacancy + dependency + slot-time gated)
 * - "awaiting_proof" (server status "awaiting_proof"): done_claimed, awaiting required proof
 * - "blocked" (server status "blocked"): dependency unmet, declined/escalated, or blocked
 * - "completed" (server status "complete"): proven/closed on server
 */
export type SlotDispatchStage =
  | "planned_slot"
  | "released"
  | "assigned"
  | "pinned"
  | "awaiting_proof"
  | "blocked"
  | "completed"

export type VacancyState =
  | "occupied"
  | "checkout_due"
  | "confirmed_vacant"
  | "empty_unit"
  | "unknown"

export type ReadinessLevel = "ready" | "at_risk" | "blocked" | "in_progress" | "no_arrival"

export type OperationsPlanItemKind =
  | "neglected_work"
  | "prearrival"
  | "turnover"
  | "repair"
  | string

export type OperationsPlanItemStatus =
  | "pending"
  | "offered"
  | "accepted"
  | "in_progress"
  | "awaiting_proof"
  | "complete"
  | "blocked"
  | string

/** Exact contract: GET /api/v1/operations/plan and POST /api/v1/operations/plan/replan */
export interface OperationsPlanItem {
  ticket_id: number
  unit_id: string
  unit_name: string | null
  building_id?: string | null
  property_id?: string | null
  city?: string | null
  reservation_id: string | null
  arrival_reservation_id: string | null
  departure_reservation_id: string | null
  vacancy_confirmed?: boolean | null
  checkout_confirmed_at?: string | null
  ready_at?: string | null
  offer_generation?: number | null
  kind: OperationsPlanItemKind
  title: string
  status: OperationsPlanItemStatus
  ticket_status: string
  window_start: string | null
  window_end: string | null
  planned_start: string | null
  planned_end: string | null
  duration_minutes: number | null
  proof_type: string | null
  proof: unknown
  dependencies: number[]
  vendor_id: number | null
  vendor_name: string | null
  worker_id: number | null
  worker_name: string | null
  reason: string | null
  reason_code: string | null
  model: string | null
  updated_at: string | null
}

export interface OperationsPlanRun {
  id: number
  trigger: string
  unit_ids: string[]
  model: string | null
  status: string
  summary: string | null
  created_at: string
}

export interface OperationsPlanResponse {
  as_of: string
  items: OperationsPlanItem[]
  runs: OperationsPlanRun[]
}

/** Exact contract: GET /api/v1/events with operational investigation projection */
export type InvestigationStatus =
  | "pending"
  | "linked"
  | "act_recommended"
  | "needs_clarification"
  | "needs_review"
  | "no_action"
  | "acted"
  | "resolved"
  | string

export type InvestigationReviewAction = "retry" | "resolve" | "link" | "resume"

export interface EventInvestigationTarget {
  type: "case" | "fault" | "ticket" | string
  id: number | string
}

export interface EventInvestigationEvidence {
  ref: string
  summary: string
}

export interface EventInvestigation {
  status: InvestigationStatus
  summary: string | null
  why: string | null
  target: EventInvestigationTarget | null
  evidence: EventInvestigationEvidence[]
  question: string | null
  owner_ref: string | null
  ticket_id: number | null
}

export interface ServerEventRecord {
  id: number
  at: string
  kind: string
  source?: string | null
  by?: string | null
  sender_type?: string | null
  refs?: Record<string, unknown> | null
  text?: string | null
  status: string
  case_ids?: number[] | null
  error?: string | null
  investigation?: EventInvestigation | null
}

export interface ServerTicketDecisionOption {
  id: string
  label?: string
  title?: string
  description?: string
  summary?: string
}

export interface ServerTicketDecisionPayload {
  kind?: string
  question?: string
  summary?: string
  recommendation?: string
  options?: ServerTicketDecisionOption[]
  [key: string]: unknown
}

export interface ServerTicketRecord {
  id: number
  type: "job" | "handover" | "decision" | "fact_check" | string
  kind?: string | null
  title: string
  owner_type: string
  owner_ref: string
  owner_name?: string | null
  status: string
  due_at?: string | null
  planned_at?: string | null
  answer_by?: string | null
  unit_id?: string | null
  unit_name?: string | null
  case_id?: number | null
  case_ids?: number[] | null
  fault_id?: number | null
  depends_on?: number[] | null
  blocked_by?: number[] | null
  goal_key?: string | null
  vendor_reason?: string | null
  rank_band?: number | null
  rank_score?: number | null
  rank_reasons?: string[]
  source?: string | null
  updated_at?: string | null
  decision?: ServerTicketDecisionPayload | null
  result?: Record<string, unknown> | null
}

export interface ServerTicketBlockerItem {
  ticket_id: number
  title: string
  reason: string
  duration_minutes?: number | null
}

export interface ServerTicketBrief {
  body?: string | null
  lead_name?: string | null
  blockers?: ServerTicketBlockerItem[] | null
  work_deadline?: string | null
  bulletin?: string | null
  next_action?: string | null
  [key: string]: unknown
}

export interface ServerTicketUpdateItem {
  id?: number
  at?: string | null
  by?: string | null
  kind?: string | null
  body?: Record<string, unknown> | string | null
}

export interface ServerTicketDetail extends ServerTicketRecord {
  brief?: ServerTicketBrief | null
  proof_type?: string | null
  proof?: unknown
  updates?: ServerTicketUpdateItem[]
}

export interface DependencyLink {
  ticketId: number
  title: string
  kind: "repair" | "clean" | "decision" | "handover" | "other"
  status: string
  satisfied: boolean
}

export interface PlannerWorkSlot {
  id: string
  ticketId: number | null
  jobId: number | null
  caseId: string | null
  unitId: string
  kind: "repair" | "turnover" | "prearrival" | "neglected_work" | "handover"
  title: string
  stage: SlotDispatchStage
  planStatus: OperationsPlanItemStatus
  ticketStatus: string
  windowStart: string | null
  windowEnd: string | null
  plannedStart: string | null
  plannedEnd: string | null
  durationMinutes: number | null
  workerLabel: string | null
  vendorName: string | null
  vendorId: number | null
  workerId: number | null
  dependsOn: DependencyLink[]
  blockedByIds: number[]
  reason: string | null
  reasonCode: string | null
  isArrivalCritical: boolean
  isNeglectedWork: boolean
  proofType: string | null
  hasProof: boolean
  offerGeneration?: number | null
  readyAt?: string | null
  model?: string | null
  updatedAt: string | null
  sourcePlanItem?: OperationsPlanItem
  sourceJob?: FieldJob
  sourceTicket?: ServerTicketRecord
}

export interface PlannerRoomRow {
  unit: ArbioUnit
  buildingKey: string
  buildingId?: string | null
  buildingName: string
  city: string
  departure: Reservation | null
  arrival: Reservation | null
  vacancyState: VacancyState
  vacancyConfirmedAt: string | null
  readyAt?: string | null
  checkInDeadlineLabel: string | null
  readiness: ReadinessLevel
  readinessSummary: string
  sensorAlerts: string[]
  locks: SmartLockDevice[]
  slots: PlannerWorkSlot[]
  linkedCases: CaseRecord[]
  hasRepairBeforeCleanDependency: boolean
  hasUnmetDependency: boolean
}

export interface PlannerBuildingGroup {
  buildingKey: string
  buildingName: string
  city: string
  rooms: PlannerRoomRow[]
  sameDayTurnovers: number
  confirmedVacantCount: number
  readyForArrivalCount: number
  atRiskCount: number
  plannedSlotCount: number
  releasedOrAssignedCount: number
}

export interface PlannerWorkerSummary {
  key: string
  name: string
  vendorName: string | null
  role: "cleaner" | "technician" | "vendor"
  vendorId: number | null
  workerId: number | null
  actorClaims?: DevActorClaims
  assignedSlots: PlannerWorkSlot[]
  plannedSlots: PlannerWorkSlot[]
  completedCount: number
  blockedCount: number
  unavailableReason: string | null
}

export interface VendorStartResult {
  id: number
  status: string
  [key: string]: unknown
}

export interface VendorDeclineResult {
  id: number
  status: string
  handed_to: string
}

export interface VendorTimeOffResult {
  id: number
  vendor_id: number
  worker_id: number | null
  from: string
  to: string
  reason: string | null
  handed_back: number[]
}

export interface TicketDecisionResult {
  id: number
  status: string
  resumes_session_ids?: number[]
  [key: string]: unknown
}

export interface EventAcceptedResult {
  event_id: number
  status: string
  duplicate: boolean
}

export interface InvestigationReviewResult {
  event_id?: number
  status?: string
  investigation?: EventInvestigation | null
  [key: string]: unknown
}
