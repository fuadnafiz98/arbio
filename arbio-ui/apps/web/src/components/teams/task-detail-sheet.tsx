import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  ArrowRightIcon,
  BadgeCheckIcon,
  BoltIcon,
  BotIcon,
  CheckIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  HistoryIcon,
  LayersIcon,
  PlusIcon,
  SendIcon,
  SparklesIcon,
  TriangleAlertIcon,
  UserIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
} from "@workspace/ui/components/sheet"
import { cn } from "@workspace/ui/lib/utils"

import { useArbioStore } from "@/data/store"
import type { CasePriority, CaseRecord, CaseStatus, TeamName } from "@/data/types"
import { navigate } from "@/lib/router"
import {
  formatEur,
  formatUnitAddress,
  generateTaskAiReply,
  type TaskAiAction,
  type TaskAiMessage,
} from "./team-helpers"

export type DetailTab = "task" | "agent" | "decisions"

export interface TaskDetailSheetProps {
  caseId: string | null
  open: boolean
  onOpenChange: (open: boolean) => void
  initialTab?: DetailTab
}

const PRIORITY_OPTIONS: readonly { value: CasePriority; label: string }[] = [
  { value: "urgent", label: "Urgent" },
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
]

const STATUS_OPTIONS: readonly { value: CaseStatus; label: string }[] = [
  { value: "open", label: "Triage / Open" },
  { value: "waiting_team", label: "Waiting on Team" },
  { value: "waiting_guest", label: "Waiting on Guest" },
  { value: "waiting_owner", label: "Needs Approval" },
  { value: "resolved", label: "Done" },
]

const TEAM_OPTIONS: readonly TeamName[] = [
  "Maintenance",
  "Property Management",
  "Cleaning Partner",
  "Guest Communication",
  "Guest Experience",
  "Central Ops",
  "FinOps",
]

const AI_PROMPT_CHIPS = [
  "Draft guest update",
  "Playbook rules",
  "Check backup units",
  "Budget & approvals",
] as const

const QUICK_DECISIONS: readonly {
  id: string
  label: string
  detail: string
  resolvesCase?: boolean
}[] = [
  {
    id: "qd-surcharge",
    label: "Approve weekend technician surcharge (€180)",
    detail: "Authorize immediate emergency call-out fee within PM weekend threshold.",
  },
  {
    id: "qd-relocation",
    label: "Authorize guest relocation hold",
    detail: "Place temporary hold on a comparable apartment before messaging the guest.",
  },
  {
    id: "qd-goodwill",
    label: "Approve goodwill compensation",
    detail: "Authorize policy-aligned partial refund or voucher via FinOps.",
  },
  {
    id: "qd-close",
    label: "Confirm fix & close case",
    detail: "Log verified resolution, confirm guest notification, and move to Done.",
    resolvesCase: true,
  },
]

function buildSeedMessage(cs: CaseRecord): TaskAiMessage {
  const checksSummary =
    cs.safetyChecks.length > 0
      ? `\n\nPlaybook checks:\n${cs.safetyChecks.map((check) => `• ${check}`).join("\n")}`
      : ""
  const conflictNote = cs.contradiction ? `\n\nConflict flagged: ${cs.contradiction}` : ""

  const starterActions: TaskAiAction[] = [
    {
      id: `seed-dec-${cs.id}`,
      label: "Log recommended decision",
      kind: "record_decision",
      payload: cs.aiNextMove.slice(0, 110),
    },
  ]

  if (cs.aiDraftReply) {
    starterActions.push({
      id: `seed-draft-${cs.id}`,
      label: "Send draft to guest",
      kind: "send_guest_draft",
      payload: cs.aiDraftReply,
    })
  }

  return {
    id: `seed-${cs.id}`,
    role: "agent",
    at: "Live context",
    body: `Briefing for ${cs.id} (${cs.ownerTeam} · ${cs.slaLabel}):\n\nRecommended next move: ${cs.aiNextMove}${conflictNote}${checksSummary}`,
    actions: starterActions,
  }
}

function getTimelineKindLabel(kind: CaseRecord["timeline"][number]["kind"]): string {
  if (kind === "guest") return "Guest"
  if (kind === "owner") return "Owner"
  if (kind === "device") return "Device"
  if (kind === "system") return "System"
  return "Team"
}

