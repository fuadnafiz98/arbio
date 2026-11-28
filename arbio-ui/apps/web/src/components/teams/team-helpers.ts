import type {
  ArbioUnit,
  CaseRecord,
  Conversation,
  FieldJob,
  KnowledgeEntry,
  OwnerApproval,
  PersonRecord,
  Reservation,
  SmartLockDevice,
  TeamName,
} from "@/data/types"

export type TeamsRouteId =
  | "dashboard"
  | "board"
  | "calendar"
  | "technician"
  | "cleaner"
  | "approvals"

export interface TeamNotification {
  id: string
  title: string
  body: string
  timeLabel: string
  severity: "urgent" | "warning" | "info" | "success"
  category: "urgent" | "approval" | "field" | "guest" | "system"
  unitName?: string
  city?: string
  caseId?: string
  jobId?: number
  approvalId?: string
  targetHref: string
  actionLabel?: string
  unread: boolean
}

export interface TaskAiAction {
  id: string
  label: string
  kind: "record_decision" | "add_task" | "escalate" | "send_guest_draft" | "mark_resolved" | "open_approvals"
  payload?: string
  team?: TeamName
}

export interface TaskAiMessage {
  id: string
  role: "agent" | "user"
  body: string
  at: string
  actions?: TaskAiAction[]
}

export const TEAMS_TABS: readonly {
  id: TeamsRouteId
  label: string
  shortLabel: string
  href: string
}[] = [
  { id: "dashboard", label: "Dashboard", shortLabel: "Home", href: "/teams/dashboard" },
  { id: "board", label: "Task Board", shortLabel: "Board", href: "/teams/board" },
  { id: "calendar", label: "Calendar", shortLabel: "Cal", href: "/teams/calendar" },
  { id: "technician", label: "Technician", shortLabel: "Tech", href: "/teams/technician" },
  { id: "cleaner", label: "Cleaner", shortLabel: "Clean", href: "/teams/cleaner" },
  { id: "approvals", label: "Approvals", shortLabel: "Approve", href: "/teams/approvals" },
] as const

export function formatEur(amount: number): string {
  return new Intl.NumberFormat("de-DE", {
    style: "currency",
    currency: "EUR",
    maximumFractionDigits: 0,
  }).format(amount)
}

export function formatUnitAddress(unit?: ArbioUnit): string {
  if (!unit) return ""
  if (typeof unit.address === "string") return unit.address
  const parts = [unit.address.street, unit.address.zipCode, unit.address.city].filter(Boolean)
  return parts.join(", ")
}

export function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return "AR"
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase()
}

