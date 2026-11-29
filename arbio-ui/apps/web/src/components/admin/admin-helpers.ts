import type {
  AccessCode,
  ArbioUnit,
  CasePriority,
  CaseRecord,
  CaseScope,
  CaseStatus,
  Conversation,
  FieldJob,
  KnowledgeEntry,
  OpsEmail,
  OwnerApproval,
  Reservation,
  SmartLockDevice,
  TeamName,
} from "@/data/types"

export const ADMIN_TEAMS: TeamName[] = [
  "Guest Communication",
  "Property Management",
  "Cleaning Partner",
  "Maintenance",
  "Guest Experience",
  "Central Ops",
  "FinOps",
]

export const CASE_STATUS_COLUMNS: {
  value: CaseStatus
  label: string
  shortLabel: string
  dotClass: string
}[] = [
  { value: "open", label: "Open", shortLabel: "Open", dotClass: "bg-destructive" },
  {
    value: "waiting_team",
    label: "Waiting on Team",
    shortLabel: "Team",
    dotClass: "bg-warning",
  },
  {
    value: "waiting_owner",
    label: "Waiting on Owner",
    shortLabel: "Owner",
    dotClass: "bg-amber-500",
  },
  {
    value: "waiting_guest",
    label: "Waiting on Guest",
    shortLabel: "Guest",
    dotClass: "bg-sky-500",
  },
  { value: "resolved", label: "Resolved", shortLabel: "Done", dotClass: "bg-success" },
]

export const CASE_PRIORITY_META: Record<
  CasePriority,
  {
    label: string
    sla: string
    badgeVariant: "destructive" | "warning" | "secondary" | "outline"
    dotClass: string
    order: number
  }
> = {
  urgent: {
    label: "Urgent",
    sla: "At once",
    badgeVariant: "destructive",
    dotClass: "bg-destructive",
    order: 0,
  },
  high: {
    label: "High",
    sla: "Within 2h",
    badgeVariant: "warning",
    dotClass: "bg-warning",
    order: 1,
  },
  medium: {
    label: "Medium",
    sla: "Same day",
    badgeVariant: "secondary",
    dotClass: "bg-faint",
    order: 2,
  },
  low: {
    label: "Low",
    sla: "Within 24h",
    badgeVariant: "outline",
    dotClass: "bg-border",
    order: 3,
  },
}

export const CASE_SCOPE_META: Record<
  CaseScope,
  { label: string; badgeVariant: "brand" | "secondary" | "outline" }
> = {
  building: { label: "Building", badgeVariant: "brand" },
  unit: { label: "Unit", badgeVariant: "secondary" },
  reservation: { label: "Stay", badgeVariant: "outline" },
}

export const ADMIN_TABS = [
  { id: "dashboard", label: "Dashboard", href: "/admin" },
  { id: "planner", label: "Day Planner", href: "/admin/planner" },
  { id: "tasks", label: "Task Board", href: "/admin/tasks" },
  { id: "approvals", label: "Approvals", href: "/admin/approvals" },
  { id: "operations", label: "Operations", href: "/admin/operations" },
] as const

export type AdminTabId = (typeof ADMIN_TABS)[number]["id"]

export interface AdminNotification {
  id: string
  category: "urgent" | "guest" | "device" | "mail"
  tone: "destructive" | "warning" | "info" | "success"
  title: string
  body: string
  time: string
  city?: string
  href: string
  unread: boolean
  caseId?: string
}

export interface AdminDecision {
  id: string
  caseId: string
  category: "relocation" | "compensation" | "override" | "dispatch"
  title: string
  summary: string
  recommendation: string
  impactLabel: string
  city: string
  unitName: string
  approveLabel: string
  approveOutcome: string
  deferLabel: string
  deferOutcome: string
  team: TeamName
  urgent: boolean
}

export interface AdminAgentAction {
  id: string
  label: string
  description: string
  kind:
    | "send_guest_reply"
    | "add_task"
    | "reassign_team"
    | "update_status"
    | "approve_quote"
    | "unlock_door"
    | "record_decision"
    | "simulate_event"
  payload: {
    text?: string
    team?: TeamName
    status?: CaseStatus
    approvalId?: string
    lockId?: string
    conversationId?: string
  }
}

