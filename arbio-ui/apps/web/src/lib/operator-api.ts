import { API_V1, devActorHeaders } from "@/lib/api-client"
import type { DevActorClaims } from "@/data/types"

export interface WorkSlot {
  id: number
  title: string
  status: string
  ticket_status?: string | null
  owner_ref?: string | null
  unit_id?: string | null
  worker_id?: number | null
  worker_name?: string | null
  vendor_id?: number | null
  vendor_name?: string | null
  start?: string | null
  end?: string | null
  previous_worker_name?: string | null
  previous_vendor_name?: string | null
  previous_start?: string | null
  previous_end?: string | null
  reason?: string | null
  reason_code?: string | null
  travel_minutes?: number | null
}

export interface Progress {
  kind: string
  label: string
}

export interface OperatorSource {
  kind: string
  id: string | number
  label: string
}

export interface OperatorMessage {
  id: string
  role: "user" | "assistant"
  text: string
  created_at?: string | null
  progress: Progress[]
  sources: OperatorSource[]
  proposal_id?: number | null
}

export interface OperatorProposal {
  id: number
  status: string
  tickets: WorkSlot[]
  created_at?: string | null
  applied_at?: string | null
}

export interface OperatorChatSummary {
  id: number
  title?: string | null
  case_id?: number | null
  reservation_id?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface OperatorChat extends OperatorChatSummary {
  messages: OperatorMessage[]
  proposals: OperatorProposal[]
  available_tickets: WorkSlot[]
}

export type OperatorStreamEvent =
  | { type: "progress"; kind: string; label: string }
  | { type: "complete"; chat: OperatorChat }
  | { type: "error"; code?: string; message?: string; details?: Record<string, unknown> }

export interface OnShiftPerson {
  sub?: string
  id?: number | string
  name?: string
  until?: string | null
  team?: string
  [key: string]: unknown
}

export interface TeamCoverage {
  team: string
  eligible: boolean
  on_shift: OnShiftPerson[]
  next_available_at: string | null
}

export interface RoutingDecision {
  team: string | null
  status: string
  reason: string
  lesson_id?: number | null
  source_ticket_id?: number | null
  coverage?: TeamCoverage | null
}

export interface AssignmentCorrectionRecord {
  id: number
  ticket_id: number
  case_id?: number | null
  property_id: string
  work_type: string
  scope: "once" | "property"
  owner_ref: string
  reason: string
  actor_sub: string
  actor_name: string
  before: RoutingDecision
  assigned_at: string
}

export interface AssignmentCorrectionView {
  can_teach_property?: boolean
  ticket_id: number
  property_id: string
  work_type: string
  owner_ref: string
  status: string
  eligible_teams: TeamCoverage[]
  correction: AssignmentCorrectionRecord | null
  decision: RoutingDecision
}

export interface AssignmentCorrectionInput {
  owner_ref: string
  reason: string
  scope?: "once" | "property"
}

export interface OperatingLessonRun {
  id: number
  trigger: "nightly" | "manual" | string
  actor_sub: string
  created_at: string
  candidates: number
}

export interface OperatingLessonEvidence {
  accepted_by?: string | null
  accepted_at?: string | null
  proved_at?: string | null
  proof_kind?: string | null
  note?: string | null
}

export interface OperatingLessonReplay {
  lesson_id: number
  ticket_id: number
  as_of: string
  before: RoutingDecision
  after: RoutingDecision
  matched: boolean
}

export interface OperatingLesson {
  id: number
  correction_id: number
  source_ticket_id: number
  source_case_id?: number | null
  source_event_id?: number | null
  review_run_id: number
  property_id: string
  work_type: string
  owner_ref: string
  reason: string
  evidence: OperatingLessonEvidence
  replay?: OperatingLessonReplay | null
  status: "pending" | "approved" | "superseded" | "rejected" | string
  created_at: string
  approved_at?: string | null
  approved_by?: string | null
  rejected_at?: string | null
  rejected_by?: string | null
  rejection_reason?: string | null
  blocked_reason?: string | null
}

export interface OperatingLessonsListResponse {
  items: OperatingLesson[]
  latest_run: OperatingLessonRun | null
}

export interface OperatingLessonReviewResponse {
  run: OperatingLessonRun
  items: OperatingLesson[]
}

export class OperatorApiError extends Error {
  readonly status: number
  readonly code: string | null
  readonly details?: Record<string, unknown>

