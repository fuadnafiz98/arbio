import type {
  AccessCode,
  ArbioUnit,
  CallKind,
  CallSession,
  CaseRecord,
  ChatMessage,
  ClaimCheckResult,
  Conversation,
  CopilotCard,
  DevActorClaims,
  DevPersona,
  FieldJob,
  GuestEntryConsent,
  KnowledgeEntry,
  OpsEmail,
  OwnerApproval,
  OwnerMessage,
  PersonRecord,
  Reservation,
  SituationRecord,
  SmartLockDevice,
} from "@/data/types"

/**
 * Defaults to same-origin (proxied to http://127.0.0.1:4000 by Vite's /api proxy).
 * Override with VITE_API_BASE_URL if running against a remote backend.
 */
export const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ?? ""
export const API_V1 = `${API_ORIGIN}/api/v1`

export function resolveMediaUrl(url?: string | null): string | undefined {
  if (!url) return undefined
  if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("data:") || url.startsWith("blob:")) {
    return url
  }
  return `${API_ORIGIN}${url.startsWith("/") ? url : `/${url}`}`
}

export function buildWsUrl(wsPath: string): string {
  if (wsPath.startsWith("ws://") || wsPath.startsWith("wss://")) return wsPath
  const normalized = wsPath.startsWith("/") ? wsPath : `/${wsPath}`
  if (API_ORIGIN) {
    return `${API_ORIGIN.replace(/^http/i, "ws")}${normalized}`
  }
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:"
    return `${proto}//${window.location.host}${normalized}`
  }
  return `ws://127.0.0.1:4000${normalized}`
}

export interface BootstrapPayload {
  snapshotAt: string
  units: ArbioUnit[]
  smartLocks: SmartLockDevice[]
  accessCodes: AccessCode[]
  reservations: Reservation[]
  conversations: Conversation[]
  jobs: FieldJob[]
  knowledge: KnowledgeEntry[]
  people: PersonRecord[]
  emails: OpsEmail[]
  situations: SituationRecord[]
  cases: CaseRecord[]
  ownerApprovals: OwnerApproval[]
  ownerMessages: OwnerMessage[]
  guestEntryConsents?: GuestEntryConsent[]
  activeCalls?: CallSession[]
}

export interface GuestMessageResponse {
  guestMessage: ChatMessage
  aiReply: ChatMessage | null
  case: CaseRecord | null
  decisionScores?: Record<string, unknown> | null
  claimCheck?: ClaimCheckResult | null
  copilotCard?: CopilotCard | null
  escalatedToHuman?: boolean
}

export interface VoiceNoteResponse {
  guestMessage: ChatMessage
  transcript: string
  aiReply: ChatMessage | null
  aiAudioUrl: string | null
  decisionScores?: Record<string, unknown> | null
  claimCheck?: ClaimCheckResult | null
  case: CaseRecord | null
}

export interface AgentReplyResult {
  ok: boolean
  blocked: boolean
  message?: ChatMessage
  claimCheck?: ClaimCheckResult | null
  warnings: string[]
  refusedReasons: string[]
  error?: string
}

export interface UnlockResponse {
  ok: boolean
  unlocked: boolean
  message: string
  reason?: string
  suggestBackupKeybox?: boolean
  vaultHandle?: string
  lock?: SmartLockDevice
}

