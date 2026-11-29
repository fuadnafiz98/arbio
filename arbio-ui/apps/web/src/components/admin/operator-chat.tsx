import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowUpIcon,
  CalendarIcon,
  CheckIcon,
  ChevronDownIcon,
  CircleCheckIcon,
  ClockIcon,
  LayersIcon,
  RefreshIcon,
  SparklesIcon,
  TriangleAlertIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Spinner } from "@workspace/ui/components/spinner"
import { cn } from "@workspace/ui/lib/utils"

import type { DevActorClaims } from "@/data/types"
import {
  ProposalStaleError,
  applyProposal,
  createChat,
  loadChat,
  readChat,
  sendTurn,
  type OperatorChat,
  type OperatorMessage,
  type OperatorProposal,
  type OperatorSource,
  type Progress,
  type WorkSlot,
} from "@/lib/operator-api"

const LOCAL_TIMEZONE = "Europe/Berlin"

type AssignmentMode = "apply" | "propose"

interface ProposalTicket extends WorkSlot {
  previous_status?: string | null
  previous_owner_ref?: string | null
}

type ChatSource = OperatorSource
type ChatMessage = OperatorMessage
type ChatProposal = OperatorProposal
type AvailableTicket = WorkSlot

interface PendingRetry {
  signature: string
  key: string
  text: string
  ticketIds: number[]
  assignmentMode: AssignmentMode
}

const QUICK_PROMPTS = [
  "What did we promise this guest, and when does the next guest arrive?",
  "Draft a calm private reply to the latest guest message.",
  "Assign the selected tickets before the next guest arrives.",
] as const

const dateDayFormatter = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  timeZone: LOCAL_TIMEZONE,
})

const timeFormatter = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: LOCAL_TIMEZONE,
})

const timeWithTzFormatter = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZoneName: "short",
  timeZone: LOCAL_TIMEZONE,
})

const dateKeyFormatter = new Intl.DateTimeFormat("en-CA", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  timeZone: LOCAL_TIMEZONE,
})

function parseDate(value?: string | null): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

function formatLocalTimestamp(value?: string | null): string | null {
  const date = parseDate(value)
  if (!date) return null
  return `${dateDayFormatter.format(date)}, ${timeFormatter.format(date)}`
}

function formatLocalWindow(start?: string | null, end?: string | null): string | null {
  const startDate = parseDate(start)
  const endDate = parseDate(end)
  if (!startDate && !endDate) return null
  if (startDate && endDate) {
    const sameDay = dateKeyFormatter.format(startDate) === dateKeyFormatter.format(endDate)
    if (sameDay) {
      return `${dateDayFormatter.format(startDate)} · ${timeFormatter.format(startDate)}–${timeWithTzFormatter.format(endDate)}`
    }
    return `${dateDayFormatter.format(startDate)} ${timeFormatter.format(startDate)} – ${dateDayFormatter.format(endDate)} ${timeWithTzFormatter.format(endDate)}`
  }
  const single = startDate ?? endDate
  return single ? `${dateDayFormatter.format(single)} · ${timeWithTzFormatter.format(single)}` : null
}

function isOperatorChat(value: unknown): value is OperatorChat {
  return (
    typeof value === "object" &&
    value !== null &&
    "id" in value &&
    typeof (value as { id?: unknown }).id === "number" &&
    "messages" in value &&
    Array.isArray((value as { messages?: unknown }).messages)
  )
}

function extractStaleProposalError(err: unknown): {
  isStale: boolean
  chat: OperatorChat | null
  message: string
} {
  const defaultMessage =
    "The calendar or a ticket changed. Review the updated proposal before confirming."
  if (err instanceof ProposalStaleError) {
    return {
      isStale: true,
      chat: err.chat,
      message: err.message.trim() || defaultMessage,
    }
  }
  if (!err || typeof err !== "object") {
    return { isStale: false, chat: null, message: "Could not apply the assignments." }
  }
  const record = err as Record<string, unknown>
  const message =
    typeof record.message === "string" && record.message.trim()
      ? record.message
      : "Could not apply the assignments."

  const code =
    typeof record.code === "string"
      ? record.code
      : typeof (record.error as Record<string, unknown> | undefined)?.code === "string"
        ? ((record.error as Record<string, unknown>).code as string)
        : null

  const candidateChat =
    (isOperatorChat(record.chat) ? record.chat : null) ??
    (isOperatorChat((record.details as Record<string, unknown> | undefined)?.chat)
      ? ((record.details as Record<string, unknown>).chat as OperatorChat)
      : null) ??
    (isOperatorChat(
      ((record.error as Record<string, unknown> | undefined)?.details as
        | Record<string, unknown>
        | undefined)?.chat
    )
      ? (((record.error as Record<string, unknown>).details as Record<string, unknown>)
          .chat as OperatorChat)
      : null)

  const status = typeof record.status === "number" ? record.status : null
  const isStale =
    code === "proposal_stale" ||
    candidateChat !== null ||
    (status === 409 && /stale|changed|updated proposal/i.test(message))

  return {
    isStale,
    chat: candidateChat,
    message: isStale && !message.trim() ? defaultMessage : message,
  }
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError")
  )
}

function formatStatusLabel(status?: string | null): string {
  if (!status) return "Unknown"
  return status.replaceAll("_", " ")
}

function isHeldForReview(ticket: ProposalTicket): boolean {
  const ticketStatus = (ticket.ticket_status || "").toLowerCase()
  const slotStatus = (ticket.status || "").toLowerCase()
  const reasonCode = (ticket.reason_code || "").toLowerCase()
  return (
    ticketStatus === "on_hold" ||
    slotStatus === "on_hold" ||
    reasonCode === "requires_team_review"
  )
}

function isBlockedTicket(ticket: ProposalTicket): boolean {
  if (isHeldForReview(ticket)) return false
  const normalized = (ticket.status || "").toLowerCase()
  return normalized === "open" || normalized === "blocked" || normalized === "unassigned"
}

const TEAM_LABELS: Record<string, string> = {
  central_ops: "Central Operations",
  property_management_de: "Property Management DE",
  property_management_at: "Property Management AT",
  guest_comm: "Guest Communication",
  maintenance_de: "Maintenance DE",
  housekeeping_de: "Housekeeping DE",
}

