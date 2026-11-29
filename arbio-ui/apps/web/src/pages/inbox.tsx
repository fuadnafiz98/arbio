import * as React from "react"
import { Avatar, AvatarFallback, AvatarImage } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { VoiceMessagePlayer } from "@workspace/ui/components/voice-message-player"
import { Bubble, BubbleContent } from "@workspace/ui/components/bubble"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  ArrowRightIcon,
  BoltIcon,
  BotIcon,
  CheckIcon,
  MicIcon,
  MicOffIcon,
  PanelLeftIcon,
  PhoneIcon,
  SearchIcon,
  SendIcon,
  SparklesIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import {
  Message,
  MessageAvatar,
  MessageContent,
  MessageFooter,
  MessageGroup,
  MessageHeader,
} from "@workspace/ui/components/message"
import { Textarea } from "@workspace/ui/components/textarea"
import { cn } from "@workspace/ui/lib/utils"

import { FormattedMessageBody } from "@/components/formatted-message-body"
import { MessageDeliveryIcon } from "@/components/message-delivery-icon"
import { FlagAiReply } from "@/components/admin/flag-ai-reply"
import { OperatorChatPanel } from "@/components/admin/operator-chat"
import { getGuestAvatar, getInitials, PRIMARY_GUEST_RESERVATION_ID } from "@/components/guest/guest-helpers"
import { SegmentedFilter } from "@/components/segmented-filter"
import { SiteHeader } from "@/components/site-header"
import { useArbioStore } from "@/data/store"
import { useLiveCall } from "@/hooks/use-live-call"
import { resolveMediaUrl } from "@/lib/api-client"
import { Link, useSearchParams } from "@/lib/router"

type InboxFilter = "active_case" | "all" | "unread" | "Berlin" | "Vienna"