export interface CreateCallSessionResponse {
  sessionId: string
  wsUrl: string
  status: CallSession["status"]
  session: CallSession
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

export async function fetchHealth(signal?: AbortSignal) {
  const res = await fetch(`${API_V1}/health`, { signal })
  if (!res.ok) throw new Error(`Health check failed (${res.status})`)
  return readJsonSafe<Record<string, unknown>>(res)
}

export async function fetchBootstrap(signal?: AbortSignal): Promise<BootstrapPayload> {
  const res = await fetch(`${API_V1}/bootstrap`, { signal })
  if (!res.ok) throw new Error(`Bootstrap failed (${res.status})`)
  return readJsonSafe<BootstrapPayload>(res)
}

export async function postGuestMessage(
  reservationId: string,
  body: string,
  files?: File[]
): Promise<GuestMessageResponse> {
  let res: Response
  if (files && files.length > 0) {
    const form = new FormData()
    form.append("body", body)
    for (const file of files) {
      form.append("files", file, file.name)
    }
    res = await fetch(`${API_V1}/conversations/${encodeURIComponent(reservationId)}/messages`, {
      method: "POST",
      body: form,
    })
  } else {
    res = await fetch(`${API_V1}/conversations/${encodeURIComponent(reservationId)}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ body }),
    })
  }
  if (!res.ok) {
    const detail = await res.text().catch(() => "")
    throw new Error(`Send guest message failed (${res.status}): ${detail}`)
  }
  return readJsonSafe<GuestMessageResponse>(res)
}

export async function postVoiceNote(
  reservationId: string,
  audioBlob: Blob,
  options?: { filename?: string; wantAudioReply?: boolean; transcriptHint?: string }
): Promise<VoiceNoteResponse> {
  const form = new FormData()
  const filename =
    options?.filename ??
    (audioBlob.type.includes("wav") ? "voice-note.wav" : "voice-note.webm")
  form.append("audio", audioBlob, filename)
  form.append("wantAudioReply", options?.wantAudioReply === false ? "false" : "true")
  if (options?.transcriptHint) {
    form.append("transcriptHint", options.transcriptHint)
  }

  const res = await fetch(
    `${API_V1}/conversations/${encodeURIComponent(reservationId)}/voice-notes`,
    {
      method: "POST",
      body: form,
    }
  )
  if (!res.ok) {
    const detail = await res.text().catch(() => "")
    throw new Error(`Voice note failed (${res.status}): ${detail}`)
  }
  return readJsonSafe<VoiceNoteResponse>(res)
}

export async function postAgentReply(
  conversationId: string,
  body: string,
  senderName = "Lena Hartmann"
): Promise<AgentReplyResult> {
  const res = await fetch(
    `${API_V1}/conversations/${encodeURIComponent(conversationId)}/agent-reply`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ body, senderName }),
    }
  )
  const payload = await readJsonSafe<{
    detail?: {
      blocked?: boolean
      claimCheck?: ClaimCheckResult
      refusedReasons?: string[]
      message?: string
    } | string
    blocked?: boolean
    message?: ChatMessage
    claimCheck?: ClaimCheckResult
    warnings?: string[]
    refusedReasons?: string[]
  }>(res)

  if (res.status === 400) {
    const nested = typeof payload.detail === "object" && payload.detail !== null ? payload.detail : undefined
    const claimCheck = payload.claimCheck ?? nested?.claimCheck ?? null
    const refusedReasons =
      claimCheck?.refusedReasons ??
      payload.refusedReasons ??
      nested?.refusedReasons ??
      (typeof payload.detail === "string" ? [payload.detail] : ["Blocked by Arbio safety guardrail (HR3/HR8)."])
    return {
      ok: false,
      blocked: true,
      claimCheck,
      warnings: claimCheck?.warnings ?? [],
      refusedReasons,
      error: refusedReasons[0],
    }
  }

  if (!res.ok) {
    throw new Error(`Agent reply failed (${res.status})`)
  }

  return {
    ok: true,
    blocked: false,
    message: payload.message,
    claimCheck: payload.claimCheck ?? null,
    warnings: payload.warnings ?? payload.claimCheck?.warnings ?? [],
    refusedReasons: [],
  }
}

export async function postCopilotDraft(conversationId: string): Promise<CopilotCard> {
  const res = await fetch(
    `${API_V1}/conversations/${encodeURIComponent(conversationId)}/copilot-draft`,
    { method: "POST" }
  )
  if (!res.ok) throw new Error(`Copilot draft failed (${res.status})`)
  return readJsonSafe<CopilotCard>(res)
}

export async function postMarkConversationRead(conversationId: string): Promise<Conversation> {
  const res = await fetch(
    `${API_V1}/conversations/${encodeURIComponent(conversationId)}/read`,
    { method: "POST" }
  )
  if (!res.ok) throw new Error(`Mark read failed (${res.status})`)
  return readJsonSafe<Conversation>(res)
}

export async function postRemoteUnlock(
  lockId: string,
  payload?: { reservationId?: string; caseId?: string; actor?: string }
): Promise<UnlockResponse> {
  const res = await fetch(`${API_V1}/locks/${encodeURIComponent(lockId)}/unlock`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload ?? { actor: "guest" }),
  })
  if (!res.ok) throw new Error(`Unlock failed (${res.status})`)
  return readJsonSafe<UnlockResponse>(res)
}

export async function postCaseConsent(
  caseId: string,
  payload: {
    reservationResourceId: string
    kind: "entry" | "move" | "fallback_booking" | "contact"
    termsSummary: string
    attendedOnly?: boolean
  }
) {
  const res = await fetch(`${API_V1}/cases/${encodeURIComponent(caseId)}/consent`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
  if (!res.ok) throw new Error(`Consent submission failed (${res.status})`)
  return readJsonSafe<{ consent: Record<string, unknown>; case: CaseRecord }>(res)
}

export async function postCreateVoiceSession(payload: {
  reservationId: string
  callKind: CallKind
  initiatedBy: "guest" | "operator"
  cameraEnabled?: boolean
  caseId?: string
  language?: string
}): Promise<CreateCallSessionResponse> {
  const res = await fetch(`${API_V1}/voice/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    const detail = await res.text().catch(() => "")
    throw new Error(`Create voice session failed (${res.status}): ${detail}`)
  }
  return readJsonSafe<CreateCallSessionResponse>(res)
}

export async function postAcceptVoiceSession(
  sessionId: string,
  operatorId = "Lena Hartmann"
): Promise<{
  sessionId: string
  wsUrl: string
  status: CallSession["status"]
  operatorId: string
  copilotLive: boolean
}> {
  const res = await fetch(`${API_V1}/voice/sessions/${encodeURIComponent(sessionId)}/accept`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ operatorId }),
  })
  if (!res.ok) throw new Error(`Accept session failed (${res.status})`)
  return readJsonSafe(res)
}