function formatAssignee(
  workerName?: string | null,
  vendorName?: string | null,
  ownerRef?: string | null,
  vendorNames?: ReadonlyMap<string, string>
): string {
  if (workerName && vendorName && workerName !== vendorName) {
    return `${workerName} (${vendorName})`
  }
  if (workerName) return workerName
  if (vendorName) return vendorName
  if (ownerRef) {
    const trimmed = ownerRef.trim()
    if (TEAM_LABELS[trimmed]) return TEAM_LABELS[trimmed]
    const resolvedVendor = vendorNames?.get(trimmed)
    if (resolvedVendor) return resolvedVendor
    if (/^\d+$/.test(trimmed)) return `Vendor #${trimmed}`
    return trimmed.replaceAll("_", " ")
  }
  return "Unassigned"
}

function buildTicketDiff(
  ticket: ProposalTicket,
  currentAvailable?: AvailableTicket,
  proposalStatus?: string,
  vendorNames?: ReadonlyMap<string, string>
): { before: string; after: string } | null {
  const hasExplicitPrevious = Boolean(
    ticket.previous_worker_name ||
      ticket.previous_vendor_name ||
      ticket.previous_owner_ref ||
      ticket.previous_status ||
      ticket.previous_start
  )

  const proposedAssignee = formatAssignee(ticket.worker_name, ticket.vendor_name, null, vendorNames)
  const proposedWindow = formatLocalWindow(ticket.start, ticket.end)
  const proposedSummary = [
    proposedAssignee !== "Unassigned" ? proposedAssignee : null,
    proposedWindow,
  ]
    .filter(Boolean)
    .join(" · ")

  if (hasExplicitPrevious) {
    const prevAssignee = formatAssignee(
      ticket.previous_worker_name,
      ticket.previous_vendor_name,
      ticket.previous_owner_ref,
      vendorNames
    )
    const prevWindow = formatLocalWindow(ticket.previous_start, ticket.previous_end)
    const before = [
      prevAssignee,
      prevWindow,
      ticket.previous_status ? `(${formatStatusLabel(ticket.previous_status)})` : null,
    ]
      .filter(Boolean)
      .join(" · ")
    const after =
      proposedSummary ||
      `${formatAssignee(ticket.worker_name, ticket.vendor_name, ticket.owner_ref, vendorNames)} (${formatStatusLabel(ticket.status)})`
    if (before && after && before !== after) return { before, after }
  }

  if (ticket.status === "proposed" && proposedSummary) {
    const currentOwner = currentAvailable?.owner_ref ?? ticket.owner_ref ?? null
    const currentWorker = currentAvailable?.worker_name ?? null
    const currentVendor = currentAvailable?.vendor_name ?? null
    const currentStatus = currentAvailable?.status ?? ticket.ticket_status ?? "open"
    const beforeAssignee = formatAssignee(currentWorker, currentVendor, currentOwner, vendorNames)
    const before = `${beforeAssignee} (${formatStatusLabel(currentStatus)})`
    return { before, after: proposedSummary }
  }

  if (
    proposalStatus !== "applied" &&
    currentAvailable &&
    !isBlockedTicket(ticket) &&
    proposedSummary
  ) {
    const currentOwner = currentAvailable.owner_ref ?? ""
    const ticketVendor = ticket.vendor_id != null ? String(ticket.vendor_id) : (ticket.owner_ref ?? "")
    const statusDiffers = currentAvailable.status !== (ticket.ticket_status ?? ticket.status)
    const ownerDiffers = currentOwner !== ticketVendor
    if (statusDiffers || ownerDiffers) {
      const before = `${formatAssignee(currentAvailable.worker_name, currentAvailable.vendor_name, currentAvailable.owner_ref, vendorNames)} (${formatStatusLabel(currentAvailable.status)})`
      return { before, after: proposedSummary }
    }
  }

  return null
}

function formatSourceReceipt(source: ChatSource): string {
  const kind = (source.kind || "record").replaceAll("_", " ")
  const idText =
    source.id !== undefined && source.id !== null && String(source.id).trim() !== ""
      ? String(source.id).trim()
      : ""
  const label = (source.label || "").trim()

  if (kind === "ticket" && idText) {
    if (!label) return `Ticket #${idText}`
    return label.includes(`#${idText}`) ? label : `Ticket #${idText} · ${label}`
  }
  if (kind === "case" && idText) {
    if (!label) return `Case #${idText}`
    return label.includes(`#${idText}`) ? label : `Case #${idText} · ${label}`
  }
  if (label) {
    return label
  }
  return idText ? `${kind} #${idText}` : kind
}

function formatAppliedReceipt(tickets: ProposalTicket[]): string {
  const offeredCount = tickets.filter((t) => t.status === "offered").length
  const heldCount = tickets.filter(isHeldForReview).length
  const blockedCount = tickets.filter(isBlockedTicket).length
  const exceptions = [
    heldCount > 0
      ? `${heldCount} ${heldCount === 1 ? "ticket on hold for lead review" : "tickets on hold for lead review"}`
      : null,
    blockedCount > 0
      ? `${blockedCount} ${blockedCount === 1 ? "ticket remains blocked" : "tickets remain blocked"}`
      : null,
  ].filter(Boolean)

  if (offeredCount > 0 && exceptions.length > 0) {
    return `Confirmed ${offeredCount} assignment ${offeredCount === 1 ? "offer" : "offers"} (${exceptions.join(", ")}).`
  }
  if (offeredCount > 0) {
    return `Confirmed ${offeredCount} assignment ${offeredCount === 1 ? "offer" : "offers"}. Operations plan updated.`
  }
  return "Assignment proposal processed. Operations plan updated."
}

function renderInlineMarkdown(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = []
  const tokenRegex = /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|(?<!\*)\*[^*\n]+\*(?!\*))/g
  let lastIndex = 0
  let key = 0

  for (const match of text.matchAll(tokenRegex)) {
    const start = match.index ?? 0
    if (start > lastIndex) {
      nodes.push(text.slice(lastIndex, start))
    }
    const token = match[0]
    if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={key++}
          className="rounded bg-muted/80 px-1 py-0.5 font-mono text-[12px] break-all text-title"
        >
          {token.slice(1, -1)}
        </code>
      )
    } else if (
      (token.startsWith("**") && token.endsWith("**")) ||
      (token.startsWith("__") && token.endsWith("__"))
    ) {
      nodes.push(
        <strong key={key++} className="font-semibold text-title">
          {token.slice(2, -2)}
        </strong>
      )
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={key++} className="italic">
          {token.slice(1, -1)}
        </em>
      )
    } else {
      nodes.push(token)
    }
    lastIndex = start + token.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}