export interface AdminAgentMessage {
  id: string
  role: "agent" | "admin"
  body: string
  time: string
  actions?: AdminAgentAction[]
}

export function getCaseUnits(cs: CaseRecord, units: ArbioUnit[]): ArbioUnit[] {
  return cs.unitResourceIds
    .map((id) => units.find((u) => u.resourceId === id))
    .filter((u): u is ArbioUnit => Boolean(u))
}

export function getCaseReservations(
  cs: CaseRecord,
  reservations: Reservation[]
): Reservation[] {
  return cs.reservationResourceIds
    .map((id) => reservations.find((r) => r.resourceId === id))
    .filter((r): r is Reservation => Boolean(r))
}

export function formatTimeShort(iso: string): string {
  if (!iso) return "10:00"
  if (!iso.includes("T")) return iso
  const [datePart, timePart] = iso.split("T")
  const time = timePart?.slice(0, 5) ?? ""
  if (datePart === "2026-11-28") return time
  const [, month, day] = datePart.split("-")
  return day && month ? `${day}.${month} ${time}` : time
}

export function buildAdminNotifications({
  cases,
  conversations,
  smartLocks,
  ownerApprovals,
  emails,
  units,
  reservations,
}: {
  cases: CaseRecord[]
  conversations: Conversation[]
  smartLocks: SmartLockDevice[]
  ownerApprovals: OwnerApproval[]
  emails: OpsEmail[]
  units: ArbioUnit[]
  reservations: Reservation[]
}): AdminNotification[] {
  const items: AdminNotification[] = []

  // 1. Critical smart lock batteries
  for (const lock of smartLocks) {
    if (lock.batteryLevel !== null && lock.batteryLevel <= 15) {
      const unit = units.find((u) => u.lockIds.includes(lock.resourceId))
      const linkedCase = cases.find((c) => unit && c.unitResourceIds.includes(unit.resourceId))
      items.push({
        id: `adm-notif-lock-${lock.resourceId}`,
        category: "device",
        tone: "destructive",
        title: `Battery critical · ${lock.name} (${lock.batteryLevel}%)`,
        body: unit
          ? `${unit.name} (${unit.city}) requires 4x AA replacement before tonight's arrival.`
          : "Smart lock battery critically low.",
        time: formatTimeShort(lock.lastSeenAt),
        city: unit?.city,
        href: linkedCase ? `/admin/tasks#${linkedCase.id}` : "/admin/operations",
        unread: true,
        caseId: linkedCase?.id,
      })
    }
  }

  // 2. Urgent open cases with contradictions or high risk
  for (const cs of cases) {
    if (cs.status !== "resolved" && cs.priority === "urgent") {
      const lastEvent = cs.timeline[cs.timeline.length - 1]
      items.push({
        id: `adm-notif-case-${cs.id}`,
        category: "urgent",
        tone: "destructive",
        title: `${cs.id} · ${cs.title}`,
        body: cs.contradiction ?? cs.aiNextMove,
        time: formatTimeShort(lastEvent?.at ?? "10:00"),
        city: cs.city,
        href: `/admin/tasks#${cs.id}`,
        unread: true,
        caseId: cs.id,
      })
    }
  }

  // 3. Pending owner spend approvals
  for (const app of ownerApprovals) {
    if (app.status === "pending") {
      const linkedCase = cases.find((c) => c.id === app.caseId)
      items.push({
        id: `adm-notif-own-${app.id}`,
        category: "mail",
        tone: "warning",
        title: `Approval pending · €${app.amountEur.toLocaleString("de-DE")} (${app.unitName})`,
        body: `${app.title} · Owner: ${app.ownerContact} (threshold €${app.budgetLimitEur}).`,
        time: formatTimeShort(app.createdAt),
        city: linkedCase?.city,
        href: `/admin/approvals`,
        unread: true,
        caseId: app.caseId,
      })
    }
  }

  // 4. Unread guest messages
  for (const conv of conversations) {
    if (!conv.hasUnreadMessages) continue
    const lastMsg = conv.messages[conv.messages.length - 1]
    const rsv = reservations.find((r) => r.resourceId === conv.reservationResourceId)
    const unit = units.find((u) => u.resourceId === rsv?.unitResourceId)
    const linkedCase = cases.find((c) =>
      c.reservationResourceIds.includes(conv.reservationResourceId)
    )
    items.push({
      id: `adm-notif-conv-${conv.id}`,
      category: "guest",
      tone: linkedCase?.priority === "urgent" ? "warning" : "info",
      title: `${conv.recipientName} · ${unit?.name ?? "Guest thread"}`,
      body: lastMsg?.body ?? "Unread guest message waiting for response.",
      time: formatTimeShort(conv.latestActivityAt),
      city: unit?.city,
      href: linkedCase ? `/admin/tasks#${linkedCase.id}` : "/inbox",
      unread: true,
      caseId: linkedCase?.id,
    })
  }

  // 5. Key ops mailbox items
  for (const mail of emails.slice(0, 3)) {
    items.push({
      id: `adm-notif-mail-${mail.id}`,
      category: "mail",
      tone: "info",
      title: mail.subject,
      body: `${mail.from.name} — ${mail.body.slice(0, 110)}…`,
      time: formatTimeShort(mail.receivedAt),
      href: "/admin/tasks",
      unread: !mail.read,
    })
  }

  return items
}