export function buildTeamNotifications(input: {
  cases: CaseRecord[]
  jobs: FieldJob[]
  ownerApprovals: OwnerApproval[]
  smartLocks: SmartLockDevice[]
  units: ArbioUnit[]
  conversations: Conversation[]
}): TeamNotification[] {
  const { cases, jobs, ownerApprovals, smartLocks, units, conversations } = input
  const list: TeamNotification[] = []

  // 1. Critical smart lock battery alerts
  for (const lock of smartLocks) {
    if (lock.batteryLevel !== null && lock.batteryLevel <= 15) {
      const unit = units.find((u) => u.lockIds.includes(lock.resourceId))
      list.push({
        id: `notif-lock-${lock.resourceId}`,
        title: `Smart lock at ${lock.batteryLevel}% — ${unit?.name ?? lock.name}`,
        body: "Guest arrives at 23:30 tonight. Swap 4× AA batteries before 18:00 to avoid lockout.",
        timeLabel: "09:58",
        severity: "urgent",
        category: "field",
        unitName: unit?.name ?? lock.name,
        city: unit?.city ?? "Berlin",
        caseId: "CAS-02",
        targetHref: "/teams/technician",
        actionLabel: "Open tech job",
        unread: true,
      })
    }
  }

  // 2. Pending high-impact owner / budget approvals
  for (const app of ownerApprovals) {
    if (app.status !== "pending") continue
    list.push({
      id: `notif-app-${app.id}`,
      title: `Approval needed: ${app.title} (${formatEur(app.amountEur)})`,
      body: `${app.unitName} · ${app.vendor} · Above ${formatEur(app.budgetLimitEur)} auto-limit.`,
      timeLabel: app.createdAt.slice(11, 16) || "09:50",
      severity: app.amountEur >= 500 || app.caseId === "CAS-01" ? "urgent" : "warning",
      category: "approval",
      unitName: app.unitName,
      city: app.propertyName.includes("Vienna") ? "Vienna" : "Berlin",
      caseId: app.caseId,
      approvalId: app.id,
      targetHref: "/teams/approvals",
      actionLabel: "Review & approve",
      unread: true,
    })
  }

  // 3. Urgent open cases
  for (const cs of cases) {
    if (cs.status === "resolved") continue
    if (cs.priority === "urgent") {
      const unit = units.find((u) => cs.unitResourceIds.includes(u.resourceId))
      list.push({
        id: `notif-case-${cs.id}`,
        title: `${cs.id} · ${cs.title}`,
        body: cs.contradiction ?? cs.aiNextMove,
        timeLabel: cs.timeline[cs.timeline.length - 1]?.at ?? "10:00",
        severity: "urgent",
        category: "urgent",
        unitName: unit?.name,
        city: cs.city,
        caseId: cs.id,
        targetHref: `/teams/board#${cs.id}`,
        actionLabel: "Open task",
        unread: true,
      })
    }
  }

  // 4. Blocked field jobs
  for (const job of jobs) {
    if (job.status === "blocked") {
      const unit = units.find((u) => u.resourceId === job.unitResourceId)
      list.push({
        id: `notif-job-blk-${job.jobId}`,
        title: `Field blocker on #${job.jobId} · ${unit?.name ?? job.name}`,
        body: job.blocker ?? "Field partner flagged an access or parts blocker.",
        timeLabel: "Just now",
        severity: "urgent",
        category: "field",
        unitName: unit?.name,
        city: unit?.city,
        jobId: job.jobId,
        targetHref: job.department === "housekeeping" ? "/teams/cleaner" : "/teams/technician",
        actionLabel: "Inspect job",
        unread: true,
      })
    }
  }

  // 5. High-priority contradictions (non-urgent)
  for (const cs of cases) {
    if (cs.status === "resolved" || cs.priority === "urgent" || !cs.contradiction) continue
    const unit = units.find((u) => cs.unitResourceIds.includes(u.resourceId))
    list.push({
      id: `notif-contra-${cs.id}`,
      title: `Data conflict flagged · ${cs.id}`,
      body: cs.contradiction,
      timeLabel: cs.timeline[cs.timeline.length - 1]?.at ?? "09:55",
      severity: "warning",
      category: "system",
      unitName: unit?.name,
      city: cs.city,
      caseId: cs.id,
      targetHref: `/teams/board#${cs.id}`,
      actionLabel: "Inspect task",
      unread: true,
    })
  }

  // 6. Unread guest threads summary
  const unreadThreads = conversations.filter((c) => c.hasUnreadMessages)
  if (unreadThreads.length > 0) {
    list.push({
      id: "notif-unread-guests",
      title: `${unreadThreads.length} guests waiting on a reply`,
      body: unreadThreads
        .slice(0, 3)
        .map((c) => c.recipientName)
        .join(", "),
      timeLabel: "Live",
      severity: "info",
      category: "guest",
      targetHref: "/inbox",
      actionLabel: "Open inbox",
      unread: true,
    })
  }

  // Sort urgent first, then warning, then info
  const rank = { urgent: 0, warning: 1, info: 2, success: 3 }
  return list.sort((a, b) => rank[a.severity] - rank[b.severity])
}