type MarkdownBlock =
  | { type: "heading"; level: number; text: string }
  | { type: "ul"; items: string[] }
  | { type: "ol"; items: string[] }
  | { type: "paragraph"; lines: string[] }

function parseMarkdownBlocks(raw: string): MarkdownBlock[] {
  const lines = raw.replace(/\r\n/g, "\n").split("\n")
  const blocks: MarkdownBlock[] = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i] ?? ""
    const trimmed = line.trim()
    if (!trimmed) {
      i += 1
      continue
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/)
    if (headingMatch) {
      blocks.push({
        type: "heading",
        level: headingMatch[1]?.length ?? 3,
        text: headingMatch[2] ?? "",
      })
      i += 1
      continue
    }

    if (/^[-*•]\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length) {
        const current = (lines[i] ?? "").trim()
        const bulletMatch = current.match(/^[-*•]\s+(.+)$/)
        if (!bulletMatch) break
        items.push(bulletMatch[1] ?? "")
        i += 1
      }
      if (items.length) blocks.push({ type: "ul", items })
      continue
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length) {
        const current = (lines[i] ?? "").trim()
        const numMatch = current.match(/^\d+\.\s+(.+)$/)
        if (!numMatch) break
        items.push(numMatch[1] ?? "")
        i += 1
      }
      if (items.length) blocks.push({ type: "ol", items })
      continue
    }

    const paragraphLines: string[] = []
    while (i < lines.length) {
      const current = lines[i] ?? ""
      const currentTrimmed = current.trim()
      if (
        !currentTrimmed ||
        /^(#{1,4})\s+/.test(currentTrimmed) ||
        /^[-*•]\s+/.test(currentTrimmed) ||
        /^\d+\.\s+/.test(currentTrimmed)
      ) {
        break
      }
      paragraphLines.push(currentTrimmed)
      i += 1
    }
    if (paragraphLines.length) {
      blocks.push({ type: "paragraph", lines: paragraphLines })
    }
  }

  return blocks
}

function MarkdownContent({ text }: { text: string }) {
  const blocks = React.useMemo(() => parseMarkdownBlocks(text), [text])
  if (!blocks.length) return null

  return (
    <div className="min-w-0 space-y-2 break-words text-sm leading-relaxed text-pretty text-foreground">
      {blocks.map((block, index) => {
        if (block.type === "heading") {
          return (
            <p key={index} className="font-semibold text-title break-words">
              {renderInlineMarkdown(block.text)}
            </p>
          )
        }
        if (block.type === "ul") {
          return (
            <ul key={index} className="list-disc space-y-1 pl-4">
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex} className="break-words">
                  {renderInlineMarkdown(item)}
                </li>
              ))}
            </ul>
          )
        }
        if (block.type === "ol") {
          return (
            <ol key={index} className="list-decimal space-y-1 pl-4">
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex} className="break-words">
                  {renderInlineMarkdown(item)}
                </li>
              ))}
            </ol>
          )
        }
        return (
          <p key={index} className="break-words">
            {block.lines.map((line, lineIndex) => (
              <React.Fragment key={lineIndex}>
                {lineIndex > 0 ? <br /> : null}
                {renderInlineMarkdown(line)}
              </React.Fragment>
            ))}
          </p>
        )
      })}
    </div>
  )
}

function proposalStatusMeta(status: string): {
  label: string
  variant: "warning" | "success" | "destructive" | "outline"
} {
  switch (status) {
    case "pending":
      return { label: "Ready to confirm", variant: "warning" }
    case "applied":
      return { label: "Confirmed", variant: "success" }
    case "stale":
      return { label: "Superseded", variant: "destructive" }
    default:
      return { label: formatStatusLabel(status), variant: "outline" }
  }
}

function ticketStatusBadge(ticket: ProposalTicket): {
  label: string
  variant: "success" | "brand" | "warning" | "destructive" | "outline"
} {
  if (ticket.status === "offered") {
    return { label: "Offered", variant: "success" }
  }
  if (ticket.status === "proposed") {
    return { label: "Proposed", variant: "brand" }
  }
  if (ticket.status === "already_assigned") {
    return { label: "Already assigned", variant: "outline" }
  }
  if (isHeldForReview(ticket)) {
    return { label: "On hold · Lead review", variant: "warning" }
  }
  if (isBlockedTicket(ticket)) {
    return { label: "Blocked", variant: "destructive" }
  }
  return { label: formatStatusLabel(ticket.ticket_status ?? ticket.status), variant: "outline" }
}