export function buildAdminDecisions(cases: CaseRecord[], units: ArbioUnit[]): AdminDecision[] {
  const unitNameFor = (caseId: string) => {
    const cs = cases.find((c) => c.id === caseId)
    const u = cs ? units.find((unit) => cs.unitResourceIds.includes(unit.resourceId)) : undefined
    return u?.name ?? cs?.city ?? "Arbio unit"
  }

  const all: AdminDecision[] = [
    {
      id: "DEC-01",
      caseId: "CAS-03",
      category: "relocation",
      title: "Approve urgent family relocation (Moreau · asthma & black mould)",
      summary:
        "Moreau family (2 adults, 2 children) reported black mould in Garden Flat 02. Daughter has asthma and coughed all night. Decision promised before 18:00.",
      recommendation:
        "Hold an equal/better 2-bedroom Berlin unit for 28 Nov–2 Dec immediately and block Garden Flat 02 for remediation.",
      impactLabel: "4 nights · Health priority",
      city: "Berlin",
      unitName: unitNameFor("CAS-03"),
      approveLabel: "Approve relocation hold",
      approveOutcome: "Approved relocation hold for Moreau family (4 nights) & blocked Garden Flat 02",
      deferLabel: "Request PM site check",
      deferOutcome: "Requested urgent PM site inspection before committing relocation",
      team: "Central Ops",
      urgent: true,
    },
    {
      id: "DEC-02",
      caseId: "CAS-11",
      category: "relocation",
      title: "Block Stadtbahn Studio & relocate tomorrow's arrival (bed bugs)",
      summary:
        "Chloé Laurent reported suspected bed bugs. Mateusz Wójcik checks in tomorrow at 11:00. Cleaner must NOT enter before specialist protocol.",
      recommendation:
        "Freeze Stadtbahn Studio calendar, hold Vienna alternative for Mateusz, and pre-approve Chloé's hotel + final night refund upon photo verification.",
      impactLabel: "2 guests impacted · €148 hotel",
      city: "Vienna",
      unitName: unitNameFor("CAS-11"),
      approveLabel: "Block unit & relocate",
      approveOutcome: "Blocked Stadtbahn Studio, paused housekeeping, and initiated Mateusz relocation",
      deferLabel: "Await guest photos",
      deferOutcome: "Placed unit on tentative hold awaiting Chloé's verification photos",
      team: "Central Ops",
      urgent: true,
    },
    {
      id: "DEC-03",
      caseId: "CAS-12",
      category: "compensation",
      title: "Sign off heating compensation (Owen Garrity · review closes today)",
      summary:
        "Guest stayed 10–14 Nov with 1 night without heating and an unfulfilled follow-up promise. Asks for 40% back; policy caps by severity & duration (not review threat).",
      recommendation:
        "Approve 25% stay refund (1 full night equivalent) via Guest Experience & FinOps today and send honest apology.",
      impactLabel: "25% policy refund · Exceeds GC limit",
      city: "Berlin",
      unitName: unitNameFor("CAS-12"),
      approveLabel: "Approve 25% refund",
      approveOutcome: "Guest Experience approved 25% (1-night) compensation refund for Owen Garrity",
      deferLabel: "Counter with 15% + voucher",
      deferOutcome: "Proposed 15% refund + future stay voucher pending GE review",
      team: "Guest Experience",
      urgent: false,
    },
    {
      id: "DEC-04",
      caseId: "CAS-05",
      category: "override",
      title: "Override incorrect auto-reply & issue laundromat voucher (Kanalblick)",
      summary:
        "Auto-reply told Carlos Medina (5 guests, arriving 15:00) the washing machine works, but unit inventory marks it out_of_order.",
      recommendation:
        "Send proactive correction before 15:00 with a €45 nearby wash-and-fold voucher and garage remote pickup instructions.",
      impactLabel: "€45 voucher · Prevents arrival escalation",
      city: "Berlin",
      unitName: unitNameFor("CAS-05"),
      approveLabel: "Approve €45 voucher & send",
      approveOutcome: "Approved €45 laundry voucher & proactive auto-reply correction for Carlos Medina",
      deferLabel: "Log note only",
      deferOutcome: "Flagged contradiction for Guest Comm lead without voucher pre-approval",
      team: "Guest Communication",
      urgent: false,
    },
    {
      id: "DEC-05",
      caseId: "CAS-08",
      category: "relocation",
      title: "Resolve paid double booking 5 days ahead (Kanalblick 1.2)",
      summary:
        "Expedia booking (Robert Kline, 3–6 Dec) overlaps Mei Tanaka (arriving 4 Dec). Both paid. Automatic check-in guides go out Dec 1.",
      recommendation:
        "Hold an upgraded 2-guest Berlin apartment now, pause automatic check-in guide, and offer complimentary move to Robert Kline (>48h avoids OTA penalties).",
      impactLabel: "Avoids OTA penalty · 5d buffer",
      city: "Berlin",
      unitName: unitNameFor("CAS-08"),
      approveLabel: "Authorize proactive move",
      approveOutcome: "Authorized complimentary apartment move for Robert Kline & paused auto guide",
      deferLabel: "Hold for GE review",
      deferOutcome: "Queued double booking for Guest Experience Monday morning review",
      team: "Guest Experience",
      urgent: false,
    },
  ]

  return all.filter((d) => cases.some((c) => c.id === d.caseId))
}

