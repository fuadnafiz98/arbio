import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import {
  BadgeCheckIcon,
  BoltIcon,
  CheckIcon,
  CircleCheckIcon,
  CopyIcon,
  MailIcon,
  MicIcon,
  PenIcon,
  PhoneIcon,
  PlusIcon,
  RefreshIcon,
  SendIcon,
  SparklesIcon,
  TriangleAlertIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import {
  ADMIN_TEAMS,
  buildAdminDecisions,
  CASE_PRIORITY_META,
  CASE_SCOPE_META,
  CASE_STATUS_COLUMNS,
  formatTimeShort,
  generateCaseAgentReply,
  getCaseReservations,
  getCaseUnits,
  type AdminAgentMessage,
} from "@/components/admin/admin-helpers"
import { OperatorChatPanel } from "@/components/admin/operator-chat"
import { TaskAiChat } from "@/components/admin/task-ai-chat"
import {
  formatChannelName,
  formatDateRange,
  getUnitPhotos,
} from "@/components/guest/guest-helpers"
import { useArbioStore } from "@/data/store"
import type { CasePriority, CaseRecord, CaseStatus, DevPersona, TeamName } from "@/data/types"
import { fetchCaseHandoverTickets, type ServerTicketSummary } from "@/lib/api-client"

type LeftSection = "tasks" | "investigate" | "timeline"
type RightPane = "guest" | "agent"
type MobilePane = "issue" | "guest" | "agent"

interface TaskDetailSheetProps {
  activeCase: CaseRecord | null
  onOpenChange: (open: boolean) => void
}

const PRIORITY_OPTIONS: CasePriority[] = ["urgent", "high", "medium", "low"]

const TEAM_SLUG_LABELS: Record<string, string> = {
  guest_communication: "Guest Communication",
  property_management: "Property Management",
  central_ops: "Central Ops",
  maintenance: "Maintenance",
  guest_experience: "Guest Experience",
  finops: "FinOps",
  cleaning: "Cleaning Partner",
}

function formatOwnerTeamLabel(ownerRef: string | null | undefined, fallback?: string): string {
  const slug = (ownerRef ?? "").trim().toLowerCase()
  if (slug && TEAM_SLUG_LABELS[slug]) return TEAM_SLUG_LABELS[slug]
  if (fallback) return fallback
  if (!slug) return "Operations"
  return slug
    .split("_")
    .filter(Boolean)
    .map((part) => part[0]!.toUpperCase() + part.slice(1))
    .join(" ")
}

interface NormalizedHandover {
  ticketId: number
  title: string
  ownerType: string
  ownerRef: string
  teamLabel: string
  status: string
  assignee?: string
}

function isHandoverCompletedStatus(status: string): boolean {
  return status === "proven" || status === "closed"
}

export function TaskDetailSheet({ activeCase, onOpenChange }: TaskDetailSheetProps) {
  const {
    backendConnected,
    personas,
    cases,
    units,
    reservations,
    smartLocks,
    accessCodes,
    conversations,
    jobs,
    knowledge,
    emails,
    ownerApprovals,
    situations,
    updateCaseStatus,
    updateCasePriority,
    updateCaseDetails,
    addCaseComment,
    reassignCaseTeam,
    toggleCaseTask,
    addCaseTask,
    respondOwnerApproval,
    recordCaseDecision,
    triggerRemoteUnlock,
    simulateNextEvent,
    sendAgentMessage,
    completeHandoverTicket,
    completeJob,
    releaseCaseToAi,
    refreshBootstrap,
  } = useArbioStore()

  const activeCaseId = activeCase?.id ?? ""
  const activeCaseStatus = activeCase?.status ?? ""
  const activeCaseTasks = activeCase?.tasks
  const activeCaseTeam: TeamName = activeCase?.ownerTeam ?? "Guest Communication"
  const isServerCase = backendConnected && /^\d+$/.test(activeCaseId)

  const [leftSectionState, setLeftSectionState] = React.useState<{
    caseId: string
    section: LeftSection
  }>({ caseId: "", section: "tasks" })
  const [rightPaneState, setRightPaneState] = React.useState<{
    caseId: string
    pane: RightPane
  }>({ caseId: "", pane: "guest" })
  const [mobilePaneState, setMobilePaneState] = React.useState<{
    caseId: string
    pane: MobilePane
  }>({ caseId: "", pane: "issue" })
  const [taskInputState, setTaskInputState] = React.useState<{
    caseId: string
    title: string
    team: TeamName | null
  }>({ caseId: "", title: "", team: null })
  const [replyState, setReplyState] = React.useState<{ caseId: string; draft: string }>({
    caseId: "",
    draft: "",
  })
  const [editState, setEditState] = React.useState<{
    caseId: string
    active: boolean
    title: string
    summary: string
  }>({ caseId: "", active: false, title: "", summary: "" })
  const [commentState, setCommentState] = React.useState<{ caseId: string; draft: string }>({
    caseId: "",
    draft: "",
  })
  const [copiedCode, setCopiedCode] = React.useState<string | null>(null)
  const [decidedOpsMap, setDecidedOpsMap] = React.useState<
    Record<string, { choice: "approved" | "deferred"; label: string }>
  >({})
  const [unlockFeedback, setUnlockFeedback] = React.useState<
    Record<string, { ok: boolean; message: string }>
  >({})
  const [messagesByCase, setMessagesByCase] = React.useState<Record<string, AdminAgentMessage[]>>(
    {}
  )
  const [executedActionIds, setExecutedActionIds] = React.useState<Set<string>>(() => new Set())
  const [handoverNotes, setHandoverNotes] = React.useState<Record<number, string>>({})
  const [handoverStaffSubByTicket, setHandoverStaffSubByTicket] = React.useState<
    Record<number, string>
  >({})
  const [handoverSubmittingId, setHandoverSubmittingId] = React.useState<number | null>(null)
  const [handoverErrorByTicket, setHandoverErrorByTicket] = React.useState<
    Record<number, string | null>
  >({})
  const [handoverResultByTicket, setHandoverResultByTicket] = React.useState<
    Record<number, { status: string; actorName: string; note: string }>
  >({})
  const [handoverRefreshNonce, setHandoverRefreshNonce] = React.useState(0)
  const [handoverFetchState, setHandoverFetchState] = React.useState<{
    key: string
    tickets: ServerTicketSummary[]
    error: string | null
  }>({ key: "", tickets: [], error: null })
  const [releasingCaseId, setReleasingCaseId] = React.useState<string | null>(null)
  const [operatorSub, setOperatorSub] = React.useState("")
  const releaseInFlightRef = React.useRef<string | null>(null)
  const guestScrollRef = React.useRef<HTMLDivElement>(null)

  const adminPersonas = React.useMemo(
    () => personas.filter((persona) => persona.claims.role === "admin"),
    [personas]
  )
  const firstAdminActor = adminPersonas[0]?.claims
  const defaultOperatorPersona = React.useMemo(
    () => adminPersonas.find((persona) => persona.claims.team === "central_ops") ?? adminPersonas[0],
    [adminPersonas]
  )
  const activeOperatorPersona = React.useMemo(
    () =>
      adminPersonas.find((persona) => persona.claims.sub === operatorSub) ?? defaultOperatorPersona,
    [adminPersonas, defaultOperatorPersona, operatorSub]
  )
  const activeOperatorActor = activeOperatorPersona?.claims ?? firstAdminActor
  const handleOperatorPlanUpdated = React.useCallback(() => {
    void refreshBootstrap()
  }, [refreshBootstrap])
  const hasProjectedTicketTypes = React.useMemo(
    () => Boolean(activeCaseTasks?.some((task) => task.ticketType != null)),
    [activeCaseTasks]
  )
  const fallbackFetchKey =
    isServerCase && !hasProjectedTicketTypes && firstAdminActor
      ? `${activeCaseId}:${activeCaseStatus}:${activeCaseTasks?.length ?? 0}:${handoverRefreshNonce}`
      : ""

  React.useEffect(() => {
    if (!fallbackFetchKey || !firstAdminActor) return
    const controller = new AbortController()
    let active = true
    void fetchCaseHandoverTickets(activeCaseId, firstAdminActor, controller.signal)
      .then((items) => {
        if (!active) return
        setHandoverFetchState({ key: fallbackFetchKey, tickets: items, error: null })
      })
      .catch((err) => {
        if (!active || controller.signal.aborted) return
        setHandoverFetchState({
          key: fallbackFetchKey,
          tickets: [],
          error: err instanceof Error ? err.message : "Could not load handover tickets.",
        })
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [activeCaseId, fallbackFetchKey, firstAdminActor])

  const serverHandovers = React.useMemo<NormalizedHandover[]>(() => {
    if (!isServerCase) return []
    const base: NormalizedHandover[] = hasProjectedTicketTypes
      ? (activeCaseTasks ?? [])
          .filter((task) => task.ticketType === "handover" && /^\d+$/.test(task.id))
          .map((task) => ({
            ticketId: Number(task.id),
            title: task.title,
            ownerType: task.ownerType ?? "team",
            ownerRef: task.ownerRef ?? "",
            teamLabel: formatOwnerTeamLabel(task.ownerRef, task.team),
            status: task.rawStatus ?? (task.done ? "proven" : "open"),
            assignee: task.assignee,
          }))
      : handoverFetchState.key.startsWith(`${activeCaseId}:`)
        ? handoverFetchState.tickets
            .filter((ticket) => ticket.type === "handover")
            .map((ticket) => ({
              ticketId: ticket.id,
              title: ticket.title,
              ownerType: ticket.owner_type,
              ownerRef: ticket.owner_ref,
              teamLabel: formatOwnerTeamLabel(ticket.owner_ref, ticket.owner_name ?? undefined),
              status: ticket.status,
            }))
        : []

    return base.map((item) => {
      const serverResult = handoverResultByTicket[item.ticketId]
      if (!serverResult) return item
      if (isHandoverCompletedStatus(item.status)) return item
      return {
        ...item,
        status: serverResult.status || item.status,
      }
    })
  }, [
    activeCaseId,
    activeCaseTasks,
    handoverFetchState,
    handoverResultByTicket,
    hasProjectedTicketTypes,
    isServerCase,
  ])

  const handoverByTicketId = React.useMemo(() => {
    const map = new Map<number, NormalizedHandover>()
    for (const item of serverHandovers) {
      map.set(item.ticketId, item)
    }
    return map
  }, [serverHandovers])

  const handoverFetchError =
    fallbackFetchKey && handoverFetchState.key === fallbackFetchKey
      ? handoverFetchState.error
      : null

  const resolveStaffPersonaForHandover = React.useCallback(
    (handover: NormalizedHandover): DevPersona | undefined => {
      const explicitSub = handoverStaffSubByTicket[handover.ticketId]
      if (explicitSub) {
        const chosen = adminPersonas.find((p) => p.claims.sub === explicitSub)
        if (chosen) return chosen
      }
      if (handover.ownerType === "team" && handover.ownerRef) {
        const matchingTeam = adminPersonas.find((p) => p.claims.team === handover.ownerRef)
        if (matchingTeam) return matchingTeam
      }
      return adminPersonas[0]
    },
    [adminPersonas, handoverStaffSubByTicket]
  )

  const handleCompleteHandover = React.useCallback(
    async (handover: NormalizedHandover) => {
      if (handoverSubmittingId !== null) return
      const note = (handoverNotes[handover.ticketId] ?? "").trim()
      if (!note) {
        setHandoverErrorByTicket((prev) => ({
          ...prev,
          [handover.ticketId]: "Add a short completion note before marking the handover done.",
        }))
        return
      }
      const actorPersona = resolveStaffPersonaForHandover(handover)
      if (!actorPersona) {
        setHandoverErrorByTicket((prev) => ({
          ...prev,
          [handover.ticketId]: "No authenticated staff actor is available for this team.",
        }))
        return
      }
      const expectedOwnerRef =
        handover.ownerType === "team" && handover.ownerRef ? handover.ownerRef : null
      if (expectedOwnerRef && actorPersona.claims.team !== expectedOwnerRef) {
        setHandoverErrorByTicket((prev) => ({
          ...prev,
          [handover.ticketId]: `Only a ${handover.teamLabel} (${expectedOwnerRef}) staff member can complete handover #${handover.ticketId}.`,
        }))
        return
      }

      setHandoverSubmittingId(handover.ticketId)
      setHandoverErrorByTicket((prev) => ({ ...prev, [handover.ticketId]: null }))
      try {
        const res = await completeHandoverTicket(handover.ticketId, note, actorPersona.claims, {
          expectedOwnerRef,
        })
        if (res.ok) {
          setHandoverResultByTicket((prev) => ({
            ...prev,
            [handover.ticketId]: {
              status: res.status ?? "proven",
              actorName: actorPersona.claims.name ?? actorPersona.label,
              note,
            },
          }))
          setHandoverNotes((prev) => ({ ...prev, [handover.ticketId]: "" }))
          setHandoverErrorByTicket((prev) => ({ ...prev, [handover.ticketId]: null }))
          setHandoverRefreshNonce((n) => n + 1)
        } else {
          if (res.status) {
            setHandoverResultByTicket((prev) => ({
              ...prev,
              [handover.ticketId]: {
                status: res.status!,
                actorName: actorPersona.claims.name ?? actorPersona.label,
                note,
              },
            }))
          }
          setHandoverErrorByTicket((prev) => ({
            ...prev,
            [handover.ticketId]:
              res.error ?? `Handover #${handover.ticketId} could not be marked done.`,
          }))
          setHandoverRefreshNonce((n) => n + 1)
        }
      } finally {
        setHandoverSubmittingId(null)
      }
    },
    [
      completeHandoverTicket,
      handoverNotes,
      handoverSubmittingId,
      resolveStaffPersonaForHandover,
    ]
  )

  const isReleasingToAi = releasingCaseId !== null && releasingCaseId === activeCaseId
  const handleReleaseCaseToAi = React.useCallback(async () => {
    if (!activeCase || !isServerCase) return
    const targetCaseId = activeCase.id
    if (releaseInFlightRef.current === targetCaseId) return
    releaseInFlightRef.current = targetCaseId
    setReleasingCaseId(targetCaseId)
    try {
      await releaseCaseToAi(targetCaseId, undefined, firstAdminActor)
    } finally {
      if (releaseInFlightRef.current === targetCaseId) {
        releaseInFlightRef.current = null
      }
      setReleasingCaseId((prev) => (prev === targetCaseId ? null : prev))
    }
  }, [activeCase, firstAdminActor, isServerCase, releaseCaseToAi])

  const linkedUnits = React.useMemo(
    () => (activeCase ? getCaseUnits(activeCase, units) : []),
    [activeCase, units]
  )
  const linkedReservations = React.useMemo(
    () => (activeCase ? getCaseReservations(activeCase, reservations) : []),
    [activeCase, reservations]
  )
  const linkedConversation = React.useMemo(() => {
    if (!activeCase) return undefined
    return conversations.find((conv) =>
      activeCase.reservationResourceIds.includes(conv.reservationResourceId)
    )
  }, [activeCase, conversations])

  const defaultRightPane: RightPane = linkedConversation ? "guest" : "agent"
  const leftSection: LeftSection =
    leftSectionState.caseId === activeCaseId ? leftSectionState.section : "tasks"
  const rightPane: RightPane =
    rightPaneState.caseId === activeCaseId ? rightPaneState.pane : defaultRightPane
  const mobilePane: MobilePane =
    mobilePaneState.caseId === activeCaseId ? mobilePaneState.pane : "issue"

  const setLeftSection = React.useCallback(
    (section: LeftSection) => setLeftSectionState({ caseId: activeCaseId, section }),
    [activeCaseId]
  )
  const setRightPane = React.useCallback(
    (pane: RightPane) => setRightPaneState({ caseId: activeCaseId, pane }),
    [activeCaseId]
  )
  const setMobilePane = React.useCallback(
    (pane: MobilePane) => setMobilePaneState({ caseId: activeCaseId, pane }),
    [activeCaseId]
  )

  const newTaskTitle = taskInputState.caseId === activeCaseId ? taskInputState.title : ""
  const newTaskTeam: TeamName =
    taskInputState.caseId === activeCaseId && taskInputState.team
      ? taskInputState.team
      : activeCaseTeam

  const setNewTaskTitle = React.useCallback(
    (title: string) =>
      setTaskInputState((prev) => ({
        caseId: activeCaseId,
        title,
        team: prev.caseId === activeCaseId ? prev.team : activeCaseTeam,
      })),
    [activeCaseId, activeCaseTeam]
  )
  const setNewTaskTeam = React.useCallback(
    (team: TeamName) =>
      setTaskInputState((prev) => ({
        caseId: activeCaseId,
        title: prev.caseId === activeCaseId ? prev.title : "",
        team,
      })),
    [activeCaseId]
  )

  const guestReplyDraft = replyState.caseId === activeCaseId ? replyState.draft : ""
  const setGuestReplyDraft = React.useCallback(
    (draft: string) => setReplyState({ caseId: activeCaseId, draft }),
    [activeCaseId]
  )

  const isEditingDetails = editState.caseId === activeCaseId && editState.active
  const editTitleDraft =
    editState.caseId === activeCaseId ? editState.title : (activeCase?.title ?? "")
  const editSummaryDraft =
    editState.caseId === activeCaseId ? editState.summary : (activeCase?.summary ?? "")

  const startEditingDetails = () => {
    if (!activeCase) return
    setEditState({
      caseId: activeCase.id,
      active: true,
      title: activeCase.title,
      summary: activeCase.summary,
    })
  }

  const cancelEditingDetails = () => {
    setEditState({ caseId: activeCaseId, active: false, title: "", summary: "" })
  }

  const saveEditingDetails = (event?: React.FormEvent) => {
    event?.preventDefault()
    if (!activeCase) return
    const nextTitle = editTitleDraft.trim()
    if (!nextTitle) return
    updateCaseDetails(activeCase.id, {
      title: nextTitle,
      summary: editSummaryDraft.trim(),
    })
    setEditState({ caseId: activeCase.id, active: false, title: "", summary: "" })
  }

  const commentDraft = commentState.caseId === activeCaseId ? commentState.draft : ""
  const setCommentDraft = React.useCallback(
    (draft: string) => setCommentState({ caseId: activeCaseId, draft }),
    [activeCaseId]
  )

  const handlePostComment = (event?: React.FormEvent) => {
    event?.preventDefault()
    if (!activeCase || !commentDraft.trim()) return
    addCaseComment(activeCase.id, commentDraft)
    setCommentDraft("")
  }

  const handleUpdateMessages = React.useCallback(
    (caseId: string, updater: (prev: AdminAgentMessage[]) => AdminAgentMessage[]) => {
      setMessagesByCase((prev) => ({
        ...prev,
        [caseId]: updater(prev[caseId] ?? []),
      }))
    },
    []
  )

  const handleMarkActionExecuted = React.useCallback((actionId: string) => {
    setExecutedActionIds((prev) => {
      const next = new Set(prev)
      next.add(actionId)
      return next
    })
  }, [])

  const linkedApprovals = React.useMemo(
    () => (activeCase ? ownerApprovals.filter((a) => a.caseId === activeCase.id) : []),
    [activeCase, ownerApprovals]
  )
  const linkedDecisions = React.useMemo(() => {
    if (!activeCase) return []
    return buildAdminDecisions(cases, units).filter((d) => d.caseId === activeCase.id)
  }, [activeCase, cases, units])

  const linkedLocks = React.useMemo(() => {
    if (linkedUnits.length === 0) return []
    const lockIds = new Set(linkedUnits.flatMap((u) => u.lockIds))
    return smartLocks.filter((l) => lockIds.has(l.resourceId))
  }, [linkedUnits, smartLocks])

  const activeAccessCode = React.useMemo(() => {
    const rsvId = linkedReservations[0]?.resourceId
    if (!rsvId) return undefined
    return accessCodes.find((c) => c.reservationResourceId === rsvId && c.status !== "expired")
  }, [linkedReservations, accessCodes])

  const linkedJobs = React.useMemo(() => {
    if (linkedUnits.length === 0) return []
    const unitIds = new Set(linkedUnits.map((u) => u.resourceId))
    return jobs.filter((j) => unitIds.has(j.unitResourceId))
  }, [linkedUnits, jobs])

  const linkedKnowledge = React.useMemo(() => {
    if (linkedUnits.length === 0) return []
    const unitIds = new Set(linkedUnits.map((u) => u.resourceId))
    return knowledge.filter((k) => k.links.some((l) => unitIds.has(l.resourceId)))
  }, [linkedUnits, knowledge])

  const linkedEmails = React.useMemo(() => {
    if (!activeCase) return []
    const tokens = [
      ...linkedUnits.map((u) => u.name.toLowerCase()),
      ...linkedUnits.map((u) => u.propertyName.toLowerCase()),
      ...linkedReservations.map((r) => r.guest.fullName.toLowerCase().split(" ").pop() ?? ""),
    ].filter((t) => t.length >= 4)
    return emails.filter((mail) => {
      const hay = `${mail.subject} ${mail.body} ${mail.from.name}`.toLowerCase()
      return tokens.some((tok) => hay.includes(tok))
    })
  }, [activeCase, emails, linkedUnits, linkedReservations])

  const linkedSituation = React.useMemo(() => {
    if (!activeCase?.situationId) return undefined
    return situations.find((s) => s.id === activeCase.situationId)
  }, [activeCase, situations])

  const nextScriptedEvent = linkedSituation?.whatCanStillHappen[activeCase?.replayedCount ?? 0]
  const remainingEvents = linkedSituation
    ? Math.max(0, linkedSituation.whatCanStillHappen.length - (activeCase?.replayedCount ?? 0))
    : 0

  const guestMsgCount = linkedConversation?.messages.length ?? 0
  React.useLayoutEffect(() => {
    const raf = window.requestAnimationFrame(() => {
      const el = guestScrollRef.current
      if (el) el.scrollTop = el.scrollHeight
    })
    return () => window.cancelAnimationFrame(raf)
  }, [activeCaseId, guestMsgCount, rightPane, mobilePane])

  const handleAddSubtask = (event: React.FormEvent) => {
    event.preventDefault()
    if (!activeCase || !newTaskTitle.trim()) return
    addCaseTask(activeCase.id, newTaskTitle, newTaskTeam)
    setNewTaskTitle("")
  }

  const handleSendGuestReply = (event: React.FormEvent) => {
    event.preventDefault()
    if (!linkedConversation || !guestReplyDraft.trim()) return
    sendAgentMessage(linkedConversation.id, guestReplyDraft)
    setGuestReplyDraft("")
  }

  const handleCopyCode = (code: string) => {
    void navigator.clipboard?.writeText(code)
    setCopiedCode(code)
    toast.add({ title: "Door code copied", description: `Code ${code} copied.` })
    window.setTimeout(() => setCopiedCode(null), 1600)
  }

  const askAgent = React.useCallback(
    (prompt: string) => {
      if (!activeCase) return
      const adminMsg: AdminAgentMessage = {
        id: `admin-q-${Date.now()}`,
        role: "admin",
        body: prompt,
        time: "Just now",
      }
      const reply = generateCaseAgentReply({
        prompt,
        cs: activeCase,
        units,
        reservations,
        smartLocks,
        accessCodes,
        jobs,
        knowledge,
        ownerApprovals,
        conversation: linkedConversation,
      })
      handleUpdateMessages(activeCase.id, (prev) => [...prev, adminMsg, reply])
      setRightPane("agent")
      setMobilePane("agent")
    },
    [
      activeCase,
      accessCodes,
      handleUpdateMessages,
      jobs,
      knowledge,
      linkedConversation,
      ownerApprovals,
      reservations,
      setMobilePane,
      setRightPane,
      smartLocks,
      units,
    ]
  )

  const handleLoadDraftToGuest = React.useCallback(
    (draftText: string) => {
      setGuestReplyDraft(draftText)
      setRightPane("guest")
      setMobilePane("guest")
    },
    [setGuestReplyDraft, setMobilePane, setRightPane]
  )

  if (!activeCase) {
    return (
      <Dialog open={false} onOpenChange={onOpenChange}>
        <DialogContent showCloseButton={false} className="hidden">
          <DialogTitle className="sr-only">Task Workspace</DialogTitle>
          <DialogDescription className="sr-only">No task selected</DialogDescription>
        </DialogContent>
      </Dialog>
    )
  }

  const priorityMeta = CASE_PRIORITY_META[activeCase.priority]
  const scopeMeta = CASE_SCOPE_META[activeCase.scope]
  const doneTasks = activeCase.tasks.filter((t) => t.done).length
  const totalTasks = activeCase.tasks.length
  const primaryGuest = linkedReservations[0]
  const primaryUnit = linkedUnits[0]
  const pendingApprovals = linkedApprovals.filter((a) => a.status === "pending")
  const pendingOps = linkedDecisions.filter((d) => !decidedOpsMap[d.id])
  const hasDecisions = linkedApprovals.length > 0 || linkedDecisions.length > 0
  const openServerHandovers = serverHandovers.filter(
    (handover) => !isHandoverCompletedStatus(handover.status)
  )
  const latestGuestMessage = linkedConversation
    ? [...linkedConversation.messages].reverse().find((msg) => msg.isIncoming)
    : undefined
  const internalComments = activeCase.timeline.filter((evt) => evt.kind === "comment")

  return (
    <Dialog open={Boolean(activeCase)} onOpenChange={onOpenChange}>
      <DialogContent
        showCloseButton={false}
        className="fixed top-1/2 left-1/2 z-50 flex h-[95dvh] w-[calc(100%-1rem)] max-w-none -translate-x-1/2 -translate-y-1/2 flex-col gap-0 overflow-hidden rounded-xl bg-background p-0 text-foreground shadow-float ring-1 ring-foreground/10 sm:h-[90dvh] sm:w-[94vw] sm:max-w-[1360px]"
      >
        <DialogTitle className="sr-only">
          {activeCase.id}: {activeCase.title}
        </DialogTitle>
        <DialogDescription className="sr-only">
          Task workspace for {activeCase.id}
        </DialogDescription>

        {/* ── LAYER 0: WHISPER-QUIET TOP BAR (48px) ── */}
        <header className="flex h-12 shrink-0 items-center justify-between gap-4 border-b border-border/70 bg-background px-5 sm:px-7">
          <div className="flex min-w-0 items-center gap-2.5 text-xs text-muted-foreground">
            <span className="font-mono font-semibold text-title">{activeCase.id}</span>
            <span className="text-border" aria-hidden="true">
              /
            </span>
            <span className="truncate font-medium text-foreground">
              {primaryUnit?.name ?? activeCase.city}
            </span>
            <span className="hidden text-border sm:inline" aria-hidden="true">
              ·
            </span>
            <span
              className={cn(
                "hidden font-mono tabular-nums sm:inline",
                activeCase.priority === "urgent" ? "font-medium text-destructive" : "text-faint"
              )}
            >
              {activeCase.slaLabel}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {nextScriptedEvent && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => simulateNextEvent(activeCase.id)}
                className="hidden text-muted-foreground hover:text-title sm:inline-flex"
              >
                <RefreshIcon className="size-3.5 shrink-0" />
                <span>Next event ({remainingEvents})</span>
              </Button>
            )}

            {isServerCase ? (
              <Badge
                variant={activeCase.status === "resolved" ? "success" : "secondary"}
                data-server-case-status={activeCase.status}
                className="rounded-md font-mono text-[11px]"
              >
                {CASE_STATUS_COLUMNS.find((col) => col.value === activeCase.status)?.label ??
                  activeCase.status}
              </Badge>
            ) : (
              <Button
                type="button"
                variant={activeCase.status === "resolved" ? "tactile-soft" : "tactile"}
                size="sm"
                onClick={() =>
                  updateCaseStatus(
                    activeCase.id,
                    activeCase.status === "resolved" ? "open" : "resolved"
                  )
                }
              >
                <CheckIcon className="size-3.5 shrink-0" />
                <span>{activeCase.status === "resolved" ? "Reopen" : "Resolve"}</span>
              </Button>
            )}

            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Close"
              onClick={() => onOpenChange(false)}
              className="rounded-lg text-muted-foreground hover:text-title"
            >
              <XIcon className="size-4" />
            </Button>
          </div>
        </header>

        {/* Mobile pane switcher (< lg) */}
        <div className="flex shrink-0 border-b border-border/70 bg-background px-4 py-2 lg:hidden">
          <div className="flex w-full items-center gap-1 rounded-lg bg-panel p-1">
            {(
              [
                { id: "issue", label: "Issue" },
                { id: "guest", label: "Guest" },
                { id: "agent", label: "AI Agent" },
              ] as const
            ).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setMobilePane(item.id)}
                className={cn(
                  "flex-1 rounded-[calc(var(--radius-lg)-3px)] py-1.5 text-xs font-medium",
                  mobilePane === item.id
                    ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                    : "text-muted-foreground"
                )}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>

        {/* ── TWO CLEAN CONTRASTING LAYERS: LEFT (Pure White Issue) + RIGHT (Solid bg-panel Conversation) ── */}
        <div className="grid min-h-0 flex-1 overflow-hidden lg:grid-cols-12">
          {/* ── LEFT LAYER: PURE WHITE ISSUE CANVAS (7 cols) — Whitespace + Hairline Dividers, NO Box Soup! ── */}
          <main
            className={cn(
              "min-h-0 flex-col overflow-y-auto overscroll-y-contain bg-background px-5 py-6 sm:px-8 sm:py-7 lg:col-span-7 lg:flex",
              mobilePane === "issue" ? "flex" : "hidden lg:flex"
            )}
          >
            <div className="mx-auto w-full max-w-2xl space-y-6">
              {/* 1. HERO: Title + Description with Linear/Jira-style inline Edit */}
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={priorityMeta.badgeVariant} className="rounded-md">
                      {priorityMeta.label}
                    </Badge>
                    <Badge variant="secondary" className="rounded-md">
                      {scopeMeta.label} · {activeCase.city}
                    </Badge>
                    {primaryGuest && (
                      <span className="text-xs text-muted-foreground">
                        {primaryGuest.guest.fullName} ·{" "}
                        {formatDateRange(primaryGuest.arrivalDate, primaryGuest.departureDate)}
                      </span>
                    )}
                  </div>

                  {!isEditingDetails && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="xs"
                      onClick={startEditingDetails}
                      className="shrink-0 text-muted-foreground hover:text-title"
                    >
                      <PenIcon className="size-3 shrink-0" />
                      <span>Edit</span>
                    </Button>
                  )}
                </div>

                {isEditingDetails ? (
                  <form
                    onSubmit={saveEditingDetails}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        e.stopPropagation()
                        cancelEditingDetails()
                      } else if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                        e.preventDefault()
                        saveEditingDetails()
                      }
                    }}
                    className="overflow-hidden rounded-xl bg-background ring-1 ring-border focus-within:ring-foreground/25"
                  >
                    <input
                      id="edit-case-title"
                      name="caseTitle"
                      aria-label="Issue title"
                      value={editTitleDraft}
                      onChange={(e) =>
                        setEditState((prev) => ({ ...prev, title: e.target.value }))
                      }
                      required
                      placeholder="Issue title…"
                      className="w-full border-0 border-b border-border/60 bg-transparent px-4 py-3 text-lg font-semibold tracking-tight text-title outline-none placeholder:text-faint"
                    />
                    <textarea
                      id="edit-case-summary"
                      name="caseDescription"
                      aria-label="Issue description"
                      value={editSummaryDraft}
                      onChange={(e) =>
                        setEditState((prev) => ({ ...prev, summary: e.target.value }))
                      }
                      rows={3}
                      placeholder="Add issue context, symptoms, constraints, or handoff notes…"
                      className="field-sizing-content min-h-20 w-full resize-none border-0 bg-transparent px-4 pt-3 pb-2 text-base leading-relaxed text-foreground outline-none placeholder:text-faint sm:text-sm"
                    />
                    <div className="flex items-center justify-between gap-2 border-t border-border/50 bg-panel/60 px-3 py-2">
                      <span className="hidden font-mono text-[11px] text-faint sm:inline">
                        ⌘↵ save · Esc cancel
                      </span>
                      <div className="ml-auto flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={cancelEditingDetails}
                        >
                          Cancel
                        </Button>
                        <Button
                          type="submit"
                          variant="brand"
                          size="sm"
                          disabled={!editTitleDraft.trim()}
                        >
                          <CheckIcon className="size-3.5 shrink-0" />
                          <span>Save</span>
                        </Button>
                      </div>
                    </div>
                  </form>
                ) : (
                  <>
                    <h1 className="text-2xl font-semibold tracking-tight text-balance text-title">
                      {activeCase.title}
                    </h1>

                    <p
                      onClick={startEditingDetails}
                      title="Click to edit description"
                      className="max-w-[62ch] cursor-text rounded-lg py-0.5 text-base leading-relaxed text-pretty text-muted-foreground hover:text-foreground sm:text-sm"
                    >
                      {activeCase.summary || "No description yet — click Edit to add details."}
                    </p>
                  </>
                )}
              </div>

              {/* 2. COMPACT INLINE CONTROLS ROW (No giant grey properties card!) */}
              <div className="flex flex-wrap items-center gap-2 border-y border-border/60 py-3">
                <NativeSelect
                  size="sm"
                  aria-label="Status"
                  value={activeCase.status}
                  disabled={isServerCase}
                  title={
                    isServerCase
                      ? "Live case status is synced from the backend"
                      : undefined
                  }
                  onChange={(e) => {
                    if (isServerCase) return
                    updateCaseStatus(activeCase.id, e.target.value as CaseStatus)
                  }}
                  className="rounded-lg bg-panel [&_select]:max-sm:text-base"
                >
                  {CASE_STATUS_COLUMNS.map((col) => (
                    <NativeSelectOption key={col.value} value={col.value}>
                      {col.label}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>

                <NativeSelect
                  size="sm"
                  aria-label="Priority"
                  value={activeCase.priority}
                  onChange={(e) =>
                    updateCasePriority(activeCase.id, e.target.value as CasePriority)
                  }
                  className="rounded-lg bg-panel [&_select]:max-sm:text-base"
                >
                  {PRIORITY_OPTIONS.map((p) => (
                    <NativeSelectOption key={p} value={p}>
                      {CASE_PRIORITY_META[p].label}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>

                <NativeSelect
                  size="sm"
                  aria-label="Active team"
                  value={activeCase.ownerTeam}
                  onChange={(e) => reassignCaseTeam(activeCase.id, e.target.value as TeamName)}
                  className="rounded-lg bg-panel [&_select]:max-sm:text-base"
                >
                  {ADMIN_TEAMS.map((team) => (
                    <NativeSelectOption key={team} value={team}>
                      {team}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>

                <span className="ml-auto hidden text-xs text-faint sm:inline">
                  Lead: <span className="text-foreground">{activeCase.accountableLead}</span>
                </span>
              </div>

              {/* 3. SINGLE CRITICAL ALERT (Only if flagged contradiction — no redundant boxes!) */}
              {activeCase.contradiction && (
                <div className="flex items-start gap-3 rounded-xl bg-destructive-muted px-4 py-3 text-destructive">
                  <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                  <p className="text-xs leading-relaxed text-pretty text-foreground">
                    <span className="font-semibold text-destructive">Contradiction: </span>
                    {activeCase.contradiction}
                  </p>
                </div>
              )}

              {/* 4. DECISIONS & APPROVALS (Surfaced cleanly ONLY when relevant to this case) */}
              {hasDecisions && (
                <section className="space-y-3">
                  <div className="flex items-center justify-between">
                    <h2 className="text-xs font-semibold uppercase tracking-wide text-faint font-mono">
                      Decisions &amp; Approvals
                    </h2>
                    {(pendingApprovals.length > 0 || pendingOps.length > 0) && (
                      <Badge variant="warning" className="rounded-md font-mono text-[10px]">
                        {pendingApprovals.length + pendingOps.length} waiting
                      </Badge>
                    )}
                  </div>

                  <div className="space-y-2.5">
                    {linkedApprovals.map((app) => {
                      const isPending = app.status === "pending"
                      return (
                        <div key={app.id} className="space-y-3 rounded-xl bg-panel p-4">
                          <div className="flex items-start justify-between gap-4">
                            <div className="min-w-0 space-y-0.5">
                              <p className="text-sm font-semibold text-title">{app.title}</p>
                              <p className="text-xs text-muted-foreground">
                                {app.vendor} · Owner: {app.ownerContact}
                              </p>
                            </div>
                            <div className="shrink-0 text-right">
                              <p className="font-mono text-base font-semibold text-title tabular-nums">
                                €{app.amountEur.toLocaleString("de-DE")}
                              </p>
                              <p className="font-mono text-[11px] text-warning tabular-nums">
                                Limit €{app.budgetLimitEur}
                              </p>
                            </div>
                          </div>

                          {isPending ? (
                            <div className="flex flex-wrap items-center gap-2">
                              <Button
                                type="button"
                                variant="brand"
                                size="sm"
                                onClick={() =>
                                  respondOwnerApproval(
                                    app.id,
                                    "approved",
                                    "Approved in Task Workspace"
                                  )
                                }
                              >
                                <CheckIcon className="size-3.5" />
                                Approve €{app.amountEur.toLocaleString("de-DE")}
                              </Button>
                              <Button
                                type="button"
                                variant="tactile-soft"
                                size="sm"
                                onClick={() =>
                                  respondOwnerApproval(
                                    app.id,
                                    "call_requested",
                                    "Requested PM call with owner"
                                  )
                                }
                              >
                                <PhoneIcon className="size-3.5" />
                                Request Call
                              </Button>
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                onClick={() =>
                                  respondOwnerApproval(
                                    app.id,
                                    "declined",
                                    "Declined in Task Workspace"
                                  )
                                }
                              >
                                Decline
                              </Button>
                            </div>
                          ) : (
                            <div className="flex items-center gap-1.5 text-xs text-success">
                              <CircleCheckIcon className="size-3.5 shrink-0" />
                              <span>{app.decisionNote ?? `Marked ${app.status}`}</span>
                            </div>
                          )}
                        </div>
                      )
                    })}

                    {linkedDecisions.map((dec) => {
                      const decided = decidedOpsMap[dec.id]
                      return (
                        <div key={dec.id} className="space-y-2.5 rounded-xl bg-panel p-4">
                          <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0 space-y-0.5">
                              <p className="text-sm font-semibold text-title">{dec.title}</p>
                              <p className="text-xs text-pretty text-muted-foreground">
                                {dec.recommendation}
                              </p>
                            </div>
                            <Badge variant="secondary" className="shrink-0 rounded-md font-mono text-[10px]">
                              {dec.impactLabel}
                            </Badge>
                          </div>

                          {decided ? (
                            <div className="flex items-center gap-1.5 text-xs text-success">
                              <BadgeCheckIcon className="size-3.5 shrink-0" />
                              <span>{decided.label}</span>
                            </div>
                          ) : (
                            <div className="flex flex-wrap items-center gap-2">
                              <Button
                                type="button"
                                variant="brand"
                                size="sm"
                                onClick={() => {
                                  recordCaseDecision(activeCase.id, dec.approveOutcome)
                                  setDecidedOpsMap((prev) => ({
                                    ...prev,
                                    [dec.id]: { choice: "approved", label: dec.approveOutcome },
                                  }))
                                }}
                              >
                                <CheckIcon className="size-3.5" />
                                {dec.approveLabel}
                              </Button>
                              <Button
                                type="button"
                                variant="tactile-soft"
                                size="sm"
                                onClick={() => {
                                  recordCaseDecision(activeCase.id, dec.deferOutcome)
                                  setDecidedOpsMap((prev) => ({
                                    ...prev,
                                    [dec.id]: { choice: "deferred", label: dec.deferOutcome },
                                  }))
                                }}
                              >
                                {dec.deferLabel}
                              </Button>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </section>
              )}

              {/* 4.5. SERVER STAFF HANDOVERS (Authoritative POST /api/v1/tickets/{id}/done) */}
              {isServerCase && (serverHandovers.length > 0 || handoverFetchError) && (
                <section className="space-y-3" aria-label="Staff handovers">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="font-mono text-xs font-semibold uppercase tracking-wide text-faint">
                      Staff Handover
                    </h2>
                    {openServerHandovers.length > 0 ? (
                      <Badge variant="warning" className="rounded-md font-mono text-[10px]">
                        {openServerHandovers.length} open
                      </Badge>
                    ) : (
                      <Badge variant="success" className="rounded-md font-mono text-[10px]">
                        Proven
                      </Badge>
                    )}
                  </div>

                  {handoverFetchError && (
                    <div
                      role="alert"
                      className="flex items-center justify-between gap-3 rounded-xl bg-destructive-muted px-4 py-3 text-xs text-destructive"
                    >
                      <span>{handoverFetchError}</span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="xs"
                        onClick={() => setHandoverRefreshNonce((n) => n + 1)}
                      >
                        Retry
                      </Button>
                    </div>
                  )}

                  <div className="space-y-3">
                    {serverHandovers.map((handover) => {
                      const isCompleted = isHandoverCompletedStatus(handover.status)
                      const isSubmitting = handoverSubmittingId === handover.ticketId
                      const actingPersona = resolveStaffPersonaForHandover(handover)
                      const requiredTeam =
                        handover.ownerType === "team" && handover.ownerRef
                          ? handover.ownerRef
                          : null
                      const matchingTeamPersonas = requiredTeam
                        ? adminPersonas.filter((p) => p.claims.team === requiredTeam)
                        : adminPersonas
                      const isWrongTeam = Boolean(
                        requiredTeam &&
                          actingPersona &&
                          actingPersona.claims.team !== requiredTeam
                      )
                      const noMatchingStaff = Boolean(
                        requiredTeam && matchingTeamPersonas.length === 0
                      )
                      const noteDraft = handoverNotes[handover.ticketId] ?? ""
                      const inlineError = handoverErrorByTicket[handover.ticketId]
                      const serverOutcome = handoverResultByTicket[handover.ticketId]

                      if (isCompleted) {
                        return (
                          <div
                            key={handover.ticketId}
                            data-handover-ticket={handover.ticketId}
                            data-handover-status={handover.status}
                            className="space-y-2 rounded-xl border border-success/30 bg-success/5 p-4"
                          >
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <div className="min-w-0 space-y-0.5">
                                <p className="text-sm font-semibold text-title">
                                  Handover #{handover.ticketId} · {handover.title}
                                </p>
                                <p className="text-xs text-muted-foreground">
                                  {handover.teamLabel}
                                  {handover.ownerRef ? ` (${handover.ownerRef})` : ""}
                                  {serverOutcome?.actorName
                                    ? ` · Completed by ${serverOutcome.actorName}`
                                    : ""}
                                </p>
                              </div>
                              <Badge
                                variant="success"
                                className="shrink-0 rounded-md font-mono text-[10px]"
                              >
                                {handover.status}
                              </Badge>
                            </div>
                            <div className="flex items-start gap-1.5 text-xs text-success">
                              <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0" />
                              <span>
                                {serverOutcome?.note
                                  ? `Marked ${handover.status} on server: "${serverOutcome.note}"`
                                  : `Marked ${handover.status} on server.`}
                              </span>
                            </div>
                          </div>
                        )
                      }

                      return (
                        <div
                          key={handover.ticketId}
                          data-handover-ticket={handover.ticketId}
                          data-handover-status={handover.status}
                          className="space-y-3 rounded-xl border border-border/70 bg-panel p-4"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0 space-y-0.5">
                              <p className="text-sm font-semibold text-title">
                                Handover #{handover.ticketId} · {handover.title}
                              </p>
                              <p className="text-xs text-muted-foreground">
                                Assigned team: <span className="font-medium text-foreground">{handover.teamLabel}</span>
                                {handover.ownerRef ? (
                                  <span className="font-mono text-[11px] text-faint">
                                    {" "}
                                    ({handover.ownerRef})
                                  </span>
                                ) : null}
                              </p>
                            </div>
                            <Badge
                              variant={handover.status === "blocked" ? "destructive" : "warning"}
                              className="shrink-0 rounded-md font-mono text-[10px]"
                            >
                              {handover.status}
                            </Badge>
                          </div>

                          {latestGuestMessage && (
                            <div className="rounded-lg border border-border/60 bg-background px-3 py-2 text-xs">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-medium text-title">
                                  Latest guest message ({linkedConversation?.recipientName ?? "Guest"})
                                </span>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setRightPane("guest")
                                    setMobilePane("guest")
                                  }}
                                  className="text-[11px] font-medium text-primary hover:underline lg:hidden"
                                >
                                  Open chat
                                </button>
                              </div>
                              <p className="mt-1 line-clamp-3 text-pretty text-muted-foreground">
                                “{latestGuestMessage.body}”
                              </p>
                            </div>
                          )}

                          <div className="space-y-1.5">
                            <label
                              htmlFor={`handover-staff-${handover.ticketId}`}
                              className="block text-xs font-medium text-muted-foreground"
                            >
                              Acting staff member
                            </label>
                            <div className="flex flex-wrap items-center gap-2">
                              <NativeSelect
                                id={`handover-staff-${handover.ticketId}`}
                                size="sm"
                                aria-label={`Acting staff member for handover #${handover.ticketId}`}
                                value={actingPersona?.claims.sub ?? ""}
                                disabled={isSubmitting || adminPersonas.length === 0}
                                onChange={(e) => {
                                  const nextSub = e.target.value
                                  setHandoverStaffSubByTicket((prev) => ({
                                    ...prev,
                                    [handover.ticketId]: nextSub,
                                  }))
                                  setHandoverErrorByTicket((prev) => ({
                                    ...prev,
                                    [handover.ticketId]: null,
                                  }))
                                }}
                                className="min-w-0 flex-1 rounded-lg bg-background [&_select]:max-sm:text-base"
                              >
                                {adminPersonas.length === 0 ? (
                                  <NativeSelectOption value="">
                                    No staff personas loaded
                                  </NativeSelectOption>
                                ) : (
                                  adminPersonas.map((persona) => {
                                    const matches =
                                      !requiredTeam || persona.claims.team === requiredTeam
                                    return (
                                      <NativeSelectOption
                                        key={persona.claims.sub}
                                        value={persona.claims.sub}
                                      >
                                        {persona.label}
                                        {!matches ? " (other team)" : ""}
                                      </NativeSelectOption>
                                    )
                                  })
                                )}
                              </NativeSelect>
                              {isWrongTeam && matchingTeamPersonas[0] && (
                                <Button
                                  type="button"
                                  variant="tactile-soft"
                                  size="sm"
                                  disabled={isSubmitting}
                                  onClick={() => {
                                    setHandoverStaffSubByTicket((prev) => ({
                                      ...prev,
                                      [handover.ticketId]: matchingTeamPersonas[0]!.claims.sub,
                                    }))
                                    setHandoverErrorByTicket((prev) => ({
                                      ...prev,
                                      [handover.ticketId]: null,
                                    }))
                                  }}
                                >
                                  Switch to {matchingTeamPersonas[0].claims.name ?? matchingTeamPersonas[0].label}
                                </Button>
                              )}
                            </div>
                            {(isWrongTeam || noMatchingStaff) && requiredTeam && (
                              <p className="text-xs text-warning">
                                {noMatchingStaff
                                  ? `No loaded staff persona belongs to team "${requiredTeam}".`
                                  : `This handover is owned by "${requiredTeam}". Select a matching ${handover.teamLabel} staff member to mark it done.`}
                              </p>
                            )}
                          </div>

                          <div className="space-y-1.5">
                            <label
                              htmlFor={`handover-note-${handover.ticketId}`}
                              className="block text-xs font-medium text-muted-foreground"
                            >
                              Handover completion note
                            </label>
                            <textarea
                              id={`handover-note-${handover.ticketId}`}
                              name={`handoverNote-${handover.ticketId}`}
                              aria-label={`Completion note for handover #${handover.ticketId}`}
                              rows={2}
                              disabled={isSubmitting}
                              value={noteDraft}
                              onChange={(e) => {
                                const nextVal = e.target.value
                                setHandoverNotes((prev) => ({
                                  ...prev,
                                  [handover.ticketId]: nextVal,
                                }))
                                if (inlineError) {
                                  setHandoverErrorByTicket((prev) => ({
                                    ...prev,
                                    [handover.ticketId]: null,
                                  }))
                                }
                              }}
                              placeholder="Confirm guest verified the repair and summarize handover closure…"
                              className="field-sizing-content min-h-16 w-full resize-none rounded-lg border border-border/70 bg-background px-3 py-2 text-base leading-relaxed text-foreground outline-none placeholder:text-faint focus:border-foreground/30 disabled:opacity-60 sm:text-sm"
                            />
                          </div>

                          {inlineError && (
                            <div
                              role="alert"
                              className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2 text-xs text-destructive"
                            >
                              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                              <span>{inlineError}</span>
                            </div>
                          )}

                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-[11px] text-muted-foreground">
                              Review guest confirmation in Guest Chat before completing.
                            </span>
                            <Button
                              type="button"
                              variant="brand"
                              size="sm"
                              disabled={
                                isSubmitting ||
                                handoverSubmittingId !== null ||
                                !noteDraft.trim() ||
                                !actingPersona ||
                                isWrongTeam ||
                                noMatchingStaff
                              }
                              onClick={() => void handleCompleteHandover(handover)}
                            >
                              <CheckIcon className="size-3.5 shrink-0" />
                              <span>{isSubmitting ? "Completing…" : "Mark Handover Done"}</span>
                            </Button>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </section>
              )}

              {/* 5. CLEAN SECTION TABS: Subtasks | Investigate | Timeline (Zero cluttered boxes!) */}
              <div className="space-y-4 pt-1">
                <div className="flex max-w-full items-center justify-between gap-3 overflow-x-auto border-b border-border/60 pb-2.5">
                  <div
                    role="tablist"
                    aria-label="Issue details"
                    className="inline-flex shrink-0 items-center gap-0.5 rounded-lg bg-panel p-1"
                  >
                    {(
                      [
                        { id: "tasks", label: `Subtasks (${doneTasks}/${totalTasks})` },
                        { id: "investigate", label: "Investigate" },
                        { id: "timeline", label: `Timeline (${activeCase.timeline.length})` },
                      ] as const
                    ).map((tab) => {
                      const active = leftSection === tab.id
                      return (
                        <button
                          key={tab.id}
                          type="button"
                          role="tab"
                          aria-selected={active}
                          onClick={() => setLeftSection(tab.id)}
                          className={cn(
                            "shrink-0 whitespace-nowrap rounded-[calc(var(--radius-lg)-3px)] px-3 py-1 text-xs font-medium outline-none transition-transform duration-150 ease-out motion-safe:active:scale-[0.97]",
                            active
                              ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                              : "text-muted-foreground hover:text-title"
                          )}
                        >
                          {tab.label}
                        </button>
                      )
                    })}
                  </div>
                </div>

                {/* TAB A: SUBTASKS — Ultra-clean Linear checklist directly on white canvas */}
                {leftSection === "tasks" && (
                  <div className="space-y-3">
                    <ul role="list" className="divide-y divide-border/50">
                      {activeCase.tasks.map((task) => {
                        const isServerTask = isServerCase && /^\d+$/.test(task.id)
                        const matchedHandover = isServerTask
                          ? handoverByTicketId.get(Number(task.id))
                          : undefined
                        const authoritativeStatus =
                          matchedHandover?.status ??
                          task.rawStatus ??
                          (task.done ? "proven" : "open")
                        const isTaskDone = isServerTask
                          ? isHandoverCompletedStatus(authoritativeStatus) ||
                            authoritativeStatus === "decided" ||
                            task.done
                          : task.done

                        return (
                          <li
                            key={task.id}
                            className="flex items-start gap-3 py-3 first:pt-1"
                          >
                            <Checkbox
                              id={`issue-task-${task.id}`}
                              checked={isTaskDone}
                              disabled={isServerTask}
                              onCheckedChange={() => {
                                if (isServerTask) return
                                toggleCaseTask(activeCase.id, task.id)
                              }}
                              className="mt-0.5"
                            />
                            <label
                              htmlFor={`issue-task-${task.id}`}
                              className={cn(
                                "min-w-0 flex-1",
                                isServerTask ? "cursor-default" : "cursor-pointer"
                              )}
                            >
                              <div className="flex flex-wrap items-center gap-2">
                                <p
                                  className={cn(
                                    "text-sm leading-snug",
                                    isTaskDone
                                      ? "text-faint line-through"
                                      : "font-medium text-title"
                                  )}
                                >
                                  {task.title}
                                </p>
                                {isServerTask && (
                                  <Badge
                                    variant={isTaskDone ? "success" : "secondary"}
                                    className="rounded-md font-mono text-[10px]"
                                  >
                                    {task.ticketType === "handover" || matchedHandover
                                      ? `handover · ${authoritativeStatus}`
                                      : authoritativeStatus}
                                  </Badge>
                                )}
                              </div>
                              <p className="mt-0.5 text-xs text-muted-foreground">
                                {task.team}
                                {task.assignee ? ` · ${task.assignee}` : ""}
                                {task.dueLabel ? (
                                  <>
                                    {" "}
                                    ·{" "}
                                    <span className="font-mono text-faint tabular-nums">
                                      {task.dueLabel}
                                    </span>
                                  </>
                                ) : null}
                                {isServerTask &&
                                !isTaskDone &&
                                (task.ticketType === "handover" || matchedHandover)
                                  ? " · Complete in Staff Handover above"
                                  : ""}
                              </p>
                            </label>
                          </li>
                        )
                      })}
                    </ul>

                    <form
                      onSubmit={handleAddSubtask}
                      className="flex flex-col gap-2 pt-1 sm:flex-row sm:items-center"
                    >
                      <Input
                        value={newTaskTitle}
                        onChange={(e) => setNewTaskTitle(e.target.value)}
                        placeholder="Add subtask…"
                        aria-label="Add subtask"
                        enterKeyHint="done"
                        className="h-9 flex-1 rounded-lg bg-panel text-base focus-visible:bg-background sm:h-8 sm:text-sm"
                      />
                      <div className="flex items-center gap-2">
                        <NativeSelect
                          size="sm"
                          value={newTaskTeam}
                          onChange={(e) => setNewTaskTeam(e.target.value as TeamName)}
                          aria-label="Subtask team"
                          className="min-w-0 flex-1 rounded-lg bg-panel [&_select]:max-sm:text-base sm:w-40 sm:flex-none"
                        >
                          {ADMIN_TEAMS.map((team) => (
                            <NativeSelectOption key={team} value={team}>
                              {team}
                            </NativeSelectOption>
                          ))}
                        </NativeSelect>
                        <Button
                          type="submit"
                          variant="tactile-soft"
                          size="sm"
                          disabled={!newTaskTitle.trim()}
                          className="shrink-0"
                        >
                          <PlusIcon className="size-3.5" />
                          Add
                        </Button>
                      </div>
                    </form>

                    {activeCase.safetyChecks.length > 0 && (
                      <div className="border-t border-border/60 pt-4">
                        <p className="mb-2 font-mono text-[11px] uppercase tracking-wide text-faint">
                          Playbook notes
                        </p>
                        <ul role="list" className="space-y-1 text-xs text-muted-foreground">
                          {activeCase.safetyChecks.map((rule, i) => (
                            <li key={i}>• {rule}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}

                {/* TAB B: INVESTIGATE — Structured key-value dossier + live actions (zero box soup) */}
                {leftSection === "investigate" && (
                  <div className="space-y-6">
                    {/* Quick Investigation Actions */}
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="sm"
                        onClick={() => askAgent("Check relocation units")}
                      >
                        Find backup units
                      </Button>
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="sm"
                        onClick={() => askAgent("Review approvals & refund")}
                      >
                        Check policy &amp; refund
                      </Button>
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="sm"
                        onClick={() => askAgent("Check lock & field jobs")}
                      >
                        Audit locks &amp; jobs
                      </Button>
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="sm"
                        onClick={() => {
                          reassignCaseTeam(activeCase.id, "Property Management")
                          recordCaseDecision(activeCase.id, "Escalated to Property Management")
                        }}
                      >
                        Escalate to PM
                      </Button>
                    </div>

                    {/* Stay & Property Details */}
                    {primaryUnit && (
                      <div className="flex items-center gap-3.5 border-t border-border/60 pt-4">
                        <img
                          src={getUnitPhotos(primaryUnit.resourceId)[0]}
                          alt={primaryUnit.name}
                          className="h-14 w-20 shrink-0 rounded-lg object-cover"
                        />
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <p className="truncate text-sm font-semibold text-title">
                            {primaryUnit.name}
                          </p>
                          <p className="text-xs text-muted-foreground">
                            {primaryUnit.propertyName} · {primaryUnit.city} · Floor{" "}
                            {primaryUnit.floor} · Max {primaryUnit.maxOccupancy} guests
                          </p>
                          {primaryGuest && (
                            <p className="font-mono text-xs text-faint tabular-nums">
                              {primaryGuest.guest.fullName} · {primaryGuest.guest.phone} · €
                              {primaryGuest.totalPrice.toFixed(0)} (
                              {primaryGuest.paymentState.replace("_", " ")})
                            </p>
                          )}
                        </div>
                        {activeAccessCode && (
                          <div className="flex shrink-0 items-center gap-1 rounded-lg bg-panel px-2.5 py-1.5">
                            <span className="font-mono text-xs font-semibold text-title tabular-nums">
                              {activeAccessCode.code}
                            </span>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-xs"
                              aria-label="Copy door code"
                              onClick={() => handleCopyCode(activeAccessCode.code)}
                            >
                              {copiedCode === activeAccessCode.code ? (
                                <CheckIcon className="size-3 text-success" />
                              ) : (
                                <CopyIcon className="size-3" />
                              )}
                            </Button>
                          </div>
                        )}
                      </div>
                    )}

                    {/* Smart Locks */}
                    {linkedLocks.length > 0 && (
                      <div className="space-y-2 border-t border-border/60 pt-4">
                        <p className="font-mono text-[11px] uppercase tracking-wide text-faint">
                          Smart Locks
                        </p>
                        <div className="divide-y divide-border/50">
                          {linkedLocks.map((lock) => {
                            const isLow = lock.batteryLevel !== null && lock.batteryLevel <= 15
                            const fb = unlockFeedback[lock.resourceId]
                            return (
                              <div
                                key={lock.resourceId}
                                className="flex items-center justify-between gap-3 py-2.5"
                              >
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <span className="text-sm font-medium text-title">
                                      {lock.name}
                                    </span>
                                    {lock.batteryLevel !== null ? (
                                      <Badge
                                        variant={isLow ? "destructive" : "secondary"}
                                        className="rounded-md font-mono text-[10px]"
                                      >
                                        {lock.batteryLevel}%
                                      </Badge>
                                    ) : (
                                      <Badge variant="outline" className="rounded-md text-[10px]">
                                        Wired
                                      </Badge>
                                    )}
                                  </div>
                                  <p className="text-xs text-muted-foreground">
                                    {fb ? fb.message : `${lock.status} · Seen ${formatTimeShort(lock.lastSeenAt)}`}
                                  </p>
                                </div>
                                <Button
                                  type="button"
                                  variant="tactile-soft"
                                  size="xs"
                                  onClick={() => {
                                    const res = triggerRemoteUnlock(lock.resourceId)
                                    setUnlockFeedback((prev) => ({
                                      ...prev,
                                      [lock.resourceId]: res,
                                    }))
                                  }}
                                >
                                  <BoltIcon className="size-3" />
                                  Unlock
                                </Button>
                              </div>
                            )
                          })}
                        </div>
                      </div>
                    )}

                    {/* Related Field Jobs */}
                    {linkedJobs.length > 0 && (
                      <div className="space-y-2 border-t border-border/60 pt-4">
                        <p className="font-mono text-[11px] uppercase tracking-wide text-faint">
                          Field Jobs
                        </p>
                        <div className="divide-y divide-border/50">
                          {linkedJobs.slice(0, 3).map((job) => (
                            <div
                              key={job.jobId}
                              className="flex items-center justify-between gap-3 py-2.5"
                            >
                              <div className="min-w-0">
                                <p className="truncate text-sm font-medium text-title">
                                  #{job.jobId} · {job.name}
                                </p>
                                <p className="text-xs text-muted-foreground">
                                  {job.department} · {job.scheduledDate ?? "Unscheduled"}{" "}
                                  {job.scheduledTime ?? ""} · {job.assignees.join(", ") || "TBD"}
                                </p>
                              </div>
                              {job.status === "finished" ? (
                                <Badge variant="success" className="rounded-md">
                                  Finished
                                </Badge>
                              ) : (
                                <Button
                                  type="button"
                                  variant="tactile-soft"
                                  size="xs"
                                  onClick={() => completeJob(job.jobId)}
                                >
                                  Mark done
                                </Button>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Ops Emails & Knowledge */}
                    {(linkedEmails.length > 0 || linkedKnowledge.length > 0) && (
                      <div className="space-y-2.5 border-t border-border/60 pt-4">
                        <p className="font-mono text-[11px] uppercase tracking-wide text-faint">
                          Related Emails &amp; Knowledge
                        </p>
                        {linkedEmails.slice(0, 2).map((mail) => (
                          <div key={mail.id} className="space-y-1 rounded-xl bg-panel p-3.5">
                            <div className="flex items-baseline justify-between gap-2">
                              <p className="truncate text-xs font-semibold text-title">
                                {mail.subject}
                              </p>
                              <span className="shrink-0 font-mono text-[11px] text-faint">
                                {formatTimeShort(mail.receivedAt)}
                              </span>
                            </div>
                            <p className="line-clamp-2 text-xs text-muted-foreground">{mail.body}</p>
                          </div>
                        ))}
                        {linkedKnowledge.slice(0, 2).map((kb) => (
                          <div key={kb.resourceId} className="space-y-1 rounded-xl bg-panel p-3.5">
                            <p className="text-xs font-semibold text-title">{kb.title}</p>
                            <p className="line-clamp-2 text-xs text-muted-foreground">
                              {kb.bodyMarkdown}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* TAB C: TIMELINE */}
                {leftSection === "timeline" && (
                  <div className="space-y-4">
                    {linkedSituation && (
                      <div className="flex items-center justify-between gap-3 rounded-xl bg-brand-muted px-4 py-3">
                        <p className="min-w-0 text-xs text-title">
                          {nextScriptedEvent
                            ? `Next @ ${formatTimeShort(nextScriptedEvent.at)}: ${nextScriptedEvent.text}`
                            : "All post-10:00 events replayed."}
                        </p>
                        <Button
                          type="button"
                          variant="tactile-soft"
                          size="xs"
                          disabled={!nextScriptedEvent}
                          onClick={() => simulateNextEvent(activeCase.id)}
                          className="shrink-0"
                        >
                          Simulate ({remainingEvents})
                        </Button>
                      </div>
                    )}

                    <ol className="space-y-3 border-l border-border pl-4">
                      {activeCase.timeline.map((evt) => (
                        <li key={evt.id} className="relative space-y-0.5">
                          <span
                            aria-hidden="true"
                            className={cn(
                              "absolute top-1.5 -left-[20.5px] size-2 rounded-full ring-2 ring-background",
                              evt.kind === "comment" ? "bg-title" : "bg-foreground/30"
                            )}
                          />
                          <div className="flex items-baseline justify-between gap-2">
                            <div className="flex items-center gap-1.5">
                              <span className="text-xs font-semibold text-title">{evt.actor}</span>
                              {evt.kind === "comment" && (
                                <Badge variant="secondary" className="h-4 rounded-md px-1.5 text-[10px]">
                                  Comment
                                </Badge>
                              )}
                            </div>
                            <span className="font-mono text-[11px] text-faint tabular-nums">
                              {evt.at}
                            </span>
                          </div>
                          <p className="whitespace-pre-wrap text-xs leading-relaxed text-muted-foreground">
                            {evt.text}
                          </p>
                        </li>
                      ))}
                    </ol>
                  </div>
                )}
              </div>

              {/* 6. INTERNAL COMMENTS — Single-surface Linear composer (zero box-inside-box!) */}
              <section
                aria-labelledby="issue-comments-heading"
                className="space-y-3 border-t border-border/60 pt-5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <h2
                      id="issue-comments-heading"
                      className="text-sm font-semibold text-title"
                    >
                      Comments
                    </h2>
                    {internalComments.length > 0 && (
                      <span className="rounded-md bg-panel px-1.5 py-0.5 font-mono text-[11px] font-medium text-muted-foreground tabular-nums">
                        {internalComments.length}
                      </span>
                    )}
                  </div>
                  <span className="text-xs text-faint">Internal only</span>
                </div>

                {internalComments.length > 0 && (
                  <ul role="list" className="divide-y divide-border/50">
                    {internalComments.map((cmt) => {
                      const initials = cmt.actor
                        .split(" ")
                        .map((part) => part[0])
                        .join("")
                        .slice(0, 2)
                        .toUpperCase()
                      return (
                        <li key={cmt.id} className="flex items-start gap-3 py-3 first:pt-1">
                          <span className="mt-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-md bg-panel font-mono text-[10px] font-semibold text-title">
                            {initials}
                          </span>
                          <div className="min-w-0 flex-1 space-y-1.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-xs font-semibold text-title">{cmt.actor}</span>
                              {cmt.role && (
                                <Badge variant="secondary" className="h-4 rounded-md px-1.5 text-[10px] capitalize">
                                  {cmt.role}
                                </Badge>
                              )}
                              {cmt.attachments && cmt.attachments.length > 0 && (
                                <Badge variant="success" className="h-4 rounded-md px-1.5 text-[10px]">
                                  Verified proof · {cmt.attachments.length}
                                </Badge>
                              )}
                              <span className="font-mono text-[11px] text-faint tabular-nums">
                                {cmt.at}
                              </span>
                            </div>
                            <p className="whitespace-pre-wrap text-sm leading-relaxed text-pretty text-foreground">
                              {cmt.text}
                            </p>
                            {cmt.attachments && cmt.attachments.length > 0 && (
                              <div className="space-y-2 pt-1">
                                {cmt.attachments.some((a) => a.kind === "image") && (
                                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                                    {cmt.attachments
                                      .filter((a) => a.kind === "image")
                                      .map((img) => (
                                        <a
                                          key={img.id}
                                          href={img.url}
                                          target="_blank"
                                          rel="noreferrer"
                                          className="overflow-hidden rounded-lg bg-panel ring-1 ring-border/60"
                                        >
                                          <img
                                            src={img.url}
                                            alt={img.filename}
                                            className="aspect-4/3 w-full object-cover"
                                          />
                                        </a>
                                      ))}
                                  </div>
                                )}
                                {cmt.attachments
                                  .filter((a) => a.kind === "audio")
                                  .map((aud) => (
                                    <div
                                      key={aud.id}
                                      className="space-y-1.5 rounded-lg bg-panel p-2.5 ring-1 ring-border/60"
                                    >
                                      <div className="flex items-center gap-1.5 text-[11px] font-medium text-title">
                                        <MicIcon className="size-3.5 text-muted-foreground" />
                                        <span>{aud.filename}</span>
                                      </div>
                                      <audio controls src={aud.url} className="h-8 w-full" />
                                      {aud.transcript && (
                                        <p className="rounded-md bg-background px-2.5 py-1.5 text-xs text-muted-foreground">
                                          <span className="font-semibold text-title">Transcript: </span>
                                          {aud.transcript}
                                        </p>
                                      )}
                                    </div>
                                  ))}
                                {cmt.attachments
                                  .filter((a) => a.kind === "video")
                                  .map((vid) => (
                                    <div
                                      key={vid.id}
                                      className="space-y-1 overflow-hidden rounded-lg bg-panel p-2 ring-1 ring-border/60"
                                    >
                                      <video
                                        controls
                                        playsInline
                                        src={vid.url}
                                        className="aspect-video w-full rounded-md bg-foreground/90 object-cover"
                                      />
                                      <p className="px-1 font-mono text-[11px] text-faint">
                                        {vid.filename}
                                      </p>
                                    </div>
                                  ))}
                              </div>
                            )}
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                )}

                <form
                  onSubmit={handlePostComment}
                  className="overflow-hidden rounded-xl bg-panel ring-1 ring-border/70 focus-within:bg-background focus-within:ring-foreground/25"
                >
                  <textarea
                    name="caseComment"
                    value={commentDraft}
                    onChange={(e) => setCommentDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                        e.preventDefault()
                        handlePostComment()
                      }
                    }}
                    rows={2}
                    placeholder="Leave an internal comment…"
                    aria-label="Add internal comment"
                    enterKeyHint="send"
                    className="field-sizing-content min-h-14 w-full resize-none border-0 bg-transparent px-3.5 pt-3 pb-1.5 text-base leading-relaxed text-foreground outline-none placeholder:text-faint sm:text-sm"
                  />
                  <div className="flex items-center justify-between gap-2 px-3 pb-2.5 pt-1">
                    <span className="hidden font-mono text-[11px] text-faint sm:inline">
                      ⌘↵ to post
                    </span>
                    <Button
                      type="submit"
                      variant={commentDraft.trim() ? "brand" : "tactile-soft"}
                      size="sm"
                      disabled={!commentDraft.trim()}
                      className="ml-auto"
                    >
                      <SendIcon className="size-3.5 shrink-0" />
                      <span>Comment</span>
                    </Button>
                  </div>
                </form>
              </section>
            </div>
          </main>

          {/* ── RIGHT LAYER: DISTINCT SOLID bg-panel COMMUNICATION PANEL (5 cols) ── */}
          <aside
            aria-label="Guest chat and AI agent"
            className={cn(
              "min-h-0 min-w-0 flex-col overflow-hidden border-border/70 bg-panel lg:col-span-5 lg:flex lg:border-l",
              mobilePane === "issue" ? "hidden lg:flex" : "flex"
            )}
          >
            {/* Clean Single-Row Mode Switch: Guest Chat vs AI Agent (Full 100% height each — zero squished split!) */}
            <div className="hidden shrink-0 items-center justify-between gap-3 border-b border-border/70 bg-panel px-4 py-2.5 lg:flex">
              <div
                role="tablist"
                aria-label="Conversation mode"
                className="inline-flex items-center gap-0.5 rounded-lg bg-chip p-1"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightPane === "guest"}
                  onClick={() => setRightPane("guest")}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-3 py-1 text-xs font-medium outline-none transition-transform duration-150 ease-out motion-safe:active:scale-[0.97]",
                    rightPane === "guest"
                      ? "bg-background text-title ring-1 ring-border/70"
                      : "text-muted-foreground hover:text-title"
                  )}
                >
                  <MailIcon className="size-3.5 shrink-0" />
                  <span>Guest Chat</span>
                  {linkedConversation && (
                    <span className="font-mono text-[10px] text-faint tabular-nums">
                      {linkedConversation.messages.length}
                    </span>
                  )}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightPane === "agent"}
                  onClick={() => setRightPane("agent")}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-3 py-1 text-xs font-medium outline-none transition-transform duration-150 ease-out motion-safe:active:scale-[0.97]",
                    rightPane === "agent"
                      ? "bg-background text-title ring-1 ring-border/70"
                      : "text-muted-foreground hover:text-title"
                  )}
                >
                  <SparklesIcon className="size-3.5 shrink-0" />
                  <span>AI Agent</span>
                </button>
              </div>

              {rightPane === "guest" && linkedConversation && (
                <div className="flex min-w-0 items-center gap-2">
                  {isServerCase && linkedConversation.speaker === "human_staff" && (
                    <button
                      type="button"
                      disabled={isReleasingToAi}
                      onClick={() => void handleReleaseCaseToAi()}
                      className="inline-flex shrink-0 items-center gap-1 rounded-full bg-chip px-2 py-0.5 text-[11px] font-medium text-muted-foreground ring-1 ring-border/70 transition-colors hover:bg-background hover:text-title focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
                      title="Resume Arbio AI replies on this guest thread"
                    >
                      <SparklesIcon className="size-3 shrink-0" />
                      <span>{isReleasingToAi ? "Resuming…" : "AI paused · Resume"}</span>
                    </button>
                  )}
                  <span className="truncate font-mono text-[11px] text-faint">
                    {formatChannelName(linkedConversation.channel)} ·{" "}
                    {primaryGuest?.guest?.preferredLanguage?.toUpperCase() ?? "EN"}
                  </span>
                </div>
              )}
              {rightPane === "agent" && (
                <span className="font-mono text-[11px] text-faint">Live context</span>
              )}
            </div>

            {/* Guest Chat View (100% full height) */}
            <div
              className={cn(
                "min-h-0 flex-1 flex-col overflow-hidden",
                mobilePane === "guest" ? "flex" : "hidden",
                rightPane === "guest" ? "lg:flex" : "lg:hidden"
              )}
            >
              {linkedConversation ? (
                <>
                  <div
                    ref={guestScrollRef}
                    className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-y-contain px-4 py-4 sm:px-5"
                  >
                    {linkedConversation.messages.map((msg) => {
                      const isGuest = msg.isIncoming
                      const isAuto =
                        msg.sentBy === "Auto-reply" ||
                        msg.sentBy === "Arbio (automatic message)" ||
                        msg.sentBy === "Arbio AI Concierge"
                      return (
                        <div
                          key={msg.id}
                          className={cn(
                            "flex flex-col gap-1",
                            isGuest ? "items-start" : "items-end"
                          )}
                        >
                          <div className="flex items-center gap-1.5 px-1 text-[11px] text-faint">
                            <span className="font-medium text-muted-foreground">
                              {isGuest ? linkedConversation.recipientName : (msg.sentBy ?? "Arbio")}
                            </span>
                            {isAuto && (
                              <span className="rounded-sm bg-chip px-1 font-mono text-[9.5px] uppercase">
                                auto
                              </span>
                            )}
                            <span className="font-mono tabular-nums">
                              {formatTimeShort(msg.sentAt)}
                            </span>
                          </div>
                          <div
                            className={cn(
                              "max-w-[88%] rounded-xl px-3.5 py-2.5 text-sm leading-relaxed text-pretty",
                              isGuest
                                ? "bg-background text-foreground"
                                : isAuto
                                  ? "bg-chip text-foreground"
                                  : "bg-primary text-primary-foreground"
                            )}
                          >
                            {msg.body}
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  {/* Single-surface Guest Composer */}
                  <div className="shrink-0 border-t border-border/70 bg-panel px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-5">
                    <form
                      onSubmit={handleSendGuestReply}
                      className="overflow-hidden rounded-xl bg-background ring-1 ring-border/70 focus-within:ring-foreground/25"
                    >
                      <textarea
                        name="guestReply"
                        value={guestReplyDraft}
                        onChange={(e) => setGuestReplyDraft(e.target.value)}
                        onKeyDown={(e) => {
                          if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                            e.preventDefault()
                            if (guestReplyDraft.trim()) {
                              sendAgentMessage(linkedConversation.id, guestReplyDraft)
                              setGuestReplyDraft("")
                            }
                          }
                        }}
                        rows={2}
                        placeholder={`Reply to ${linkedConversation.recipientName}…`}
                        aria-label="Reply to guest"
                        enterKeyHint="send"
                        className="field-sizing-content min-h-14 w-full resize-none border-0 bg-transparent px-3.5 pt-3 pb-1.5 text-base leading-relaxed text-foreground outline-none placeholder:text-faint sm:text-sm"
                      />
                      <div className="flex items-center justify-between gap-2 px-2.5 pb-2 pt-1">
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setGuestReplyDraft(activeCase.aiDraftReply)}
                          className="text-muted-foreground hover:text-title"
                        >
                          <SparklesIcon className="size-3.5 shrink-0" />
                          <span>Insert AI Draft</span>
                        </Button>

                        <Button
                          type="submit"
                          variant={guestReplyDraft.trim() ? "brand" : "tactile-soft"}
                          size="sm"
                          disabled={!guestReplyDraft.trim()}
                        >
                          <SendIcon className="size-3.5 shrink-0" />
                          <span>Send</span>
                        </Button>
                      </div>
                    </form>
                  </div>
                </>
              ) : (
                <div className="flex flex-1 flex-col items-center justify-center gap-2.5 p-8 text-center">
                  <MailIcon className="size-5 text-faint" />
                  <p className="text-sm font-medium text-title">No guest messages yet</p>
                  <p className="max-w-xs text-xs text-pretty text-muted-foreground">
                    Switch to the AI Agent to investigate or draft proactive outreach.
                  </p>
                  <Button
                    type="button"
                    variant="tactile-soft"
                    size="sm"
                    onClick={() => {
                      setRightPane("agent")
                      setMobilePane("agent")
                    }}
                  >
                    <SparklesIcon className="size-3.5 shrink-0" />
                    Open AI Agent
                  </Button>
                </div>
              )}
            </div>

            {/* AI Agent View (100% full height, with pinned latest guest message bar!) */}
            <div
              className={cn(
                "min-h-0 min-w-0 flex-1 flex-col overflow-hidden",
                mobilePane === "agent" ? "flex" : "hidden",
                rightPane === "agent" ? "lg:flex" : "lg:hidden"
              )}
            >
              {isServerCase ? (
                activeOperatorActor ? (
                  <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-y-contain p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
                    <div className="space-y-1.5 rounded-xl border border-border/70 bg-background px-3 py-2.5">
                      <label
                        htmlFor={`task-operator-select-${activeCase.id}`}
                        className="block text-xs font-medium text-muted-foreground"
                      >
                        Acting operator
                      </label>
                      <NativeSelect
                        id={`task-operator-select-${activeCase.id}`}
                        size="sm"
                        aria-label="Acting operator for private chat"
                        value={activeOperatorActor.sub}
                        disabled={adminPersonas.length === 0}
                        onChange={(e) => setOperatorSub(e.target.value)}
                        className="w-full min-w-0 rounded-lg bg-panel [&_select]:min-h-9 [&_select]:sm:min-h-8 [&_select]:max-sm:text-base"
                      >
                        {adminPersonas.map((persona) => (
                          <NativeSelectOption key={persona.claims.sub} value={persona.claims.sub}>
                            {persona.label || persona.claims.name || persona.claims.sub}
                          </NativeSelectOption>
                        ))}
                      </NativeSelect>
                    </div>
                    <OperatorChatPanel
                      key={`${activeOperatorActor.sub}:${activeCase.id}`}
                      caseId={Number(activeCase.id)}
                      actor={activeOperatorActor}
                      onPlanUpdated={handleOperatorPlanUpdated}
                    />
                  </div>
                ) : (
                  <p className="p-3 text-sm text-muted-foreground">
                    An operator account is required for private chat.
                  </p>
                )
              ) : (
                <TaskAiChat
                  activeCase={activeCase}
                  conversation={linkedConversation}
                  messagesByCase={messagesByCase}
                  onUpdateMessages={handleUpdateMessages}
                  executedActionIds={executedActionIds}
                  onMarkActionExecuted={handleMarkActionExecuted}
                  onLoadDraftToGuest={handleLoadDraftToGuest}
                  onSwitchToGuest={() => {
                    setRightPane("guest")
                    setMobilePane("guest")
                  }}
                />
              )}
            </div>
          </aside>
        </div>
      </DialogContent>
    </Dialog>
  )
}