  constructor(
    message: string,
    status: number,
    code: string | null = null,
    details?: Record<string, unknown>,
  ) {
    super(message)
    this.name = "OperatorApiError"
    this.status = status
    this.code = code
    this.details = details
    Object.setPrototypeOf(this, new.target.prototype)
  }
}

export class ProposalStaleError extends OperatorApiError {
  override readonly status = 409 as const
  override readonly code = "proposal_stale" as const
  readonly chat: OperatorChat | null

  constructor(
    message: string,
    chat: OperatorChat | null = null,
    details?: Record<string, unknown>,
  ) {
    super(message, 409, "proposal_stale", details ?? (chat ? { chat } : undefined))
    this.name = "ProposalStaleError"
    this.chat = chat
    Object.setPrototypeOf(this, new.target.prototype)
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function isOperatorChat(value: unknown): value is OperatorChat {
  return (
    isRecord(value) &&
    typeof value.id === "number" &&
    Array.isArray(value.messages) &&
    Array.isArray(value.proposals) &&
    Array.isArray(value.available_tickets)
  )
}

function isAbortError(error: unknown): boolean {
  return (
    (typeof DOMException !== "undefined" && error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  )
}

function extractStaleChat(payload: unknown, details?: Record<string, unknown>): OperatorChat | null {
  const candidates: unknown[] = []
  if (isRecord(payload)) {
    if (isRecord(payload.error) && isRecord(payload.error.details)) {
      candidates.push(payload.error.details.chat)
    }
    if (isRecord(payload.detail)) {
      if (isRecord(payload.detail.error) && isRecord(payload.detail.error.details)) {
        candidates.push(payload.detail.error.details.chat)
      }
      if (isRecord(payload.detail.details)) {
        candidates.push(payload.detail.details.chat)
      }
      candidates.push(payload.detail.chat)
    }
    if (isRecord(payload.details)) {
      candidates.push(payload.details.chat)
    }
    candidates.push(payload.chat)
  }
  if (details) {
    candidates.push(details.chat)
  }
  for (const candidate of candidates) {
    if (isOperatorChat(candidate)) return candidate
  }
  return null
}

function parseErrorPayload(
  payload: unknown,
  status: number,
): {
  message: string
  code: string | null
  details?: Record<string, unknown>
  staleChat: OperatorChat | null
} {
  const fallback = `Request failed (${status})`
  if (!isRecord(payload)) {
    return { message: fallback, code: null, details: undefined, staleChat: null }
  }

  let errorObj: Record<string, unknown> | null = null
  if (isRecord(payload.detail) && isRecord(payload.detail.error)) {
    errorObj = payload.detail.error
  } else if (isRecord(payload.error)) {
    errorObj = payload.error
  } else if (isRecord(payload.detail)) {
    errorObj = payload.detail
  } else if (typeof payload.message === "string" || typeof payload.code === "string") {
    errorObj = payload
  }

  const code =
    typeof errorObj?.code === "string" && errorObj.code.length > 0
      ? errorObj.code
      : typeof payload.code === "string" && payload.code.length > 0
        ? payload.code
        : null

  const message =
    (typeof errorObj?.message === "string" && errorObj.message) ||
    (typeof payload.error === "string" && payload.error) ||
    (typeof payload.detail === "string" && payload.detail) ||
    (typeof payload.message === "string" && payload.message) ||
    fallback

  const details = isRecord(errorObj?.details)
    ? errorObj.details
    : isRecord(payload.details)
      ? payload.details
      : undefined

  const staleChat = extractStaleChat(payload, details)
  return { message, code, details, staleChat }
}

export async function operatorRequest(
  actor: DevActorClaims,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<Response> {
  const response = await fetch(API_V1 + path, {
    headers: devActorHeaders(actor, { "Content-Type": "application/json" }),
    method: body === undefined ? "GET" : "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
  if (!response.ok) {
    const raw = await response.text().catch(() => "")
    let parsed: unknown = null
    if (raw) {
      try {
        parsed = JSON.parse(raw)
      } catch {
        parsed = null
      }
    }
    const { message, code, details, staleChat } = parseErrorPayload(parsed, response.status)
    if (response.status === 409 && code === "proposal_stale") {
      throw new ProposalStaleError(message, staleChat, details)
    }
    throw new OperatorApiError(message, response.status, code, details)
  }
  return response
}

const base = "/operator-copilot/chats"

export async function loadChat(
  actor: DevActorClaims,
  caseId: number,
  signal?: AbortSignal,
): Promise<OperatorChat | null> {
  const response = await operatorRequest(
    actor,
    `${base}?case_id=${encodeURIComponent(String(caseId))}`,
    undefined,
    signal,
  )
  const list = (await response.json()) as { items?: OperatorChatSummary[] }
  const first = list.items?.[0]
  return first ? readChat(actor, first.id, signal) : null
}

export async function readChat(
  actor: DevActorClaims,
  id: number,
  signal?: AbortSignal,
): Promise<OperatorChat> {
  return (await operatorRequest(actor, `${base}/${id}`, undefined, signal)).json() as Promise<OperatorChat>
}

export async function createChat(
  actor: DevActorClaims,
  caseId: number,
  signal?: AbortSignal,
): Promise<OperatorChat> {
  return (
    await operatorRequest(actor, base, { case_id: caseId }, signal)
  ).json() as Promise<OperatorChat>
}

export async function applyProposal(
  actor: DevActorClaims,
  id: number,
  proposal: number,
  signal?: AbortSignal,
): Promise<OperatorChat> {
  try {
    const response = await operatorRequest(
      actor,
      `${base}/${id}/proposals/${proposal}/apply`,
      {},
      signal,
    )
    return (await response.json()) as OperatorChat
  } catch (error) {
    if (error instanceof ProposalStaleError) throw error
    if (error instanceof OperatorApiError && error.status === 409 && error.code === "proposal_stale") {
      const refreshed = extractStaleChat(null, error.details)
      throw new ProposalStaleError(error.message, refreshed, error.details)
    }
    throw error
  }
}

function getStreamReader(
  body: ReadableStream<Uint8Array>,
): {
  reader: ReadableStreamDefaultReader<Uint8Array | string>
  decoder: TextDecoder | null
} {
  if (typeof TextDecoderStream === "function" && typeof body.pipeThrough === "function") {
    try {
      const textStream = new TextDecoderStream() as unknown as ReadableWritablePair<
        string,
        Uint8Array
      >
      return {
        reader: body.pipeThrough(textStream).getReader(),
        decoder: null,
      }
    } catch {
      // Fall back to direct byte reader + TextDecoder when TextDecoderStream is unavailable or throws.
    }
  }
  return {
    reader: body.getReader(),
    decoder: new TextDecoder("utf-8"),
  }
}

export async function sendTurn(
  actor: DevActorClaims,
  chat: number,
  text: string,
  ticketIds: number[],
  requestId: string,
  assignmentMode: "apply" | "propose",
  onProgress: (value: Progress) => void,
  signal?: AbortSignal,
): Promise<OperatorChat> {
  const response = await operatorRequest(
    actor,
    `${base}/${chat}/turns`,
    {
      text,
      ticket_ids: ticketIds,
      request_id: requestId,
      assignment_mode: assignmentMode,
    },
    signal,
  )
  if (!response.body) {
    throw new OperatorApiError("The connection closed. Reload the conversation.", 0, "stream_closed")
  }

  const { reader, decoder } = getStreamReader(response.body)
  const onAbort = () => {
    void reader.cancel(signal?.reason).catch(() => {})
  }
  if (signal) {
    if (signal.aborted) {
      void reader.cancel(signal.reason).catch(() => {})
      try {
        reader.releaseLock()
      } catch {
        // Ignore if lock was already released.
      }
      throw signal.reason instanceof Error
        ? signal.reason
        : new DOMException("The operation was aborted.", "AbortError")
    }
    signal.addEventListener("abort", onAbort, { once: true })
  }

  let buffer = ""
  let streamDone = false
  try {
    while (true) {
      let chunk: ReadableStreamReadResult<Uint8Array | string>
      try {
        chunk = await reader.read()
      } catch (error) {
        if (signal?.aborted || isAbortError(error)) throw error
        if (error instanceof OperatorApiError) throw error
        throw new OperatorApiError(
          "The connection closed before the result arrived. Reload the conversation.",
          0,
          "stream_closed",
        )
      }

      if (signal?.aborted) {
        throw signal.reason instanceof Error
          ? signal.reason
          : new DOMException("The operation was aborted.", "AbortError")
      }

      const { value, done } = chunk
      streamDone = done

      if (typeof value === "string") {
        buffer += value
      } else if (value) {
        buffer += decoder ? decoder.decode(value, { stream: true }) : new TextDecoder("utf-8").decode(value)
      }
      if (done && decoder) {
        buffer += decoder.decode()
      }

      const lines = buffer.split(/\r?\n/)
      buffer = done ? "" : (lines.pop() ?? "")

      for (const rawLine of lines) {
        const line = rawLine.trim()
        if (!line) continue

        let event: unknown
        try {
          event = JSON.parse(line)
        } catch {
          throw new OperatorApiError(
            "Received a malformed update from the copilot stream. Reload the conversation.",
            502,
            "malformed_stream",
          )
        }

        if (!isRecord(event) || typeof event.type !== "string") {
          throw new OperatorApiError(
            "Received an unexpected event from the copilot stream. Reload the conversation.",
            502,
            "malformed_stream",
          )
        }

        if (event.type === "progress") {
          onProgress({
            kind: typeof event.kind === "string" ? event.kind : "",
            label: typeof event.label === "string" ? event.label : "",
          })
          continue
        }
        if (event.type === "complete") {
          if (!isOperatorChat(event.chat)) {
            throw new OperatorApiError(
              "Received an incomplete result from the copilot stream. Reload the conversation.",
              502,
              "malformed_stream",
            )
          }
          return event.chat
        }
        if (event.type === "error") {
          const code = typeof event.code === "string" && event.code.length > 0 ? event.code : "turn_failed"
          const message =
            typeof event.message === "string" && event.message.length > 0
              ? event.message
              : "The copilot could not finish this turn."
          const details = isRecord(event.details) ? event.details : undefined
          throw new OperatorApiError(message, 500, code, details)
        }
      }

      if (done) {
        throw new OperatorApiError(
          "The connection closed before the result arrived. Reload the conversation.",
          0,
          "stream_closed",
        )
      }
    }
  } finally {
    if (signal) {
      signal.removeEventListener("abort", onAbort)
    }
    if (!streamDone) {
      await reader.cancel().catch(() => {})
    }
    try {
      reader.releaseLock()
    } catch {
      // Ignore if lock was already released.
    }
  }
}

const lessonsBase = "/operations/lessons"

export async function getAssignmentCorrection(
  actor: DevActorClaims,
  ticketId: number,
  signal?: AbortSignal,
): Promise<AssignmentCorrectionView> {
  return (
    await operatorRequest(actor, `/tickets/${ticketId}/assignment-correction`, undefined, signal)
  ).json() as Promise<AssignmentCorrectionView>
}

export async function correctAssignment(
  actor: DevActorClaims,
  ticketId: number,
  input: AssignmentCorrectionInput,
  signal?: AbortSignal,
): Promise<AssignmentCorrectionView> {
  return (
    await operatorRequest(
      actor,
      `/tickets/${ticketId}/assignment-correction`,
      {
        owner_ref: input.owner_ref,
        reason: input.reason,
        scope: input.scope ?? "once",
      },
      signal,
    )
  ).json() as Promise<AssignmentCorrectionView>
}

export async function listOperatingLessons(
  actor: DevActorClaims,
  signal?: AbortSignal,
): Promise<OperatingLessonsListResponse> {
  return (
    await operatorRequest(actor, lessonsBase, undefined, signal)
  ).json() as Promise<OperatingLessonsListResponse>
}

export async function runOperatingLessonsReview(
  actor: DevActorClaims,
  signal?: AbortSignal,
): Promise<OperatingLessonReviewResponse> {
  return (
    await operatorRequest(actor, `${lessonsBase}/review`, {}, signal)
  ).json() as Promise<OperatingLessonReviewResponse>
}

export async function approveOperatingLesson(
  actor: DevActorClaims,
  lessonId: number,
  signal?: AbortSignal,
): Promise<OperatingLesson> {
  return (
    await operatorRequest(actor, `${lessonsBase}/${lessonId}/approve`, {}, signal)
  ).json() as Promise<OperatingLesson>
}

export async function rejectOperatingLesson(
  actor: DevActorClaims,
  lessonId: number,
  reason?: string | null,
  signal?: AbortSignal,
): Promise<OperatingLesson> {
  const trimmed = typeof reason === "string" ? reason.trim() : ""
  const body = trimmed ? { reason: trimmed } : {}
  return (
    await operatorRequest(actor, `${lessonsBase}/${lessonId}/reject`, body, signal)
  ).json() as Promise<OperatingLesson>
}

export async function replayOperatingLesson(
  actor: DevActorClaims,
  lessonId: number,
  ticketId?: number | null,
  signal?: AbortSignal,
): Promise<OperatingLessonReplay> {
  const body = ticketId === undefined ? {} : { ticket_id: ticketId }
  return (
    await operatorRequest(actor, `${lessonsBase}/${lessonId}/replay`, body, signal)
  ).json() as Promise<OperatingLessonReplay>
}
