import type { DevActorClaims } from "@/data/types"
import { API_V1 } from "@/lib/api-client"
import type {
  EventAcceptedResult,
  InvestigationReviewAction,
  InvestigationReviewResult,
  OperationsPlanResponse,
  ServerEventRecord,
  ServerTicketDetail,
  ServerTicketRecord,
  TicketDecisionResult,
  VendorDeclineResult,
  VendorStartResult,
  VendorTimeOffResult,
} from "@/lib/peak-season-types"

function encodeAsciiJson(value: unknown): string {
  return JSON.stringify(value).replace(/[\u0080-\uffff]/g, (ch) =>
    `\\u${ch.charCodeAt(0).toString(16).padStart(4, "0")}`
  )
}

function buildActorHeaders(
  actor: DevActorClaims,
  extra?: Record<string, string>
): HeadersInit {
  const headerClaims: DevActorClaims = {
    role: actor.role,
    sub: actor.sub,
    ...(actor.name ? { name: actor.name } : {}),
    ...(actor.team ? { team: actor.team } : {}),
    ...(actor.vendor_id != null ? { vendor_id: actor.vendor_id } : {}),
    ...(actor.worker_id != null ? { worker_id: actor.worker_id } : {}),
    ...(actor.property_ids?.length ? { property_ids: actor.property_ids } : {}),
    ...(actor.reservation_ids?.length ? { reservation_ids: actor.reservation_ids } : {}),
    ...(actor.step_up ? { step_up: true } : {}),
    ...(actor.verified ? { verified: true } : {}),
    ...(actor.language ? { language: actor.language } : {}),
  }
  return {
    "X-Dev-Actor": encodeAsciiJson(headerClaims),
    ...extra,
  }
}

async function readJsonSafe<T>(res: Response): Promise<T> {
  const text = await res.text()
  if (!text) return {} as T
  try {
    return JSON.parse(text) as T
  } catch {
    return {} as T
  }
}

async function readApiError(res: Response, fallback: string): Promise<string> {
  try {
    const raw = await res.text()
    if (!raw) return `${fallback} (${res.status})`
    const parsed = JSON.parse(raw) as {
      error?: { code?: string; message?: string } | string
      detail?: { message?: string; code?: string } | string
      message?: string
    }
    if (typeof parsed.error === "string") return parsed.error
    if (parsed.error?.message) {
      return parsed.error.code ? `${parsed.error.message} (${parsed.error.code})` : parsed.error.message
    }
    if (typeof parsed.detail === "string") return parsed.detail
    if (parsed.detail?.message) {
      return parsed.detail.code
        ? `${parsed.detail.message} (${parsed.detail.code})`
        : parsed.detail.message
    }
    if (parsed.message) return parsed.message
    return `${fallback} (${res.status})`
  } catch {
    return `${fallback} (${res.status})`
  }
}

// ---------------------------------------------------------------------------
// 1. Operations Day Planner (Admin)
// ---------------------------------------------------------------------------