export async function postDeclineVoiceSession(
  sessionId: string,
  fallbackToAi = true
): Promise<{
  sessionId: string
  status: CallSession["status"]
  fallbackToAi: boolean
}> {
  const res = await fetch(`${API_V1}/voice/sessions/${encodeURIComponent(sessionId)}/decline`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fallbackToAi }),
  })
  if (!res.ok) throw new Error(`Decline session failed (${res.status})`)
  return readJsonSafe(res)
}

export async function postHandoffVoiceSession(
  sessionId: string,
  reason: "guest_requested" | "operator_takeover" = "guest_requested",
  operatorId = "Lena Hartmann"
): Promise<{
  sessionId: string
  status: CallSession["status"]
  operatorId?: string
}> {
  const res = await fetch(`${API_V1}/voice/sessions/${encodeURIComponent(sessionId)}/handoff`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason, operatorId }),
  })
  if (!res.ok) throw new Error(`Handoff session failed (${res.status})`)
  return readJsonSafe(res)
}

export function openEventStream(): EventSource {
  return new EventSource(`${API_V1}/stream?heartbeatSec=15`)
}

function encodeAsciiJson(value: unknown): string {
  return JSON.stringify(value).replace(/[\u0080-\uffff]/g, (ch) =>
    `\\u${ch.charCodeAt(0).toString(16).padStart(4, "0")}`
  )
}

