import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  BadgeCheckIcon,
  CheckIcon,
  ChevronRightIcon,
  CircleCheckIcon,
  MailIcon,
  PhoneIcon,
  SendIcon,
  SparklesIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { cn } from "@workspace/ui/lib/utils"

import { AdminHeader } from "@/components/admin/admin-header"
import {
  buildAdminDecisions,
  formatTimeShort,
  type AdminDecision,
} from "@/components/admin/admin-helpers"
import { ServerWorkInbox } from "@/components/admin/server-work-inbox"
import { useArbioStore } from "@/data/store"
import type { DevActorClaims, OwnerApproval, OwnerMessage } from "@/data/types"
import { fetchServerTickets } from "@/lib/peak-season-api"
import type { ServerTicketRecord } from "@/lib/peak-season-types"
import { Link } from "@/lib/router"

type ApprovalFilter = "pending" | "quotes" | "decisions" | "completed"

interface RecordedDecision {
  status: "approved" | "deferred"
  outcome: string
  at: string
}

const PANEL_CARD_CLASS = "rounded-xl bg-panel"

const DECISION_CATEGORY_META: Record<
  AdminDecision["category"],
  { label: string; variant: "secondary" | "outline" | "warning" }
> = {
  relocation: { label: "Relocation", variant: "secondary" },
  compensation: { label: "Compensation", variant: "outline" },
  override: { label: "Override", variant: "warning" },
  dispatch: { label: "Dispatch", variant: "secondary" },
}

const QUOTE_STATUS_META: Record<
  OwnerApproval["status"],
  { label: string; variant: "warning" | "success" | "destructive" }
> = {
  pending: { label: "Pending", variant: "warning" },
  approved: { label: "Approved", variant: "success" },
  call_requested: { label: "PM call requested", variant: "warning" },
  declined: { label: "Declined", variant: "destructive" },
}

const isAwaitingDecision = (status: OwnerApproval["status"]) =>
  status === "pending" || status === "call_requested"

function formatEur(amount: number): string {
  return `€${amount.toLocaleString("de-DE")}`
}

function formatMultiplier(amount: number, limit: number): string | null {
  if (limit <= 0 || amount <= limit) return null
  const ratio = amount / limit
  if (ratio < 1.5) return null
  const rounded = ratio >= 10 ? Math.round(ratio).toString() : ratio.toFixed(1).replace(/\.0$/, "")
  return `${rounded}×`
}