const INBOX_FILTER_OPTIONS = [
  { value: "active_case", label: "Cases" },
  { value: "all", label: "All" },
  { value: "unread", label: "Unread" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
] as const

function formatMsgTime(iso: string) {
  if (!iso.includes("T")) return iso
  const [datePart, timePart] = iso.split("T")
  const time = timePart.slice(0, 5)
  if (datePart === "2026-11-28") return time
  const [, month, day] = datePart.split("-")
  return `${day}.${month} ${time}`
}

const ticketActivityLabels: Record<string, string> = {
  accepted: "Assignment accepted",
  quote_approval_requested: "Quote sent for approval",
  quote_approved: "Quote approved",
  entry_requested: "Guest entry requested",
  entry_granted: "Guest entry granted",
  proven: "Work completed · proof verified",
}

function formatCaseActivity(text: string) {
  const ticket = text.match(/^\[ticket_update\]\s+Ticket (\d+) \((.+)\): (\w+) by /)
  if (ticket) {
    return {
      title: ticketActivityLabels[ticket[3]] ?? ticket[3].replace(/_/g, " "),
      detail: `#${ticket[1]} · ${ticket[2]}`,
    }
  }
  const event = text.match(/^\[(\w+)\]\s*(.*)$/s)
  return {
    title: event?.[1] === "guest_message" ? "Guest message received" : event?.[1].replace(/_/g, " ") ?? "Case update",
    detail: event?.[2] ?? text,
  }
}

export function InboxPage() {
  const [searchParams] = useSearchParams()
  const openingStayId = searchParams.get("rsv") || PRIMARY_GUEST_RESERVATION_ID
  const {
    personas,
    backendConnected,
    conversations,
    reservations,
    units,
    cases,
    smartLocks,
    activeCalls,
    copilotCardsByConv,
    agentRunsByReservation,
    claimWarningsByConv,
    callTranscriptsBySession,
    sendAgentMessage,
    generateCopilotDraft,
    markConversationRead,
    toggleCaseTask,
    createCase,
    triggerRemoteUnlock,
    acceptCallSession,
    declineCallSession,
    refreshBootstrap,
  } = useArbioStore()

  const panesRef = React.useRef<HTMLDivElement>(null)
  const [guestComposer, setGuestComposer] = React.useState<HTMLDivElement | null>(null)
  const [copilotComposer, setCopilotComposer] = React.useState<HTMLDivElement | null>(null)

  React.useLayoutEffect(() => {
    const panes = panesRef.current
    if (!panes || !guestComposer || !copilotComposer) return
    // Measure the natural content so the shared minimum can grow and shrink.
    const align = () => {
      const height = Math.max(guestComposer.offsetHeight, copilotComposer.offsetHeight) + 1
      panes.style.setProperty("--inbox-composer-height", `${height}px`)
    }
    align()
    const observer = new ResizeObserver(align)
    observer.observe(guestComposer)
    observer.observe(copilotComposer)
    return () => {
      observer.disconnect()
      panes.style.removeProperty("--inbox-composer-height")
    }
  }, [guestComposer, copilotComposer])

  const [queueExpanded, setQueueExpanded] = React.useState(false)
  const [showContext, setShowContext] = React.useState(false)
  const [detailsConversationId, setDetailsConversationId] = React.useState<string | null>(null)
  const operators = React.useMemo(
    () => personas.filter((persona) => persona.claims.role === "admin"),
    [personas]
  )
  const vendorNames = React.useMemo(() => {
    const map = new Map<string, string>()
    for (const persona of personas) {
      const vid = persona.claims.vendor_id
      if (vid !== undefined && vid !== null) {
        const key = String(vid)
        if (!map.has(key)) {
          const cleanLabel = (persona.claims.name || persona.label || "").replace(/^Vendor\s+/i, "").trim()
          if (cleanLabel) map.set(key, cleanLabel)
        }
      }
    }
    return map
  }, [personas])
  const adminActor = (
    operators.find((persona) => persona.claims.team === "central_ops") ?? operators[0]
  )?.claims
  const handlePlanUpdated = React.useCallback(() => {
    void refreshBootstrap()
  }, [refreshBootstrap])
  const [filter, setFilter] = React.useState<InboxFilter>("all")
  const [query, setQuery] = React.useState("")
  const [replyDraft, setReplyDraft] = React.useState("")
  const [checkedSafety, setCheckedSafety] = React.useState<Record<string, boolean>>({})
  const [guardrailBlock, setGuardrailBlock] = React.useState<string[] | null>(null)
  const [draftLoading, setDraftLoading] = React.useState(false)
  const [joinedCall, setJoinedCall] = React.useState<{
    sessionId: string
    wsUrl: string
    reservationId: string
  } | null>(null)
  const threadScrollRef = React.useRef<HTMLDivElement>(null)

  const handleOperatorCallEnded = React.useCallback(() => {
    setJoinedCall(null)
  }, [])

  const operatorLive = useLiveCall({
    sessionId: joinedCall?.sessionId ?? null,
    wsUrl: joinedCall?.wsUrl ?? null,
    role: "operator",
    onCallEnded: handleOperatorCallEnded,
  })

  const ringingCalls = React.useMemo(
    () =>
      activeCalls.filter(
        (c) =>
          (c.status === "ringing" || c.status === "handoff_ringing") &&
          c.handoffStatus !== "acknowledged" &&
          c.sessionId !== joinedCall?.sessionId
      ),
    [activeCalls, joinedCall?.sessionId]
  )

  const enriched = React.useMemo(() => {
    return conversations.map((conv) => {
      const rsv = reservations.find((r) => r.resourceId === conv.reservationResourceId)
      const unit = units.find((u) => u.resourceId === rsv?.unitResourceId)
      const linkedCase = cases.find((c) =>
        c.reservationResourceIds.includes(conv.reservationResourceId)
      )
      return { conv, rsv, unit, linkedCase }
    }).sort((a, b) =>
      Number(b.conv.reservationResourceId === openingStayId) -
      Number(a.conv.reservationResourceId === openingStayId)
    )
  }, [conversations, reservations, units, cases, openingStayId])

  const filtered = React.useMemo(() => {
    const q = query.trim().toLowerCase()
    return enriched.filter(({ conv, rsv, unit, linkedCase }) => {
      if (filter === "active_case" && !linkedCase) return false
      if (filter === "unread" && !conv.hasUnreadMessages) return false
      if (filter === "Berlin" && unit?.city !== "Berlin") return false
      if (filter === "Vienna" && unit?.city !== "Vienna") return false
      if (!q) return true
      return (
        conv.recipientName.toLowerCase().includes(q) ||
        (unit?.name.toLowerCase().includes(q) ?? false) ||
        (rsv?.channelName.toLowerCase().includes(q) ?? false) ||
        (linkedCase?.title.toLowerCase().includes(q) ?? false)
      )
    })
  }, [enriched, filter, query])

  const [selection, setSelection] = React.useState<{ openingStayId: string; stayId: string }>()
  const selectedStayId = selection?.openingStayId === openingStayId ? selection.stayId : openingStayId

  const activeEntry =
    enriched.find((entry) => entry.conv.reservationResourceId === selectedStayId) ??
    filtered[0] ??
    enriched[0]
  const linkedCaseId = activeEntry?.linkedCase?.id
  const privateCaseId = linkedCaseId && /^\d+$/.test(linkedCaseId) ? Number(linkedCaseId) : null

  const compactEntries = filtered.slice(0, 6)
  if (activeEntry && !compactEntries.includes(activeEntry)) {
    compactEntries.splice(5, 1, activeEntry)
  }
  const visibleEntries = queueExpanded ? filtered : compactEntries

  const activeMsgCount = activeEntry?.conv.messages.length ?? 0
  React.useEffect(() => {
    const el = threadScrollRef.current
    if (el && !showContext) el.scrollTop = el.scrollHeight
  }, [activeEntry?.conv.id, activeMsgCount, showContext])

  const unitDoorLock = smartLocks.find(
    (l) => activeEntry?.unit?.lockIds.includes(l.resourceId) && l.provider === "vendor_b"
  )

  const handleSelect = (id: string, stayId: string) => {
    setSelection({ openingStayId, stayId })
    markConversationRead(id)
    setReplyDraft("")
    setGuardrailBlock(null)
  }

  const activeCopilotCard = activeEntry ? copilotCardsByConv[activeEntry.conv.id] : undefined
  const activeClaimWarnings = activeEntry ? (claimWarningsByConv[activeEntry.conv.id] ?? []) : []
  const linkedCaseTasks = activeEntry?.linkedCase?.tasks ?? []
  const linkedServerTickets = linkedCaseTasks.filter((task) => /^\d+$/.test(task.id))
  const localChecklistTasks = linkedCaseTasks.filter((task) => !/^\d+$/.test(task.id))

  const handleInsertDraft = async () => {
    if (!activeEntry) return
    setDraftLoading(true)
    try {
      const liveCard = await generateCopilotDraft(activeEntry.conv.id)
      const text =
        liveCard?.draftReply ??
        activeCopilotCard?.draftReply ??
        activeEntry.linkedCase?.aiDraftReply ??
        `Hi ${activeEntry.conv.recipientName.split(" ")[0]}, thanks for reaching out about ${activeEntry.unit?.name ?? "your stay"}. Let me check this right away and get back to you shortly.`
      setReplyDraft(text)
    } finally {
      setDraftLoading(false)
    }
  }

  const handleSend = async () => {
    if (!activeEntry || !replyDraft.trim()) return
    setGuardrailBlock(null)
    const res = await sendAgentMessage(activeEntry.conv.id, replyDraft, "Lena Hartmann")
    if (res.blocked) {
      setGuardrailBlock(res.refusedReasons)
      return
    }
    if (res.ok) {
      setReplyDraft("")
    }
  }

  const handleAcceptIncomingCall = async (
    sessionId: string,
    reservationId: string,
    operatorId?: string | null
  ) => {
    const accepted = await acceptCallSession(sessionId, operatorId ?? undefined)
    if (accepted) {
      setJoinedCall({ sessionId, wsUrl: accepted.wsUrl, reservationId })
      const matchingConv = conversations.find((c) => c.reservationResourceId === reservationId)
      if (matchingConv) {
        setSelection({ openingStayId, stayId: matchingConv.reservationResourceId })
      }
    }
  }

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-x-hidden">
      <SiteHeader page="Support Inbox" alignConversationRail />
      {!backendConnected && (
        <p role="status" className="border-b border-border/70 px-4 py-2 text-sm text-muted-foreground">
          Connection lost. Showing the last synced inbox.
        </p>
      )}

      {/* Live Incoming Call Ring Banner (SSE call.incoming) */}
      {ringingCalls.map((call) => {
        const callRsv = reservations.find((r) => r.resourceId === call.reservationId)
        const callUnit = units.find((u) => u.resourceId === callRsv?.unitResourceId)
        return (
          <div
            key={call.sessionId}
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 border-b border-brand/60 bg-brand/25 px-4 py-2.5 text-sm"
          >
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-brand text-brand-foreground">
                <PhoneIcon aria-hidden="true" className="size-4 shrink-0" />
              </div>
              <div className="min-w-0">
                <p className="truncate font-semibold text-title">
                  {call.handoffTicketId
                    ? "Emergency Call Handoff"
                    : call.status === "handoff_ringing"
                      ? "Warm AI → Human Handoff"
                      : "Incoming Call"}{" "}
                  · {callRsv?.guest.fullName ?? call.reservationId}
                </p>
                <p className="truncate text-xs text-muted-foreground">
                  {callUnit?.name ?? "Apartment"}
                  {call.operatorId ? ` · Assigned to ${call.operatorId}` : ""}
                </p>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <Button
                type="button"
                variant="brand"
                size="sm"
                onClick={() =>
                  void handleAcceptIncomingCall(call.sessionId, call.reservationId, call.operatorId)
                }
              >
                <PhoneIcon aria-hidden="true" className="size-3.5 shrink-0" />
                Accept Call
              </Button>
              <Button
                type="button"
                variant="tactile-soft"
                size="sm"
                onClick={() => void declineCallSession(call.sessionId, true)}
              >
                Decline (AI Fallback)
              </Button>
            </div>
          </div>
        )
      })}

      {/* Active Operator Live Call Bar (WS 0x01 <-> 0x03 PCM audio + live captions) */}
      {joinedCall && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 border-b border-success/40 bg-success-muted px-4 py-2.5 text-sm"
        >
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <Badge variant="success" className="rounded-full font-mono text-[10px]">
                LIVE CALL
              </Badge>
              <p className="truncate font-semibold text-title">
                Connected ·{" "}
                {reservations.find((r) => r.resourceId === joinedCall.reservationId)?.guest
                  .fullName ?? joinedCall.reservationId}
              </p>
            </div>
            {(operatorLive.transcripts[operatorLive.transcripts.length - 1] ??
              callTranscriptsBySession[joinedCall.sessionId]?.slice(-1)[0]) && (
              <p className="mt-0.5 truncate text-xs text-muted-foreground">
                Live caption:{" "}
                {(
                  operatorLive.transcripts[operatorLive.transcripts.length - 1] ??
                  callTranscriptsBySession[joinedCall.sessionId]?.slice(-1)[0]
                )?.text}
              </p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button
              type="button"
              variant={operatorLive.micMuted ? "secondary" : "tactile-soft"}
              size="icon-sm"
              aria-label={operatorLive.micMuted ? "Unmute operator mic" : "Mute operator mic"}
              aria-pressed={operatorLive.micMuted}
              onClick={operatorLive.toggleMute}
            >
              {operatorLive.micMuted ? (
                <MicOffIcon aria-hidden="true" className="size-3.5 shrink-0" />
              ) : (
                <MicIcon aria-hidden="true" className="size-3.5 shrink-0" />
              )}
            </Button>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              onClick={() => {
                operatorLive.endCall()
                setJoinedCall(null)
              }}
            >
              End Call
            </Button>
          </div>
        </div>
      )}

      <div ref={panesRef} className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden lg:[--inbox-header-height:--spacing(15)] lg:flex-row">
        <aside
          aria-label="Conversation queue"
          className={cn(
            "flex min-w-0 shrink-0 border-b border-border/70 lg:min-h-0 lg:flex-col lg:border-r lg:border-b-0",
            queueExpanded ? "max-h-[38dvh] flex-col lg:max-h-none lg:w-60 xl:w-68" : "items-center lg:w-16"
          )}
        >
          <div className={cn(
            "flex h-12 shrink-0 items-center lg:h-(--inbox-header-height)",
            queueExpanded && "border-b border-border/60"
          )}>
            <div className="flex w-16 shrink-0 items-center justify-center">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="relative max-sm:size-12"
                aria-label={queueExpanded ? "Collapse conversation list" : "Expand conversation list"}
                aria-expanded={queueExpanded}
                aria-controls="inbox-conversation-filters"
                title={queueExpanded ? "Collapse conversation list" : "Expand conversation list"}
                onClick={() => setQueueExpanded((expanded) => !expanded)}
              >
                <PanelLeftIcon aria-hidden="true" className="size-4 shrink-0" />
              </Button>
            </div>
            {queueExpanded && <h2 className="text-sm font-semibold text-title">Conversations</h2>}
          </div>

          <div id="inbox-conversation-filters" hidden={!queueExpanded} className="shrink-0 space-y-2 border-b border-border/60 p-3">
            <div className="relative">
              <SearchIcon aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-faint" />
              <Input
                type="search"
                aria-label="Search guests or units"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search guests or units…"
                className="h-9 pl-8 max-sm:text-base"
              />
            </div>
            <SegmentedFilter
              ariaLabel="Filter conversations"
              value={filter}
              onChange={setFilter}
              options={INBOX_FILTER_OPTIONS}
              compact
            />
          </div>

          <div className={cn(
            "min-h-0 min-w-0 px-2 py-1.5",
            queueExpanded ? "flex-1 overflow-y-auto" : "overflow-x-auto lg:w-full lg:flex-1 lg:overflow-x-hidden lg:overflow-y-auto"
          )}>
            <ul role="list" aria-label="Conversations" className={cn(
              "flex gap-1",
              queueExpanded ? "flex-col" : "w-max lg:w-full lg:flex-col"
            )}>
              {visibleEntries.map(({ conv, unit }) => {
                const selected = activeEntry?.conv.id === conv.id
                const lastMessage = conv.messages.at(-1)
                const count = conv.unreadMessageCount ?? 0
                const label = count > 0
                  ? `${conv.recipientName}, ${count} unread ${count === 1 ? "message" : "messages"}`
                  : conv.recipientName
                return (
                  <li key={conv.id} className="min-w-0 shrink-0">
                    <button
                      type="button"
                      aria-current={selected ? "true" : undefined}
                      aria-label={label}
                      title={queueExpanded ? undefined : label}
                      onClick={() => handleSelect(conv.id, conv.reservationResourceId)}
                      className={cn(
                        "flex min-w-0 items-center rounded-lg outline-none active:scale-[0.97] focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
                        queueExpanded ? "w-full gap-3 px-2 py-2 text-left" : "size-12 justify-center",
                        selected ? "bg-muted ring-1 ring-inset ring-border/80" : "hover:bg-muted/65"
                      )}
                    >
                      <div className="relative shrink-0">
                        <Avatar className="size-9">
                          <AvatarImage src={getGuestAvatar(conv.reservationResourceId)} alt="" className="object-cover" />
                          <AvatarFallback className="bg-chip text-xs font-semibold text-foreground">
                            {getInitials(conv.recipientName)}
                          </AvatarFallback>
                        </Avatar>
                        {count > 0 && (
                          <div aria-hidden="true" className="absolute -top-1 -right-1 grid h-4 min-w-4 place-items-center rounded-full bg-red-700 px-1 text-[0.625rem] font-medium text-white tabular-nums ring-2 ring-background">
                            {count > 99 ? "99+" : count}
                          </div>
                        )}
                      </div>
                      {queueExpanded && (
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-base font-medium text-title sm:text-sm">{conv.recipientName}</p>
                          <p className="truncate text-sm text-muted-foreground">{unit?.name ?? "Apartment"}</p>
                          {lastMessage && <p className="truncate text-sm text-muted-foreground">{lastMessage.body}</p>}
                        </div>
                      )}
                    </button>
                  </li>
                )
              })}
            </ul>
            {filtered.length === 0 && queueExpanded && (
              <p className="p-3 text-sm text-muted-foreground">No conversations match these filters.</p>
            )}
          </div>
        </aside>

        {/* Center Pane: Live Message Thread & Composer */}
        <section
          aria-label={
            activeEntry
              ? `Conversation with ${activeEntry.conv.recipientName}`
              : "Conversation thread"
          }
          className={cn(
            "flex min-h-0 min-w-0 flex-1 flex-col lg:border-r lg:border-border/70",
            showContext && "max-lg:hidden"
          )}
        >
          {activeEntry ? (
            <>
              {/* Single-row thread header (no wrapping button to a 3rd line) */}
              <div className="flex shrink-0 items-center justify-between gap-3 border-b border-border/60 px-4 py-3 lg:h-(--inbox-header-height) lg:py-0">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <h1 className="truncate text-sm font-semibold text-title">
                      {activeEntry.conv.recipientName}
                    </h1>
                    <Badge
                      variant="secondary"
                      className="shrink-0 rounded-md font-mono text-[10px] uppercase"
                    >
                      {activeEntry.rsv?.guest.preferredLanguage ?? "EN"}
                    </Badge>
                    <Badge
                      variant="outline"
                      className="hidden shrink-0 rounded-md font-mono text-[10px] sm:inline-flex"
                    >
                      {activeEntry.conv.reservationResourceId === PRIMARY_GUEST_RESERVATION_ID
                        ? "Arbio"
                        : activeEntry.conv.channel}
                    </Badge>
                  </div>
                  <p className="truncate text-xs text-muted-foreground">
                    {activeEntry.unit?.name} · {activeEntry.rsv?.arrivalDate} →{" "}
                    {activeEntry.rsv?.departureDate} ·{" "}
                    {activeEntry.rsv?.guest.composition.numberOfGuests ?? 2} guests
                  </p>
                </div>
                {adminActor && privateCaseId !== null && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="shrink-0 max-sm:h-12 lg:hidden"
                    aria-controls="inbox-case-context"
                    onClick={() => {
                      setDetailsConversationId(null)
                      setShowContext(true)
                    }}
                  >
                    Copilot
                  </Button>
                )}
                <Button
                  type="button"
                  variant="tactile-soft"
                  size="sm"
                  className={cn("shrink-0 max-sm:h-12", !linkedCaseId && "lg:hidden")}
                  aria-controls="inbox-case-context"
                  onClick={() => {
                    setDetailsConversationId(activeEntry.conv.id)
                    setShowContext(true)
                  }}
                >
                  Details
                </Button>
                {!activeEntry.linkedCase && (
                  <Button
                    type="button"
                    variant="tactile-soft"
                    size="sm"
                    className="shrink-0"
                    onClick={() =>
                      activeEntry.unit &&
                      createCase({
                        title: `Guest request · ${activeEntry.conv.recipientName}`,
                        summary:
                          activeEntry.conv.messages[activeEntry.conv.messages.length - 1]?.body ??
                          "Opened from Support Inbox.",
                        scope: "reservation",
                        priority: "medium",
                        unitResourceId: activeEntry.unit.resourceId,
                        ownerTeam: "Guest Communication",
                      })
                    }
                  >
                    Open Case
                  </Button>
                )}
              </div>

              {/* Message Thread — auto-scrolled to latest messages */}
              <div
                ref={threadScrollRef}
                role="log"
                aria-live="polite"
                aria-relevant="additions"
                aria-label="Guest messages"
                className="min-h-0 flex-1 overflow-y-auto px-4 py-4"
              >
                <MessageGroup className="gap-4">
                  {activeEntry.conv.messages.map((msg) => {
                    const isGuest = msg.isIncoming
                    const isAi = msg.authorKind === "agent"
                    const isAuto =
                      isAi || msg.authorKind === "auto_reply" ||
                      msg.sentBy === "Auto-reply" ||
                      msg.sentBy === "Arbio (automatic message)" ||
                      msg.sentBy === "Arbio AI Concierge"
                    return (
                      <Message key={msg.id} align={isGuest ? "start" : "end"}>
                        {isGuest && (
                          <MessageAvatar>
                            <Avatar className="size-7">
                              <AvatarImage src={getGuestAvatar(activeEntry.conv.reservationResourceId)} alt="" className="object-cover" />
                              <AvatarFallback className="bg-chip font-mono text-[10px] text-foreground">
                                {getInitials(activeEntry.conv.recipientName)}
                              </AvatarFallback>
                            </Avatar>
                          </MessageAvatar>
                        )}
                        <MessageContent className={isGuest ? undefined : "gap-1.5"}>
                          <MessageHeader className={!isGuest ? "justify-end" : undefined}>
                            <span>
                              {isGuest ? activeEntry.conv.recipientName : (msg.sentBy ?? "Arbio")}
                            </span>
                            {isAuto && (
                              <Badge
                                variant="secondary"
                                className="ml-1.5 h-4 rounded-sm px-1 font-mono text-[9px]"
                              >
                                {isAi ? "AI" : "AUTO"}
                              </Badge>
                            )}
                            {isGuest && (
                              <span className="ml-1.5 font-mono text-[10px] text-faint tabular-nums">
                                {formatMsgTime(msg.sentAt)}
                              </span>
                            )}
                          </MessageHeader>
                          <Bubble
                            align={isGuest ? "start" : "end"}
                            variant={isGuest ? "secondary" : isAuto ? "muted" : "default"}
                          >
                            <BubbleContent className="max-sm:text-base">
                              <FormattedMessageBody text={msg.body} />
                              {(msg.attachments ?? []).length > 0 && (
                                <div className="mt-2 space-y-1.5">
                                  {(msg.attachments ?? []).map((att, idx) =>
                                    att.url &&
                                    (att.kind === "audio" ||
                                      att.mimeType?.startsWith("audio/")) ? (
                                      <VoiceMessagePlayer
                                        key={att.id ?? `${msg.id}-a-${idx}`}
                                        src={resolveMediaUrl(att.url) ?? att.url}
                                        variant={!isGuest && !isAuto ? "primary" : "muted"}
                                        durationHintSec={
                                          att.durationMs ? att.durationMs / 1000 : undefined
                                        }
                                        className="max-w-full sm:max-w-full"
                                      />
                                    ) : att.url ? (
                                      <img
                                        key={att.id ?? `${msg.id}-i-${idx}`}
                                        src={resolveMediaUrl(att.url)}
                                        alt={att.filename ?? "Attachment"}
                                        className="max-h-40 rounded-lg object-cover"
                                      />
                                    ) : null
                                  )}
                                </div>
                              )}
                            </BubbleContent>
                          </Bubble>
                          {!isGuest && (
                            <MessageFooter className="gap-1 px-1 font-mono text-[0.6875rem] text-faint tabular-nums">
                              <span>{formatMsgTime(msg.sentAt)}</span>
                              <MessageDeliveryIcon status={msg.deliveryStatus} />
                            </MessageFooter>
                          )}
                          {adminActor && msg.replyFeedbackId && !isGuest && (
                            <FlagAiReply actor={adminActor} messageId={msg.replyFeedbackId} text={msg.body} />
                          )}
                        </MessageContent>
                      </Message>
                    )
                  })}
                </MessageGroup>
              </div>

              {/* Reply Composer — single primary Send CTA + HR3 Guardrail / Claim Check banners */}
              <div className="flex shrink-0 items-end border-t border-border/60 bg-panel/60 lg:min-h-[var(--inbox-composer-height,0px)]">
                <div ref={setGuestComposer} className="@container flex w-full flex-col gap-2 p-3">
                  {guardrailBlock && guardrailBlock.length > 0 && (
                    <div
                      role="alert"
                      className="flex items-start gap-2 rounded-xl bg-destructive-muted px-3 py-2 text-xs text-destructive"
                    >
                      <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="font-semibold">Blocked by Hard Rule 3 Guardrail</p>
                        <p className="text-pretty">{guardrailBlock.join(" · ")}</p>
                      </div>
                    </div>
                  )}
                  {!guardrailBlock && activeClaimWarnings.length > 0 && (
                    <div
                      role="status"
                      className="flex items-start gap-2 rounded-xl bg-warning-muted px-3 py-2 text-xs text-warning"
                    >
                      <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                      <p className="text-pretty">{activeClaimWarnings.join(" · ")}</p>
                    </div>
                  )}
                  <label htmlFor="inbox-reply-composer" className="sr-only">
                    Reply to {activeEntry.conv.recipientName}
                  </label>
                  <Textarea
                    id="inbox-reply-composer"
                    name="reply"
                    value={replyDraft}
                    onChange={(e) => {
                      setReplyDraft(e.target.value)
                      if (guardrailBlock) setGuardrailBlock(null)
                    }}
                    onKeyDown={(e) => {
                      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                        e.preventDefault()
                        void handleSend()
                      }
                    }}
                    rows={2}
                    placeholder="Write a reply…"
                    className="max-h-36 min-h-14 bg-background"
                  />
                  <div className="flex items-center justify-between gap-2">
                    <p className="min-w-0 truncate font-mono text-[0.6875rem] text-faint">
                      <span className="hidden @min-[27rem]:inline">Replying as </span>
                      Lena Hartmann · {activeEntry.rsv?.guest.preferredLanguage.toUpperCase() ?? "EN"}
                    </p>
                    <div className="flex shrink-0 items-center gap-2">
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="sm"
                        className="pointer-coarse:min-h-12"
                        disabled={draftLoading}
                        onClick={() => void handleInsertDraft()}
                      >
                        <SparklesIcon aria-hidden="true" className="size-3.5 shrink-0" />
                        {draftLoading ? "Drafting…" : "Draft with AI"}
                      </Button>
                      <Button
                        type="button"
                        variant="tactile"
                        size="sm"
                        className="pointer-coarse:min-h-12"
                        aria-label="Send to Guest"
                        disabled={!replyDraft.trim()}
                        onClick={() => void handleSend()}
                      >
                        <SendIcon aria-hidden="true" className="size-3.5 shrink-0" />
                        <span>
                          Send<span className="hidden @min-[22rem]:inline"> to Guest</span>
                        </span>
                      </Button>
                    </div>
                  </div>
                </div>
              </div>
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center p-8 text-sm text-muted-foreground">
              Select a conversation to view the thread.
            </div>
          )}
        </section>

        <aside
          id="inbox-case-context"
          aria-label="Conversation assistance"
          className={cn(
            "flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background lg:w-[33%] lg:min-w-64 lg:max-w-112 lg:flex-none",
            !showContext && "max-lg:hidden"
          )}
        >
          <div className="border-b border-border/60 px-2 lg:hidden">
            <Button type="button" variant="ghost" size="sm" className="h-12" onClick={() => setShowContext(false)}>
              Back to conversation
            </Button>
          </div>
          {activeEntry ? (
            (() => {
              const showDetails =
                !adminActor || privateCaseId === null || detailsConversationId === activeEntry.conv.id
              const agentRun = agentRunsByReservation[activeEntry.conv.reservationResourceId]
              const liveStep = agentRun?.active
                ? agentRun.steps.filter((step) => step.status === "running").at(-1)
                : undefined

              return (
                <>
                  <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/60 px-4 py-2 lg:h-(--inbox-header-height) lg:py-0">
                    {adminActor && privateCaseId !== null ? (
                      <SegmentedFilter
                        ariaLabel="Conversation assistance view"
                        value={showDetails ? "details" : "copilot"}
                        options={[
                          { value: "copilot", label: "Copilot" },
                          { value: "details", label: "Details" },
                        ]}
                        onChange={(view) => setDetailsConversationId(view === "details" ? activeEntry.conv.id : null)}
                      />
                    ) : (
                      <h2 className="text-sm font-semibold text-title">Conversation details</h2>
                    )}
                  </div>

                  {!showDetails && adminActor && privateCaseId !== null ? (
                    <OperatorChatPanel
                      actor={adminActor}
                      caseId={privateCaseId}
                      vendorNames={vendorNames}
                      onPlanUpdated={handlePlanUpdated}
                      composerContentRef={setCopilotComposer}
                    />
                  ) : (
                    <div className="min-h-0 flex-1 divide-y divide-border/60 overflow-x-hidden overflow-y-auto">
                      {/* Contradiction Alert */}
                      {activeEntry.linkedCase?.contradiction && (
                        <div
                          role="note"
                          aria-label="System contradiction detected"
                          className="space-y-1.5 bg-warning-muted/45 px-4 py-3.5 text-warning"
                        >
                          <div className="flex items-center gap-1.5 text-xs font-semibold">
                            <TriangleAlertIcon aria-hidden="true" className="size-3.5 shrink-0" />
                            System Contradiction Detected
                          </div>
                          <p className="text-xs leading-relaxed text-pretty">
                            {activeEntry.linkedCase.contradiction}
                          </p>
                        </div>
                      )}

                      {/* Recommended Next Move */}
                      <section className="space-y-2.5 px-4 py-4">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            <BotIcon aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
                            <h2 className="truncate font-mono text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                              Next Move
                            </h2>
                          </div>
                          <Badge variant="brand" className="shrink-0 rounded-md font-mono text-[10px]">
                            LIVE
                          </Badge>
                        </div>

                        <p className="text-sm leading-relaxed text-pretty text-foreground">
                          {activeCopilotCard?.doNext?.[0] ??
                            activeEntry.linkedCase?.aiNextMove ??
                            "No open escalations detected. Answer using live unit profile and verify cleaning/access records before promising changes."}
                        </p>

                        {activeCopilotCard && (activeCopilotCard.owed.length > 0 || activeCopilotCard.dont.length > 0) && (
                          <div className="space-y-1 border-l-2 border-border/80 pl-3 text-xs">
                            {activeCopilotCard.owed.length > 0 && (
                              <p className="break-words text-muted-foreground">
                                <strong className="font-medium text-title">Owed:</strong>{" "}
                                {activeCopilotCard.owed.join("; ")}
                              </p>
                            )}
                            {activeCopilotCard.dont.length > 0 && (
                              <p className="break-words text-destructive">
                                <strong className="font-medium">Don&apos;t:</strong>{" "}
                                {activeCopilotCard.dont.join("; ")}
                              </p>
                            )}
                          </div>
                        )}

                        <div className="flex flex-wrap gap-1.5 pt-1">
                          <Button
                            type="button"
                            variant="secondary"
                            size="xs"
                            disabled={draftLoading}
                            onClick={() => void handleInsertDraft()}
                          >
                            <SparklesIcon aria-hidden="true" className="size-3 shrink-0" />
                            Use AI Draft
                          </Button>
                          {unitDoorLock && (
                            <Button
                              type="button"
                              variant="outline"
                              size="xs"
                              onClick={() => triggerRemoteUnlock(unitDoorLock.resourceId)}
                            >
                              <BoltIcon aria-hidden="true" className="size-3 shrink-0" />
                              Unlock Door
                            </Button>
                          )}
                          {activeEntry.linkedCase && (
                            <Button
                              variant="ghost"
                              size="xs"
                              nativeButton={false}
                              render={<Link href={`/cases#${activeEntry.linkedCase.id}`} />}
                            >
                              Open Case
                              <ArrowRightIcon aria-hidden="true" className="size-3 shrink-0" />
                            </Button>
                          )}
                        </div>
                      </section>

                      {/* Linked Server Tickets */}
                      {activeEntry.linkedCase && linkedServerTickets.length > 0 && (
                        <section aria-label="Linked case tickets" className="space-y-2.5 px-4 py-4">
                          <div className="flex items-center justify-between gap-2">
                            <h2 className="truncate text-xs font-semibold text-title">
                              Linked Tickets · Case #{activeEntry.linkedCase.id}
                            </h2>
                            <span className="shrink-0 font-mono text-[11px] tabular-nums text-faint">
                              {linkedServerTickets.filter((t) => t.done).length}/
                              {linkedServerTickets.length} done
                            </span>
                          </div>
                          <ul className="divide-y divide-border/50">
                            {linkedServerTickets.map((ticket) => {
                              const statusLabel = (
                                ticket.rawStatus ?? (ticket.done ? "done" : "open")
                              ).replace(/_/g, " ")
                              const isDone =
                                ticket.done ||
                                ticket.rawStatus === "proven" ||
                                ticket.rawStatus === "closed"
                              const isBlocked =
                                ticket.rawStatus === "blocked" || ticket.rawStatus === "escalated"
                              const typeLabel = ticket.ticketType
                                ? ticket.ticketType.replace(/_/g, " ")
                                : null
                              return (
                                <li key={ticket.id} className="min-w-0 space-y-1 py-2.5 first:pt-0 last:pb-0 text-xs">
                                  <div className="flex items-start justify-between gap-2">
                                    <div className="min-w-0 flex-1">
                                      <div className="flex flex-wrap items-center gap-1.5">
                                        <span className="font-mono text-[11px] font-medium text-muted-foreground">
                                          #{ticket.id}
                                        </span>
                                        {typeLabel && (
                                          <span className="font-mono text-[10px] uppercase tracking-wide text-faint">
                                            {typeLabel}
                                          </span>
                                        )}
                                      </div>
                                      <p
                                        className={cn(
                                          "mt-0.5 break-words font-medium text-title",
                                          isDone && "text-faint line-through"
                                        )}
                                      >
                                        {ticket.title}
                                      </p>
                                    </div>
                                    <Badge
                                      variant={isDone ? "success" : isBlocked ? "destructive" : "warning"}
                                      className="shrink-0 rounded-md font-mono text-[10px] capitalize"
                                    >
                                      {statusLabel}
                                    </Badge>
                                  </div>
                                  <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[11px] text-faint">
                                    <span className="min-w-0 truncate">
                                      {ticket.team}
                                      {ticket.assignee ? ` · ${ticket.assignee}` : ""}
                                    </span>
                                    <span className="shrink-0 font-mono">{ticket.dueLabel}</span>
                                  </div>
                                </li>
                              )
                            })}
                          </ul>
                        </section>
                      )}

                      {activeEntry.linkedCase && (
                        <section aria-label="Case activity" className="space-y-2 px-4 py-4">
                          <h2 className="text-xs font-semibold text-title">Case activity</h2>
                          {liveStep && (
                            <p role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
                              <span className="size-1.5 shrink-0 rounded-full bg-success" aria-hidden="true" />
                              {liveStep.label}
                            </p>
                          )}
                          <div role="log" aria-label="Case activity" className="max-h-64 overflow-y-auto">
                            {activeEntry.linkedCase?.timeline.length ? (
                              <ol className="divide-y divide-border/60">
                                {activeEntry.linkedCase.timeline.slice().reverse().map((item) => {
                                  const { title, detail } = formatCaseActivity(item.text)
                                  return (
                                    <li key={item.id} className="space-y-1 py-2.5 text-xs">
                                      <div className="flex items-start justify-between gap-2">
                                        <p className="font-medium capitalize text-title">{title}</p>
                                        <time dateTime={item.at} className="shrink-0 font-mono text-[11px] text-faint">
                                          {formatMsgTime(item.at)}
                                        </time>
                                      </div>
                                      <p className="break-words text-muted-foreground">{detail}</p>
                                    </li>
                                  )
                                })}
                              </ol>
                            ) : (
                              <p className="py-2 text-sm text-muted-foreground">No case activity yet.</p>
                            )}
                          </div>
                        </section>
                      )}

                      {/* Pre-Send Safety Checks */}
                      {activeEntry.linkedCase && activeEntry.linkedCase.safetyChecks.length > 0 && (
                        <section className="space-y-2.5 px-4 py-4">
                          <h2 className="text-xs font-semibold text-title">Pre-Send Safety Checks</h2>
                          <div className="space-y-2">
                            {activeEntry.linkedCase.safetyChecks.map((rule, idx) => {
                              const key = `${activeEntry.linkedCase!.id}-${idx}`
                              const isChecked = Boolean(checkedSafety[key])
                              return (
                                <label
                                  key={key}
                                  className="flex cursor-pointer items-start gap-2.5 text-xs leading-relaxed text-muted-foreground"
                                >
                                  <Checkbox
                                    checked={isChecked}
                                    onCheckedChange={(val) =>
                                      setCheckedSafety((prev) => ({ ...prev, [key]: Boolean(val) }))
                                    }
                                    className="mt-0.5 shrink-0"
                                  />
                                  <span
                                    className={cn(
                                      "min-w-0 break-words",
                                      isChecked && "text-faint line-through"
                                    )}
                                  >
                                    {rule}
                                  </span>
                                </label>
                              )
                            })}
                          </div>
                        </section>
                      )}

                      {/* Live Unit & Reservation Facts */}
                      <section className="space-y-2.5 px-4 py-4">
                        <div className="flex items-center justify-between gap-2">
                          <h2 className="shrink-0 text-xs font-semibold text-title">Stay &amp; Unit</h2>
                          <span className="min-w-0 truncate font-mono text-[10px] text-faint">
                            {activeEntry.unit?.resourceId}
                          </span>
                        </div>
                        <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-xs">
                          <div className="min-w-0">
                            <dt className="text-[11px] text-faint">Payment</dt>
                            <dd className="mt-0.5 truncate font-medium capitalize text-title">
                              {activeEntry.rsv?.paymentState.replace("_", " ") ?? "—"}
                            </dd>
                          </div>
                          <div className="min-w-0">
                            <dt className="text-[11px] text-faint">Smart Lock</dt>
                            <dd className="mt-0.5 truncate font-mono font-medium text-title tabular-nums">
                              {unitDoorLock ? `${unitDoorLock.batteryLevel ?? "Wired"}%` : "Pinpad"}
                            </dd>
                          </div>
                          <div className="min-w-0">
                            <dt className="text-[11px] text-faint">Stay Total</dt>
                            <dd className="mt-0.5 truncate font-mono font-medium text-title tabular-nums">
                              €{activeEntry.rsv?.totalPrice.toFixed(0) ?? "—"}
                            </dd>
                          </div>
                          <div className="min-w-0">
                            <dt className="text-[11px] text-faint">City</dt>
                            <dd className="mt-0.5 truncate font-medium text-title">
                              {activeEntry.unit?.city ?? "—"}
                            </dd>
                          </div>
                        </dl>
                        {activeEntry.unit?.amenities.some((a) => a.status !== "operational") && (
                          <div className="break-words rounded-lg bg-destructive-muted/60 px-2.5 py-2 text-xs text-destructive">
                            Out of order:{" "}
                            {activeEntry.unit.amenities
                              .filter((a) => a.status !== "operational")
                              .map((a) => a.name)
                              .join(", ")}
                          </div>
                        )}
                      </section>

                      {/* Linked Local Case Checklist Tasks */}
                      {activeEntry.linkedCase && localChecklistTasks.length > 0 && (
                        <section className="space-y-2.5 px-4 py-4">
                          <div className="flex items-center justify-between gap-2">
                            <h2 className="truncate text-xs font-semibold text-title">
                              Checklist Tasks
                            </h2>
                            <span className="shrink-0 font-mono text-[11px] tabular-nums text-faint">
                              {localChecklistTasks.filter((t) => t.done).length}/
                              {localChecklistTasks.length}
                            </span>
                          </div>
                          <div className="space-y-2">
                            {localChecklistTasks.map((task) => (
                              <label
                                key={task.id}
                                className="flex cursor-pointer items-start gap-2.5 text-xs"
                              >
                                <Checkbox
                                  checked={task.done}
                                  onCheckedChange={() =>
                                    toggleCaseTask(activeEntry.linkedCase!.id, task.id)
                                  }
                                  className="mt-0.5 shrink-0"
                                />
                                <div className="min-w-0 flex-1">
                                  <div
                                    className={cn(
                                      "break-words text-foreground",
                                      task.done && "text-faint line-through"
                                    )}
                                  >
                                    {task.title}
                                  </div>
                                  <div className="mt-0.5 flex items-center justify-between gap-2 text-[10px] text-faint">
                                    <span className="truncate">{task.team}</span>
                                    <span className="shrink-0 font-mono">{task.dueLabel}</span>
                                  </div>
                                </div>
                                {task.done && (
                                  <CheckIcon aria-hidden="true" className="size-3.5 shrink-0 text-success" />
                                )}
                              </label>
                            ))}
                          </div>
                        </section>
                      )}
                    </div>
                  )}
                </>
              )
            })()
          ) : null}
        </aside>
      </div>
    </div>
  )
}