export function devActorHeaders(actor: DevActorClaims, extra?: Record<string, string>): HeadersInit {
  // ASCII-escape any non-Latin-1 characters (e.g. names with diacritics) so fetch() never rejects headers,
  // while preserving actor.name so server audit fields (accepted_by, actor_name) record human names.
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

export async function fetchSimPersonas(signal?: AbortSignal): Promise<DevPersona[]> {
  const res = await fetch(`${API_V1}/sim/personas`, { signal })
  if (!res.ok) throw new Error(await readApiError(res, "Load demo personas failed"))
  const payload = await readJsonSafe<{ items?: DevPersona[] }>(res)
  return Array.isArray(payload.items) ? payload.items : []
}

export async function postPropertyConsentDecision(
  ticketId: string | number,
  actor: DevActorClaims,
  payload: {
    answer: "yes" | "no" | "call_me"
    note?: string
    option_id?: string
  }
): Promise<{ id: number; status?: string; [key: string]: unknown }> {
  const res = await fetch(`${API_V1}/property/consents/${encodeURIComponent(String(ticketId))}`, {
    method: "POST",
    headers: devActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Owner consent decision failed"))
  }
  return readJsonSafe(res)
}

export async function postUploadPhoto(
  file: File,
  actor: DevActorClaims
): Promise<{ url: string; mime: string }> {
  const form = new FormData()
  form.append("file", file, file.name || "proof.jpg")
  const res = await fetch(`${API_V1}/uploads`, {
    method: "POST",
    headers: devActorHeaders(actor),
    body: form,
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Photo upload failed"))
  }
  return readJsonSafe(res)
}

export async function postVendorAcceptTicket(
  ticketId: number,
  actor: DevActorClaims,
  payload: { planned_at?: string; worker_id?: number; offer_generation?: number } = {}
): Promise<{ id: number; status?: string; [key: string]: unknown }> {
  const res = await fetch(`${API_V1}/vendor/tickets/${encodeURIComponent(String(ticketId))}/accept`, {
    method: "POST",
    headers: devActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Vendor ticket accept failed"))
  }
  return readJsonSafe(res)
}

export async function postVendorUpdateTicket(
  ticketId: number,
  actor: DevActorClaims,
  payload: { note?: string; blocked_on?: string; photos?: string[]; cost_estimate_eur?: number }
): Promise<{ id: number; status?: string; [key: string]: unknown }> {
  const res = await fetch(`${API_V1}/vendor/tickets/${encodeURIComponent(String(ticketId))}/update`, {
    method: "POST",
    headers: devActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Vendor ticket update failed"))
  }
  return readJsonSafe(res)
}

export async function postVendorDoneTicket(
  ticketId: number,
  actor: DevActorClaims,
  payload: {
    note?: string
    photos?: string[]
    reading?: Record<string, unknown>
    offer_generation?: number
  }
): Promise<{ id: number; status?: string; reading?: Record<string, unknown> | null }> {
  const res = await fetch(`${API_V1}/vendor/tickets/${encodeURIComponent(String(ticketId))}/done`, {
    method: "POST",
    headers: devActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Vendor completion failed"))
  }
  return readJsonSafe(res)
}

export async function postVendorRequestEntry(
  ticketId: number,
  actor: DevActorClaims
): Promise<{ id?: number; status?: string; [key: string]: unknown }> {
  const res = await fetch(
    `${API_V1}/vendor/tickets/${encodeURIComponent(String(ticketId))}/request-entry`,
    {
      method: "POST",
      headers: devActorHeaders(actor, { "Content-Type": "application/json" }),
      body: JSON.stringify({}),
    }
  )
  if (!res.ok) {
    throw new Error(await readApiError(res, "Guest entry request failed"))
  }
  return readJsonSafe(res)
}

export async function postGuestEntryConsentDecision(
  caseId: string | number,
  decisionTicketId: number,
  payload: {
    reservationResourceId: string
    answer: "yes" | "no"
  }
): Promise<GuestEntryConsent> {
  const res = await fetch(
    `${API_V1}/cases/${encodeURIComponent(String(caseId))}/entry-consents/${encodeURIComponent(String(decisionTicketId))}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  )
  if (!res.ok) {
    throw new Error(await readApiError(res, "Entry consent response failed"))
  }
  return readJsonSafe<GuestEntryConsent>(res)
}

export interface ServerTicketSummary {
  id: number
  type: string
  kind?: string | null
  title: string
  owner_type: string
  owner_ref: string
  owner_name?: string | null
  status: string
  case_id?: number | null
  case_ids?: number[] | null
  unit_id?: string | null
  unit_name?: string | null
  due_at?: string | null
  updated_at?: string | null
  blocked_by?: number[]
}

export async function fetchCaseHandoverTickets(
  caseId: string | number,
  actor: DevActorClaims,
  signal?: AbortSignal
): Promise<ServerTicketSummary[]> {
  const params = new URLSearchParams({
    case_id: String(caseId),
    type: "handover",
  })
  const res = await fetch(`${API_V1}/tickets?${params.toString()}`, {
    headers: devActorHeaders(actor),
    signal,
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Load handover tickets failed"))
  }
  const payload = await readJsonSafe<{ items?: ServerTicketSummary[] }>(res)
  return Array.isArray(payload.items) ? payload.items : []
}

export async function postTicketDone(
  ticketId: number,
  actor: DevActorClaims,
  payload: { note: string }
): Promise<{ id: number; status: string }> {
  const res = await fetch(`${API_V1}/tickets/${encodeURIComponent(String(ticketId))}/done`, {
    method: "POST",
    headers: devActorHeaders(actor, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    throw new Error(await readApiError(res, "Complete handover failed"))
  }
  return readJsonSafe<{ id: number; status: string }>(res)
}