export function TaskDetailSheet({
  caseId,
  open,
  onOpenChange,
  initialTab = "task",
}: TaskDetailSheetProps) {
  const {
    cases,
    units,
    reservations,
    conversations,
    smartLocks,
    jobs,
    ownerApprovals,
    people,
    knowledge,
    situations,
    updateCasePriority,
    updateCaseStatus,
    reassignCaseTeam,
    toggleCaseTask,
    addCaseTask,
    recordCaseDecision,
    sendAgentMessage,
    simulateNextEvent,
    respondOwnerApproval,
  } = useArbioStore()

  // Preserve last case during sheet close animation so content does not flash empty
  const [cachedCaseId, setCachedCaseId] = React.useState<string | null>(caseId)
  if (caseId && caseId !== cachedCaseId) {
    setCachedCaseId(caseId)
  }

  const effectiveCaseId = caseId ?? cachedCaseId
  const cs = React.useMemo(
    () => cases.find((c) => c.id === effectiveCaseId) ?? null,
    [cases, effectiveCaseId]
  )

  const [activeTab, setActiveTab] = React.useState<DetailTab>(initialTab)
  const [newTaskTitle, setNewTaskTitle] = React.useState("")
  const [newTaskTeam, setNewTaskTeam] = React.useState<TeamName>(cs?.ownerTeam ?? "Maintenance")
  const [customDecision, setCustomDecision] = React.useState("")
  const [aiInput, setAiInput] = React.useState("")
  const [chatByCase, setChatByCase] = React.useState<Record<string, TaskAiMessage[]>>({})
  const [executedActions, setExecutedActions] = React.useState<Set<string>>(() => new Set())
  const chatEndRef = React.useRef<HTMLDivElement | null>(null)

  const sessionKey = open && cs ? `${cs.id}:${initialTab}` : null
  const [prevSessionKey, setPrevSessionKey] = React.useState<string | null>(sessionKey)
  if (sessionKey && sessionKey !== prevSessionKey) {
    setPrevSessionKey(sessionKey)
    setActiveTab(initialTab)
    setNewTaskTeam(cs?.ownerTeam ?? "Maintenance")
    setNewTaskTitle("")
    setCustomDecision("")
    setAiInput("")
  }

  const linkedUnits = React.useMemo(
    () => (cs ? units.filter((u) => cs.unitResourceIds.includes(u.resourceId)) : []),
    [cs, units]
  )
  const linkedReservations = React.useMemo(
    () => (cs ? reservations.filter((r) => cs.reservationResourceIds.includes(r.resourceId)) : []),
    [cs, reservations]
  )
  const linkedLocks = React.useMemo(
    () =>
      smartLocks.filter((l) => linkedUnits.some((u) => u.lockIds.includes(l.resourceId))),
    [linkedUnits, smartLocks]
  )
  const linkedApprovals = React.useMemo(
    () => (cs ? ownerApprovals.filter((a) => a.caseId === cs.id) : []),
    [cs, ownerApprovals]
  )
  const pendingApprovals = React.useMemo(
    () => linkedApprovals.filter((a) => a.status === "pending"),
    [linkedApprovals]
  )
  const linkedConversation = React.useMemo(
    () =>
      cs
        ? conversations.find((conv) =>
            cs.reservationResourceIds.includes(conv.reservationResourceId)
          )
        : undefined,
    [cs, conversations]
  )
  const linkedSituation = React.useMemo(
    () => (cs?.situationId ? situations.find((s) => s.id === cs.situationId) : undefined),
    [cs, situations]
  )
  const remainingEvents = React.useMemo(
    () =>
      cs && linkedSituation
        ? linkedSituation.whatCanStillHappen.slice(cs.replayedCount)
        : [],
    [cs, linkedSituation]
  )

  const messages = React.useMemo(() => {
    if (!cs) return []
    const existing = chatByCase[cs.id]
    if (existing && existing.length > 0) return existing
    return [buildSeedMessage(cs)]
  }, [cs, chatByCase])

  React.useEffect(() => {
    if (activeTab === "agent") {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" })
    }
  }, [messages.length, activeTab])

  const handleAddSubtask = (event: React.FormEvent) => {
    event.preventDefault()
    if (!cs || !newTaskTitle.trim()) return
    addCaseTask(cs.id, newTaskTitle.trim(), newTaskTeam)
    setNewTaskTitle("")
  }

  const handleSendAiPrompt = (promptText: string) => {
    if (!cs) return
    const trimmed = promptText.trim()
    if (!trimmed) return

    const nowTime = new Date().toLocaleTimeString("en-GB", {
      hour: "2-digit",
      minute: "2-digit",
    })
    const reply = generateTaskAiReply(cs, trimmed, {
      units,
      reservations,
      smartLocks,
      jobs,
      ownerApprovals,
      people,
      knowledge,
      cases,
    })

    setChatByCase((prev) => {
      const base = prev[cs.id] && prev[cs.id].length > 0 ? prev[cs.id] : [buildSeedMessage(cs)]
      const seq = base.length + 1
      const userMsg: TaskAiMessage = {
        id: `user-${cs.id}-${seq}`,
        role: "user",
        body: trimmed,
        at: nowTime,
      }
      const agentMsg: TaskAiMessage = {
        id: `agent-${cs.id}-${seq + 1}`,
        role: "agent",
        body: reply.body,
        at: nowTime,
        actions: reply.actions,
      }
      return {
        ...prev,
        [cs.id]: [...base, userMsg, agentMsg],
      }
    })
    setAiInput("")
  }

  const handleExecuteAiAction = (action: TaskAiAction) => {
    if (!cs) return
    if (action.kind === "send_guest_draft") {
      const body = action.payload ?? cs.aiDraftReply
      if (linkedConversation) {
        sendAgentMessage(linkedConversation.id, body, cs.accountableLead)
      } else {
        recordCaseDecision(cs.id, `Prepared guest update: "${body.slice(0, 90)}…"`)
      }
    } else if (action.kind === "record_decision") {
      recordCaseDecision(cs.id, action.payload ?? action.label)
    } else if (action.kind === "add_task") {
      addCaseTask(cs.id, action.payload ?? action.label, action.team ?? cs.ownerTeam)
    } else if (action.kind === "escalate") {
      updateCasePriority(cs.id, "urgent")
    } else if (action.kind === "mark_resolved") {
      updateCaseStatus(cs.id, "resolved")
    } else if (action.kind === "open_approvals") {
      onOpenChange(false)
      navigate("/teams/approvals")
      return
    }

    setExecutedActions((prev) => {
      const next = new Set(prev)
      next.add(action.id)
      return next
    })
  }

  const handleQuickDecision = (item: (typeof QUICK_DECISIONS)[number]) => {
    if (!cs) return
    recordCaseDecision(cs.id, item.label)
    if (item.resolvesCase) {
      updateCaseStatus(cs.id, "resolved")
    }
  }

  const handleCustomDecisionSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    if (!cs || !customDecision.trim()) return
    recordCaseDecision(cs.id, customDecision.trim())
    setCustomDecision("")
  }

  const doneTaskCount = cs ? cs.tasks.filter((t) => t.done).length : 0
  const totalTaskCount = cs ? cs.tasks.length : 0

  const recordedDecisions = React.useMemo(() => {
    if (!cs) return []
    return [...cs.timeline]
      .reverse()
      .filter(
        (item) =>
          item.text.startsWith("Decision recorded:") ||
          item.kind === "owner" ||
          item.text.startsWith("Status changed") ||
          item.text.startsWith("Owner ")
      )
  }, [cs])

  const criticalLock = linkedLocks.find((l) => l.batteryLevel !== null && l.batteryLevel <= 15)

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        showCloseButton={false}
        className="w-full sm:max-w-xl md:max-w-2xl data-[side=right]:w-full data-[side=right]:sm:max-w-xl data-[side=right]:md:max-w-2xl p-0 flex flex-col h-dvh gap-0 overscroll-contain bg-background"
      >
        {cs ? (
          <>
            {/* Sticky Sheet Header */}
            <div className="shrink-0 border-b border-border/70 bg-background/95 backdrop-blur-sm pt-[env(safe-area-inset-top)]">
              <div className="px-4 pt-3.5 pb-3 sm:px-5">
                {/* Top Meta Bar */}
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                    <span className="rounded-md bg-panel px-2 py-0.5 font-mono text-xs font-medium text-title">
                      {cs.id}
                    </span>
                    <Badge variant="outline" className="capitalize">
                      {cs.scope}
                    </Badge>
                    <span className="truncate text-xs text-muted-foreground">{cs.slaLabel}</span>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label="Close task details"
                    onClick={() => onOpenChange(false)}
                    className="shrink-0 rounded-full"
                  >
                    <XIcon className="size-4" />
                  </Button>
                </div>

                {/* Title */}
                <div className="mt-2">
                  <SheetTitle className="text-base sm:text-lg font-semibold leading-snug text-title">
                    {cs.title}
                  </SheetTitle>
                  <SheetDescription className="sr-only">
                    Inspect and manage task details, AI Agent assistance, and decisions for {cs.id}.
                  </SheetDescription>
                </div>

                {/* Inline Selectors: Priority, Status, Team Handoff */}
                <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <div className="space-y-1">
                    <Label
                      htmlFor={`sheet-priority-${cs.id}`}
                      className="text-[11px] font-medium text-muted-foreground"
                    >
                      Priority
                    </Label>
                    <NativeSelect
                      id={`sheet-priority-${cs.id}`}
                      name="task-priority"
                      aria-label="Task priority"
                      value={cs.priority}
                      onChange={(e) =>
                        updateCasePriority(cs.id, e.target.value as CasePriority)
                      }
                      className="w-full [&_select]:max-sm:text-base [&_select]:h-9 sm:[&_select]:h-8"
                    >
                      {PRIORITY_OPTIONS.map((opt) => (
                        <NativeSelectOption key={opt.value} value={opt.value}>
                          {opt.label}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </div>

                  <div className="space-y-1">
                    <Label
                      htmlFor={`sheet-status-${cs.id}`}
                      className="text-[11px] font-medium text-muted-foreground"
                    >
                      Stage
                    </Label>
                    <NativeSelect
                      id={`sheet-status-${cs.id}`}
                      name="task-status"
                      aria-label="Task status"
                      value={cs.status}
                      onChange={(e) => updateCaseStatus(cs.id, e.target.value as CaseStatus)}
                      className="w-full [&_select]:max-sm:text-base [&_select]:h-9 sm:[&_select]:h-8"
                    >
                      {STATUS_OPTIONS.map((opt) => (
                        <NativeSelectOption key={opt.value} value={opt.value}>
                          {opt.label}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </div>

                  <div className="space-y-1">
                    <Label
                      htmlFor={`sheet-team-${cs.id}`}
                      className="text-[11px] font-medium text-muted-foreground"
                    >
                      Owner team
                    </Label>
                    <NativeSelect
                      id={`sheet-team-${cs.id}`}
                      name="task-team"
                      aria-label="Owner team"
                      value={cs.ownerTeam}
                      onChange={(e) => reassignCaseTeam(cs.id, e.target.value as TeamName)}
                      className="w-full [&_select]:max-sm:text-base [&_select]:h-9 sm:[&_select]:h-8"
                    >
                      {TEAM_OPTIONS.map((team) => (
                        <NativeSelectOption key={team} value={team}>
                          {team}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </div>
                </div>
              </div>

              {/* 3 Clean Thumb-Friendly Tabs */}
              <div
                role="tablist"
                aria-label="Task detail sections"
                className="grid grid-cols-3 gap-1 px-4 pb-2.5 sm:px-5"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "task"}
                  onClick={() => setActiveTab("task")}
                  className={cn(
                    "flex min-h-10 items-center justify-center gap-1.5 rounded-lg px-2 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                    activeTab === "task"
                      ? "bg-panel text-title ring-1 ring-border/70"
                      : "text-muted-foreground hover:bg-panel/50 hover:text-title"
                  )}
                >
                  <LayersIcon className="size-3.5 shrink-0" />
                  <span>Task</span>
                  <span className="rounded-full bg-secondary px-1.5 py-0.5 font-mono text-[11px] leading-none text-muted-foreground tabular-nums">
                    {doneTaskCount}/{totalTaskCount}
                  </span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "agent"}
                  onClick={() => setActiveTab("agent")}
                  className={cn(
                    "flex min-h-10 items-center justify-center gap-1.5 rounded-lg px-2 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                    activeTab === "agent"
                      ? "bg-panel text-title ring-1 ring-border/70"
                      : "text-muted-foreground hover:bg-panel/50 hover:text-title"
                  )}
                >
                  <BotIcon className="size-3.5 shrink-0" />
                  <span>AI Agent</span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "decisions"}
                  onClick={() => setActiveTab("decisions")}
                  className={cn(
                    "flex min-h-10 items-center justify-center gap-1.5 rounded-lg px-2 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                    activeTab === "decisions"
                      ? "bg-panel text-title ring-1 ring-border/70"
                      : "text-muted-foreground hover:bg-panel/50 hover:text-title"
                  )}
                >
                  <BadgeCheckIcon className="size-3.5 shrink-0" />
                  <span>Decisions</span>
                  {pendingApprovals.length > 0 && (
                    <span className="rounded-full bg-warning-muted px-1.5 py-0.5 font-mono text-[11px] leading-none text-warning tabular-nums">
                      {pendingApprovals.length}
                    </span>
                  )}
                </button>
              </div>
            </div>

            {/* TAB 1: TASK */}
            {activeTab === "task" && (
              <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 pb-[calc(1.25rem+env(safe-area-inset-bottom))] sm:px-5 space-y-5">
                {/* Contradiction Warning */}
                {cs.contradiction && (
                  <div className="rounded-xl border border-warning/35 bg-warning-muted/60 p-3.5">
                    <div className="flex items-start gap-2.5">
                      <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" />
                      <div className="min-w-0 space-y-1">
                        <p className="text-xs font-semibold uppercase tracking-wide text-warning">
                          AI conflict flagged
                        </p>
                        <p className="text-base sm:text-sm leading-relaxed text-title">
                          {cs.contradiction}
                        </p>
                      </div>
                    </div>
                  </div>
                )}

                {/* Summary + AI Next Move */}
                <section className="space-y-3">
                  <div className="space-y-1.5">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Summary
                    </h3>
                    <p className="text-base sm:text-sm leading-relaxed text-foreground">
                      {cs.summary}
                    </p>
                  </div>

                  <div className="rounded-xl border border-border/70 bg-panel/50 p-3.5 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 text-xs font-semibold text-title">
                        <SparklesIcon className="size-3.5 text-brand" />
                        <span>Recommended next move</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => setActiveTab("agent")}
                        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-brand hover:bg-background"
                      >
                        <span>Open AI Agent</span>
                        <ArrowRightIcon className="size-3" />
                      </button>
                    </div>
                    <p className="text-base sm:text-sm leading-relaxed text-muted-foreground">
                      {cs.aiNextMove}
                    </p>
                  </div>
                </section>

                {/* Linked Unit & Guest Info */}
                <section className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border border-border/70 bg-card p-3.5 space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-muted-foreground">
                        Linked apartment
                      </span>
                      <Badge variant="secondary">{cs.city}</Badge>
                    </div>
                    {linkedUnits.length > 0 ? (
                      <div className="space-y-1.5">
                        {linkedUnits.map((unit) => (
                          <div key={unit.resourceId} className="space-y-0.5">
                            <p className="text-base sm:text-sm font-semibold text-title">
                              {unit.name}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {unit.propertyName} · {formatUnitAddress(unit)}
                            </p>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-base sm:text-sm text-muted-foreground">
                        City-level ({cs.city})
                      </p>
                    )}
                    {criticalLock && (
                      <div className="pt-1">
                        <Badge variant="destructive" className="gap-1">
                          <BoltIcon className="size-3" />
                          Smart lock battery {criticalLock.batteryLevel}%
                        </Badge>
                      </div>
                    )}
                  </div>

                  <div className="rounded-xl border border-border/70 bg-card p-3.5 space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-muted-foreground">
                        Guest & ownership
                      </span>
                      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                        <UserIcon className="size-3" />
                        {cs.accountableLead}
                      </span>
                    </div>
                    {linkedReservations.length > 0 ? (
                      <div className="space-y-1.5">
                        {linkedReservations.map((rsv) => (
                          <div key={rsv.resourceId} className="space-y-0.5">
                            <p className="text-base sm:text-sm font-semibold text-title">
                              {rsv.guest.fullName}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {rsv.arrivalDate} → {rsv.departureDate} ·{" "}
                              {rsv.guest.composition.numberOfGuests} guests · {rsv.channelName}
                            </p>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-base sm:text-sm text-muted-foreground">
                        No linked reservation yet
                      </p>
                    )}
                  </div>
                </section>

                {/* Interactive Sub-task Checklist */}
                <section className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Action checklist
                    </h3>
                    <span className="font-mono text-xs text-muted-foreground tabular-nums">
                      {doneTaskCount} of {totalTaskCount} done
                    </span>
                  </div>

                  <div className="divide-y divide-border/60 rounded-xl border border-border/70 bg-card">
                    {cs.tasks.length === 0 ? (
                      <div className="p-4 text-center text-base sm:text-sm text-muted-foreground">
                        No sub-tasks yet. Add one below.
                      </div>
                    ) : (
                      cs.tasks.map((task) => {
                        const checkboxId = `subtask-${cs.id}-${task.id}`
                        return (
                          <div
                            key={task.id}
                            className="flex items-start gap-3 px-3.5 py-3 transition-colors hover:bg-panel/40"
                          >
                            <Checkbox
                              id={checkboxId}
                              checked={task.done}
                              onCheckedChange={() => toggleCaseTask(cs.id, task.id)}
                              className="mt-1"
                            />
                            <label
                              htmlFor={checkboxId}
                              className="min-w-0 flex-1 cursor-pointer space-y-1"
                            >
                              <p
                                className={cn(
                                  "text-base sm:text-sm leading-snug",
                                  task.done
                                    ? "text-muted-foreground line-through"
                                    : "text-title"
                                )}
                              >
                                {task.title}
                              </p>
                              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                                <span className="rounded bg-panel px-1.5 py-0.5 font-medium text-foreground">
                                  {task.team}
                                </span>
                                {task.assignee && <span>{task.assignee}</span>}
                                <span className="font-mono text-[11px] tabular-nums">
                                  {task.dueLabel}
                                </span>
                              </div>
                            </label>
                          </div>
                        )
                      })
                    )}
                  </div>

                  {/* Quick Add Sub-task */}
                  <form
                    onSubmit={handleAddSubtask}
                    className="flex flex-col gap-2 sm:flex-row sm:items-center"
                  >
                    <Input
                      name="new-subtask-title"
                      aria-label="Add sub-task"
                      value={newTaskTitle}
                      onChange={(e) => setNewTaskTitle(e.target.value)}
                      placeholder="Add a follow-up sub-task…"
                      className="flex-1 max-sm:text-base h-9 sm:h-8"
                    />
                    <div className="flex items-center gap-2">
                      <NativeSelect
                        name="new-subtask-team"
                        aria-label="Sub-task owner team"
                        value={newTaskTeam}
                        onChange={(e) => setNewTaskTeam(e.target.value as TeamName)}
                        className="flex-1 sm:w-44 [&_select]:max-sm:text-base [&_select]:h-9 sm:[&_select]:h-8"
                      >
                        {TEAM_OPTIONS.map((team) => (
                          <NativeSelectOption key={team} value={team}>
                            {team}
                          </NativeSelectOption>
                        ))}
                      </NativeSelect>
                      <Button
                        type="submit"
                        variant="secondary"
                        className="h-9 sm:h-8 shrink-0"
                        disabled={!newTaskTitle.trim()}
                      >
                        <PlusIcon className="size-3.5" />
                        <span>Add</span>
                      </Button>
                    </div>
                  </form>
                </section>

                {/* Dynamic Event Replay */}
                {remainingEvents.length > 0 && (
                  <section className="rounded-xl border border-border/70 bg-panel/50 p-3.5">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-title">
                          <BoltIcon className="size-3.5 text-warning" />
                          <span>Live incident simulator</span>
                          <Badge variant="secondary" className="font-mono text-[11px]">
                            {remainingEvents.length} left
                          </Badge>
                        </div>
                        <p className="text-xs text-muted-foreground">
                          Next scripted event: {remainingEvents[0]?.by} (
                          {remainingEvents[0]?.at.slice(11, 16) || remainingEvents[0]?.at})
                        </p>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => simulateNextEvent(cs.id)}
                        className="shrink-0"
                      >
                        <BoltIcon className="size-3.5" />
                        <span>Replay next event</span>
                      </Button>
                    </div>
                  </section>
                )}

                {/* Concise Timeline */}
                <section className="space-y-2.5">
                  <div className="flex items-center gap-1.5">
                    <HistoryIcon className="size-3.5 text-muted-foreground" />
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Timeline ({cs.timeline.length})
                    </h3>
                  </div>
                  <ol className="space-y-2">
                    {[...cs.timeline].reverse().map((item) => (
                      <li
                        key={item.id}
                        className="rounded-xl border border-border/60 bg-card px-3.5 py-2.5 space-y-1"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            <span className="truncate text-xs font-semibold text-title">
                              {item.actor}
                            </span>
                            <Badge variant="outline" className="text-[10px] h-4 px-1.5">
                              {getTimelineKindLabel(item.kind)}
                            </Badge>
                          </div>
                          <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                            {item.at}
                          </span>
                        </div>
                        <p className="text-base sm:text-sm leading-relaxed text-muted-foreground">
                          {item.text}
                        </p>
                      </li>
                    ))}
                  </ol>
                </section>
              </div>
            )}

            {/* TAB 2: AI AGENT */}
            {activeTab === "agent" && (
              <div className="flex min-h-0 flex-1 flex-col">
                {/* Chat Messages */}
                <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-5 space-y-3.5">
                  {messages.map((msg) => {
                    const isAgent = msg.role === "agent"
                    return (
                      <div
                        key={msg.id}
                        className={cn(
                          "flex flex-col gap-1",
                          isAgent ? "items-start" : "items-end"
                        )}
                      >
                        <div className="flex items-center gap-1.5 px-1 text-[11px] text-faint">
                          {isAgent && <BotIcon className="size-3 text-brand" />}
                          <span className="font-medium">
                            {isAgent ? "Arbio AI Agent" : "You"}
                          </span>
                          <span className="font-mono tabular-nums">{msg.at}</span>
                        </div>

                        <div
                          className={cn(
                            "max-w-[92%] rounded-2xl px-3.5 py-2.5 text-base sm:text-sm leading-relaxed whitespace-pre-line",
                            isAgent
                              ? "rounded-tl-md border border-border/70 bg-panel/60 text-foreground"
                              : "rounded-tr-md bg-title text-background"
                          )}
                        >
                          <p>{msg.body}</p>

                          {isAgent && msg.actions && msg.actions.length > 0 && (
                            <div className="mt-3 flex flex-wrap gap-1.5 border-t border-border/60 pt-2.5">
                              {msg.actions.map((action) => {
                                const isDone = executedActions.has(action.id)
                                return (
                                  <Button
                                    key={action.id}
                                    type="button"
                                    size="sm"
                                    variant={isDone ? "secondary" : "outline"}
                                    disabled={isDone}
                                    onClick={() => handleExecuteAiAction(action)}
                                    className={cn(
                                      "h-8 text-xs",
                                      !isDone && "bg-background hover:bg-panel"
                                    )}
                                  >
                                    {isDone ? (
                                      <CircleCheckIcon className="size-3.5 text-success" />
                                    ) : action.kind === "escalate" ? (
                                      <BoltIcon className="size-3.5 text-destructive" />
                                    ) : action.kind === "open_approvals" ? (
                                      <ArrowRightIcon className="size-3.5" />
                                    ) : action.kind === "send_guest_draft" ? (
                                      <SendIcon className="size-3.5" />
                                    ) : action.kind === "add_task" ? (
                                      <PlusIcon className="size-3.5" />
                                    ) : (
                                      <CheckIcon className="size-3.5" />
                                    )}
                                    <span>{isDone ? `Done · ${action.label}` : action.label}</span>
                                  </Button>
                                )
                              })}
                            </div>
                          )}
                        </div>
                      </div>
                    )
                  })}
                  <div ref={chatEndRef} />
                </div>

                {/* One-Tap Prompt Chips + Mobile-Safe Composer */}
                <div className="shrink-0 border-t border-border/70 bg-background px-4 pt-2.5 pb-[calc(0.75rem+env(safe-area-inset-bottom))] sm:px-5 space-y-2.5">
                  <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
                    {AI_PROMPT_CHIPS.map((chip) => (
                      <button
                        key={chip}
                        type="button"
                        onClick={() => handleSendAiPrompt(chip)}
                        className="shrink-0 rounded-full border border-border/80 bg-panel/60 px-3 py-1.5 text-xs font-medium text-title transition-colors hover:bg-panel active:scale-[0.98]"
                      >
                        {chip}
                      </button>
                    ))}
                  </div>

                  <form
                    onSubmit={(event) => {
                      event.preventDefault()
                      handleSendAiPrompt(aiInput)
                    }}
                    className="flex items-center gap-2"
                  >
                    <Input
                      name="task-ai-prompt"
                      aria-label="Message Arbio AI Agent"
                      enterKeyHint="send"
                      value={aiInput}
                      onChange={(e) => setAiInput(e.target.value)}
                      placeholder={`Ask AI about ${cs.id} (roster, backup flat, draft)…`}
                      className="flex-1 max-sm:text-base h-10 sm:h-9"
                    />
                    <Button
                      type="submit"
                      variant="brand"
                      size="icon"
                      aria-label="Send message to AI Agent"
                      disabled={!aiInput.trim()}
                      className="size-10 sm:size-9 shrink-0"
                    >
                      <SendIcon className="size-4" />
                    </Button>
                  </form>
                </div>
              </div>
            )}

            {/* TAB 3: DECISIONS & APPROVALS */}
            {activeTab === "decisions" && (
              <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 pb-[calc(1.25rem+env(safe-area-inset-bottom))] sm:px-5 space-y-5">
                {/* Linked Owner Approvals */}
                <section className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Linked owner approvals ({linkedApprovals.length})
                    </h3>
                    <button
                      type="button"
                      onClick={() => {
                        onOpenChange(false)
                        navigate("/teams/approvals")
                      }}
                      className="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-title"
                    >
                      <span>All approvals</span>
                      <ArrowRightIcon className="size-3" />
                    </button>
                  </div>

                  {linkedApprovals.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-border/80 bg-panel/30 p-4 text-base sm:text-sm text-muted-foreground">
                      No owner budget approvals attached to {cs.id}. Use quick operational decisions
                      below to record team sign-offs.
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {linkedApprovals.map((app) => {
                        const isPending = app.status === "pending"
                        return (
                          <div
                            key={app.id}
                            className="rounded-xl border border-border/70 bg-card p-4 space-y-3"
                          >
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0 space-y-0.5">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="font-mono text-xs text-muted-foreground">
                                    {app.id}
                                  </span>
                                  <Badge
                                    variant={
                                      app.status === "approved"
                                        ? "success"
                                        : app.status === "declined"
                                          ? "destructive"
                                          : app.status === "call_requested"
                                            ? "warning"
                                            : "warning"
                                    }
                                  >
                                    {app.status === "pending"
                                      ? "Pending approval"
                                      : app.status === "approved"
                                        ? "Approved"
                                        : app.status === "call_requested"
                                          ? "Call requested"
                                          : "Declined"}
                                  </Badge>
                                </div>
                                <h4 className="text-base sm:text-sm font-semibold text-title">
                                  {app.title}
                                </h4>
                                <p className="text-xs text-muted-foreground">
                                  {app.vendor} · Owner: {app.ownerContact} · PM:{" "}
                                  {app.propertyManager}
                                </p>
                              </div>
                              <div className="shrink-0 text-right">
                                <p className="font-mono text-base font-semibold text-title tabular-nums">
                                  {formatEur(app.amountEur)}
                                </p>
                                <p className="text-[11px] text-muted-foreground">
                                  Limit {formatEur(app.budgetLimitEur)}
                                </p>
                              </div>
                            </div>

                            <p className="text-base sm:text-sm leading-relaxed text-muted-foreground">
                              {app.summary}
                            </p>

                            {isPending ? (
                              <div className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-3">
                                <Button
                                  type="button"
                                  variant="brand"
                                  className="h-10 sm:h-9"
                                  onClick={() => respondOwnerApproval(app.id, "approved")}
                                >
                                  <CheckIcon className="size-4" />
                                  <span>Approve</span>
                                </Button>
                                <Button
                                  type="button"
                                  variant="outline"
                                  className="h-10 sm:h-9"
                                  onClick={() => respondOwnerApproval(app.id, "call_requested")}
                                >
                                  <CircleAlertIcon className="size-4" />
                                  <span>Request Call</span>
                                </Button>
                                <Button
                                  type="button"
                                  variant="destructive"
                                  className="h-10 sm:h-9"
                                  onClick={() => respondOwnerApproval(app.id, "declined")}
                                >
                                  <XIcon className="size-4" />
                                  <span>Decline</span>
                                </Button>
                              </div>
                            ) : (
                              <div className="flex items-center gap-2 rounded-lg bg-panel/60 px-3 py-2 text-xs text-muted-foreground">
                                <CircleCheckIcon className="size-3.5 shrink-0 text-success" />
                                <span>
                                  Recorded as{" "}
                                  <span className="font-medium text-title">
                                    {app.status.replace("_", " ")}
                                  </span>
                                  {app.decisionNote ? ` · ${app.decisionNote}` : ""}
                                </span>
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  )}
                </section>

                {/* Quick Operational One-Tap Decisions */}
                <section className="space-y-2.5">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Quick operational decisions
                  </h3>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {QUICK_DECISIONS.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => handleQuickDecision(item)}
                        className={cn(
                          "flex flex-col items-start gap-1 rounded-xl border p-3 text-left transition-colors active:scale-[0.99] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                          item.resolvesCase
                            ? "border-success/35 bg-success-muted/40 hover:bg-success-muted/70"
                            : "border-border/70 bg-card hover:bg-panel/60"
                        )}
                      >
                        <span className="flex items-center gap-1.5 text-sm font-semibold text-title">
                          {item.resolvesCase ? (
                            <CircleCheckIcon className="size-4 shrink-0 text-success" />
                          ) : (
                            <BadgeCheckIcon className="size-4 shrink-0 text-brand" />
                          )}
                          <span>{item.label}</span>
                        </span>
                        <span className="text-xs text-muted-foreground">{item.detail}</span>
                      </button>
                    ))}
                  </div>
                </section>

                {/* Custom Decision Input */}
                <section className="space-y-2">
                  <Label
                    htmlFor={`custom-decision-${cs.id}`}
                    className="text-xs font-semibold uppercase tracking-wide text-muted-foreground"
                  >
                    Record custom decision
                  </Label>
                  <form
                    onSubmit={handleCustomDecisionSubmit}
                    className="flex flex-col gap-2 sm:flex-row sm:items-center"
                  >
                    <Input
                      id={`custom-decision-${cs.id}`}
                      name="custom-decision"
                      value={customDecision}
                      onChange={(e) => setCustomDecision(e.target.value)}
                      placeholder="Log an authorization, exception, or call outcome…"
                      className="flex-1 max-sm:text-base h-10 sm:h-9"
                    />
                    <Button
                      type="submit"
                      variant="default"
                      className="h-10 sm:h-9 shrink-0"
                      disabled={!customDecision.trim()}
                    >
                      <CheckIcon className="size-3.5" />
                      <span>Log decision</span>
                    </Button>
                  </form>
                </section>

                {/* Audit Trail of Recorded Decisions */}
                <section className="space-y-2.5">
                  <div className="flex items-center gap-1.5">
                    <HistoryIcon className="size-3.5 text-muted-foreground" />
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Decision audit trail ({recordedDecisions.length})
                    </h3>
                  </div>

                  {recordedDecisions.length === 0 ? (
                    <div className="rounded-xl border border-border/60 bg-panel/30 p-3.5 text-base sm:text-sm text-muted-foreground">
                      No formal decisions recorded on this case yet.
                    </div>
                  ) : (
                    <ul role="list" className="space-y-2">
                      {recordedDecisions.map((item) => (
                        <li
                          key={item.id}
                          className="rounded-xl border border-border/60 bg-card px-3.5 py-2.5 space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-title">{item.actor}</span>
                            <span className="font-mono text-[11px] text-faint tabular-nums">
                              {item.at}
                            </span>
                          </div>
                          <p className="text-base sm:text-sm leading-relaxed text-foreground">
                            {item.text}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>
            )}
          </>
        ) : null}
      </SheetContent>
    </Sheet>
  )
}
