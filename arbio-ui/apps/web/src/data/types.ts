export type CaseScope = "reservation" | "unit" | "building"
export type CasePriority = "urgent" | "high" | "medium" | "low"
export type CaseStatus =
  | "open"
  | "waiting_team"
  | "waiting_owner"
  | "waiting_guest"
  | "resolved"

export type TeamName =
  | "Guest Communication"
  | "Property Management"
  | "Cleaning Partner"
  | "Maintenance"
  | "Guest Experience"
  | "Central Ops"
  | "FinOps"

export interface ArbioUnit {
  resourceId: string
  name: string
  headline: string
  sku: string
  city: string
  propertyName: string
  buildingId?: string | null
  buildingName: string
  address: string | { street?: string; city?: string; zipCode?: string }
  bedrooms: number
  bathrooms: number
  maxOccupancy: number
  avgRating: number
  floor: number
  area: number
  locationInBuilding: string
  maxPetsAllowed: number
  wifi: {
    networkName?: string
    ssid?: string
    password?: string
    notes?: string
  } | null
  checkInSteps: {
    layer: string
    title: string
    instructions: string
    smartLockResourceId?: string | null
    code?: string | null
  }[]
  lockIds: string[]
  amenities: {
    name: string
    status: string
    notes?: string | null
  }[]
  houseRules: Record<string, unknown>
  operationalNotes: string
}

export interface SmartLockDevice {
  resourceId: string
  provider: string
  externalId: string
  name: string
  type: string
  deviceKind: string
  hasKeypad: boolean
  status: string
  batteryLevel: number | null
  lockState: string | null
  lastSeenAt: string
}

export interface AccessCode {
  resourceId: string
  smartLockResourceId: string
  reservationResourceId: string
  code: string
  validFrom: string
  validUntil: string
  status: string
}

export interface Reservation {
  resourceId: string
  unitResourceId: string
  listingName: string
  channelName: string
  lifecycleState: string
  paymentState: string
  arrivalDate: string
  departureDate: string
  checkInTime: string
  checkOutTime: string
  totalPrice: number
  totalPaid: number
  guest: {
    fullName: string
    email: string
    phone: string
    country: string
    preferredLanguage: string
    composition: {
      numberOfGuests: number
      adults: number
      children: number
      infants: number
    }
  }
  guestNotes: string | null
  invoiceTo: string | null
  nightlyRate: number | null
  extras: unknown[]
}

export interface MessageAttachment {
  id?: string
  kind?: "image" | "audio" | "document" | "keyframe" | string
  filename?: string
  mimeType?: string
  url?: string
  sizeBytes?: number
  durationMs?: number
}

export interface ClaimCheckResult {
  passed: boolean
  blocked: boolean
  warnings: string[]
  refusedReasons: string[]
}

export interface CopilotCard {
  conversationId: string
  caseId?: string | null
  owed: string[]
  doNext: string[]
  dont: string[]
  draftReply: string
  warnings: string[]
  language: string
  updatedAt?: string
}

export type CallKind = "ai_voice" | "ai_video" | "human_audio" | "human_video"

export type CallStatus =
  | "ringing"
  | "connecting"
  | "active_ai"
  | "handoff_ringing"
  | "active_human"
  | "declined"
  | "ended"

export interface CallSession {
  sessionId: string
  reservationId: string
  caseId?: string | null
  callKind: CallKind
  status: CallStatus
  initiatedBy: "guest" | "operator" | string
  operatorId?: string | null
  handoffStatus?: "ringing" | "acknowledged" | "connected" | "unavailable" | "unanswered" | "declined" | null
  handoffTicketId?: number | null
  cameraEnabled?: boolean
  language?: string | null
  startedAt?: string | null
  endedAt?: string | null
  summary?: string | null
  copilotCard?: CopilotCard | null
}

export interface CallTranscriptLine {
  id: string
  sessionId: string
  speaker: "guest" | "ai" | "human_staff" | string
  text: string
  translatedText?: string | null
  isFinal: boolean
  at: string
}

export interface CallKeyframe {
  id: string
  sessionId: string
  url?: string
  dataBase64?: string
  scores?: Record<string, unknown>
  at: string
}

export interface ChatMessage {
  id: string
  clientKey?: string
  conversationId?: string
  reservationResourceId?: string
  body: string
  isIncoming: boolean
  sentBy: string | null
  sentAt: string
  modality?: "text" | "voice_note" | "call_summary" | string
  authorKind?: string
  replyFeedbackId?: string | null
  language?: string | null
  attachments?: MessageAttachment[]
  claimCheck?: ClaimCheckResult | null
  decisionScores?: Record<string, unknown> | null
  deliveryStatus?: string
}

export interface Conversation {
  id: string
  reservationResourceId: string
  channel: string
  recipientName: string
  hasUnreadMessages: boolean
  unreadMessageCount?: number
  latestActivityAt: string
  speaker?: string
  speakerLockedUntil?: string | null
  speakerPinned?: boolean
  messages: ChatMessage[]
}

export interface DevActorClaims {
  role: "guest" | "admin" | "vendor" | "property_manager" | "service"
  sub: string
  name?: string | null
  reservation_ids?: string[]
  verified?: boolean
  team?: string | null
  vendor_id?: number | null
  worker_id?: number | null
  property_ids?: string[]
  step_up?: boolean
  language?: string | null
}

