import * as React from "react"
import { Avatar, AvatarFallback } from "@workspace/ui/components/avatar"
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
  LayersIcon,
  MicIcon,
  MicOffIcon,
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
  MessageGroup,
  MessageHeader,
} from "@workspace/ui/components/message"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Textarea } from "@workspace/ui/components/textarea"
import { cn } from "@workspace/ui/lib/utils"

import { OperatorChatPanel } from "@/components/admin/operator-chat"
import { SegmentedFilter } from "@/components/segmented-filter"
import { SiteHeader } from "@/components/site-header"
import { useArbioStore } from "@/data/store"
import { useLiveCall } from "@/hooks/use-live-call"
import { resolveMediaUrl } from "@/lib/api-client"
import { Link } from "@/lib/router"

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

export function InboxPage() {
  const {
    personas,
    conversations,
    reservations,
    units,
    cases,
    smartLocks,
    activeCalls,
    copilotCardsByConv,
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

  const [operatorSub, setOperatorSub] = React.useState("")
  const operators = React.useMemo(
    () => personas.filter((persona) => persona.claims.role === "admin"),
    [personas]
  )
  const defaultOperator = React.useMemo(
    () => operators.find((persona) => persona.claims.team === "central_ops") ?? operators[0],
    [operators]
  )
  const adminActor = (
    operators.find((persona) => persona.claims.sub === operatorSub) ?? defaultOperator
  )?.claims
  const handlePlanUpdated = React.useCallback(() => {
    void refreshBootstrap()
  }, [refreshBootstrap])
  const [filter, setFilter] = React.useState<InboxFilter>("active_case")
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
    })
  }, [conversations, reservations, units, cases])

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

  const [selectedId, setSelectedId] = React.useState<string>(() => filtered[0]?.conv.id ?? "")

  const activeEntry =
    filtered.find((e) => e.conv.id === selectedId) ??
    enriched.find((e) => e.conv.id === selectedId) ??
    filtered[0] ??
    enriched[0]

  const activeMsgCount = activeEntry?.conv.messages.length ?? 0
  React.useEffect(() => {
    const el = threadScrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [activeEntry?.conv.id, activeMsgCount])

  const unitDoorLock = smartLocks.find(
    (l) => activeEntry?.unit?.lockIds.includes(l.resourceId) && l.provider === "vendor_b"
  )

  const handleSelect = (id: string) => {
    setSelectedId(id)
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
        setSelectedId(matchingConv.id)
      }
    }
  }

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-x-hidden">
      <SiteHeader page="Support Inbox" />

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

      <div className="grid min-h-0 min-w-0 flex-1 overflow-x-hidden lg:grid-cols-12">
        {/* Left Rail: Conversation Queue */}
        <aside
          aria-label="Conversation queue"
          className="flex min-h-0 min-w-0 flex-col border-b border-border/70 lg:col-span-3 lg:border-r lg:border-b-0"
        >
          <div className="space-y-2.5 border-b border-border/60 p-3">
            <div className="relative">
              <label htmlFor="inbox-search-input" className="sr-only">
                Search guests or units
              </label>
              <SearchIcon
                aria-hidden="true"
                className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-faint"
              />
              <Input
                id="inbox-search-input"
                type="search"
                aria-label="Search guests or units"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search guests or units…"
                className="h-8 pl-8 text-xs"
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

          <div className="min-h-0 flex-1 overflow-y-auto p-2">
            {filtered.length > 0 ? (
              <ul aria-label="Conversations" className="space-y-1">
                {filtered.map(({ conv, unit, linkedCase }) => {
                  const isSelected = activeEntry?.conv.id === conv.id
                  const lastMsg = conv.messages[conv.messages.length - 1]
                  return (
                    <li key={conv.id} className="min-w-0">
                      <button
                        type="button"
                        aria-current={isSelected ? "true" : undefined}
                        aria-pressed={isSelected}
                        onClick={() => handleSelect(conv.id)}
                        className={cn(
                          "flex w-full min-w-0 flex-col gap-1.5 rounded-xl p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
                          isSelected
                            ? "bg-panel ring-1 ring-border/80 dark:ring-white/10"
                            : "hover:bg-panel/70"
                        )}
                      >
                        <div className="flex w-full min-w-0 items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            {conv.hasUnreadMessages && (
                              <>
                                <span
                                  aria-hidden="true"
                                  className="size-2 shrink-0 rounded-full bg-brand ring-1 ring-foreground/20"
                                />
                                <span className="sr-only">Unread</span>
                              </>
                            )}
                            <span className="truncate text-sm font-medium text-title">
                              {conv.recipientName}
                            </span>
                          </div>
                          {linkedCase && (
                            <Badge
                              variant={
                                linkedCase.priority === "urgent"
                                  ? "destructive"
                                  : linkedCase.priority === "high"
                                    ? "warning"
                                    : "secondary"
                              }
                              className="shrink-0 rounded-md font-mono text-[10px]"
                            >
                              {linkedCase.id}
                            </Badge>
                          )}
                        </div>
                        <div className="flex w-full min-w-0 items-center justify-between gap-2 text-[11px] text-faint">
                          <span className="truncate">{unit?.name ?? "Apartment"}</span>
                          <span className="shrink-0 font-mono uppercase">{conv.channel}</span>
                        </div>
                        {lastMsg && (
                          <p className="line-clamp-2 break-words text-xs text-muted-foreground">
                            {lastMsg.body}
                          </p>
                        )}
                      </button>
                    </li>
                  )
                })}
              </ul>
            ) : (
              <div className="p-6 text-center text-xs text-muted-foreground">
                No conversations match this filter.
              </div>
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
          className="flex min-h-0 min-w-0 flex-col border-b border-border/70 lg:col-span-5 lg:border-r lg:border-b-0"
        >
          {activeEntry ? (
            <>
              {/* Single-row thread header (no wrapping button to a 3rd line) */}
              <div className="flex shrink-0 items-center justify-between gap-3 border-b border-border/60 px-4 py-3">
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
                      {activeEntry.conv.channel}
                    </Badge>
                  </div>
                  <p className="truncate text-xs text-muted-foreground">
                    {activeEntry.unit?.name} · {activeEntry.rsv?.arrivalDate} →{" "}
                    {activeEntry.rsv?.departureDate} ·{" "}
                    {activeEntry.rsv?.guest.composition.numberOfGuests ?? 2} guests
                  </p>
                </div>
                {activeEntry.linkedCase ? (
                  <Button
                    variant="tactile-soft"
                    size="sm"
                    className="shrink-0"
                    aria-label={`Open case ${activeEntry.linkedCase.id}`}
                    nativeButton={false}
                    render={<Link href={`/cases#${activeEntry.linkedCase.id}`} />}
                  >
                    <LayersIcon aria-hidden="true" className="size-3.5 shrink-0" />
                    {activeEntry.linkedCase.id}
                  </Button>
                ) : (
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
                    const isAuto =
                      msg.sentBy === "Auto-reply" ||
                      msg.sentBy === "Arbio (automatic message)" ||
                      msg.sentBy === "Arbio AI Concierge"
                    return (
                      <Message key={msg.id} align={isGuest ? "start" : "end"}>
                        {isGuest && (
                          <MessageAvatar>
                            <Avatar className="size-7">
                              <AvatarFallback className="bg-chip font-mono text-[10px] text-foreground">
                                {activeEntry.conv.recipientName.slice(0, 2).toUpperCase()}
                              </AvatarFallback>
                            </Avatar>
                          </MessageAvatar>
                        )}
                        <MessageContent>
                          <MessageHeader className={!isGuest ? "justify-end" : undefined}>
                            <span>
                              {isGuest ? activeEntry.conv.recipientName : (msg.sentBy ?? "Arbio")}
                            </span>
                            {isAuto && (
                              <Badge
                                variant="secondary"
                                className="ml-1.5 h-4 rounded-sm px-1 font-mono text-[9px]"
                              >
                                AUTO
                              </Badge>
                            )}
                            <span className="ml-1.5 font-mono text-[10px] text-faint">
                              {formatMsgTime(msg.sentAt)}
                            </span>
                          </MessageHeader>
                          <Bubble
                            align={isGuest ? "start" : "end"}
                            variant={isGuest ? "secondary" : isAuto ? "muted" : "default"}
                          >
                            <BubbleContent>
                              {msg.body}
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
                        </MessageContent>
                      </Message>
                    )
                  })}
                </MessageGroup>
              </div>

              {/* Reply Composer — single primary Send CTA + HR3 Guardrail / Claim Check banners */}
              <div className="shrink-0 space-y-2.5 border-t border-border/60 bg-panel/60 p-3.5">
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
                <div className="flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate font-mono text-[11px] text-faint">
                    Replying as Lena Hartmann ·{" "}
                    {activeEntry.rsv?.guest.preferredLanguage.toUpperCase() ?? "EN"}
                  </span>
                  <Button
                    type="button"
                    variant="tactile-soft"
                    size="xs"
                    className="shrink-0"
                    disabled={draftLoading}
                    onClick={() => void handleInsertDraft()}
                  >
                    <SparklesIcon aria-hidden="true" className="size-3.5 shrink-0" />
                    {draftLoading ? "Drafting…" : "Draft with AI"}
                  </Button>
                </div>
                <label htmlFor="inbox-reply-composer" className="sr-only">
                  Reply to {activeEntry.conv.recipientName}
                </label>
                <Textarea
                  id="inbox-reply-composer"
                  aria-label={`Reply to ${activeEntry.conv.recipientName}`}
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
                  rows={3}
                  placeholder="Write a clear, calm reply or click Draft with AI…"
                  className="bg-background text-sm"
                />
                <div className="flex items-center justify-between gap-2">
                  <span className="hidden font-mono text-[11px] text-faint sm:inline">
                    ⌘↵ to send
                  </span>
                  <Button
                    type="button"
                    variant="tactile"
                    size="sm"
                    className="ml-auto"
                    disabled={!replyDraft.trim()}
                    onClick={() => void handleSend()}
                  >
                    <SendIcon aria-hidden="true" className="size-3.5 shrink-0" />
                    Send to Guest
                  </Button>
                </div>
              </div>
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center p-8 text-sm text-muted-foreground">
              Select a conversation to view the thread.
            </div>
          )}
        </section>

        {/* Right Pane: Live AI Copilot Widget */}
        <aside
          aria-label="Case copilot and context"
          className="flex min-h-0 min-w-0 flex-col space-y-4 overflow-x-hidden overflow-y-auto bg-panel/40 p-4 lg:col-span-4"
        >
          {activeEntry ? (
            <>
              {adminActor && activeEntry.linkedCase && /^\d+$/.test(activeEntry.linkedCase.id) && (
                <div className="min-w-0 space-y-2.5">
                  <div className="space-y-1.5 rounded-xl bg-panel p-3 dark:ring-1 dark:ring-white/5">
                    <label
                      htmlFor="inbox-operator-select"
                      className="block text-xs font-medium text-muted-foreground"
                    >
                      Acting operator (private chat)
                    </label>
                    <NativeSelect
                      id="inbox-operator-select"
                      size="sm"
                      aria-label="Acting operator (private chat)"
                      value={adminActor.sub}
                      onChange={(event) => setOperatorSub(event.target.value)}
                      className="w-full min-w-0 rounded-lg bg-background [&_select]:min-h-9 [&_select]:sm:min-h-8 [&_select]:max-sm:text-base"
                    >
                      {operators.map((persona) => (
                        <NativeSelectOption key={persona.claims.sub} value={persona.claims.sub}>
                          {persona.label || persona.claims.name || persona.claims.sub}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </div>
                  <div className="min-w-0">
                    <OperatorChatPanel
                      key={`${adminActor.sub}:${activeEntry.linkedCase.id}`}
                      actor={adminActor}
                      caseId={Number(activeEntry.linkedCase.id)}
                      onPlanUpdated={handlePlanUpdated}
                    />
                  </div>
                </div>
              )}

              {/* Linked Server Tickets — surfaced right alongside private copilot */}
              {activeEntry.linkedCase && linkedServerTickets.length > 0 && (
                <section
                  aria-label="Linked case tickets"
                  className="min-w-0 space-y-2.5 rounded-xl bg-panel p-4 dark:ring-1 dark:ring-white/5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="truncate text-xs font-semibold text-title">
                      Linked Case Tickets ({activeEntry.linkedCase.id})
                    </h2>
                    <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                      {linkedServerTickets.filter((t) => t.done).length}/
                      {linkedServerTickets.length} done
                    </span>
                  </div>
                  <ul className="space-y-2">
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
                        <li
                          key={ticket.id}
                          className="min-w-0 space-y-1.5 rounded-lg bg-background p-2.5 text-xs ring-1 ring-border/50"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-mono text-[11px] font-semibold text-title">
                                  #{ticket.id}
                                </span>
                                {typeLabel && (
                                  <Badge
                                    variant="outline"
                                    className="h-4 rounded px-1 font-mono text-[9px] uppercase"
                                  >
                                    {typeLabel}
                                  </Badge>
                                )}
                              </div>
                              <p
                                className={cn(
                                  "mt-0.5 break-words text-foreground",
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
                          <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[10px] text-faint">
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

              {/* Recommended Next Move */}
              <div className="min-w-0 space-y-3 rounded-xl bg-panel p-4 dark:ring-1 dark:ring-white/5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <BotIcon aria-hidden="true" className="size-4 shrink-0 text-title" />
                    <span className="truncate font-mono text-[11px] font-medium uppercase tracking-wide text-title">
                      AI Copilot · Next Move
                    </span>
                  </div>
                  <Badge variant="brand" className="shrink-0 rounded-md font-mono text-[10px]">
                    LIVE
                  </Badge>
                </div>

                <p className="text-sm leading-relaxed text-pretty text-foreground sm:text-xs">
                  {activeCopilotCard?.doNext?.[0] ??
                    activeEntry.linkedCase?.aiNextMove ??
                    "No open escalations detected. Answer using live unit profile and verify cleaning/access records before promising changes."}
                </p>

                {activeCopilotCard && (
                  <div className="space-y-1.5 rounded-lg bg-background p-2.5 text-xs">
                    {activeCopilotCard.owed.length > 0 && (
                      <p className="break-words text-muted-foreground">
                        <strong className="text-title">Owed:</strong>{" "}
                        {activeCopilotCard.owed.join("; ")}
                      </p>
                    )}
                    {activeCopilotCard.dont.length > 0 && (
                      <p className="break-words text-destructive">
                        <strong>Don&apos;t:</strong> {activeCopilotCard.dont.join("; ")}
                      </p>
                    )}
                  </div>
                )}

                <div className="flex flex-wrap gap-1.5 pt-1">
                  <Button
                    type="button"
                    variant="brand"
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
                      variant="tactile-soft"
                      size="xs"
                      onClick={() => triggerRemoteUnlock(unitDoorLock.resourceId)}
                    >
                      <BoltIcon aria-hidden="true" className="size-3 shrink-0" />
                      Unlock Door
                    </Button>
                  )}
                  {activeEntry.linkedCase && (
                    <Button
                      variant="tactile-soft"
                      size="xs"
                      nativeButton={false}
                      render={<Link href={`/cases#${activeEntry.linkedCase.id}`} />}
                    >
                      Open Case
                      <ArrowRightIcon aria-hidden="true" className="size-3 shrink-0" />
                    </Button>
                  )}
                </div>
              </div>

              {/* Contradiction Alert */}
              {activeEntry.linkedCase?.contradiction && (
                <div
                  role="note"
                  aria-label="System contradiction detected"
                  className="min-w-0 space-y-1.5 rounded-xl bg-warning-muted p-4 text-warning"
                >
                  <div className="flex items-center gap-1.5 text-xs font-semibold">
                    <TriangleAlertIcon aria-hidden="true" className="size-4 shrink-0" />
                    System Contradiction Detected
                  </div>
                  <p className="text-xs leading-relaxed text-pretty">
                    {activeEntry.linkedCase.contradiction}
                  </p>
                </div>
              )}

              {/* Pre-Send Safety Checks */}
              {activeEntry.linkedCase && activeEntry.linkedCase.safetyChecks.length > 0 && (
                <div className="min-w-0 space-y-2.5 rounded-xl bg-panel p-4 dark:ring-1 dark:ring-white/5">
                  <div className="text-xs font-semibold text-title">Pre-Send Safety Checks</div>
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
                          <span className={cn("min-w-0 break-words", isChecked && "text-faint line-through")}>
                            {rule}
                          </span>
                        </label>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Live Unit & Reservation Facts */}
              <div className="min-w-0 space-y-2.5 rounded-xl bg-panel p-4 dark:ring-1 dark:ring-white/5">
                <div className="flex items-center justify-between gap-2">
                  <span className="shrink-0 text-xs font-semibold text-title">Live System Context</span>
                  <span className="min-w-0 truncate font-mono text-[10px] text-faint">
                    {activeEntry.unit?.resourceId}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="min-w-0 rounded-lg bg-background p-2.5">
                    <div className="text-[11px] text-faint">Payment</div>
                    <div className="mt-0.5 truncate font-medium capitalize text-title">
                      {activeEntry.rsv?.paymentState.replace("_", " ") ?? "—"}
                    </div>
                  </div>
                  <div className="min-w-0 rounded-lg bg-background p-2.5">
                    <div className="text-[11px] text-faint">Smart Lock</div>
                    <div className="mt-0.5 truncate font-mono font-medium text-title tabular-nums">
                      {unitDoorLock ? `${unitDoorLock.batteryLevel ?? "Wired"}%` : "Pinpad"}
                    </div>
                  </div>
                  <div className="min-w-0 rounded-lg bg-background p-2.5">
                    <div className="text-[11px] text-faint">Stay Total</div>
                    <div className="mt-0.5 truncate font-mono font-medium text-title tabular-nums">
                      €{activeEntry.rsv?.totalPrice.toFixed(0) ?? "—"}
                    </div>
                  </div>
                  <div className="min-w-0 rounded-lg bg-background p-2.5">
                    <div className="text-[11px] text-faint">City</div>
                    <div className="mt-0.5 truncate font-medium text-title">
                      {activeEntry.unit?.city ?? "—"}
                    </div>
                  </div>
                </div>
                {activeEntry.unit?.amenities.some((a) => a.status !== "operational") && (
                  <div className="break-words rounded-lg bg-destructive-muted px-2.5 py-2 text-xs text-destructive">
                    Out of order:{" "}
                    {activeEntry.unit.amenities
                      .filter((a) => a.status !== "operational")
                      .map((a) => a.name)
                      .join(", ")}
                  </div>
                )}
              </div>

              {/* Linked Local Case Checklist Tasks (non-server tasks) */}
              {activeEntry.linkedCase && localChecklistTasks.length > 0 && (
                <div className="min-w-0 space-y-2.5 rounded-xl bg-panel p-4 dark:ring-1 dark:ring-white/5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold text-title">
                      Linked Tasks ({activeEntry.linkedCase.id})
                    </span>
                    <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                      {localChecklistTasks.filter((t) => t.done).length}/
                      {localChecklistTasks.length}
                    </span>
                  </div>
                  <div className="space-y-2">
                    {localChecklistTasks.map((task) => (
                      <label
                        key={task.id}
                        className="flex cursor-pointer items-start gap-2.5 rounded-lg bg-background p-2.5 text-xs"
                      >
                        <Checkbox
                          checked={task.done}
                          onCheckedChange={() => toggleCaseTask(activeEntry.linkedCase!.id, task.id)}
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
                          <div className="mt-1 flex items-center justify-between gap-2 text-[10px] text-faint">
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
                </div>
              )}
            </>
          ) : null}
        </aside>
      </div>
    </div>
  )
}