export function buildInitialAgentBriefing({
  cs,
  units,
  reservations,
  smartLocks,
  ownerApprovals,
  conversation,
}: {
  cs: CaseRecord
  units: ArbioUnit[]
  reservations: Reservation[]
  smartLocks: SmartLockDevice[]
  ownerApprovals: OwnerApproval[]
  conversation?: Conversation
}): AdminAgentMessage {
  const linkedUnits = getCaseUnits(cs, units)
  const linkedRsvs = getCaseReservations(cs, reservations)
  const linkedApprovals = ownerApprovals.filter(
    (a) => a.caseId === cs.id && a.status === "pending"
  )
  const lowLock = smartLocks.find(
    (l) =>
      linkedUnits.some((u) => u.lockIds.includes(l.resourceId)) &&
      l.batteryLevel !== null &&
      l.batteryLevel <= 15
  )

  const lines: string[] = [
    `I'm reviewing **${cs.id}** (${linkedUnits.map((u) => u.name).join(", ") || cs.city} · ${cs.slaLabel}).`,
  ]
  if (cs.contradiction) {
    lines.push(`Flagged issue: ${cs.contradiction}`)
  }
  lines.push(`Recommended next move: ${cs.aiNextMove}`)
  if (linkedApprovals.length > 0) {
    lines.push(
      `There ${linkedApprovals.length === 1 ? "is 1 pending owner quote" : `are ${linkedApprovals.length} pending owner quotes`} totaling €${linkedApprovals.reduce((sum, a) => sum + a.amountEur, 0).toLocaleString("de-DE")}.`
    )
  }
  if (linkedRsvs[0]) {
    lines.push(
      `Primary guest: ${linkedRsvs[0].guest.fullName} (${linkedRsvs[0].guest.preferredLanguage.toUpperCase()}, ${linkedRsvs[0].arrivalDate} → ${linkedRsvs[0].departureDate}).`
    )
  }

  const actions: AdminAgentAction[] = []
  if (conversation && cs.aiDraftReply) {
    actions.push({
      id: `act-init-reply-${cs.id}`,
      label: "Send AI draft to guest",
      description: `Delivers reply to ${conversation.recipientName} and updates timeline.`,
      kind: "send_guest_reply",
      payload: { conversationId: conversation.id, text: cs.aiDraftReply },
    })
  }
  if (linkedApprovals[0]) {
    actions.push({
      id: `act-init-own-${linkedApprovals[0].id}`,
      label: `Approve €${linkedApprovals[0].amountEur.toLocaleString("de-DE")} quote`,
      description: linkedApprovals[0].title,
      kind: "approve_quote",
      payload: { approvalId: linkedApprovals[0].id },
    })
  }
  if (lowLock) {
    actions.push({
      id: `act-init-lock-${lowLock.resourceId}`,
      label: `Test lock (${lowLock.batteryLevel}%)`,
      description: `Check remote responsiveness on ${lowLock.name}.`,
      kind: "unlock_door",
      payload: { lockId: lowLock.resourceId },
    })
  }

  return {
    id: `agent-init-${cs.id}`,
    role: "agent",
    body: lines.join("\n\n"),
    time: "10:00",
    actions: actions.slice(0, 2),
  }
}