export async function fetchOperationsPlan(
  actor: DevActorClaims,
  options?: { unitId?: string; signal?: AbortSignal }
): Promise<OperationsPlanResponse> {
  const params = new URLSearchParams()
  if (options?.unitId) params.set("unit_id", options.unitId)
  const qs = params.toString()
  const res = await fetch(`${API_V1}/operations/plan${qs ? `?${qs}` : ""}`, {
    headers: buildActorHeaders(actor),
    signal: options?.signal,
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Load day plan failed"))
  }
  const data = await readJsonSafe<Partial<OperationsPlanResponse>>(res)
  return {
    as_of: data.as_of ?? new Date().toISOString(),
    items: Array.isArray(data.items) ? data.items : [],
    runs: Array.isArray(data.runs) ? data.runs : [],
  }
}

export async function postOperationsReplan(
  actor: DevActorClaims,
  payload: { unit_ids?: string[]; reason?: string } = {}
): Promise<OperationsPlanResponse> {
  const res = await fetch(`${API_V1}/operations/plan/replan`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Replan failed"))
  }
  const data = await readJsonSafe<Partial<OperationsPlanResponse>>(res)
  return {
    as_of: data.as_of ?? new Date().toISOString(),
    items: Array.isArray(data.items) ? data.items : [],
    runs: Array.isArray(data.runs) ? data.runs : [],
  }
}

// ---------------------------------------------------------------------------
// 2. Events: Confirmed Checkout (Vacancy) & Operational Intake + Investigation
// ---------------------------------------------------------------------------

export async function postConfirmCheckoutEvent(
  actor: DevActorClaims,
  payload: {
    reservation_id: string
    unit_id?: string
    dedupe_key?: string
    text?: string
  }
): Promise<EventAcceptedResult> {
  const dedupeKey =
    payload.dedupe_key ?? `checkout:${payload.reservation_id}:${Date.now()}`
  const res = await fetch(`${API_V1}/events`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify({
      kind: "checkout",
      refs: {
        reservation_id: payload.reservation_id,
        ...(payload.unit_id ? { unit_id: payload.unit_id } : {}),
      },
      dedupe_key: dedupeKey,
      ...(payload.text ? { text: payload.text } : {}),
    }),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Confirm departure failed"))
  }
  return readJsonSafe<EventAcceptedResult>(res)
}

export async function postOperationalMessageEvent(
  actor: DevActorClaims,
  payload: {
    text: string
    by?: string
    sender_type?: string
    dedupe_key?: string
  }
): Promise<EventAcceptedResult> {
  const res = await fetch(`${API_V1}/events`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify({
      kind: "operational_message",
      text: payload.text,
      ...(payload.by ? { by: payload.by } : {}),
      ...(payload.sender_type ? { sender_type: payload.sender_type } : {}),
      dedupe_key: payload.dedupe_key ?? `ops-msg:${Date.now()}:${Math.random().toString(36).slice(2, 8)}`,
    }),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Submit operational report failed"))
  }
  return readJsonSafe<EventAcceptedResult>(res)
}

export async function fetchServerEvents(
  actor: DevActorClaims,
  options?: { kind?: string; status?: string; limit?: number; signal?: AbortSignal }
): Promise<ServerEventRecord[]> {
  const params = new URLSearchParams()
  if (options?.kind) params.set("kind", options.kind)
  if (options?.status) params.set("status", options.status)
  if (options?.limit) params.set("limit", String(options.limit))
  const qs = params.toString()
  const res = await fetch(`${API_V1}/events${qs ? `?${qs}` : ""}`, {
    headers: buildActorHeaders(actor),
    signal: options?.signal,
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Load server events failed"))
  }
  const data = await readJsonSafe<{ items?: ServerEventRecord[] }>(res)
  return Array.isArray(data.items) ? data.items : []
}

export async function fetchServerEventById(
  eventId: number,
  actor: DevActorClaims,
  signal?: AbortSignal
): Promise<ServerEventRecord> {
  const res = await fetch(`${API_V1}/events/${encodeURIComponent(String(eventId))}`, {
    headers: buildActorHeaders(actor),
    signal,
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Load server event failed"))
  }
  return readJsonSafe<ServerEventRecord>(res)
}

export async function postInvestigationReview(
  eventId: number,
  actor: DevActorClaims,
  payload: {
    action: InvestigationReviewAction
    note: string
    target?: { type: "case" | "fault" | "ticket"; id: number | string }
  }
): Promise<InvestigationReviewResult> {
  const res = await fetch(
    `${API_V1}/events/${encodeURIComponent(String(eventId))}/investigation/review`,
    {
      method: "POST",
      headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    }
  )
  if (!res.ok) {
    throw new Error(await readApiError(res, "Investigation review failed"))
  }
  return readJsonSafe<InvestigationReviewResult>(res)
}

// ---------------------------------------------------------------------------
// 3. Worker Actions (Vendor + Worker Scoped Claims)
// ---------------------------------------------------------------------------

export async function postVendorStartTicket(
  ticketId: number,
  actor: DevActorClaims,
  payload: { offer_generation?: number } = {}
): Promise<VendorStartResult> {
  const body =
    payload.offer_generation != null ? { offer_generation: payload.offer_generation } : {}
  const res = await fetch(
    `${API_V1}/vendor/tickets/${encodeURIComponent(String(ticketId))}/start`,
    {
      method: "POST",
      headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    }
  )
  if (!res.ok) {
    throw new Error(await readApiError(res, "Start job failed"))
  }
  return readJsonSafe<VendorStartResult>(res)
}

export async function postVendorDeclineTicket(
  ticketId: number,
  actor: DevActorClaims,
  payload: { reason: string; offer_generation?: number }
): Promise<VendorDeclineResult> {
  const body = {
    reason: payload.reason,
    ...(payload.offer_generation != null ? { offer_generation: payload.offer_generation } : {}),
  }
  const res = await fetch(
    `${API_V1}/vendor/tickets/${encodeURIComponent(String(ticketId))}/decline`,
    {
      method: "POST",
      headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
      body: JSON.stringify(body),
    }
  )
  if (!res.ok) {
    throw new Error(await readApiError(res, "Decline job failed"))
  }
  return readJsonSafe<VendorDeclineResult>(res)
}

export async function postVendorTimeOff(
  actor: DevActorClaims,
  payload: {
    from: string
    to: string
    reason?: string
    worker_id?: number
  }
): Promise<VendorTimeOffResult> {
  const res = await fetch(`${API_V1}/vendor/time-off`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Report unavailability failed"))
  }
  return readJsonSafe<VendorTimeOffResult>(res)
}

// ---------------------------------------------------------------------------
// 4. Server Tickets, Standalone Handovers, Team Decisions & Case Notes/Release
// ---------------------------------------------------------------------------

export async function fetchServerTickets(
  actor: DevActorClaims,
  options?: {
    type?: string
    status?: string
    unit?: string
    caseId?: number
    ownerRef?: string
    limit?: number
    signal?: AbortSignal
  }
): Promise<ServerTicketRecord[]> {
  const params = new URLSearchParams()
  if (options?.type) params.set("type", options.type)
  if (options?.status) params.set("status", options.status)
  if (options?.unit) params.set("unit", options.unit)
  if (options?.caseId != null) params.set("case_id", String(options.caseId))
  if (options?.ownerRef) params.set("owner_ref", options.ownerRef)
  if (options?.limit) params.set("limit", String(options.limit))
  const qs = params.toString()
  const res = await fetch(`${API_V1}/tickets${qs ? `?${qs}` : ""}`, {
    headers: buildActorHeaders(actor),
    signal: options?.signal,
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Load server tickets failed"))
  }
  const data = await readJsonSafe<{ items?: ServerTicketRecord[] }>(res)
  return Array.isArray(data.items) ? data.items : []
}

export async function fetchServerTicketDetail(
  ticketId: number,
  actor: DevActorClaims,
  signal?: AbortSignal
): Promise<ServerTicketDetail> {
  const res = await fetch(`${API_V1}/tickets/${encodeURIComponent(String(ticketId))}`, {
    headers: buildActorHeaders(actor),
    signal,
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, `Load ticket #${ticketId} details failed`))
  }
  return readJsonSafe<ServerTicketDetail>(res)
}

export async function postTicketDecision(
  ticketId: number,
  actor: DevActorClaims,
  payload: { option_id?: string; answer?: string; note?: string }
): Promise<TicketDecisionResult> {
  const res = await fetch(`${API_V1}/tickets/${encodeURIComponent(String(ticketId))}/decide`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Submit decision failed"))
  }
  return readJsonSafe<TicketDecisionResult>(res)
}

export async function postTicketReassign(
  ticketId: number,
  actor: DevActorClaims,
  payload: {
    owner_type: "team" | "vendor" | "property_manager"
    owner_ref: string
    reason: string
  }
): Promise<{ id: number; status: string; feedback?: string }> {
  const res = await fetch(`${API_V1}/tickets/${encodeURIComponent(String(ticketId))}/reassign`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Reassign ticket failed"))
  }
  return readJsonSafe(res)
}

export async function postCaseNote(
  caseId: string | number,
  actor: DevActorClaims,
  payload: { text: string }
): Promise<{ status: string; session_id?: number; seq?: number }> {
  const res = await fetch(`${API_V1}/cases/${encodeURIComponent(String(caseId))}/notes`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Save case note failed"))
  }
  return readJsonSafe(res)
}

export async function postCaseReleaseToAi(
  caseId: string | number,
  actor: DevActorClaims,
  payload: { note?: string } = {}
): Promise<{ case?: unknown; status?: string }> {
  const res = await fetch(`${API_V1}/cases/${encodeURIComponent(String(caseId))}/release`, {
    method: "POST",
    headers: buildActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Hand case back to AI failed"))
  }
  return readJsonSafe(res)
}