export interface DevPersona {
  label: string
  claims: DevActorClaims
}

export interface FieldJob {
  jobId: number
  ticketId?: number
  caseId?: string | null
  vendorId?: number | null
  workerId?: number | null
  rawStatus?: string
  startedAt?: string | null
  plannerManaged?: boolean
  plannedStart?: string | null
  plannedEnd?: string | null
  offerGeneration?: number | null
  proofType?: string | null
  quoteRequired?: boolean
  assessmentOnly?: boolean
  approvedQuoteDecisionId?: number | null
  costEstimateEur?: number | null
  budgetCeilingEur?: number | null
  entryRequired?: boolean
  listingExternalId: string
  unitResourceId: string
  reservationResourceId: string | null
  name: string
  department: "housekeeping" | "maintenance" | string
  status: "not_started" | "in_progress" | "blocked" | "finished" | string
  statusName: string
  scheduledDate: string | null
  scheduledTime: string | null
  finishedAt: string | null
  assignees: string[]
  notes: string | null
  checklist?: { label: string; done: boolean }[]
  alreadyChecked?: string[]
  blocker?: string | null
  proofLogs?: CaseTimelineItem[]
}

export interface KnowledgeEntry {
  resourceId: string
  status: string
  aiEligible: boolean
  title: string
  tags: string[]
  bodyMarkdown: string
  createdAt: string
  links: { resourceType: string; resourceId: string; linkMode: string }[]
}

export interface PersonRecord {
  _id: string
  type: string
  name: string
  description?: string | null
  parent?: string | null
  attributes?: Record<string, unknown>
  contacts?: { type?: string; value?: string; label?: string }[]
  status?: string
}

export interface OpsEmail {
  id: string
  receivedAt: string
  from: { name: string; email: string }
  to: string[]
  subject: string
  body: string
  attachments: string[]
  read: boolean
  mailbox: string
}

export interface SituationEvent {
  at: string
  kind: string
  by: string
  text: string
  refs?: Record<string, string>
}

export interface SituationRecord {
  id: string
  title: string
  whatIsGoingOn: string
  refs: {
    unitResourceIds?: string[]
    reservationResourceIds?: string[]
  }
  whatCanStillHappen: SituationEvent[]
}

export interface CaseTask {
  id: string
  title: string
  team: TeamName
  assignee?: string
  done: boolean
  dueLabel: string
  ticketType?: string | null
  ownerType?: string | null
  ownerRef?: string | null
  rawStatus?: string | null
}

export interface CaseProofAttachment {
  id: string
  kind: "image" | "audio" | "video"
  filename: string
  url: string
  durationSec?: number
  transcript?: string
  capturedAt?: string
  verifiedProof?: boolean
  file?: File
}

export interface CaseTimelineItem {
  id: string
  at: string
  actor: string
  kind: "system" | "guest" | "team" | "device" | "owner" | "comment"
  text: string
  role?: "technician" | "cleaner" | "admin"
  attachments?: CaseProofAttachment[]
}

export interface CaseRecord {
  id: string
  situationId?: string
  title: string
  summary: string
  scope: CaseScope
  priority: CasePriority
  status: CaseStatus
  city: string
  unitResourceIds: string[]
  reservationResourceIds: string[]
  ownerTeam: TeamName
  accountableLead: string
  slaLabel: string
  guestFacingStatus: string
  contradiction?: string
  aiNextMove: string
  aiDraftReply: string
  safetyChecks: string[]
  tasks: CaseTask[]
  timeline: CaseTimelineItem[]
  replayedCount: number
}

export interface OwnerApproval {
  id: string
  propertyId?: string
  ownerActorSub?: string
  ownerName: string
  ownerContact: string
  propertyManager: string
  propertyName: string
  unitResourceId: string
  unitName: string
  caseId: string
  title: string
  vendor: string
  amountEur: number
  budgetLimitEur: number
  summary: string
  quoteRef?: string
  jobTicketId?: number | null
  status: "pending" | "approved" | "call_requested" | "declined"
  createdAt: string
  decisionNote?: string
}

export type GuestEntryConsentStatus =
  | "pending"
  | "granted"
  | "declined"
  | "expired"
  | "cancelled"

export interface GuestEntryConsent {
  decisionTicketId: number
  reservationResourceId: string
  caseId: string
  jobTicketId: number | null
  vendorName: string | null
  visitAt: string | null
  question: string
  status: GuestEntryConsentStatus
  requestedAt: string
  answeredAt: string | null
  answer: "yes" | "no" | null
  updatedAt: string
  revision?: number
}

export interface OwnerMessage {
  id: string
  ownerName: string
  sender: "pm" | "owner"
  senderName: string
  body: string
  sentAt: string
}

export interface AgentActivityStep {
  stepId: string
  phase: "intake" | "tool" | "reasoning" | "verify" | "complete"
  label: string
  status: "running" | "done" | "error"
  detail?: string
  durationMs?: number
}

export interface AgentRunState {
  active: boolean
  steps: AgentActivityStep[]
  streamingText: string
  streamingMessageId?: string
  completedStepsByMessageId: Record<string, AgentActivityStep[]>
}