export function generateTaskAiReply(
  cs: CaseRecord,
  prompt: string,
  ctx: {
    units: ArbioUnit[]
    reservations: Reservation[]
    smartLocks: SmartLockDevice[]
    jobs: FieldJob[]
    ownerApprovals: OwnerApproval[]
    people: PersonRecord[]
    knowledge: KnowledgeEntry[]
    cases?: CaseRecord[]
  }
): Omit<TaskAiMessage, "id" | "role" | "at"> {
  const lower = prompt.toLowerCase()
  const linkedUnits = ctx.units.filter((u) => cs.unitResourceIds.includes(u.resourceId))
  const primaryUnit = linkedUnits[0]
  const linkedReservations = ctx.reservations.filter((r) =>
    cs.reservationResourceIds.includes(r.resourceId)
  )
  const primaryGuest = linkedReservations[0]?.guest.fullName ?? "the guest"
  const linkedApprovals = ctx.ownerApprovals.filter((a) => a.caseId === cs.id)
  const pendingApproval = linkedApprovals.find((a) => a.status === "pending")
  const linkedLocks = ctx.smartLocks.filter((l) =>
    linkedUnits.some((u) => u.lockIds.includes(l.resourceId))
  )

  if (lower.includes("draft") || lower.includes("reply") || lower.includes("message") || lower.includes("guest")) {
    return {
      body: `Here is a calm, policy-safe update for ${primaryGuest}:\n\n"${cs.aiDraftReply}"\n\nSafety check: ${cs.safetyChecks[0] ?? "Confirm fix before closing the case."}`,
      actions: [
        {
          id: `act-draft-${Date.now()}`,
          label: "Send draft to guest",
          kind: "send_guest_draft",
          payload: cs.aiDraftReply,
        },
        {
          id: `act-log-${Date.now() + 1}`,
          label: "Log guest update decision",
          kind: "record_decision",
          payload: `Approved AI guest update for ${primaryGuest}`,
        },
      ],
    }
  }

  if (lower.includes("rule") || lower.includes("playbook") || lower.includes("policy") || lower.includes("sla")) {
    const checks = cs.safetyChecks.map((s) => `• ${s}`).join("\n")
    return {
      body: `Arbio Playbook for ${cs.id} (${cs.scope} scope · ${cs.slaLabel}):\n\n${checks}\n\nOwnership rule: ${cs.ownerTeam} owns execution while ${cs.accountableLead} stays accountable for the guest until the fix is confirmed and communicated.`,
      actions: [
        {
          id: `act-rule-${Date.now()}`,
          label: "Add safety follow-up task",
          kind: "add_task",
          payload: cs.safetyChecks[0] ?? "Verify fix and confirm with guest",
          team: cs.ownerTeam,
        },
      ],
    }
  }

  if (lower.includes("backup") || lower.includes("move") || lower.includes("relocat") || lower.includes("unit")) {
    const requiredGuests = linkedReservations.reduce(
      (max, r) => Math.max(max, r.guest.composition.numberOfGuests),
      1
    )
    const activeBlockedUnitIds = new Set<string>()
    for (const otherCase of ctx.cases ?? []) {
      if (otherCase.status === "resolved") continue
      const text = `${otherCase.title} ${otherCase.summary}`.toLowerCase()
      if (
        otherCase.priority === "urgent" &&
        (text.includes("bed bug") ||
          text.includes("pest") ||
          text.includes("mould") ||
          text.includes("mold") ||
          text.includes("no heating") ||
          text.includes("central heating"))
      ) {
        for (const uid of otherCase.unitResourceIds) activeBlockedUnitIds.add(uid)
      }
    }

    const sameCityCandidates = ctx.units
      .filter(
        (u) =>
          u.city === cs.city &&
          !cs.unitResourceIds.includes(u.resourceId) &&
          u.maxOccupancy >= requiredGuests
      )
      .sort((a, b) => {
        const aBlocked = activeBlockedUnitIds.has(a.resourceId) ? 1 : 0
        const bBlocked = activeBlockedUnitIds.has(b.resourceId) ? 1 : 0
        if (aBlocked !== bBlocked) return aBlocked - bBlocked
        const targetBeds = primaryUnit?.bedrooms ?? 1
        const aBedMatch = a.bedrooms >= targetBeds ? 0 : 1
        const bBedMatch = b.bedrooms >= targetBeds ? 0 : 1
        if (aBedMatch !== bBedMatch) return aBedMatch - bBedMatch
        return a.maxOccupancy - b.maxOccupancy
      })
      .slice(0, 3)

    const unitLines = sameCityCandidates
      .map((u) => {
        const flag = activeBlockedUnitIds.has(u.resourceId) ? " · verify active alert first" : ""
        return `• ${u.name} (${u.bedrooms} BR, fits up to ${u.maxOccupancy} guests, ${u.propertyName}${flag})`
      })
      .join("\n")

    const topUnit = sameCityCandidates[0]
    return {
      body: `Relocation check for ${cs.city} (party of ${requiredGuests} ${requiredGuests === 1 ? "guest" : "guests"} — always hold BEFORE telling the guest):\n\n${unitLines || `• No spare ${cs.city} units currently fit ${requiredGuests} guests — check Central Ops for external partner or hotel fallback.`}\n\nReminder: Manual moves stop automatic check-in messages, so schedule check-in details manually once confirmed.`,
      actions: [
        ...(topUnit
          ? [
              {
                id: `act-hold-${Date.now()}`,
                label: `Hold ${topUnit.name} (up to ${topUnit.maxOccupancy} guests)`,
                kind: "record_decision" as const,
                payload: `Placed temporary hold on ${topUnit.name} (fits ${requiredGuests} guests) via Central Ops`,
              },
            ]
          : []),
        {
          id: `act-task-move-${Date.now() + 1}`,
          label: "Assign move check to Central Ops",
          kind: "add_task",
          payload: `Verify & hold replacement unit (${requiredGuests}+ guests) for ${primaryGuest}`,
          team: "Central Ops",
        },
      ],
    }
  }

  if (lower.includes("approv") || lower.includes("owner") || lower.includes("budget") || lower.includes("cost") || lower.includes("quote")) {
    if (pendingApproval) {
      return {
        body: `Pending approval linked to ${cs.id}:\n• ${pendingApproval.title} — ${formatEur(pendingApproval.amountEur)} (${pendingApproval.vendor})\n• Auto-limit: ${formatEur(pendingApproval.budgetLimitEur)} · Owner: ${pendingApproval.ownerName} (${pendingApproval.ownerContact})\n\nRule: Only Property Management (${pendingApproval.propertyManager}) speaks directly to the owner.`,
        actions: [
          {
            id: `act-open-app-${Date.now()}`,
            label: "Jump to Approvals queue",
            kind: "open_approvals",
          },
          {
            id: `act-dec-app-${Date.now() + 1}`,
            label: "Pre-approve emergency spend",
            kind: "record_decision",
            payload: `Authorized emergency threshold for ${pendingApproval.title} (${formatEur(pendingApproval.amountEur)})`,
          },
        ],
      }
    }
    return {
      body: `No pending owner quote is currently attached to ${cs.id}. Standard weekend rule: Property Management lead on call (${cs.city === "Vienna" ? "Katharina Gruber" : "Sophie Wendt / Jonas Albrecht"}) decides emergency spend within limits, and owners are only contacted by Property Management.`,
      actions: [
        {
          id: `act-dec-spend-${Date.now()}`,
          label: "Record budget authorization",
          kind: "record_decision",
          payload: `Authorized standard spend within PM limit on ${cs.id}`,
        },
      ],
    }
  }

  if (lower.includes("who") || lower.includes("shift") || lower.includes("team") || lower.includes("assign")) {
    const cityKey = cs.city === "Vienna" ? "Wien" : "Berlin"
    const relevantPeople = ctx.people
      .filter((p) => {
        const pCity = typeof p.attributes?.city === "string" ? p.attributes.city : ""
        return (
          (p.type === "Employee" || p.type === "Technician" || p.type === "Cleaner") &&
          (pCity === cityKey || pCity === "Remote" || pCity === "")
        )
      })
      .slice(0, 4)
    const roster = relevantPeople
      .map((p) => `• ${p.name} (${p.description ?? p.type}) — ${String(p.attributes?.availability ?? "On roster")}`)
      .join("\n")
    return {
      body: `Available roster for ${cs.city}:\n\n${roster}`,
      actions: [
        {
          id: `act-esc-${Date.now()}`,
          label: "Escalate to Urgent",
          kind: "escalate",
        },
      ],
    }
  }

  // Default contextual briefing
  const openTasks = cs.tasks.filter((t) => !t.done).length
  const lockNote = linkedLocks.some((l) => l.batteryLevel !== null && l.batteryLevel <= 15)
    ? "\n• Smart lock warning: battery is critical on this unit."
    : ""
  return {
    body: `Recommended next move for ${cs.id} (${primaryUnit?.name ?? cs.city}):\n\n${cs.aiNextMove}${cs.contradiction ? `\n\nWatch out: ${cs.contradiction}` : ""}${lockNote}\n\nOpen work items: ${openTasks}/${cs.tasks.length}.`,
    actions: [
      {
        id: `act-apply-${Date.now()}`,
        label: "Log recommended decision",
        kind: "record_decision",
        payload: cs.aiNextMove.slice(0, 96),
      },
      {
        id: `act-send-${Date.now() + 1}`,
        label: "Send AI draft to guest",
        kind: "send_guest_draft",
        payload: cs.aiDraftReply,
      },
    ],
  }
}
