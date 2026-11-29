import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BotIcon,
  CalendarIcon,
  CheckIcon,
  CircleCheckIcon,
  ClockIcon,
  RefreshIcon,
  SendIcon,
  TriangleAlertIcon,
  UserIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Spinner } from "@workspace/ui/components/spinner"
import { Textarea } from "@workspace/ui/components/textarea"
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
  return `${dateDayFormatter.format(date)}, ${timeWithTzFormatter.format(date)}`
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

function formatAssignee(
  workerName?: string | null,
  vendorName?: string | null,
  ownerRef?: string | null
): string {
  if (workerName && vendorName && workerName !== vendorName) {
    return `${workerName} (${vendorName})`
  }
  if (workerName) return workerName
  if (vendorName) return vendorName
  if (ownerRef) return ownerRef.replaceAll("_", " ")
  return "Unassigned"
}

function buildTicketDiff(
  ticket: ProposalTicket,
  currentAvailable?: AvailableTicket,
  proposalStatus?: string
): { before: string; after: string } | null {
  const hasExplicitPrevious = Boolean(
    ticket.previous_worker_name ||
      ticket.previous_vendor_name ||
      ticket.previous_owner_ref ||
      ticket.previous_status ||
      ticket.previous_start
  )

  const proposedAssignee = formatAssignee(ticket.worker_name, ticket.vendor_name, null)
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
      ticket.previous_owner_ref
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
      `${formatAssignee(ticket.worker_name, ticket.vendor_name, ticket.owner_ref)} (${formatStatusLabel(ticket.status)})`
    if (before && after && before !== after) return { before, after }
  }

  if (ticket.status === "proposed" && proposedSummary) {
    const currentOwner = currentAvailable?.owner_ref ?? ticket.owner_ref ?? null
    const currentWorker = currentAvailable?.worker_name ?? null
    const currentVendor = currentAvailable?.vendor_name ?? null
    const currentStatus = currentAvailable?.status ?? ticket.ticket_status ?? "open"
    const beforeAssignee = formatAssignee(currentWorker, currentVendor, currentOwner)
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
      const before = `${formatAssignee(currentAvailable.worker_name, currentAvailable.vendor_name, currentAvailable.owner_ref)} (${formatStatusLabel(currentAvailable.status)})`
      return { before, after: proposedSummary }
    }
  }

  return null
}