function ProposalBlock({
  proposal,
  availableById,
  vendorNames,
  isBusy,
  isConfirming,
  onApply,
}: {
  proposal: ChatProposal
  availableById: ReadonlyMap<number, AvailableTicket>
  vendorNames?: ReadonlyMap<string, string>
  isBusy: boolean
  isConfirming: boolean
  onApply: (proposalId: number) => void
}) {
  const statusMeta = proposalStatusMeta(proposal.status)
  const proposalTimestamp = formatLocalTimestamp(proposal.applied_at ?? proposal.created_at)
  const canConfirm =
    proposal.status === "pending" && proposal.tickets.some((t) => t.status === "proposed")

  return (
    <div
      className={cn(
        "min-w-0 overflow-hidden rounded-xl border bg-panel/60 dark:bg-white/[0.03]",
        proposal.status === "stale"
          ? "border-border/50 opacity-75"
          : proposal.status === "applied"
            ? "border-success/35"
            : "border-border/80"
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 px-3 py-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <CalendarIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="text-xs font-medium text-title">Plan #{proposal.id}</span>
          <Badge variant={statusMeta.variant} className="text-[11px]">
            {statusMeta.label}
          </Badge>
        </div>
        {proposalTimestamp && (
          <span className="font-mono text-[11px] tabular-nums text-faint">{proposalTimestamp}</span>
        )}
      </div>

      <div className="divide-y divide-border/50">
        {proposal.tickets.map((ticket) => {
          const held = isHeldForReview(ticket)
          const blocked = isBlockedTicket(ticket)
          const badgeMeta = ticketStatusBadge(ticket)
          const assignee = formatAssignee(ticket.worker_name, ticket.vendor_name, null, vendorNames)
          const windowLabel = formatLocalWindow(ticket.start, ticket.end)
          const diff = buildTicketDiff(
            ticket,
            availableById.get(ticket.id),
            proposal.status,
            vendorNames
          )

          return (
            <div key={ticket.id} className="min-w-0 space-y-1 px-3 py-2.5 text-xs">
              <div className="flex min-w-0 items-start justify-between gap-2">
                <p className="min-w-0 flex-1 break-words font-medium text-title">
                  <span className="font-mono text-muted-foreground">#{ticket.id}</span>{" "}
                  {ticket.title}
                </p>
                <Badge variant={badgeMeta.variant} className="shrink-0 text-[10px]">
                  {badgeMeta.label}
                </Badge>
              </div>

              {!blocked && !held && (assignee !== "Unassigned" || windowLabel) && (
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-muted-foreground">
                  {assignee !== "Unassigned" && (
                    <span className="font-medium text-foreground">{assignee}</span>
                  )}
                  {windowLabel && (
                    <span className="inline-flex items-center gap-1 font-mono text-[11px] tabular-nums">
                      <ClockIcon className="size-3 shrink-0" aria-hidden="true" />
                      <span>{windowLabel}</span>
                    </span>
                  )}
                  {typeof ticket.travel_minutes === "number" && (
                    <span className="text-faint">· {ticket.travel_minutes} min travel</span>
                  )}
                </div>
              )}

              {diff && (
                <p className="text-[11px] leading-snug break-words text-muted-foreground">
                  <span>{diff.before}</span>
                  <span className="mx-1 text-faint" aria-hidden="true">
                    →
                  </span>
                  <span className="font-medium text-title">{diff.after}</span>
                </p>
              )}

              {ticket.reason && (
                <p
                  className={cn(
                    "flex items-start gap-1.5 break-words text-[11px] leading-snug",
                    held
                      ? "text-warning"
                      : blocked
                        ? "text-destructive"
                        : "text-muted-foreground"
                  )}
                >
                  {(blocked || held) && (
                    <TriangleAlertIcon className="mt-0.5 size-3 shrink-0" aria-hidden="true" />
                  )}
                  <span className="min-w-0 break-words">{ticket.reason}</span>
                </p>
              )}
            </div>
          )
        })}
      </div>

      {canConfirm && (
        <div className="flex items-center justify-end gap-2 border-t border-border/60 bg-background/60 px-3 py-2">
          <Button
            type="button"
            size="sm"
            variant="tactile"
            disabled={isBusy}
            onClick={() => onApply(proposal.id)}
          >
            {isConfirming ? (
              <>
                <Spinner role="presentation" aria-hidden="true" className="size-3.5" />
                <span>Confirming…</span>
              </>
            ) : (
              <>
                <CircleCheckIcon className="size-3.5" aria-hidden="true" />
                <span>Confirm assignments</span>
              </>
            )}
          </Button>
        </div>
      )}

      {proposal.status === "pending" && !canConfirm && (
        <div className="border-t border-border/60 px-3 py-2 text-[11px] text-muted-foreground">
          No schedulable offers yet — resolve held or blocked items first.
        </div>
      )}
    </div>
  )
}

export function OperatorChatPanel({
  caseId,
  actor,
  vendorNames,
  onPlanUpdated,
  composerContentRef,
}: {
  caseId: number
  actor: DevActorClaims
  vendorNames?: ReadonlyMap<string, string>
  onPlanUpdated?: () => void
  composerContentRef?: React.Ref<HTMLDivElement>
}) {
  return (
    <OperatorChatPanelInner
      key={`${actor.sub}:${actor.team ?? ""}:${caseId}`}
      caseId={caseId}
      actor={actor}
      vendorNames={vendorNames}
      onPlanUpdated={onPlanUpdated}
      composerContentRef={composerContentRef}
    />
  )
}

function OperatorChatPanelInner({
  caseId,
  actor,
  vendorNames,
  onPlanUpdated,
  composerContentRef,
}: {
  caseId: number
  actor: DevActorClaims
  vendorNames?: ReadonlyMap<string, string>
  onPlanUpdated?: () => void
  composerContentRef?: React.Ref<HTMLDivElement>
}) {
  const [chat, setChat] = React.useState<OperatorChat | null>(null)
  const [text, setText] = React.useState("")
  const [selected, setSelected] = React.useState<number[]>([])
  const [progress, setProgress] = React.useState<Progress[]>([])
  const [pendingUserText, setPendingUserText] = React.useState<string | null>(null)
  const [error, setError] = React.useState("")
  const [staleWarning, setStaleWarning] = React.useState("")
  const [statusNotice, setStatusNotice] = React.useState("")
  const [isLoading, setIsLoading] = React.useState(true)
  const [isStreaming, setIsStreaming] = React.useState(false)
  const [applyingProposalId, setApplyingProposalId] = React.useState<number | null>(null)
  const [failedTurn, setFailedTurn] = React.useState<{
    text: string
    ticketIds: number[]
    assignmentMode: AssignmentMode
  } | null>(null)
  const [pickerOpen, setPickerOpen] = React.useState(false)
  const [attempt, reload] = React.useReducer((n: number) => n + 1, 0)

  const retryRef = React.useRef<PendingRetry | null>(null)
  const streamControllerRef = React.useRef<AbortController | null>(null)
  const applyingRef = React.useRef(false)
  const scrollRef = React.useRef<HTMLDivElement>(null)
  const pickerRef = React.useRef<HTMLDivElement>(null)

  const isBusy = isLoading || isStreaming || applyingProposalId !== null

  const applyChatUpdate = React.useCallback((nextChat: OperatorChat | null) => {
    setChat(nextChat)
    const available = nextChat?.available_tickets ?? []
    const validIds = new Set(available.map((item) => item.id))
    setSelected((prev) => {
      const pruned = prev.filter((id) => validIds.has(id))
      return pruned.length === prev.length ? prev : pruned
    })
  }, [])

  React.useEffect(() => {
    return () => {
      streamControllerRef.current?.abort()
      streamControllerRef.current = null
    }
  }, [])

  // Close ticket picker on outside click or Escape.
  React.useEffect(() => {
    if (!pickerOpen) return
    const handlePointerDown = (event: MouseEvent) => {
      if (pickerRef.current && !pickerRef.current.contains(event.target as Node)) {
        setPickerOpen(false)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPickerOpen(false)
    }
    document.addEventListener("mousedown", handlePointerDown)
    document.addEventListener("keydown", handleKeyDown)
    return () => {
      document.removeEventListener("mousedown", handlePointerDown)
      document.removeEventListener("keydown", handleKeyDown)
    }
  }, [pickerOpen])

  React.useEffect(() => {
    const controller = new AbortController()
    loadChat(actor, caseId, controller.signal)
      .then((detail) => {
        if (!controller.signal.aborted) {
          applyChatUpdate(detail)
          setError("")
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted && !isAbortError(err)) {
          setError(err instanceof Error ? err.message : "Could not load the conversation.")
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoading(false)
        }
      })
    return () => controller.abort()
  }, [actor, caseId, attempt, applyChatUpdate])

  const messageCount = chat?.messages?.length ?? 0
  const progressCount = progress.length

  // Keep the chat stream scrolled to the latest event/message.
  React.useEffect(() => {
    const el = scrollRef.current
    if (!el) return
    el.scrollTop = el.scrollHeight
  }, [messageCount, progressCount, pendingUserText, isStreaming])

  const handleReload = React.useCallback(() => {
    streamControllerRef.current?.abort()
    streamControllerRef.current = null
    setIsStreaming(false)
    setPendingUserText(null)
    setIsLoading(true)
    setProgress([])
    setError("")
    setStatusNotice("")
    reload()
  }, [])

  const ensureChat = React.useCallback(async (): Promise<OperatorChat> => {
    if (chat) return chat
    const created = await createChat(actor, caseId)
    applyChatUpdate(created)
    return created
  }, [actor, applyChatUpdate, caseId, chat])

  const executeTurn = React.useCallback(
    async (rawText: string, ticketIds: number[], assignmentMode: AssignmentMode) => {
      const trimmed = rawText.trim()
      if (isBusy || !trimmed) return

      setPickerOpen(false)
      setIsStreaming(true)
      setPendingUserText(trimmed)
      setError("")
      setStaleWarning("")
      setStatusNotice("")
      setFailedTurn(null)
      setProgress([{ kind: "connect", label: "Starting private copilot turn" }])

      streamControllerRef.current?.abort()
      const controller = new AbortController()
      streamControllerRef.current = controller

      try {
        const activeChat = await ensureChat()
        if (controller.signal.aborted) return

        const validTicketIds = new Set((activeChat.available_tickets ?? []).map((t) => t.id))
        const sortedSelected = [...new Set(ticketIds)]
          .filter((id) => validTicketIds.has(id))
          .sort((a, b) => a - b)

        if (assignmentMode === "apply" && sortedSelected.length === 0) {
          setError("Select at least one ticket before assigning.")
          setPendingUserText(null)
          setProgress([])
          return
        }

        const signature = JSON.stringify([activeChat.id, trimmed, sortedSelected, assignmentMode])
        if (retryRef.current?.signature !== signature) {
          retryRef.current = {
            signature,
            key: crypto.randomUUID(),
            text: trimmed,
            ticketIds: sortedSelected,
            assignmentMode,
          }
        }
        const requestKey = retryRef.current.key

        const prevAppliedIds = new Set(
          (activeChat.proposals ?? []).filter((p) => p.status === "applied").map((p) => p.id)
        )

        setProgress([])

        const updated = await sendTurn(
          actor,
          activeChat.id,
          trimmed,
          sortedSelected,
          requestKey,
          assignmentMode,
          (item) => {
            if (!controller.signal.aborted) {
              setProgress((previous) => [...previous, item])
            }
          },
          controller.signal
        )
        if (controller.signal.aborted) return

        applyChatUpdate(updated)
        setText("")
        setPendingUserText(null)
        setProgress([])
        retryRef.current = null
        setFailedTurn(null)

        if (assignmentMode === "apply") {
          const newlyApplied = (updated.proposals as ChatProposal[]).find(
            (proposal) => proposal.status === "applied" && !prevAppliedIds.has(proposal.id)
          )
          if (newlyApplied) {
            onPlanUpdated?.()
            setStatusNotice(formatAppliedReceipt(newlyApplied.tickets))
          }
        }
      } catch (err) {
        setPendingUserText(null)
        if (controller.signal.aborted || isAbortError(err)) {
          setFailedTurn({ text: trimmed, ticketIds, assignmentMode })
          setError("Stopped before completion. Retry safely or reload the session.")
          return
        }
        setFailedTurn({ text: trimmed, ticketIds, assignmentMode })
        setError(err instanceof Error ? err.message : "Could not complete the request.")
      } finally {
        if (streamControllerRef.current === controller) {
          streamControllerRef.current = null
        }
        setIsStreaming(false)
      }
    },
    [actor, applyChatUpdate, ensureChat, isBusy, onPlanUpdated]
  )

  const handleSubmit = React.useCallback(
    (e: React.FormEvent, assignmentMode: AssignmentMode = "propose") => {
      e.preventDefault()
      void executeTurn(text, selected, assignmentMode)
    },
    [executeTurn, selected, text]
  )

  const handleCancelStream = React.useCallback(() => {
    streamControllerRef.current?.abort()
  }, [])

  const handleRetryLastTurn = React.useCallback(() => {
    if (!failedTurn) return
    void executeTurn(failedTurn.text, failedTurn.ticketIds, failedTurn.assignmentMode)
  }, [executeTurn, failedTurn])

  const handleApplyProposal = React.useCallback(
    async (proposalId: number) => {
      if (isBusy || applyingRef.current || !chat) return
      applyingRef.current = true
      setApplyingProposalId(proposalId)
      setError("")
      setStaleWarning("")
      setStatusNotice("")
      try {
        const updated = await applyProposal(actor, chat.id, proposalId)
        applyChatUpdate(updated)
        onPlanUpdated?.()
        const applied = (updated.proposals as ChatProposal[]).find((p) => p.id === proposalId)
        setStatusNotice(
          applied
            ? formatAppliedReceipt(applied.tickets)
            : "Assignments confirmed and saved to the operations plan."
        )
      } catch (err) {
        const stale = extractStaleProposalError(err)
        if (stale.isStale) {
          if (stale.chat) {
            applyChatUpdate(stale.chat)
          } else {
            try {
              const refreshed = await readChat(actor, chat.id)
              applyChatUpdate(refreshed)
            } catch {
              /* Keep stale warning visible even if secondary reload fails. */
            }
          }
          setStaleWarning(
            stale.message ||
              "The calendar or a ticket changed. Review the updated proposal before confirming."
          )
        } else {
          setError(err instanceof Error ? err.message : "Could not apply the assignments.")
          try {
            const refreshed = await readChat(actor, chat.id)
            applyChatUpdate(refreshed)
          } catch {
            /* Keep the original failure visible. */
          }
        }
      } finally {
        applyingRef.current = false
        setApplyingProposalId(null)
      }
    },
    [actor, applyChatUpdate, chat, isBusy, onPlanUpdated]
  )

  const availableTickets = React.useMemo(
    () => (chat?.available_tickets ?? []) as AvailableTicket[],
    [chat]
  )
  const messages = React.useMemo(
    () => (chat?.messages ?? []) as ChatMessage[],
    [chat]
  )
  const proposals = React.useMemo(
    () => (chat?.proposals ?? []) as ChatProposal[],
    [chat]
  )

  const availableById = React.useMemo(() => {
    const map = new Map<number, AvailableTicket>()
    for (const ticket of availableTickets) {
      map.set(ticket.id, ticket)
    }
    return map
  }, [availableTickets])

  const proposalById = React.useMemo(() => {
    const map = new Map<number, ChatProposal>()
    for (const proposal of proposals) {
      map.set(proposal.id, proposal)
    }
    return map
  }, [proposals])

  const linkedProposalIds = React.useMemo(() => {
    const ids = new Set<number>()
    for (const message of messages) {
      if (message.proposal_id != null && proposalById.has(message.proposal_id)) {
        ids.add(message.proposal_id)
      }
    }
    return ids
  }, [messages, proposalById])

  const orphanProposals = React.useMemo(
    () => proposals.filter((proposal) => !linkedProposalIds.has(proposal.id)),
    [proposals, linkedProposalIds]
  )

  const allSelected =
    availableTickets.length > 0 && selected.length === availableTickets.length

  const toggleTicket = React.useCallback((ticketId: number, checked: boolean) => {
    setSelected((prev) =>
      checked
        ? prev.includes(ticketId)
          ? prev
          : [...prev, ticketId]
        : prev.filter((id) => id !== ticketId)
    )
  }, [])

  const handleOpenPicker = React.useCallback(async () => {
    if (pickerOpen) {
      setPickerOpen(false)
      return
    }
    if (!chat && !isBusy) {
      try {
        await ensureChat()
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load tickets in scope.")
        return
      }
    }
    setPickerOpen(true)
  }, [chat, ensureChat, isBusy, pickerOpen])

  return (
    <section
      aria-label="Private operator chat"
      className="flex min-h-0 flex-1 flex-col bg-background text-sm"
    >
      {/* Slim privacy status strip */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/60 px-4 py-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className="size-1.5 shrink-0 rounded-full bg-emerald-500/80" aria-hidden="true" />
          <span className="truncate text-xs font-medium text-muted-foreground">
            Private session · Not visible to guest
          </span>
        </div>
        <button
          type="button"
          aria-label="Reload private conversation"
          title="Reload private conversation"
          disabled={isLoading || applyingProposalId !== null}
          onClick={handleReload}
          className="relative inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/30 motion-safe:active:scale-[0.97] disabled:opacity-40"
        >
          <span
            className="absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2 pointer-fine:hidden"
            aria-hidden="true"
          />
          <RefreshIcon
            className={cn("size-3.5", isLoading && "animate-spin")}
            aria-hidden="true"
          />
        </button>
      </div>

      {/* Scrollable borderless chat stream */}
      <div
        ref={scrollRef}
        aria-label="Conversation messages"
        className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4"
      >
        {isLoading && messages.length === 0 && !pendingUserText && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2 py-6 text-xs text-muted-foreground"
          >
            <Spinner role="presentation" aria-hidden="true" className="size-3.5 shrink-0" />
            <span>Loading session…</span>
          </div>
        )}

        {/* Quiet empty state with one-click prompt starters */}
        {!isLoading && messages.length === 0 && !pendingUserText && (
          <div className="space-y-4 py-4">
            <div className="space-y-1">
              <p className="text-sm font-medium text-title">Ask anything about this stay</p>
              <p className="text-xs leading-relaxed text-pretty text-muted-foreground">
                Check recorded promises, verify the next arrival, draft a reply, or plan ticket
                assignments with live tool checks.
              </p>
            </div>
            <div className="space-y-1.5">
              {QUICK_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={isBusy}
                  onClick={() => void executeTurn(prompt, selected, "propose")}
                  className="flex w-full items-start gap-2 rounded-lg border border-border/70 bg-panel/40 px-3 py-2 text-left text-xs leading-snug text-foreground outline-none hover:bg-panel focus-visible:ring-2 focus-visible:ring-ring/30 motion-safe:active:scale-[0.99] disabled:opacity-50"
                >
                  <SparklesIcon
                    className="mt-0.5 size-3.5 shrink-0 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <span className="min-w-0 text-pretty">{prompt}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Persisted turns */}
        {messages.map((message) => {
          const isUser = message.role === "user"
          const timestamp = formatLocalTimestamp(message.created_at)
          const stepCount = message.progress?.length ?? 0
          const sources = message.sources ?? []
          const inlineProposal =
            !isUser && message.proposal_id != null
              ? proposalById.get(message.proposal_id)
              : undefined

          if (isUser) {
            return (
              <article key={String(message.id)} className="flex justify-end">
                <div className="max-w-[88%] space-y-1 rounded-2xl bg-muted/75 px-3.5 py-2.5 text-sm leading-relaxed text-foreground dark:bg-white/[0.08]">
                  <p className="whitespace-pre-wrap break-words text-pretty">{message.text}</p>
                  {timestamp && (
                    <time
                      dateTime={message.created_at ?? undefined}
                      className="block text-right font-mono text-[10px] tabular-nums text-faint"
                    >
                      {timestamp}
                    </time>
                  )}
                </div>
              </article>
            )
          }

          return (
            <article key={String(message.id)} className="min-w-0 space-y-2.5">
              {/* Claude Code–style collapsible tool trace */}
              {stepCount > 0 && (
                <details className="group text-xs">
                  <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 text-muted-foreground select-none hover:text-foreground [&::-webkit-details-marker]:hidden">
                    <span className="size-1.5 rounded-full bg-emerald-500/80" aria-hidden="true" />
                    <span className="font-mono text-[11px] tabular-nums">
                      Checked {stepCount} {stepCount === 1 ? "tool" : "tools"}
                    </span>
                    <ChevronDownIcon
                      className="size-3 transition-transform duration-150 ease-out group-open:rotate-180"
                      aria-hidden="true"
                    />
                  </summary>
                  <ol className="mt-2 ml-0.5 space-y-1 border-l border-border/70 pl-3 text-[11px] text-muted-foreground">
                    {message.progress?.map((step, index) => (
                      <li key={`${step.kind}-${index}`} className="flex items-start gap-1.5">
                        <CheckIcon
                          className="mt-0.5 size-3 shrink-0 text-emerald-500"
                          aria-hidden="true"
                        />
                        <span className="min-w-0 break-words">{step.label}</span>
                      </li>
                    ))}
                  </ol>
                </details>
              )}

              {/* Assistant prose */}
              <MarkdownContent text={message.text} />

              {/* Inline assignment proposal for this turn */}
              {inlineProposal && (
                <ProposalBlock
                  proposal={inlineProposal}
                  availableById={availableById}
                  vendorNames={vendorNames}
                  isBusy={isBusy}
                  isConfirming={applyingProposalId === inlineProposal.id}
                  onApply={(id) => void handleApplyProposal(id)}
                />
              )}

              {/* Subtle inline source receipts */}
              {sources.length > 0 && (
                <div className="flex flex-wrap items-center gap-1 pt-0.5">
                  {sources.map((source, index) => {
                    const chipLabel = formatSourceReceipt(source)
                    return (
                      <span
                        key={`${source.kind}-${String(source.id)}-${index}`}
                        title={chipLabel}
                        className="inline-flex max-w-full items-center truncate rounded-md bg-muted/60 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground dark:bg-white/[0.06]"
                      >
                        {chipLabel}
                      </span>
                    )
                  })}
                  {timestamp && (
                    <time
                      dateTime={message.created_at ?? undefined}
                      className="ml-auto font-mono text-[10px] tabular-nums text-faint"
                    >
                      {timestamp}
                    </time>
                  )}
                </div>
              )}
            </article>
          )
        })}

        {/* Unlinked fallback proposals if any */}
        {orphanProposals.map((proposal) => (
          <ProposalBlock
            key={proposal.id}
            proposal={proposal}
            availableById={availableById}
            vendorNames={vendorNames}
            isBusy={isBusy}
            isConfirming={applyingProposalId === proposal.id}
            onApply={(id) => void handleApplyProposal(id)}
          />
        ))}

        {/* Optimistic user turn + live streaming tool trace */}
        {pendingUserText && (
          <div className="space-y-4">
            <div className="flex justify-end">
              <div className="max-w-[88%] rounded-2xl bg-muted/75 px-3.5 py-2.5 text-sm leading-relaxed text-foreground dark:bg-white/[0.08]">
                <p className="whitespace-pre-wrap break-words text-pretty">{pendingUserText}</p>
              </div>
            </div>

            <div role="status" aria-live="polite" className="space-y-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2 text-title">
                  <Spinner role="presentation" aria-hidden="true" className="size-3.5 shrink-0" />
                  <span className="truncate font-medium">
                    {progress.length > 0
                      ? progress[progress.length - 1]?.label
                      : "Checking live records…"}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={handleCancelStream}
                  className="shrink-0 rounded-md px-2 py-1 text-[11px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground motion-safe:active:scale-[0.97]"
                >
                  Stop
                </button>
              </div>

              {progress.length > 1 && (
                <ol className="ml-1.5 space-y-1 border-l border-border/70 pl-3 text-[11px] text-muted-foreground">
                  {progress.slice(0, -1).map((item, index) => (
                    <li key={`${item.kind}-${index}`} className="flex items-start gap-1.5">
                      <CheckIcon
                        className="mt-0.5 size-3 shrink-0 text-emerald-500"
                        aria-hidden="true"
                      />
                      <span className="min-w-0 break-words">{item.label}</span>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          </div>
        )}

        {/* Inline stale warning / confirmation receipt / error */}
        {staleWarning && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-warning/35 bg-warning-muted/60 px-3 py-2 text-xs text-warning"
          >
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <p className="min-w-0 break-words leading-relaxed">{staleWarning}</p>
          </div>
        )}

        {statusNotice && !isStreaming && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-start gap-2 rounded-lg border border-success/30 bg-success-muted/45 px-3 py-2 text-xs text-success"
          >
            <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <p className="min-w-0 break-words leading-relaxed">{statusNotice}</p>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="space-y-2 rounded-lg border border-destructive/30 bg-destructive-muted/45 px-3 py-2.5 text-xs text-destructive"
          >
            <div className="flex items-start gap-2">
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
              <p className="min-w-0 break-words leading-relaxed">{error}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {failedTurn && (
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  disabled={isBusy}
                  onClick={handleRetryLastTurn}
                >
                  Retry
                </Button>
              )}
              <Button
                type="button"
                size="xs"
                variant="ghost"
                disabled={isLoading || applyingProposalId !== null}
                onClick={handleReload}
              >
                Reload session
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* Pinned bottom composer */}
      <div className="flex shrink-0 items-end border-t border-border/60 bg-background lg:min-h-[var(--inbox-composer-height,0px)]">
        <div ref={composerContentRef} className="w-full px-3 py-3">
          <form
            onSubmit={(e) => handleSubmit(e, "propose")}
            className="relative rounded-xl border border-border/80 bg-panel/40 focus-within:border-foreground/30 dark:bg-white/[0.03]"
          >
            {/* Origin-aware ticket scope popover */}
            {pickerOpen && (
              <div
                ref={pickerRef}
                role="dialog"
                aria-label="Tickets in scope"
                className="absolute right-0 bottom-full left-0 z-30 mb-2 origin-bottom-left overflow-hidden rounded-xl border border-border bg-background shadow-lg dark:border-white/10 dark:shadow-none"
              >
                <div className="flex items-center justify-between gap-2 border-b border-border/60 px-3 py-2">
                  <span className="text-xs font-medium text-title">
                    Tickets in scope ({selected.length}/{availableTickets.length})
                  </span>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={isBusy || allSelected || availableTickets.length === 0}
                      onClick={() => setSelected(availableTickets.slice(0, 20).map((t) => t.id))}
                      className="rounded px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40"
                    >
                      All
                    </button>
                    <button
                      type="button"
                      disabled={isBusy || selected.length === 0}
                      onClick={() => setSelected([])}
                      className="rounded px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40"
                    >
                      Clear
                    </button>
                    <button
                      type="button"
                      aria-label="Close ticket picker"
                      onClick={() => setPickerOpen(false)}
                      className="inline-flex size-6 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <XIcon className="size-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </div>

                {availableTickets.length > 0 ? (
                  <div className="max-h-56 divide-y divide-border/50 overflow-y-auto">
                    {availableTickets.map((ticket) => {
                      const checked = selected.includes(ticket.id)
                      const currentOwner = formatAssignee(
                        ticket.worker_name,
                        ticket.vendor_name,
                        ticket.owner_ref,
                        vendorNames
                      )
                      return (
                        <label
                          key={ticket.id}
                          className={cn(
                            "flex cursor-pointer items-start gap-2.5 px-3 py-2 text-xs",
                            checked ? "bg-muted/50" : "hover:bg-muted/30"
                          )}
                        >
                          <input
                            type="checkbox"
                            className="mt-0.5 size-3.5 shrink-0 accent-primary"
                            checked={checked}
                            onChange={(e) => toggleTicket(ticket.id, e.target.checked)}
                          />
                          <span className="min-w-0 flex-1 space-y-0.5">
                            <span className="block break-words font-medium text-title">
                              <span className="font-mono text-muted-foreground">#{ticket.id}</span>{" "}
                              {ticket.title}
                            </span>
                            <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                              <span>
                                {isHeldForReview(ticket)
                                  ? "On hold · Lead review"
                                  : formatStatusLabel(ticket.ticket_status ?? ticket.status)}
                              </span>
                              <span aria-hidden="true">·</span>
                              <span className="truncate">{currentOwner}</span>
                            </span>
                          </span>
                        </label>
                      )
                    })}
                  </div>
                ) : (
                  <p className="px-3 py-4 text-xs text-muted-foreground">
                    No open work tickets linked to this case.
                  </p>
                )}
              </div>
            )}

            {/* Compact selected ticket chips */}
            {selected.length > 0 && (
              <div className="flex flex-wrap gap-1 px-2.5 pt-2">
                {selected.map((id) => {
                  const ticket = availableById.get(id)
                  return (
                    <span
                      key={id}
                      className="inline-flex max-w-full items-center gap-1 rounded-md bg-muted px-2 py-0.5 text-[11px] text-title dark:bg-white/[0.08]"
                    >
                      <span className="font-mono">#{id}</span>
                      {ticket && <span className="max-w-[140px] truncate">{ticket.title}</span>}
                      <button
                        type="button"
                        aria-label={`Remove ticket #${id}`}
                        onClick={() => toggleTicket(id, false)}
                        className="inline-flex size-3.5 items-center justify-center rounded text-muted-foreground hover:text-foreground"
                      >
                        <XIcon className="size-2.5" aria-hidden="true" />
                      </button>
                    </span>
                  )
                })}
              </div>
            )}

            <textarea
              aria-label="Ask the private copilot"
              rows={2}
              value={text}
              disabled={isBusy}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault()
                  void executeTurn(text, selected, "propose")
                }
              }}
              placeholder={
                selected.length > 0
                  ? `Plan or ask about ${selected.length} selected ${selected.length === 1 ? "ticket" : "tickets"}…`
                  : "Message private copilot…"
              }
              className="block max-h-36 min-h-[56px] w-full resize-none bg-transparent px-3 pt-2.5 pb-1.5 text-sm leading-relaxed text-foreground placeholder:text-faint focus:outline-none disabled:opacity-50"
            />

            {/* Composer footer toolbar */}
            <div className="flex items-center justify-between gap-2 px-2 pb-2">
              <button
                type="button"
                aria-expanded={pickerOpen}
                aria-haspopup="dialog"
                disabled={isBusy}
                onClick={() => void handleOpenPicker()}
                className={cn(
                  "inline-flex h-7 items-center gap-1.5 rounded-lg pr-2.5 pl-2 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/30 motion-safe:active:scale-[0.97] disabled:opacity-40",
                  selected.length > 0
                    ? "bg-muted text-title dark:bg-white/10"
                    : "text-muted-foreground hover:bg-muted/70 hover:text-foreground"
                )}
              >
                <LayersIcon className="size-3.5 shrink-0" aria-hidden="true" />
                <span>
                  {selected.length > 0 ? `Tickets (${selected.length})` : "Scope tickets"}
                </span>
              </button>

              <div className="flex items-center gap-1.5">
                {selected.length > 0 && !isStreaming && (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={isBusy || !text.trim()}
                    onClick={(e) => handleSubmit(e, "apply")}
                  >
                    Assign selected
                  </Button>
                )}

                {isStreaming ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={handleCancelStream}
                  >
                    <XIcon className="size-3.5" aria-hidden="true" />
                    <span>Stop</span>
                  </Button>
                ) : (
                  <Button
                    type="submit"
                    size="icon-sm"
                    variant="tactile"
                    aria-label="Send privately"
                    title="Send privately (Enter)"
                    disabled={isBusy || !text.trim()}
                  >
                    <ArrowUpIcon className="size-3.5" aria-hidden="true" />
                  </Button>
                )}
              </div>
            </div>
          </form>
        </div>
      </div>
    </section>
  )
}