export function AdminApprovalsPage() {
  const {
    backendConnected,
    personas,
    cases,
    units,
    ownerApprovals,
    ownerMessages,
    respondOwnerApproval,
    sendOwnerMessage,
    recordCaseDecision,
    completeHandoverTicket,
    decideServerTicket,
  } = useArbioStore()

  const [filter, setFilter] = React.useState<ApprovalFilter>("pending")
  const [localDecisions, setLocalDecisions] = React.useState<Record<string, RecordedDecision>>({})
  const [openComposerId, setOpenComposerId] = React.useState<string | null>(null)
  const [messageDrafts, setMessageDrafts] = React.useState<Record<string, string>>({})
  const [pendingStepUp, setPendingStepUp] = React.useState<{
    approvalId: string
    decision: "approved" | "declined"
    note: string
  } | null>(null)
  const [submittingApprovalId, setSubmittingApprovalId] = React.useState<string | null>(null)
  const [approvalErrorById, setApprovalErrorById] = React.useState<Record<string, string>>({})

  // Authoritative server work inbox state (async-only updates inside effect)
  const [serverTickets, setServerTickets] = React.useState<ServerTicketRecord[]>([])
  const [serverTicketsError, setServerTicketsError] = React.useState<string | null>(null)
  const [loadedTicketsKey, setLoadedTicketsKey] = React.useState<string | null>(null)
  const [ticketsRefreshNonce, setTicketsRefreshNonce] = React.useState(0)
  const [manualRefreshingTickets, setManualRefreshingTickets] = React.useState(false)

  const adminPersonas = React.useMemo(
    () => personas.filter((p) => p.claims.role === "admin"),
    [personas]
  )
  const firstAdminActor = React.useMemo<DevActorClaims | null>(() => {
    const preferred =
      adminPersonas.find((p) => p.claims.team === "central_ops") ??
      adminPersonas.find((p) => p.claims.team === "property_management") ??
      adminPersonas[0]
    return preferred?.claims ?? null
  }, [adminPersonas])

  const ticketsRequestKey = `${firstAdminActor?.sub ?? ""}:${cases.length}:${ownerApprovals.length}:${ticketsRefreshNonce}`

  React.useEffect(() => {
    if (!backendConnected || !firstAdminActor) return
    const actor = firstAdminActor
    const controller = new AbortController()
    let cancelled = false

    async function loadServerTickets() {
      try {
        const items = await fetchServerTickets(actor, {
          status: "open_any",
          limit: 100,
          signal: controller.signal,
        })
        if (cancelled || controller.signal.aborted) return
        setServerTickets(items)
        setServerTicketsError(null)
      } catch (err) {
        if (cancelled || controller.signal.aborted) return
        setServerTicketsError(
          err instanceof Error && err.message.trim()
            ? err.message.trim()
            : "Failed to load open server tickets."
        )
      } finally {
        if (!cancelled && !controller.signal.aborted) {
          setLoadedTicketsKey(ticketsRequestKey)
        }
      }
    }

    void loadServerTickets()

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [backendConnected, firstAdminActor, ticketsRequestKey])

  const serverTicketsLoading = Boolean(
    backendConnected &&
      firstAdminActor &&
      (loadedTicketsKey !== ticketsRequestKey || manualRefreshingTickets)
  )

  const handleRefreshServerTickets = React.useCallback(async () => {
    if (!backendConnected || !firstAdminActor) return
    setManualRefreshingTickets(true)
    try {
      const items = await fetchServerTickets(firstAdminActor, {
        status: "open_any",
        limit: 100,
      })
      setServerTickets(items)
      setServerTicketsError(null)
    } catch (err) {
      setServerTicketsError(
        err instanceof Error && err.message.trim()
          ? err.message.trim()
          : "Failed to refresh open server tickets."
      )
    } finally {
      setManualRefreshingTickets(false)
      setTicketsRefreshNonce((n) => n + 1)
    }
  }, [backendConnected, firstAdminActor])

  const handleCompleteHandover = React.useCallback(
    async (
      ticketId: number,
      note: string,
      actor: DevActorClaims,
      expectedOwnerRef?: string | null
    ) => {
      const result = await completeHandoverTicket(ticketId, note, actor, {
        expectedOwnerRef,
      })
      if (result.ok) {
        await handleRefreshServerTickets()
      }
      return result
    },
    [completeHandoverTicket, handleRefreshServerTickets]
  )

  const handleDecideServerTicket = React.useCallback(
    async (
      ticketId: number,
      payload: { option_id?: string; answer?: string; note?: string },
      actor: DevActorClaims
    ) => {
      const result = await decideServerTicket(ticketId, payload, actor)
      if (result.ok) {
        await handleRefreshServerTickets()
      }
      return result
    },
    [decideServerTicket, handleRefreshServerTickets]
  )

  const openServerTickets = React.useMemo(
    () => (backendConnected ? serverTickets : []),
    [backendConnected, serverTickets]
  )

  const teamDecisions = React.useMemo(
    () =>
      openServerTickets.filter(
        (t) =>
          t.type === "decision" &&
          t.kind !== "guest_consent" &&
          t.kind !== "owner_consent" &&
          t.status === "open"
      ),
    [openServerTickets]
  )

  const standaloneHandovers = React.useMemo(
    () =>
      openServerTickets.filter(
        (t) =>
          t.type === "handover" &&
          t.case_id == null &&
          !["proven", "closed", "cancelled"].includes(t.status)
      ),
    [openServerTickets]
  )

  const decisions = React.useMemo(
    () => (backendConnected ? [] : buildAdminDecisions(cases, units)),
    [backendConnected, cases, units]
  )

  const getDecisionRecord = React.useCallback(
    (dec: AdminDecision): RecordedDecision | undefined => {
      const local = localDecisions[dec.id]
      if (local) return local

      const linkedCase = cases.find((c) => c.id === dec.caseId)
      if (!linkedCase) return undefined

      const approvedEvent = linkedCase.timeline.find(
        (evt) => evt.text === `Decision recorded: ${dec.approveOutcome}`
      )
      if (approvedEvent) {
        return { status: "approved", outcome: dec.approveOutcome, at: approvedEvent.at }
      }

      const deferredEvent = linkedCase.timeline.find(
        (evt) => evt.text === `Decision recorded: ${dec.deferOutcome}`
      )
      if (deferredEvent) {
        return { status: "deferred", outcome: dec.deferOutcome, at: deferredEvent.at }
      }

      return undefined
    },
    [cases, localDecisions]
  )

  const pendingQuotes = React.useMemo(
    () => ownerApprovals.filter((a) => isAwaitingDecision(a.status)),
    [ownerApprovals]
  )
  const completedQuotes = React.useMemo(
    () => ownerApprovals.filter((a) => !isAwaitingDecision(a.status)),
    [ownerApprovals]
  )

  const pendingDecisions = React.useMemo(
    () => decisions.filter((d) => !getDecisionRecord(d)),
    [decisions, getDecisionRecord]
  )
  const completedDecisions = React.useMemo(
    () => decisions.filter((d) => Boolean(getDecisionRecord(d))),
    [decisions, getDecisionRecord]
  )

  const serverWorkPendingCount = backendConnected
    ? teamDecisions.length + standaloneHandovers.length
    : 0
  const pendingOpsCount = backendConnected ? serverWorkPendingCount : pendingDecisions.length

  const pendingTotalCount = pendingQuotes.length + pendingOpsCount
  const completedTotalCount = completedQuotes.length + completedDecisions.length
  const pendingQuoteTotalEur = pendingQuotes.reduce((sum, q) => sum + q.amountEur, 0)

  const visibleQuotes = React.useMemo(() => {
    if (filter === "pending") return pendingQuotes
    if (filter === "quotes") return [...pendingQuotes, ...completedQuotes]
    if (filter === "completed") return completedQuotes
    return []
  }, [filter, pendingQuotes, completedQuotes])

  const visibleDecisions = React.useMemo(() => {
    if (filter === "pending") return pendingDecisions
    if (filter === "decisions") return [...pendingDecisions, ...completedDecisions]
    if (filter === "completed") return completedDecisions
    return []
  }, [filter, pendingDecisions, completedDecisions])

  const topPendingQuoteId = React.useMemo(
    () => visibleQuotes.find((q) => isAwaitingDecision(q.status))?.id ?? null,
    [visibleQuotes]
  )

  const topPendingDecisionId = React.useMemo(() => {
    if (topPendingQuoteId) return null
    const firstPending = visibleDecisions.find((d) => !getDecisionRecord(d))
    return firstPending?.id ?? null
  }, [topPendingQuoteId, visibleDecisions, getDecisionRecord])

  const handleDecision = (dec: AdminDecision, action: "approved" | "deferred") => {
    const outcome = action === "approved" ? dec.approveOutcome : dec.deferOutcome
    recordCaseDecision(dec.caseId, outcome)
    setLocalDecisions((prev) => ({
      ...prev,
      [dec.id]: { status: action, outcome, at: "Just now" },
    }))
  }

  const handleSendOwnerNote = (app: OwnerApproval, e: React.FormEvent) => {
    e.preventDefault()
    const draft = (messageDrafts[app.id] ?? "").trim()
    if (!draft) return
    sendOwnerMessage(app.ownerName, draft, "pm")
    setMessageDrafts((prev) => ({ ...prev, [app.id]: "" }))
  }

  const handleQuoteAction = async (
    app: OwnerApproval,
    decision: "approved" | "call_requested" | "declined"
  ) => {
    if (submittingApprovalId === app.id) return
    setApprovalErrorById((prev) => {
      if (!(app.id in prev)) return prev
      const next = { ...prev }
      delete next[app.id]
      return next
    })
    if (app.amountEur > 0 && decision !== "call_requested") {
      setPendingStepUp({
        approvalId: app.id,
        decision,
        note: "",
      })
      return
    }
    const defaultNote =
      decision === "approved"
        ? "Approved by Operations Admin & logged to case"
        : decision === "declined"
          ? "Declined — requested revised quote or alternative"
          : `PM call requested with ${app.ownerContact} before authorising spend`
    setSubmittingApprovalId(app.id)
    try {
      await respondOwnerApproval(app.id, decision, defaultNote, {
        onError: (msg) => setApprovalErrorById((prev) => ({ ...prev, [app.id]: msg })),
      })
    } finally {
      setSubmittingApprovalId((prev) => (prev === app.id ? null : prev))
    }
  }

  const handleConfirmStepUp = async (app: OwnerApproval) => {
    if (!pendingStepUp || pendingStepUp.approvalId !== app.id) return
    if (submittingApprovalId === app.id) return
    setApprovalErrorById((prev) => {
      if (!(app.id in prev)) return prev
      const next = { ...prev }
      delete next[app.id]
      return next
    })
    const decision = pendingStepUp.decision
    const note =
      pendingStepUp.note.trim() ||
      (decision === "approved"
        ? "Approved by Operations Admin & logged to case"
        : "Declined — requested revised quote or alternative")
    setSubmittingApprovalId(app.id)
    try {
      const ok = await respondOwnerApproval(app.id, decision, note, {
        stepUpConfirmed: true,
        onError: (msg) => setApprovalErrorById((prev) => ({ ...prev, [app.id]: msg })),
      })
      if (ok) {
        setPendingStepUp(null)
      }
    } finally {
      setSubmittingApprovalId((prev) => (prev === app.id ? null : prev))
    }
  }

  const filterTabs: { id: ApprovalFilter; label: string; count: number }[] = [
    { id: "pending", label: "All pending", count: pendingTotalCount },
    { id: "quotes", label: "Owner quotes", count: ownerApprovals.length },
    {
      id: "decisions",
      label: "Ops decisions",
      count: backendConnected ? serverWorkPendingCount : decisions.length,
    },
    { id: "completed", label: "Completed", count: completedTotalCount },
  ]

  const showServerWorkInbox =
    backendConnected &&
    (filter === "decisions" ||
      (filter === "pending" &&
        (teamDecisions.length > 0 ||
          standaloneHandovers.length > 0 ||
          serverTicketsLoading ||
          Boolean(serverTicketsError))))

  const isEmpty =
    visibleQuotes.length === 0 && visibleDecisions.length === 0 && !showServerWorkInbox

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background">
      <AdminHeader activeTab="approvals" title="Approvals" />

      <div className="min-h-0 flex-1 overflow-y-auto bg-background py-8 sm:py-10">
        <div className="mx-auto max-w-5xl space-y-7 px-4 sm:px-6 lg:px-8">
          {/* Page Header */}
          <header className="space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight text-balance text-title sm:text-3xl">
              Approvals &amp; Decisions
            </h1>
            <p className="max-w-[62ch] text-base text-pretty text-muted-foreground sm:text-sm">
              Single triage queue for over-threshold owner spend quotes and operational sign-offs.
              Every decision syncs directly to the linked task and owner or team timeline.
            </p>
          </header>

          {/* Container-Query KPI Strip */}
          <div className="@container">
            <dl
              className={cn(
                PANEL_CARD_CLASS,
                "grid grid-cols-1 divide-y divide-border @md:grid-cols-3 @md:divide-x @md:divide-y-0"
              )}
            >
              <div className="min-w-0 px-5 py-4.5">
                <dt className="truncate font-mono text-[11px] uppercase tracking-wide text-faint">
                  Pending sign-offs
                </dt>
                <dd className="mt-2 flex items-baseline gap-2.5">
                  <span className="font-mono text-3xl font-semibold tracking-tight text-title tabular-nums">
                    {pendingTotalCount}
                  </span>
                  <span className="truncate text-xs text-muted-foreground tabular-nums">
                    {pendingQuotes.length} quotes · {pendingOpsCount} ops
                  </span>
                </dd>
              </div>

              <div className="min-w-0 px-5 py-4.5">
                <dt className="truncate font-mono text-[11px] uppercase tracking-wide text-faint">
                  Total quote value
                </dt>
                <dd className="mt-2 flex items-baseline gap-2.5">
                  <span className="font-mono text-3xl font-semibold tracking-tight text-title tabular-nums">
                    {formatEur(pendingQuoteTotalEur)}
                  </span>
                  <span className="truncate text-xs text-muted-foreground tabular-nums">
                    {pendingQuotes.length}{" "}
                    {pendingQuotes.length === 1 ? "quote waiting" : "quotes waiting"}
                  </span>
                </dd>
              </div>

              <div className="min-w-0 px-5 py-4.5">
                <dt className="truncate font-mono text-[11px] uppercase tracking-wide text-faint">
                  Decided this shift
                </dt>
                <dd className="mt-2 flex items-baseline gap-2.5">
                  <span className="font-mono text-3xl font-semibold tracking-tight text-title tabular-nums">
                    {completedTotalCount}
                  </span>
                  <span className="truncate text-xs text-muted-foreground">
                    synced to timelines
                  </span>
                </dd>
              </div>
            </dl>
          </div>

          {/* Segmented Filter Bar */}
          <div>
            <div
              className="grid w-full grid-cols-2 gap-1 rounded-lg bg-panel p-1 sm:inline-flex sm:w-auto sm:flex-nowrap sm:items-center"
              role="tablist"
              aria-label="Filter approvals and decisions"
            >
              {filterTabs.map((tab) => {
                const isActive = filter === tab.id
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    onClick={() => setFilter(tab.id)}
                    className={cn(
                      "inline-flex min-w-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1.5 text-xs font-medium outline-none transition-[color,background-color,transform] duration-150 ease-out focus-visible:ring-2 focus-visible:ring-ring/25 motion-safe:active:scale-[0.97] sm:shrink-0 sm:px-3.5 sm:text-sm",
                      isActive
                        ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                        : "text-muted-foreground hover:bg-chip hover:text-title"
                    )}
                  >
                    <span className="truncate">{tab.label}</span>
                    <span
                      className={cn(
                        "inline-flex min-w-5 shrink-0 items-center justify-center rounded-md px-1.5 py-0.5 font-mono text-[11px] tabular-nums",
                        isActive
                          ? "bg-panel text-title dark:bg-background"
                          : "bg-chip text-muted-foreground"
                      )}
                    >
                      {tab.count}
                    </span>
                  </button>
                )
              })}
            </div>
          </div>

          {/* Empty State */}
          {isEmpty ? (
            <div className={cn(PANEL_CARD_CLASS, "px-6 py-12 text-center")}>
              <div className="mx-auto flex max-w-sm flex-col items-center space-y-2.5">
                <BadgeCheckIcon className="size-6 text-success" />
                <p className="text-base font-semibold text-title">
                  {filter === "completed"
                    ? "No decisions recorded yet"
                    : "All sign-offs cleared for this shift"}
                </p>
                <p className="text-sm text-pretty text-muted-foreground">
                  {filter === "completed"
                    ? "Approved quotes, PM call requests, and operational decisions will appear here."
                    : "Every owner quote and operational decision in this queue has been handled."}
                </p>
                {filter === "pending" && completedTotalCount > 0 && (
                  <div className="pt-2">
                    <Button
                      type="button"
                      variant="tactile-soft"
                      size="sm"
                      onClick={() => setFilter("completed")}
                    >
                      View completed ({completedTotalCount})
                    </Button>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-8">
              {/* Owner Spend Quotes Section */}
              {visibleQuotes.length > 0 && (
                <section aria-labelledby="owner-quotes-heading" className="space-y-3.5">
                  <div className="flex min-h-7 flex-wrap items-baseline justify-between gap-2 px-0.5">
                    <h2 id="owner-quotes-heading" className="text-base font-semibold text-title">
                      Owner spend quotes
                    </h2>
                    <p className="font-mono text-[11px] text-muted-foreground tabular-nums">
                      {visibleQuotes.length} {visibleQuotes.length === 1 ? "quote" : "quotes"} ·
                      Owner outreach routed via PM
                    </p>
                  </div>

                  <ul role="list" className="space-y-3.5">
                    {visibleQuotes.map((app) => {
                      const thread = ownerMessages.filter((m) => m.ownerName === app.ownerName)
                      const isComposerOpen = openComposerId === app.id
                      const activeStepUp =
                        pendingStepUp?.approvalId === app.id
                          ? { decision: pendingStepUp.decision, note: pendingStepUp.note }
                          : null
                      return (
                        <OwnerQuoteRow
                          key={app.id}
                          approval={app}
                          thread={thread}
                          isPrimaryAction={app.id === topPendingQuoteId}
                          composerOpen={isComposerOpen}
                          draft={messageDrafts[app.id] ?? ""}
                          submitting={submittingApprovalId === app.id}
                          error={approvalErrorById[app.id]}
                          pendingStepUp={activeStepUp}
                          onToggleComposer={() =>
                            setOpenComposerId((prev) => (prev === app.id ? null : app.id))
                          }
                          onDraftChange={(value) =>
                            setMessageDrafts((prev) => ({ ...prev, [app.id]: value }))
                          }
                          onSendNote={(e) => handleSendOwnerNote(app, e)}
                          onApprove={() => void handleQuoteAction(app, "approved")}
                          onRequestCall={() => void handleQuoteAction(app, "call_requested")}
                          onDecline={() => void handleQuoteAction(app, "declined")}
                          onStepUpNoteChange={(value) =>
                            setPendingStepUp((prev) =>
                              prev && prev.approvalId === app.id ? { ...prev, note: value } : prev
                            )
                          }
                          onConfirmStepUp={() => void handleConfirmStepUp(app)}
                          onCancelStepUp={() => setPendingStepUp(null)}
                        />
                      )
                    })}
                  </ul>
                </section>
              )}

              {/* Authoritative Server Work Inbox (Live Mode) */}
              {showServerWorkInbox && (
                <section aria-label="Server work inbox">
                  <ServerWorkInbox
                    adminPersonas={adminPersonas}
                    standaloneHandovers={standaloneHandovers}
                    teamDecisions={teamDecisions}
                    openServerTickets={openServerTickets}
                    loading={serverTicketsLoading}
                    loadError={serverTicketsError}
                    onRefresh={handleRefreshServerTickets}
                    onCompleteHandover={handleCompleteHandover}
                    onDecideTicket={handleDecideServerTicket}
                  />
                </section>
              )}

              {/* Operational Decisions Section (Offline Demo Mode) */}
              {visibleDecisions.length > 0 && (
                <section aria-labelledby="ops-decisions-heading" className="space-y-3.5">
                  <div className="flex min-h-7 flex-wrap items-baseline justify-between gap-2 px-0.5">
                    <h2 id="ops-decisions-heading" className="text-base font-semibold text-title">
                      Operational decisions
                    </h2>
                    <p className="font-mono text-[11px] text-muted-foreground tabular-nums">
                      {visibleDecisions.length}{" "}
                      {visibleDecisions.length === 1 ? "decision" : "decisions"} · Relocations,
                      compensation &amp; overrides
                    </p>
                  </div>

                  <ul role="list" className="space-y-3.5">
                    {visibleDecisions.map((dec) => (
                      <OperationalDecisionRow
                        key={dec.id}
                        decision={dec}
                        record={getDecisionRecord(dec)}
                        isPrimaryAction={dec.id === topPendingDecisionId}
                        onApprove={() => handleDecision(dec, "approved")}
                        onDefer={() => handleDecision(dec, "deferred")}
                      />
                    ))}
                  </ul>
                </section>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

interface OwnerQuoteRowProps {
  approval: OwnerApproval
  thread: OwnerMessage[]
  isPrimaryAction: boolean
  composerOpen: boolean
  draft: string
  submitting: boolean
  error?: string
  pendingStepUp: { decision: "approved" | "declined"; note: string } | null
  onToggleComposer: () => void
  onDraftChange: (value: string) => void
  onSendNote: (e: React.FormEvent) => void
  onApprove: () => void
  onRequestCall: () => void
  onDecline: () => void
  onStepUpNoteChange: (value: string) => void
  onConfirmStepUp: () => void
  onCancelStepUp: () => void
}

function OwnerQuoteRow({
  approval,
  thread,
  isPrimaryAction,
  composerOpen,
  draft,
  submitting,
  error,
  pendingStepUp,
  onToggleComposer,
  onDraftChange,
  onSendNote,
  onApprove,
  onRequestCall,
  onDecline,
  onStepUpNoteChange,
  onConfirmStepUp,
  onCancelStepUp,
}: OwnerQuoteRowProps) {
  const statusMeta = QUOTE_STATUS_META[approval.status]
  const overThreshold = approval.amountEur > approval.budgetLimitEur
  const isOverDoubleLimit =
    approval.budgetLimitEur > 0 && approval.amountEur > approval.budgetLimitEur * 2
  const multiplierLabel = formatMultiplier(approval.amountEur, approval.budgetLimitEur)
  const recentMessages = thread.slice(-2)

  return (
    <li className={cn(PANEL_CARD_CLASS, "space-y-4 p-5")}>
      {/* Top 2-zone scan header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-medium text-faint">Ticket #{approval.id}</span>
            <span className="font-mono text-xs text-muted-foreground">Case #{approval.caseId}</span>
            {approval.jobTicketId != null && (
              <Badge variant="outline" className="rounded-md font-mono text-[10px]">
                Repair #{approval.jobTicketId}
              </Badge>
            )}
            <Badge variant={statusMeta.variant} className="rounded-md">
              {statusMeta.label}
            </Badge>
            <Badge variant="secondary" className="rounded-md">
              {approval.unitName}
            </Badge>
            <span className="font-mono text-[11px] text-faint tabular-nums">
              {formatTimeShort(approval.createdAt)}
            </span>
          </div>
          <h3 className="text-base font-semibold tracking-tight text-title">{approval.title}</h3>
        </div>

        {/* Price callout box */}
        <div className="shrink-0 rounded-lg bg-background px-3.5 py-2 text-right ring-1 ring-border/60">
          <div className="font-mono text-2xl font-semibold tracking-tight text-title tabular-nums">
            {formatEur(approval.amountEur)}
          </div>
          <p
            className={cn(
              "mt-0.5 text-xs tabular-nums",
              overThreshold
                ? isOverDoubleLimit
                  ? "font-medium text-destructive"
                  : "font-medium text-warning"
                : "text-faint"
            )}
          >
            {overThreshold ? (
              <>
                Over {formatEur(approval.budgetLimitEur)} limit
                {multiplierLabel ? (
                  <span className="ml-1 font-mono text-[11px]">{multiplierLabel}</span>
                ) : null}
              </>
            ) : (
              <>Within {formatEur(approval.budgetLimitEur)} limit</>
            )}
          </p>
        </div>
      </div>

      {/* Full untruncated technician quote scope */}
      <div className="space-y-1">
        <span className="block font-mono text-[10px] uppercase tracking-wide text-faint">
          Scope
        </span>
        <p className="text-sm leading-relaxed text-pretty text-muted-foreground">
          {approval.summary}
        </p>
      </div>

      {/* Structured 3-Cell Key Facts Strip */}
      <dl className="grid grid-cols-1 gap-3 rounded-lg bg-background p-3 ring-1 ring-border/60 sm:grid-cols-3">
        <div className="min-w-0">
          <dt className="truncate font-mono text-[10px] uppercase tracking-wide text-faint">
            Vendor
          </dt>
          <dd className="mt-1 space-y-1">
            <span className="block text-xs font-medium text-title">
              {approval.vendor.trim() || "Assigned vendor"}
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              {approval.quoteRef && (
                <span className="inline-block max-w-full rounded-md bg-panel px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">
                  {approval.quoteRef}
                </span>
              )}
              {approval.jobTicketId != null && (
                <span className="inline-block rounded-md bg-panel px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">
                  Repair #{approval.jobTicketId}
                </span>
              )}
            </div>
          </dd>
        </div>

        <div className="min-w-0">
          <dt className="truncate font-mono text-[10px] uppercase tracking-wide text-faint">
            Owner
          </dt>
          <dd className="mt-1 space-y-0.5">
            <span className="block truncate text-xs font-medium text-title">
              {approval.ownerContact}
            </span>
            <span className="block truncate text-[11px] text-muted-foreground">
              {approval.ownerName}
            </span>
          </dd>
        </div>

        <div className="min-w-0">
          <dt className="truncate font-mono text-[10px] uppercase tracking-wide text-faint">
            Property Manager
          </dt>
          <dd className="mt-1 space-y-0.5">
            <span className="block truncate text-xs font-medium text-title">
              {approval.propertyManager}
            </span>
            <span className="block truncate text-[11px] text-muted-foreground">
              Routed exclusively via PM
            </span>
          </dd>
        </div>
      </dl>

      {/* Action bar (when awaiting decision) OR Confirmation strip (when decided) */}
      {isAwaitingDecision(approval.status) ? (
        <div className="space-y-3 border-t border-border pt-3.5">
          {approval.status === "call_requested" && (
            <div className="flex items-center gap-2 text-xs font-medium text-warning">
              <PhoneIcon className="size-3.5 shrink-0" />
              <span>PM call requested — decision still open for approval or decline.</span>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant={isPrimaryAction ? "tactile" : "tactile-soft"}
                size="sm"
                disabled={submitting}
                onClick={onApprove}
              >
                <CheckIcon className="size-3.5 shrink-0" />
                Approve {formatEur(approval.amountEur)}
              </Button>
              {approval.status === "pending" && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={submitting}
                  onClick={onRequestCall}
                >
                  <PhoneIcon className="size-3.5 shrink-0" />
                  {submitting && !pendingStepUp ? "Submitting…" : "Request PM Call"}
                </Button>
              )}
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={submitting}
                onClick={onDecline}
                className="hover:bg-chip"
              >
                Decline
              </Button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-expanded={composerOpen}
                onClick={onToggleComposer}
                className="text-muted-foreground hover:bg-chip hover:text-title"
              >
                <MailIcon className="size-3.5 shrink-0" />
                <span>Message Owner / PM</span>
                <ChevronRightIcon
                  className={cn(
                    "size-3.5 shrink-0 transition-transform duration-150 ease-out",
                    composerOpen && "rotate-90"
                  )}
                />
              </Button>

              <Link
                href={`/admin/tasks#${approval.caseId}`}
                className="inline-flex h-7 items-center gap-1 rounded-lg px-2.5 text-xs font-medium text-muted-foreground transition-[color,background-color,transform] duration-150 ease-out hover:bg-chip hover:text-title focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-safe:active:scale-[0.97]"
              >
                <span>Open Case #{approval.caseId}</span>
                <ArrowRightIcon className="size-3.5 shrink-0" />
              </Link>
            </div>
          </div>

          {pendingStepUp && (
            <div className="space-y-2.5 rounded-lg bg-background p-3.5 ring-1 ring-border/70">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold text-title">
                  Confirm {formatEur(approval.amountEur)}{" "}
                  {pendingStepUp.decision === "approved" ? "approval" : "decline"} (step-up 2FA)
                </p>
                <span className="font-mono text-[10px] text-faint">
                  Ticket #{approval.id} · Case #{approval.caseId}
                </span>
              </div>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <Input
                  value={pendingStepUp.note}
                  disabled={submitting}
                  onChange={(e) => onStepUpNoteChange(e.target.value)}
                  placeholder="Optional decision note…"
                  aria-label={`Optional note for Ticket #${approval.id}`}
                  className="h-8 bg-background text-xs"
                />
                <div className="flex shrink-0 items-center gap-2">
                  <Button
                    type="button"
                    variant={pendingStepUp.decision === "approved" ? "tactile" : "destructive"}
                    size="sm"
                    disabled={submitting}
                    onClick={onConfirmStepUp}
                  >
                    {submitting ? "Confirming…" : "Confirm"}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={submitting}
                    onClick={onCancelStepUp}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            </div>
          )}
          {error && (
            <p
              role="alert"
              className="rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive"
            >
              {error}
            </p>
          )}
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-background px-3.5 py-2.5 text-xs ring-1 ring-border/60">
          <div className="flex min-w-0 flex-1 items-start gap-2">
            <div className="flex h-lh shrink-0 items-center">
              {approval.status === "approved" ? (
                <CircleCheckIcon className="size-4 shrink-0 text-success" />
              ) : (
                <XIcon className="size-3.5 shrink-0 text-destructive" />
              )}
            </div>
            <p className="text-pretty text-foreground/90">
              <span className="font-semibold text-title">{statusMeta.label}</span>
              {approval.decisionNote ? ` — ${approval.decisionNote}. ` : " — "}
              <span className="text-muted-foreground">
                Synced to {approval.propertyManager} and Case #{approval.caseId}.
              </span>
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <Button
              type="button"
              variant="ghost"
              size="xs"
              aria-expanded={composerOpen}
              onClick={onToggleComposer}
              className="text-muted-foreground hover:text-title"
            >
              <MailIcon className="size-3 shrink-0" />
              <span>Message Owner / PM</span>
            </Button>
            <Link
              href={`/admin/tasks#${approval.caseId}`}
              className="inline-flex h-6 items-center gap-1 rounded-md px-2 text-xs font-medium text-muted-foreground transition-[color,background-color,transform] duration-150 ease-out hover:bg-panel hover:text-title focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-safe:active:scale-[0.97]"
            >
              <span>Open Case #{approval.caseId}</span>
              <ArrowRightIcon className="size-3 shrink-0" />
            </Link>
          </div>
        </div>
      )}

      {/* Collapsible inline Owner / PM messaging drawer */}
      {composerOpen && (
        <div className="space-y-3 rounded-lg bg-background p-3.5 ring-1 ring-border/60">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <p className="font-medium text-title">
              PM thread with {approval.ownerContact} ({approval.ownerName})
            </p>
            <span className="text-faint">Sent via {approval.propertyManager}</span>
          </div>

          {recentMessages.length > 0 && (
            <ul role="list" className="space-y-2">
              {recentMessages.map((msg) => (
                <li key={msg.id} className="rounded-lg bg-panel px-3 py-2 text-xs">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-medium text-title">{msg.senderName}</span>
                    <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                      {formatTimeShort(msg.sentAt)}
                    </span>
                  </div>
                  <p className="mt-1 text-pretty text-muted-foreground">{msg.body}</p>
                </li>
              ))}
            </ul>
          )}

          <form onSubmit={onSendNote} className="flex items-center gap-2">
            <Input
              value={draft}
              onChange={(e) => onDraftChange(e.target.value)}
              placeholder={`Send update to ${approval.ownerContact} via ${approval.propertyManager}…`}
              enterKeyHint="send"
              className="bg-background text-base sm:text-sm"
              aria-label={`Message ${approval.ownerContact} via ${approval.propertyManager}`}
            />
            <Button type="submit" variant="tactile" size="default" disabled={!draft.trim()}>
              <SendIcon className="size-3.5 shrink-0" />
              <span>Send</span>
            </Button>
          </form>
        </div>
      )}
    </li>
  )
}

interface OperationalDecisionRowProps {
  decision: AdminDecision
  record?: RecordedDecision
  isPrimaryAction: boolean
  onApprove: () => void
  onDefer: () => void
}

function OperationalDecisionRow({
  decision,
  record,
  isPrimaryAction,
  onApprove,
  onDefer,
}: OperationalDecisionRowProps) {
  const categoryMeta = DECISION_CATEGORY_META[decision.category]

  return (
    <li className={cn(PANEL_CARD_CLASS, "space-y-3.5 p-5")}>
      {/* Top metadata row with prominent impact chip */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs font-medium text-faint">{decision.id}</span>
          <Badge variant={categoryMeta.variant} className="rounded-md">
            {categoryMeta.label}
          </Badge>
          {decision.urgent && !record && (
            <Badge variant="destructive" className="rounded-md">
              Urgent
            </Badge>
          )}
          <span className="text-xs font-medium text-muted-foreground">
            {decision.unitName} · {decision.city}
          </span>
        </div>

        <span className="inline-flex shrink-0 items-center rounded-md bg-background px-2.5 py-1 font-mono text-xs font-medium text-title ring-1 ring-border/60 tabular-nums">
          {decision.impactLabel}
        </span>
      </div>

      {/* Title & Summary */}
      <div className="space-y-1">
        <h3 className="text-base font-semibold tracking-tight text-title">{decision.title}</h3>
        <p className="line-clamp-2 text-sm leading-relaxed text-pretty text-muted-foreground">
          {decision.summary}
        </p>
      </div>

      {/* Solid AI Recommendation callout */}
      <div className="flex items-start gap-2.5 rounded-lg bg-brand-muted px-3.5 py-2.5">
        <div className="flex h-lh shrink-0 items-center text-xs">
          <SparklesIcon className="size-3.5 shrink-0 text-title" />
        </div>
        <div className="min-w-0 space-y-0.5">
          <span className="block font-mono text-[10px] font-medium uppercase tracking-wide text-faint">
            AI recommendation
          </span>
          <p className="text-xs leading-relaxed text-pretty text-title">
            {decision.recommendation}
          </p>
        </div>
      </div>

      {/* Action bar OR Confirmation strip */}
      {!record ? (
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-border pt-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant={isPrimaryAction ? "tactile" : "tactile-soft"}
              size="sm"
              onClick={onApprove}
            >
              <CheckIcon className="size-3.5 shrink-0" />
              {decision.approveLabel}
            </Button>
            <Button type="button" variant="outline" size="sm" onClick={onDefer}>
              {decision.deferLabel}
            </Button>
          </div>

          <div className="flex items-center gap-3">
            <span className="hidden text-xs text-faint sm:inline">{decision.team}</span>
            <Link
              href={`/admin/tasks#${decision.caseId}`}
              className="inline-flex h-7 items-center gap-1 rounded-lg px-2.5 text-xs font-medium text-muted-foreground transition-[color,background-color,transform] duration-150 ease-out hover:bg-chip hover:text-title focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-safe:active:scale-[0.97]"
            >
              <span>Open {decision.caseId}</span>
              <ArrowRightIcon className="size-3.5 shrink-0" />
            </Link>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-background px-3.5 py-2.5 text-xs ring-1 ring-border/60">
          <div className="flex min-w-0 flex-1 items-start gap-2">
            <div className="flex h-lh shrink-0 items-center">
              {record.status === "approved" ? (
                <CircleCheckIcon className="size-4 shrink-0 text-success" />
              ) : (
                <BadgeCheckIcon className="size-4 shrink-0 text-warning" />
              )}
            </div>
            <p className="text-pretty text-foreground/90">
              <span className="font-semibold text-title">
                {record.status === "approved" ? "Approved" : "Deferred"}
              </span>{" "}
              — {record.outcome}.{" "}
              <span className="font-mono text-[11px] text-faint tabular-nums">{record.at}</span>
            </p>
          </div>

          <Link
            href={`/admin/tasks#${decision.caseId}`}
            className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium text-muted-foreground transition-[color,background-color,transform] duration-150 ease-out hover:bg-panel hover:text-title focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-safe:active:scale-[0.97]"
          >
            <span>Open {decision.caseId}</span>
            <ArrowRightIcon className="size-3 shrink-0" />
          </Link>
        </div>
      )}
    </li>
  )
}