function formatSourceReceipt(source: ChatSource): string {
  const kind = (source.kind || "record").replaceAll("_", " ")
  const idText = source.id !== undefined && source.id !== null && String(source.id).trim() !== ""
    ? String(source.id).trim()
    : ""
  const label = (source.label || "").trim()

  if (kind === "ticket" && idText) {
    if (!label) return `ticket #${idText}`
    return label.includes(`#${idText}`) ? label : `ticket #${idText} · ${label}`
  }
  if (kind === "case" && idText) {
    if (!label) return `case #${idText}`
    return label.includes(`#${idText}`) ? label : `case #${idText} · ${label}`
  }
  if (label) {
    return label.toLowerCase().startsWith(kind.toLowerCase()) ? label : `${kind} · ${label}`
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
    return `Confirmed ${offeredCount} assignment ${offeredCount === 1 ? "offer" : "offers"} (${exceptions.join(", ")}). Operations plan updated.`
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
          className="rounded bg-muted px-1 py-0.5 font-mono text-[0.75rem] break-all text-title"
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
    <div className="min-w-0 space-y-2 break-words text-foreground">
      {blocks.map((block, index) => {
        if (block.type === "heading") {
          return (
            <p
              key={index}
              className={cn(
                "font-semibold text-title break-words",
                block.level <= 2 ? "text-sm" : "text-[0.8125rem]"
              )}
            >
              {renderInlineMarkdown(block.text)}
            </p>
          )
        }
        if (block.type === "ul") {
          return (
            <ul key={index} className="list-disc space-y-1 pl-4 leading-relaxed">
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
            <ol key={index} className="list-decimal space-y-1 pl-4 leading-relaxed">
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex} className="break-words">
                  {renderInlineMarkdown(item)}
                </li>
              ))}
            </ol>
          )
        }
        return (
          <p key={index} className="leading-relaxed break-words">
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
      return { label: "Pending confirmation", variant: "warning" }
    case "applied":
      return { label: "Applied", variant: "success" }
    case "stale":
      return { label: "Superseded / Stale", variant: "destructive" }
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

export function OperatorChatPanel({
  caseId,
  actor,
  onPlanUpdated,
}: {
  caseId: number
  actor: DevActorClaims
  onPlanUpdated?: () => void
}) {
  return (
    <OperatorChatPanelInner
      key={`${actor.sub}:${actor.team ?? ""}:${caseId}`}
      caseId={caseId}
      actor={actor}
      onPlanUpdated={onPlanUpdated}
    />
  )
}

function OperatorChatPanelInner({
  caseId,
  actor,
  onPlanUpdated,
}: {
  caseId: number
  actor: DevActorClaims
  onPlanUpdated?: () => void
}) {
  const [chat, setChat] = React.useState<OperatorChat | null>(null)
  const [text, setText] = React.useState("")
  const [selected, setSelected] = React.useState<number[]>([])
  const [progress, setProgress] = React.useState<Progress[]>([])
  const [error, setError] = React.useState("")
  const [staleWarning, setStaleWarning] = React.useState("")
  const [statusNotice, setStatusNotice] = React.useState("")
  const [isLoading, setIsLoading] = React.useState(true)
  const [isStarting, setIsStarting] = React.useState(false)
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
  const pickerInitializedForChatRef = React.useRef<number | null>(null)

  const isBusy = isLoading || isStarting || isStreaming || applyingProposalId !== null

  const applyChatUpdate = React.useCallback((nextChat: OperatorChat | null) => {
    setChat(nextChat)
    const available = nextChat?.available_tickets ?? []
    const validIds = new Set(available.map((item) => item.id))
    setSelected((prev) => {
      const pruned = prev.filter((id) => validIds.has(id))
      return pruned.length === prev.length ? prev : pruned
    })
    if (nextChat && pickerInitializedForChatRef.current !== nextChat.id) {
      pickerInitializedForChatRef.current = nextChat.id
      setPickerOpen(available.length > 0 && available.length <= 5)
    } else if (!nextChat) {
      pickerInitializedForChatRef.current = null
      setPickerOpen(false)
    }
  }, [])

  // Abort any in-flight stream cleanly on unmount (or caseId/actor remount).
  React.useEffect(() => {
    return () => {
      streamControllerRef.current?.abort()
      streamControllerRef.current = null
    }
  }, [])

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

  const handleReload = React.useCallback(() => {
    streamControllerRef.current?.abort()
    streamControllerRef.current = null
    setIsStreaming(false)
    setIsLoading(true)
    setProgress([])
    setError("")
    setStatusNotice("")
    reload()
  }, [])

  const handleStartChat = React.useCallback(async () => {
    if (isBusy) return
    setIsStarting(true)
    setError("")
    setStaleWarning("")
    setStatusNotice("")
    try {
      const created = await createChat(actor, caseId)
      applyChatUpdate(created)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start private chat.")
    } finally {
      setIsStarting(false)
    }
  }, [actor, applyChatUpdate, caseId, isBusy])

  const executeTurn = React.useCallback(
    async (rawText: string, ticketIds: number[], assignmentMode: AssignmentMode) => {
      const trimmed = rawText.trim()
      if (isBusy || !chat || !trimmed) return

      const validTicketIds = new Set((chat.available_tickets ?? []).map((t) => t.id))
      const sortedSelected = [...new Set(ticketIds)]
        .filter((id) => validTicketIds.has(id))
        .sort((a, b) => a - b)

      if (assignmentMode === "apply" && sortedSelected.length === 0) {
        setError("Select at least one ticket before assigning.")
        return
      }

      const signature = JSON.stringify([chat.id, trimmed, sortedSelected, assignmentMode])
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

      streamControllerRef.current?.abort()
      const controller = new AbortController()
      streamControllerRef.current = controller

      const prevAppliedIds = new Set(
        (chat.proposals ?? []).filter((p) => p.status === "applied").map((p) => p.id)
      )

      setIsStreaming(true)
      setError("")
      setStaleWarning("")
      setStatusNotice("")
      setFailedTurn(null)
      setProgress([])

      try {
        const updated = await sendTurn(
          actor,
          chat.id,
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
        if (controller.signal.aborted || isAbortError(err)) {
          setFailedTurn({ text: trimmed, ticketIds: sortedSelected, assignmentMode })
          setError(
            "Streaming cancelled. You can retry the last turn safely or reload the conversation."
          )
          return
        }
        setFailedTurn({ text: trimmed, ticketIds: sortedSelected, assignmentMode })
        setError(err instanceof Error ? err.message : "Could not complete the request.")
      } finally {
        if (streamControllerRef.current === controller) {
          streamControllerRef.current = null
        }
        setIsStreaming(false)
      }
    },
    [actor, applyChatUpdate, chat, isBusy, onPlanUpdated]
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
  const messages = (chat?.messages ?? []) as ChatMessage[]
  const proposals = (chat?.proposals ?? []) as ChatProposal[]

  const availableById = React.useMemo(() => {
    const map = new Map<number, AvailableTicket>()
    for (const ticket of availableTickets) {
      map.set(ticket.id, ticket)
    }
    return map
  }, [availableTickets])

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

  return (
    <section
      aria-label="Private operator chat"
      className="min-w-0 space-y-3 rounded-xl border border-border bg-panel p-3.5 text-sm"
    >
      {/* Private scope header */}
      <header className="flex min-w-0 items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <BotIcon className="size-4 shrink-0 text-title" aria-hidden="true" />
            <h3 className="font-semibold text-title">Private copilot</h3>
          </div>
          <Badge
            variant="secondary"
            className="h-auto max-w-full whitespace-normal py-0.5 text-[11px] font-medium text-muted-foreground"
          >
            Internal only · Not sent to guest
          </Badge>
        </div>

        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-9 shrink-0"
          aria-label="Reload private conversation"
          title="Reload private conversation"
          disabled={isLoading || isStarting || applyingProposalId !== null}
          onClick={handleReload}
        >
          <RefreshIcon
            className={cn("size-4", isLoading && "animate-spin")}
            aria-hidden="true"
          />
        </Button>
      </header>

      {/* Initial loading / Empty state */}
      {!chat && isLoading && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 rounded-lg border border-border/70 bg-background/70 p-3 text-xs text-muted-foreground"
        >
          <Spinner role="presentation" aria-hidden="true" className="size-3.5 shrink-0" />
          <span>Loading private conversation…</span>
        </div>
      )}

      {!chat && !isLoading && (
        <div className="space-y-2.5 rounded-lg border border-dashed border-border bg-background/60 p-3">
          <p className="text-xs leading-relaxed text-muted-foreground">
            Check recorded guest promises, verify the next arrival window, and preview or confirm
            multi-ticket assignments before updating the operations plan. Nothing here is shared
            with the guest.
          </p>
          <Button
            type="button"
            size="default"
            className="min-h-9 w-full sm:w-auto"
            disabled={isBusy}
            onClick={() => void handleStartChat()}
          >
            {isStarting ? (
              <>
                <Spinner role="presentation" aria-hidden="true" className="size-3.5" />
                <span>Starting private chat…</span>
              </>
            ) : (
              <span>Start private chat</span>
            )}
          </Button>
        </div>
      )}

      {/* Messages thread */}
      {chat && messages.length > 0 && (
        <div className="space-y-2.5" aria-label="Conversation messages">
          {messages.map((message) => {
            const isUser = message.role === "user"
            const timestamp = formatLocalTimestamp(message.created_at)
            const stepCount = message.progress?.length ?? 0
            const sources = message.sources ?? []

            return (
              <article
                key={String(message.id)}
                className={cn(
                  "min-w-0 space-y-2 rounded-lg border p-3",
                  isUser
                    ? "border-border/70 bg-muted/45"
                    : "border-border bg-background"
                )}
              >
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
                  <div className="flex items-center gap-1.5">
                    {isUser ? (
                      <UserIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                    ) : (
                      <BotIcon className="size-3.5 shrink-0 text-title" aria-hidden="true" />
                    )}
                    <strong className="text-xs font-semibold text-title">
                      {isUser ? "You" : "Copilot"}
                    </strong>
                  </div>
                  {timestamp && (
                    <time
                      dateTime={message.created_at ?? undefined}
                      className="text-[11px] tabular-nums text-muted-foreground"
                    >
                      {timestamp}
                    </time>
                  )}
                </div>

                {isUser ? (
                  <p className="whitespace-pre-wrap break-words leading-relaxed text-foreground">
                    {message.text}
                  </p>
                ) : (
                  <MarkdownContent text={message.text} />
                )}

                {stepCount > 0 && (
                  <details className="rounded-md border border-border/70 bg-muted/35 px-2.5 py-1.5 text-xs">
                    <summary className="flex min-h-7 cursor-pointer list-none items-center justify-between gap-2 font-medium text-muted-foreground select-none hover:text-foreground">
                      <span>
                        Work checked ({stepCount} {stepCount === 1 ? "step" : "steps"})
                      </span>
                    </summary>
                    <ol className="mt-2 space-y-1 border-t border-border/60 pt-2">
                      {message.progress?.map((step, index) => (
                        <li
                          key={`${step.kind}-${index}`}
                          className="flex min-w-0 items-start gap-1.5 text-muted-foreground"
                        >
                          <CheckIcon
                            className="mt-0.5 size-3 shrink-0 text-success"
                            aria-hidden="true"
                          />
                          <span className="min-w-0 break-words">{step.label}</span>
                        </li>
                      ))}
                    </ol>
                  </details>
                )}

                {sources.length > 0 && (
                  <div className="space-y-1 border-t border-border/60 pt-2">
                    <span className="block text-[11px] font-medium text-muted-foreground">
                      Sources
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {sources.map((source, index) => {
                        const chipLabel = formatSourceReceipt(source)
                        return (
                          <Badge
                            key={`${source.kind}-${String(source.id)}-${index}`}
                            variant="outline"
                            title={chipLabel}
                            className="h-auto max-w-full whitespace-normal break-words py-0.5 text-[11px] font-normal text-muted-foreground"
                          >
                            {chipLabel}
                          </Badge>
                        )
                      })}
                    </div>
                  </div>
                )}
              </article>
            )
          })}
        </div>
      )}

      {/* Stale-409 warning banner */}
      {staleWarning && (
        <div
          role="alert"
          className="min-w-0 space-y-1.5 rounded-lg border border-warning/40 bg-warning-muted p-3 text-xs text-warning"
        >
          <div className="flex items-start gap-2">
            <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <div className="min-w-0 space-y-1">
              <p className="font-semibold">Schedule updated — review before confirming</p>
              <p className="break-words leading-relaxed">{staleWarning}</p>
            </div>
          </div>
        </div>
      )}

      {/* Assignment proposals */}
      {chat && proposals.length > 0 && (
        <div className="space-y-2.5" aria-label="Assignment proposals">
          {proposals.map((proposal) => {
            const statusMeta = proposalStatusMeta(proposal.status)
            const proposalTimestamp = formatLocalTimestamp(
              proposal.applied_at ?? proposal.created_at
            )
            const isConfirming = applyingProposalId === proposal.id
            const offeredOrProposedCount = proposal.tickets.filter(
              (t) => t.status === "offered" || t.status === "proposed"
            ).length
            const heldCount = proposal.tickets.filter(isHeldForReview).length
            const blockedCount = proposal.tickets.filter(isBlockedTicket).length

            return (
              <div
                key={proposal.id}
                className={cn(
                  "min-w-0 space-y-2.5 rounded-lg border p-3",
                  proposal.status === "stale"
                    ? "border-border/70 bg-muted/35 opacity-85"
                    : proposal.status === "applied"
                      ? "border-success/35 bg-background"
                      : "border-border bg-background"
                )}
              >
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                    <CalendarIcon className="size-3.5 shrink-0 text-title" aria-hidden="true" />
                    <strong className="text-xs font-semibold text-title">
                      Assignment proposal #{proposal.id}
                    </strong>
                    <Badge variant={statusMeta.variant} className="text-[11px]">
                      {statusMeta.label}
                    </Badge>
                  </div>
                  {proposalTimestamp && (
                    <span className="text-[11px] tabular-nums text-muted-foreground">
                      {proposalTimestamp}
                    </span>
                  )}
                </div>

                {(offeredOrProposedCount > 0 || heldCount > 0 || blockedCount > 0) && (
                  <p className="text-xs text-muted-foreground">
                    {[
                      offeredOrProposedCount > 0
                        ? `${offeredOrProposedCount} ${proposal.status === "applied" ? "offered" : "feasible"}`
                        : null,
                      heldCount > 0 ? `${heldCount} on hold` : null,
                      blockedCount > 0 ? `${blockedCount} blocked` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                )}

                <div className="space-y-2">
                  {proposal.tickets.map((ticket) => {
                    const held = isHeldForReview(ticket)
                    const blocked = isBlockedTicket(ticket)
                    const badgeMeta = ticketStatusBadge(ticket)
                    const assignee = formatAssignee(
                      ticket.worker_name,
                      ticket.vendor_name,
                      null
                    )
                    const windowLabel = formatLocalWindow(ticket.start, ticket.end)
                    const diff = buildTicketDiff(
                      ticket,
                      availableById.get(ticket.id),
                      proposal.status
                    )

                    return (
                      <div
                        key={ticket.id}
                        className={cn(
                          "min-w-0 space-y-1.5 rounded-md border p-2.5 text-xs",
                          held
                            ? "border-warning/40 bg-warning-muted/35"
                            : blocked
                              ? "border-destructive/35 bg-destructive-muted/35"
                              : ticket.status === "offered"
                                ? "border-success/30 bg-success-muted/25"
                                : "border-border/80 bg-muted/25"
                        )}
                      >
                        <div className="flex min-w-0 flex-wrap items-start justify-between gap-1.5">
                          <p className="min-w-0 flex-1 break-words font-medium text-title">
                            #{ticket.id} {ticket.title}
                          </p>
                          <Badge variant={badgeMeta.variant} className="shrink-0 text-[11px]">
                            {badgeMeta.label}
                          </Badge>
                        </div>

                        {!blocked && !held && (assignee !== "Unassigned" || windowLabel) && (
                          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
                            {assignee !== "Unassigned" && (
                              <span className="font-medium text-foreground break-words">
                                {assignee}
                              </span>
                            )}
                            {windowLabel && (
                              <span className="inline-flex items-center gap-1 tabular-nums">
                                <ClockIcon className="size-3 shrink-0" aria-hidden="true" />
                                <span>{windowLabel}</span>
                              </span>
                            )}
                            {typeof ticket.travel_minutes === "number" && (
                              <span>· {ticket.travel_minutes} min travel</span>
                            )}
                          </div>
                        )}

                        {diff && (
                          <p className="rounded bg-background/80 px-2 py-1 text-[11px] leading-snug break-words text-muted-foreground">
                            <span className="font-medium text-foreground">Current → Proposed:</span>{" "}
                            <span>{diff.before}</span> →{" "}
                            <span className="font-medium text-title">{diff.after}</span>
                          </p>
                        )}

                        {ticket.reason && (
                          <p
                            className={cn(
                              "flex min-w-0 items-start gap-1.5 break-words leading-snug",
                              held
                                ? "font-medium text-warning"
                                : blocked
                                  ? "font-medium text-destructive"
                                  : "text-muted-foreground"
                            )}
                          >
                            {(blocked || held) && (
                              <TriangleAlertIcon
                                className="mt-0.5 size-3.5 shrink-0"
                                aria-hidden="true"
                              />
                            )}
                            <span className="min-w-0 break-words">{ticket.reason}</span>
                          </p>
                        )}
                      </div>
                    )
                  })}
                </div>

                {proposal.status === "pending" &&
                  proposal.tickets.some((t) => t.status === "proposed") && (
                    <div className="flex flex-wrap items-center gap-2 pt-0.5">
                      <Button
                        type="button"
                        size="default"
                        className="min-h-9"
                        disabled={isBusy}
                        onClick={() => void handleApplyProposal(proposal.id)}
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
                {proposal.status === "pending" &&
                  !proposal.tickets.some((t) => t.status === "proposed") && (
                    <p className="text-xs text-muted-foreground">
                      No schedulable offers in this proposal — resolve held or blocked items first.
                    </p>
                  )}
              </div>
            )
          })}
        </div>
      )}

      {/* Live streaming progress & confirmation receipt status region */}
      <div role="status" aria-live="polite" className="space-y-2">
        {isStreaming && (
          <div className="min-w-0 space-y-2 rounded-lg border border-border bg-background p-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2 font-medium text-title">
                <Spinner role="presentation" aria-hidden="true" className="size-3.5 shrink-0" />
                <span className="min-w-0 break-words">
                  {progress.length > 0
                    ? progress[progress.length - 1]?.label
                    : "Checking scoped records…"}
                </span>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="min-h-9 shrink-0"
                onClick={handleCancelStream}
              >
                <XIcon className="size-3.5" aria-hidden="true" />
                <span>Cancel</span>
              </Button>
            </div>
            {progress.length > 1 && (
              <ul className="space-y-1 border-t border-border/60 pt-2 text-muted-foreground">
                {progress.slice(0, -1).map((item, index) => (
                  <li key={`${item.kind}-${index}`} className="flex min-w-0 items-start gap-1.5">
                    <CheckIcon
                      className="mt-0.5 size-3 shrink-0 text-success"
                      aria-hidden="true"
                    />
                    <span className="min-w-0 break-words">{item.label}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {statusNotice && !isStreaming && (
          <div className="flex min-w-0 items-start gap-2 rounded-lg border border-success/35 bg-success-muted/45 p-2.5 text-xs text-success">
            <CircleCheckIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <p className="min-w-0 break-words font-medium leading-relaxed">{statusNotice}</p>
          </div>
        )}
      </div>

      {/* Error alert with Retry last turn + Reload conversation */}
      {error && (
        <div
          role="alert"
          className="min-w-0 space-y-2 rounded-lg border border-destructive/35 bg-destructive-muted/45 p-3 text-xs text-destructive"
        >
          <div className="flex items-start gap-2">
            <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <p className="min-w-0 break-words leading-relaxed">{error}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {failedTurn && chat && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-9 border-destructive/35 bg-background text-foreground hover:bg-muted"
                disabled={isBusy}
                onClick={handleRetryLastTurn}
              >
                Retry last turn
              </Button>
            )}
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="min-h-9 border-destructive/35 bg-background text-foreground hover:bg-muted"
              disabled={isLoading || isStarting || applyingProposalId !== null}
              onClick={handleReload}
            >
              Reload conversation
            </Button>
          </div>
        </div>
      )}

      {/* Multi-ticket selector + Dual-mode composer */}
      {chat && (
        <form onSubmit={(e) => handleSubmit(e, "propose")} className="min-w-0 space-y-2.5">
          {availableTickets.length > 0 && (
            <details
              open={pickerOpen}
              onToggle={(e) => setPickerOpen(e.currentTarget.open)}
              className="min-w-0 rounded-lg border border-border bg-background p-2.5"
            >
              <summary className="flex min-h-9 cursor-pointer items-center justify-between gap-2 text-xs font-medium text-title select-none">
                <span className="min-w-0 break-words">
                  Tickets in scope ({selected.length}/{availableTickets.length} selected)
                </span>
              </summary>

              <div className="mt-2 space-y-2 border-t border-border/70 pt-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="min-h-9"
                    disabled={isBusy || allSelected || selected.length >= 20}
                    onClick={() => setSelected(availableTickets.slice(0, 20).map((t) => t.id))}
                  >
                    {availableTickets.length > 20 ? "Select first 20" : "Select all"}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="min-h-9"
                    disabled={isBusy || selected.length === 0}
                    onClick={() => setSelected([])}
                  >
                    Clear
                  </Button>
                </div>

                <fieldset className="m-0 min-w-0 space-y-1.5 border-0 p-0" disabled={isBusy}>
                  <legend className="sr-only">Select tickets in scope</legend>
                  {availableTickets.map((ticket) => {
                    const checked = selected.includes(ticket.id)
                    const currentOwner = formatAssignee(
                      ticket.worker_name,
                      ticket.vendor_name,
                      ticket.owner_ref
                    )
                    return (
                      <label
                        key={ticket.id}
                        className={cn(
                          "flex min-h-9 min-w-0 cursor-pointer items-start gap-2.5 rounded-md border p-2 text-xs transition-colors",
                          checked
                            ? "border-primary/45 bg-muted/55"
                            : "border-border/70 bg-panel/40 hover:bg-muted/35"
                        )}
                      >
                        <input
                          type="checkbox"
                          className="mt-0.5 size-4 shrink-0 accent-primary"
                          checked={checked}
                          onChange={(e) => toggleTicket(ticket.id, e.target.checked)}
                        />
                        <span className="min-w-0 flex-1 space-y-1">
                          <span className="block break-words font-medium text-title">
                            #{ticket.id} {ticket.title}
                          </span>
                          <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                            {isHeldForReview(ticket) ? (
                              <Badge variant="warning" className="h-4 px-1.5 text-[10px]">
                                On hold · Lead review
                              </Badge>
                            ) : (
                              <Badge variant="outline" className="h-4 px-1.5 text-[10px]">
                                {formatStatusLabel(ticket.ticket_status ?? ticket.status)}
                              </Badge>
                            )}
                            <span className="break-words">Owner: {currentOwner}</span>
                          </span>
                        </span>
                      </label>
                    )
                  })}
                </fieldset>
              </div>
            </details>
          )}

          <Textarea
            aria-label="Ask the private copilot"
            value={text}
            disabled={isBusy}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                e.preventDefault()
                void executeTurn(text, selected, "propose")
              }
            }}
            placeholder={
              selected.length > 0
                ? `Ask about or assign ${selected.length} selected ${selected.length === 1 ? "ticket" : "tickets"}…`
                : "Ask about this stay, guest promises, or select tickets to plan…"
            }
            className="min-h-20 min-w-0 w-full resize-y bg-background"
          />

          <div className="flex flex-wrap gap-2">
            <Button
              size="default"
              type="submit"
              className="min-h-9"
              disabled={isBusy || !text.trim()}
            >
              <SendIcon className="size-3.5" aria-hidden="true" />
              <span>Send privately</span>
            </Button>

            {selected.length > 0 && (
              <Button
                size="default"
                type="button"
                variant="outline"
                className="min-h-9"
                disabled={isBusy || !text.trim()}
                onClick={(e) => handleSubmit(e, "apply")}
              >
                <CircleCheckIcon className="size-3.5" aria-hidden="true" />
                <span>Assign selected tickets</span>
              </Button>
            )}
          </div>
        </form>
      )}
    </section>
  )
}