export function generateCaseAgentReply({
  prompt,
  cs,
  units,
  reservations,
  smartLocks,
  accessCodes,
  jobs,
  knowledge,
  ownerApprovals,
  conversation,
}: {
  prompt: string
  cs: CaseRecord
  units: ArbioUnit[]
  reservations: Reservation[]
  smartLocks: SmartLockDevice[]
  accessCodes: AccessCode[]
  jobs: FieldJob[]
  knowledge: KnowledgeEntry[]
  ownerApprovals: OwnerApproval[]
  conversation?: Conversation
}): AdminAgentMessage {
  const lower = prompt.toLowerCase()
  const linkedUnits = getCaseUnits(cs, units)
  const primaryUnit = linkedUnits[0]
  const linkedRsvs = getCaseReservations(cs, reservations)
  const primaryRsv = linkedRsvs[0]
  const linkedApprovals = ownerApprovals.filter((a) => a.caseId === cs.id)
  const pendingApproval = linkedApprovals.find((a) => a.status === "pending")
  const unitLock = smartLocks.find(
    (l) => primaryUnit?.lockIds.includes(l.resourceId) && l.provider === "vendor_b"
  )
  const activeCode = primaryRsv
    ? accessCodes.find(
        (c) => c.reservationResourceId === primaryRsv.resourceId && c.status !== "expired"
      )
    : undefined

  // 1. Draft reply / message guest
  if (
    lower.includes("draft") ||
    lower.includes("reply") ||
    lower.includes("message") ||
    lower.includes("tell the guest") ||
    lower.includes("write")
  ) {
    const lang = primaryRsv?.guest.preferredLanguage.toUpperCase() ?? "EN"
    const safetyNote = cs.safetyChecks[0] ? `\n\nGuardrail checked: ${cs.safetyChecks[0]}.` : ""
    return {
      id: `agent-${Date.now()}`,
      role: "agent",
      body: `Here is a calm, policy-safe reply for ${primaryRsv?.guest.fullName ?? "the guest"} (${lang}):\n\n"${cs.aiDraftReply}"${safetyNote}`,
      time: "Just now",
      actions: conversation
        ? [
            {
              id: `act-send-${Date.now()}`,
              label: "Send reply to guest now",
              description: `Sends via ${conversation.channel} as Lena Richter.`,
              kind: "send_guest_reply",
              payload: { conversationId: conversation.id, text: cs.aiDraftReply },
            },
          ]
        : [],
    }
  }

  // 2. Relocation / backup apartment check
  if (
    lower.includes("relocat") ||
    lower.includes("move") ||
    lower.includes("backup") ||
    lower.includes("alternative") ||
    lower.includes("available")
  ) {
    const sameCityUnits = units.filter(
      (u) => u.city === cs.city && !cs.unitResourceIds.includes(u.resourceId)
    )
    const guestCount = primaryRsv?.guest.composition.numberOfGuests ?? 2
    const fitting = sameCityUnits.filter((u) => u.maxOccupancy >= guestCount)
    const best = fitting[0] ?? sameCityUnits[0]
    return {
      id: `agent-${Date.now()}`,
      role: "agent",
      body: best
        ? `Checked ${cs.city} inventory for ${guestCount} guests per Arbio move hierarchy (same building → nearby → same city):\n\nBest candidate: **${best.name}** (${best.bedrooms} BR, max ${best.maxOccupancy} guests, ${best.area} m²). Remember: hold the unit BEFORE offering to the guest, and pause automatic check-in messages if moved manually.`
        : `No surplus ${guestCount}-guest unit found in ${cs.city}. Per policy, offer a hotel reimbursement or free cancellation of unused nights.`,
      time: "Just now",
      actions: [
        {
          id: `act-hold-${Date.now()}`,
          label: best ? `Assign hold task (${best.name})` : "Escalate hotel backup to Central Ops",
          description: "Adds a tracked task for Central Ops and logs the decision.",
          kind: "add_task",
          payload: {
            text: best
              ? `Hold ${best.name} as relocation backup for ${primaryRsv?.guest.fullName ?? cs.id}`
              : `Arrange hotel fallback for ${primaryRsv?.guest.fullName ?? cs.id}`,
            team: "Central Ops",
          },
        },
        {
          id: `act-handoff-co-${Date.now()}`,
          label: "Hand off to Central Ops",
          description: "Transfers active work to Central Ops while GC keeps guest ownership.",
          kind: "reassign_team",
          payload: { team: "Central Ops" },
        },
      ],
    }
  }

  // 3. Budget / owner / approval / quote / compensation
  if (
    lower.includes("owner") ||
    lower.includes("quote") ||
    lower.includes("budget") ||
    lower.includes("approv") ||
    lower.includes("refund") ||
    lower.includes("compens")
  ) {
    if (pendingApproval) {
      return {
        id: `agent-${Date.now()}`,
        role: "agent",
        body: `Pending owner approval **${pendingApproval.id}**: ${pendingApproval.title} from ${pendingApproval.vendor} for **€${pendingApproval.amountEur.toLocaleString("de-DE")}** (owner threshold €${pendingApproval.budgetLimitEur}).\n\nRule: Only Property Management (${pendingApproval.propertyManager}) communicates directly with owner ${pendingApproval.ownerContact}.`,
        time: "Just now",
        actions: [
          {
            id: `act-app-${Date.now()}`,
            label: `Record approval (€${pendingApproval.amountEur.toLocaleString("de-DE")})`,
            description: `Marks ${pendingApproval.id} approved and syncs ${cs.id}.`,
            kind: "approve_quote",
            payload: { approvalId: pendingApproval.id },
          },
          {
            id: `act-pm-${Date.now()}`,
            label: "Hand off to Property Management",
            description: `Routes owner follow-up to ${pendingApproval.propertyManager}.`,
            kind: "reassign_team",
            payload: { team: "Property Management" },
          },
        ],
      }
    }

    const nightly = primaryRsv?.nightlyRate ?? Math.round((primaryRsv?.totalPrice ?? 400) / 3)
    return {
      id: `agent-${Date.now()}`,
      role: "agent",
      body: `Compensation check for ${cs.id}: nightly rate is ~€${nightly}. Per HOW_WE_WORK.md, compensation is based strictly on severity & duration — review threats do not inflate the payout. Above GC limits, Guest Experience signs off and FinOps transfers.`,
      time: "Just now",
      actions: [
        {
          id: `act-comp-${Date.now()}`,
          label: `Log 1-night policy refund (€${nightly})`,
          description: "Records decision on timeline and adds FinOps payout task.",
          kind: "record_decision",
          payload: { text: `Approved policy-aligned €${nightly} compensation (1 night)` },
        },
        {
          id: `act-finops-${Date.now()}`,
          label: "Add FinOps payout task",
          description: "Creates settlement task for FinOps Desk.",
          kind: "add_task",
          payload: {
            text: `Process €${nightly} approved refund for ${primaryRsv?.guest.fullName ?? cs.id}`,
            team: "FinOps",
          },
        },
      ],
    }
  }

  // 4. Smart lock / door / access / field jobs
  if (
    lower.includes("lock") ||
    lower.includes("door") ||
    lower.includes("code") ||
    lower.includes("clean") ||
    lower.includes("field") ||
    lower.includes("tech")
  ) {
    const unitJobs = jobs.filter(
      (j) => primaryUnit && j.unitResourceId === primaryUnit.resourceId && j.status !== "finished"
    )
    const lockLine = unitLock
      ? `Smart lock **${unitLock.name}** (${unitLock.provider}): battery ${unitLock.batteryLevel ?? "wired"}%, status ${unitLock.status}.`
      : "No battery-powered smart lock linked to this unit."
    const codeLine = activeCode
      ? `Active access code: **${activeCode.code}** (valid until ${activeCode.validUntil.slice(0, 10)}).`
      : "No active code found for this reservation."
    const jobLine =
      unitJobs.length > 0
        ? `Open field jobs: ${unitJobs.map((j) => `#${j.jobId} ${j.name} (${j.statusName})`).join("; ")}.`
        : "No open field jobs currently scheduled for this apartment."

    const actions: AdminAgentAction[] = []
    if (unitLock) {
      actions.push({
        id: `act-unlock-${Date.now()}`,
        label: `Remote unlock ${unitLock.name}`,
        description: "Triggers live lock telemetry & read-back check.",
        kind: "unlock_door",
        payload: { lockId: unitLock.resourceId },
      })
    }
    actions.push({
      id: `act-maint-${Date.now()}`,
      label: "Dispatch Maintenance task",
      description: "Adds an urgent field verification task.",
      kind: "add_task",
      payload: {
        text: `Verify on-site hardware / access for ${primaryUnit?.name ?? cs.city}`,
        team: "Maintenance",
      },
    })

    return {
      id: `agent-${Date.now()}`,
      role: "agent",
      body: `${lockLine}\n${codeLine}\n${jobLine}`,
      time: "Just now",
      actions,
    }
  }

  // 5. Blockers / policy / contradictions / default analysis
  const openTasks = cs.tasks.filter((t) => !t.done)
  const relevantKb = knowledge.find((k) =>
    primaryUnit ? k.links.some((l) => l.resourceId === primaryUnit.resourceId) : false
  )
  const summaryParts = [
    `Status check for **${cs.id}** (${cs.ownerTeam} owns active work; ${cs.accountableLead} stays guest-accountable):`,
    openTasks.length > 0
      ? `• **${openTasks.length} open subtask${openTasks.length === 1 ? "" : "s"}**: ${openTasks
          .slice(0, 2)
          .map((t) => `${t.title} (${t.team})`)
          .join(" · ")}.`
      : "• All subtasks are checked off! Confirm fix with the guest before marking Resolved.",
    cs.contradiction
      ? `• **Contradiction to resolve**: ${cs.contradiction}`
      : `• **Playbook reminder**: ${cs.safetyChecks[0] ?? "Close only once fix is confirmed and guest is notified."}`,
  ]
  if (relevantKb) {
    summaryParts.push(`• **Linked knowledge note**: "${relevantKb.title}" (${relevantKb.status}).`)
  }

  return {
    id: `agent-${Date.now()}`,
    role: "agent",
    body: summaryParts.join("\n"),
    time: "Just now",
    actions: [
      openTasks.length === 0
        ? {
            id: `act-resolve-${Date.now()}`,
            label: "Mark case Resolved",
            description: "All tasks done — closes the case and updates timeline.",
            kind: "update_status",
            payload: { status: "resolved" },
          }
        : {
            id: `act-sim-${Date.now()}`,
            label: "Simulate next incoming event",
            description: "Test how this case reacts to the next post-10:00 event.",
            kind: "simulate_event",
            payload: {},
          },
      {
        id: `act-task-${Date.now()}`,
        label: `Add follow-up task (${cs.ownerTeam})`,
        description: "Logs an immediate follow-up check on this case.",
        kind: "add_task",
        payload: {
          text: `Confirm status update & ETA for ${primaryUnit?.name ?? cs.id}`,
          team: cs.ownerTeam,
        },
      },
    ],
  }
}
