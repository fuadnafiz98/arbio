import * as React from "react"
import { Avatar, AvatarFallback } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Bubble, BubbleContent } from "@workspace/ui/components/bubble"
import { Button } from "@workspace/ui/components/button"
import {
  BadgeCheckIcon,
  CheckIcon,
  CircleCheckIcon,
  HouseIcon,
  SendIcon,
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

import { SegmentedFilter } from "@/components/segmented-filter"
import { SiteHeader } from "@/components/site-header"
import { useArbioStore } from "@/data/store"
import type { OwnerApproval } from "@/data/types"

const OWNERS = [
  {
    name: "Lindenhof Grundbesitz GmbH",
    contact: "Frau Weiß",
    pm: "Jonas Albrecht",
    city: "Berlin",
    unitIds: [
      "unt-04d1cfc2733a",
      "unt-6afae923ccc8",
      "unt-f781c5368a2e",
      "unt-a80ad179fd0b",
    ],
    monthlyRevenueEur: 14820,
    occupancyPct: 86,
  },
  {
    name: "Sabine Reiter",
    contact: "Sabine Reiter",
    pm: "Katharina Gruber",
    city: "Vienna",
    unitIds: ["unt-a3bd2dc97b50", "unt-7c8c5824772c", "unt-f7264edf7620"],
    monthlyRevenueEur: 11490,
    occupancyPct: 91,
  },
  {
    name: "Herbert Lechner",
    contact: "Herr Lechner",
    pm: "Katharina Gruber",
    city: "Vienna",
    unitIds: ["unt-cab3955b7c25"],
    monthlyRevenueEur: 3180,
    occupancyPct: 79,
  },
  {
    name: "Mehmet Aksoy",
    contact: "Mehmet Aksoy",
    pm: "Jonas Albrecht",
    city: "Berlin",
    unitIds: ["unt-01c572fed84c", "unt-467bd4d4d64f"],
    monthlyRevenueEur: 8640,
    occupancyPct: 88,
  },
]

const OWNER_OPTIONS = OWNERS.map((o) => ({
  value: o.name,
  label: `${o.contact} · ${o.city}`,
}))

const isAwaitingDecision = (status: OwnerApproval["status"]) =>
  status === "pending" || status === "call_requested"

export function OwnerPortalPage() {
  const {
    units,
    ownerApprovals,
    ownerMessages,
    cases,
    personas,
    respondOwnerApproval,
    sendOwnerMessage,
  } = useArbioStore()

  const [selectedOwnerName, setSelectedOwnerName] = React.useState(OWNERS[0].name)
  const [msgDraft, setMsgDraft] = React.useState("")
  const [pendingStepUp, setPendingStepUp] = React.useState<{
    approvalId: string
    decision: "approved" | "declined"
    note: string
  } | null>(null)
  const [submittingApprovalId, setSubmittingApprovalId] = React.useState<string | null>(null)
  const [approvalErrorById, setApprovalErrorById] = React.useState<Record<string, string>>({})
  const chatScrollRef = React.useRef<HTMLDivElement>(null)

  const owner = OWNERS.find((o) => o.name === selectedOwnerName) ?? OWNERS[0]
  const ownerPersonas = React.useMemo(
    () => personas.filter((p) => p.claims.role === "property_manager"),
    [personas]
  )
  const selectedOwnerPersona = React.useMemo(() => {
    const direct = ownerPersonas.find(
      (p) =>
        p.claims.name === owner.name ||
        p.claims.sub === owner.name ||
        p.claims.name === owner.contact
    )
    if (direct) return direct
    const approvalSub = ownerApprovals.find(
      (a) =>
        a.ownerActorSub &&
        (a.ownerName === owner.name || owner.unitIds.includes(a.unitResourceId))
    )?.ownerActorSub
    if (approvalSub) {
      const bySub = ownerPersonas.find((p) => p.claims.sub === approvalSub)
      if (bySub) return bySub
    }
    return ownerPersonas.find((p) => p.label.includes(owner.name))
  }, [ownerPersonas, ownerApprovals, owner.name, owner.contact, owner.unitIds])

  const ownerUnits = units.filter((u) => owner.unitIds.includes(u.resourceId))
  const selectedOwnerSub = selectedOwnerPersona?.claims.sub
  const selectedPropertyIds = selectedOwnerPersona?.claims.property_ids
  const approvals = ownerApprovals.filter(
    (a) =>
      (selectedOwnerSub != null && a.ownerActorSub === selectedOwnerSub) ||
      (a.propertyId != null && Boolean(selectedPropertyIds?.includes(a.propertyId))) ||
      a.ownerName === owner.name ||
      owner.unitIds.includes(a.unitResourceId)
  )
  const thread = ownerMessages.filter((m) => m.ownerName === owner.name)
  const pendingCount = approvals.filter((a) => isAwaitingDecision(a.status)).length

  React.useEffect(() => {
    const el = chatScrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [owner.name, thread.length])

  const handleSelectOwner = (nextOwnerName: string) => {
    setSelectedOwnerName(nextOwnerName)
    setPendingStepUp(null)
  }

  const handleApprovalAction = async (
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
        ? "Approved via Arbio Owner Portal"
        : decision === "declined"
          ? "Please request a second quote"
          : "Would like to discuss quote briefly by phone first"
    setSubmittingApprovalId(app.id)
    try {
      await respondOwnerApproval(app.id, decision, defaultNote, {
        actorOverride: selectedOwnerPersona?.claims,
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
        ? "Approved via Arbio Owner Portal"
        : "Please request a second quote")
    setSubmittingApprovalId(app.id)
    try {
      const ok = await respondOwnerApproval(app.id, decision, note, {
        stepUpConfirmed: true,
        actorOverride: selectedOwnerPersona?.claims,
        onError: (msg) => setApprovalErrorById((prev) => ({ ...prev, [app.id]: msg })),
      })
      if (ok) {
        setPendingStepUp(null)
      }
    } finally {
      setSubmittingApprovalId((prev) => (prev === app.id ? null : prev))
    }
  }

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault()
    if (!msgDraft.trim()) return
    sendOwnerMessage(owner.name, msgDraft, "owner")
    setMsgDraft("")
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page="Owner Portal" />

      <div className="flex-1 overflow-y-auto px-5 py-6 md:px-8">
        <div className="mx-auto max-w-6xl space-y-6">
          {/* Owner Header & Unified Switcher */}
          <div className="space-y-3">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <Badge
                  variant="brand"
                  className="rounded-md px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wide"
                >
                  Arbio Owner Portal
                </Badge>
                {selectedOwnerPersona && (
                  <Badge
                    variant="outline"
                    className="rounded-md px-2 py-0.5 font-mono text-[10px] text-muted-foreground"
                  >
                    Persona: {selectedOwnerPersona.claims.sub}
                  </Badge>
                )}
              </div>
              <h1 className="text-2xl font-semibold tracking-tight text-balance text-title">
                {owner.name}
              </h1>
              <p className="text-base text-pretty text-muted-foreground sm:text-sm">
                Dedicated Property Manager:{" "}
                <strong className="text-foreground">{owner.pm}</strong> ({owner.city}). Owners only
                hear from Property Management, with clear quotes and one-tap approval.
              </p>
            </div>

            <SegmentedFilter
              ariaLabel="Select property owner"
              value={owner.name}
              onChange={handleSelectOwner}
              options={OWNER_OPTIONS}
            />
          </div>

          {/* Unified Divider-Separated KPI Row */}
          <div className="grid grid-cols-1 rounded-2xl bg-panel sm:grid-cols-3 dark:ring-1 dark:ring-white/5">
            <div className="p-5">
              <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                <span>November Net Forecast</span>
                <Badge variant="brand" className="rounded-md font-mono text-[10px]">
                  +14% YoY
                </Badge>
              </div>
              <div className="mt-2 font-mono text-2xl font-semibold text-title tabular-nums">
                €{owner.monthlyRevenueEur.toLocaleString("de-DE")}
              </div>
            </div>
            <div className="border-t border-border/70 p-5 sm:border-t-0 sm:border-l">
              <div className="text-xs text-muted-foreground">Portfolio Occupancy</div>
              <div className="mt-2 flex items-baseline gap-2">
                <span className="font-mono text-2xl font-semibold text-title tabular-nums">
                  {owner.occupancyPct}%
                </span>
                <span className="text-xs text-faint">across {ownerUnits.length} apartments</span>
              </div>
            </div>
            <div className="border-t border-border/70 p-5 sm:border-t-0 sm:border-l">
              <div className="text-xs text-muted-foreground">Approvals Waiting</div>
              <div className="mt-2 flex items-baseline gap-2">
                <span className="font-mono text-2xl font-semibold text-title tabular-nums">
                  {pendingCount}
                </span>
                <span className="text-xs text-faint">above spend threshold</span>
              </div>
            </div>
          </div>

          <div className="grid items-start gap-6 lg:grid-cols-12">
            {/* Left: Pending Budget Approvals & Units */}
            <div className="space-y-6 lg:col-span-7">
              <section id="owner-approvals" className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-base font-semibold text-title">
                    Maintenance &amp; Spend Approvals
                  </h2>
                  <span className="text-xs text-faint">Written owner consent log</span>
                </div>

                {approvals.length > 0 ? (
                  <div className="space-y-3">
                    {approvals.map((app) => {
                      const isSubmitting = submittingApprovalId === app.id
                      const activeStepUp =
                        pendingStepUp?.approvalId === app.id ? pendingStepUp : null
                      const approvalError = approvalErrorById[app.id]
                      return (
                        <div
                          key={app.id}
                          className="space-y-3 rounded-2xl bg-panel p-5 dark:ring-1 dark:ring-white/5"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-3">
                            <div className="space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-xs font-medium text-faint">
                                  Ticket #{app.id}
                                </span>
                                <span className="font-mono text-xs text-muted-foreground">
                                  Case #{app.caseId}
                                </span>
                                {app.jobTicketId != null && (
                                  <Badge
                                    variant="outline"
                                    className="rounded-md font-mono text-[10px]"
                                  >
                                    Repair #{app.jobTicketId}
                                  </Badge>
                                )}
                                <Badge variant="secondary" className="rounded-md text-[10px]">
                                  {app.unitName}
                                </Badge>
                                <Badge
                                  variant={
                                    app.status === "approved"
                                      ? "success"
                                      : app.status === "call_requested"
                                        ? "warning"
                                        : app.status === "declined"
                                          ? "destructive"
                                          : "brand"
                                  }
                                  className="rounded-md text-[10px] uppercase"
                                >
                                  {app.status.replace("_", " ")}
                                </Badge>
                              </div>
                              <h3 className="text-base font-semibold text-title">{app.title}</h3>
                            </div>
                            <div className="text-right">
                              <div className="font-mono text-xl font-semibold text-title tabular-nums">
                                €{app.amountEur.toLocaleString("de-DE")}
                              </div>
                              <div className="text-[11px] text-faint">
                                Threshold €{app.budgetLimitEur.toLocaleString("de-DE")}
                              </div>
                            </div>
                          </div>

                          <div className="space-y-3 rounded-xl bg-background p-3.5 ring-1 ring-border/60">
                            <div className="space-y-1">
                              <div className="font-mono text-[10px] uppercase tracking-wide text-faint">
                                Scope
                              </div>
                              <p className="text-sm leading-relaxed text-pretty text-foreground/90 sm:text-xs">
                                {app.summary}
                              </p>
                            </div>

                            <dl className="grid grid-cols-1 gap-3 border-t border-border/60 pt-3 sm:grid-cols-3">
                              <div className="min-w-0">
                                <dt className="font-mono text-[10px] uppercase tracking-wide text-faint">
                                  Vendor
                                </dt>
                                <dd className="mt-1 space-y-1">
                                  <span className="block text-xs font-medium text-title">
                                    {app.vendor.trim() || "Assigned vendor"}
                                  </span>
                                  {app.quoteRef && (
                                    <Badge
                                      variant="outline"
                                      className="rounded-md font-mono text-[10px]"
                                    >
                                      {app.quoteRef}
                                    </Badge>
                                  )}
                                </dd>
                              </div>

                              <div className="min-w-0">
                                <dt className="font-mono text-[10px] uppercase tracking-wide text-faint">
                                  Price
                                </dt>
                                <dd className="mt-1 space-y-0.5">
                                  <span className="block font-mono text-xs font-semibold text-title tabular-nums">
                                    €{app.amountEur.toLocaleString("de-DE")}
                                  </span>
                                  <span className="block text-[11px] text-faint tabular-nums">
                                    Threshold €{app.budgetLimitEur.toLocaleString("de-DE")}
                                  </span>
                                </dd>
                              </div>

                              <div className="min-w-0">
                                <dt className="font-mono text-[10px] uppercase tracking-wide text-faint">
                                  {app.jobTicketId != null ? "Repair" : "Linked Case"}
                                </dt>
                                <dd className="mt-1 space-y-0.5 font-mono text-xs">
                                  {app.jobTicketId != null ? (
                                    <>
                                      <span className="block font-medium text-title">
                                        Repair #{app.jobTicketId}
                                      </span>
                                      <span className="block text-[11px] text-faint">
                                        Case #{app.caseId}
                                      </span>
                                    </>
                                  ) : (
                                    <span className="block font-medium text-title">
                                      Case #{app.caseId}
                                    </span>
                                  )}
                                </dd>
                              </div>
                            </dl>
                          </div>

                          {isAwaitingDecision(app.status) ? (
                            <div className="space-y-3 border-t border-border/60 pt-3">
                              {app.status === "call_requested" && (
                                <p className="text-xs font-medium text-warning">
                                  PM call requested — decision still open for approval or decline.
                                </p>
                              )}
                              <div className="flex flex-wrap items-center gap-2">
                                <Button
                                  variant="brand"
                                  size="sm"
                                  disabled={isSubmitting}
                                  onClick={() => void handleApprovalAction(app, "approved")}
                                >
                                  <CheckIcon className="size-3.5 shrink-0" />
                                  Approve €{app.amountEur.toLocaleString("de-DE")}
                                </Button>
                                {app.status === "pending" && (
                                  <Button
                                    variant="tactile-soft"
                                    size="sm"
                                    disabled={isSubmitting}
                                    onClick={() => void handleApprovalAction(app, "call_requested")}
                                  >
                                    {isSubmitting && !activeStepUp
                                      ? "Submitting…"
                                      : "Request PM Call"}
                                  </Button>
                                )}
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  disabled={isSubmitting}
                                  onClick={() => void handleApprovalAction(app, "declined")}
                                >
                                  Decline
                                </Button>
                              </div>

                              {activeStepUp && (
                                <div className="space-y-2.5 rounded-xl bg-background p-3.5 ring-1 ring-border/70">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <p className="text-xs font-semibold text-title">
                                      Confirm €{app.amountEur.toLocaleString("de-DE")}{" "}
                                      {activeStepUp.decision === "approved"
                                        ? "approval"
                                        : "decline"}{" "}
                                      (step-up 2FA)
                                    </p>
                                    <span className="font-mono text-[10px] text-faint">
                                      Ticket #{app.id}
                                    </span>
                                  </div>
                                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                                    <Input
                                      value={activeStepUp.note}
                                      disabled={isSubmitting}
                                      onChange={(e) =>
                                        setPendingStepUp((prev) =>
                                          prev && prev.approvalId === app.id
                                            ? { ...prev, note: e.target.value }
                                            : prev
                                        )
                                      }
                                      placeholder="Optional note for Property Management…"
                                      aria-label={`Optional note for Ticket #${app.id}`}
                                      className="h-8 bg-background text-xs"
                                    />
                                    <div className="flex shrink-0 items-center gap-2">
                                      <Button
                                        type="button"
                                        variant={
                                          activeStepUp.decision === "approved"
                                            ? "brand"
                                            : "destructive"
                                        }
                                        size="sm"
                                        disabled={isSubmitting}
                                        onClick={() => void handleConfirmStepUp(app)}
                                      >
                                        {isSubmitting ? "Confirming…" : "Confirm"}
                                      </Button>
                                      <Button
                                        type="button"
                                        variant="ghost"
                                        size="sm"
                                        disabled={isSubmitting}
                                        onClick={() => setPendingStepUp(null)}
                                      >
                                        Cancel
                                      </Button>
                                    </div>
                                  </div>
                                </div>
                              )}
                              {approvalError && (
                                <p
                                  role="alert"
                                  className="rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive"
                                >
                                  {approvalError}
                                </p>
                              )}
                            </div>
                          ) : (
                            <div className="flex items-center gap-2 border-t border-border/60 pt-3 text-xs text-muted-foreground">
                              <CircleCheckIcon className="size-4 shrink-0 text-success" />
                              <span>
                                Decision recorded ({app.status.replace("_", " ")}) — synced to{" "}
                                {owner.pm} and Case #{app.caseId}.
                              </span>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <div className="flex items-center gap-3 rounded-2xl bg-panel p-5 text-xs text-muted-foreground dark:ring-1 dark:ring-white/5">
                    <BadgeCheckIcon className="size-5 shrink-0 text-success" />
                    No over-budget approvals pending for {owner.name}.
                  </div>
                )}
              </section>

              {/* Owner Apartments */}
              <section id="owner-apartments" className="space-y-3">
                <h2 className="text-base font-semibold text-title">Managed Apartments</h2>
                <div className="grid gap-3 sm:grid-cols-2">
                  {ownerUnits.map((unit) => {
                    const activeCasesForUnit = cases.filter(
                      (c) => c.unitResourceIds.includes(unit.resourceId) && c.status !== "resolved"
                    )
                    return (
                      <div
                        key={unit.resourceId}
                        className="space-y-2 rounded-xl bg-panel p-4 dark:ring-1 dark:ring-white/5"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-2">
                            <HouseIcon className="size-4 shrink-0 text-title" />
                            <span className="truncate text-sm font-semibold text-title">
                              {unit.name}
                            </span>
                          </div>
                          <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                            ★ {unit.avgRating}
                          </span>
                        </div>
                        <p className="text-xs text-muted-foreground">
                          {unit.area} m² · Floor {unit.floor} · Max {unit.maxOccupancy} guests
                        </p>
                        {activeCasesForUnit.length > 0 ? (
                          <div className="flex items-center gap-1.5 text-xs text-warning">
                            <TriangleAlertIcon className="size-3.5 shrink-0" />
                            <span className="truncate">
                              {activeCasesForUnit.length} active case ({activeCasesForUnit[0].id})
                            </span>
                          </div>
                        ) : (
                          <div className="flex items-center gap-1.5 text-xs text-success">
                            <CircleCheckIcon className="size-3.5 shrink-0" />
                            All systems healthy
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              </section>
            </div>

            {/* Right: Sticky Bounded Property Manager Thread */}
            <div className="flex h-[520px] flex-col overflow-hidden rounded-2xl bg-panel lg:sticky lg:top-0 lg:col-span-5 dark:ring-1 dark:ring-white/5">
              <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/60 px-5 py-3.5">
                <div className="min-w-0">
                  <div className="truncate text-sm font-semibold text-title">{owner.pm}</div>
                  <div className="truncate text-xs text-muted-foreground">
                    Property Management · {owner.city}
                  </div>
                </div>
                <Badge variant="brand" className="shrink-0 rounded-md font-mono text-[10px]">
                  DIRECT
                </Badge>
              </div>

              <div ref={chatScrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
                <MessageGroup className="gap-4">
                  {thread.map((msg) => {
                    const isOwner = msg.sender === "owner"
                    return (
                      <Message key={msg.id} align={isOwner ? "end" : "start"}>
                        {!isOwner && (
                          <MessageAvatar>
                            <Avatar className="size-7">
                              <AvatarFallback className="bg-brand font-mono text-[10px] text-brand-foreground">
                                PM
                              </AvatarFallback>
                            </Avatar>
                          </MessageAvatar>
                        )}
                        <MessageContent>
                          <MessageHeader className={isOwner ? "justify-end" : undefined}>
                            <span>{msg.senderName}</span>
                          </MessageHeader>
                          <Bubble
                            align={isOwner ? "end" : "start"}
                            variant={isOwner ? "default" : "outline"}
                          >
                            <BubbleContent className={!isOwner ? "bg-background" : undefined}>
                              {msg.body}
                            </BubbleContent>
                          </Bubble>
                        </MessageContent>
                      </Message>
                    )
                  })}
                  {thread.length === 0 && (
                    <div className="rounded-xl bg-background p-4 text-center text-xs text-muted-foreground">
                      Start a direct message with your Property Manager {owner.pm}.
                    </div>
                  )}
                </MessageGroup>
              </div>

              <form
                onSubmit={handleSend}
                className="flex shrink-0 items-center gap-2 border-t border-border/60 bg-background/80 p-3.5"
              >
                <Input
                  value={msgDraft}
                  onChange={(e) => setMsgDraft(e.target.value)}
                  placeholder={`Message ${owner.pm} as ${owner.contact}…`}
                  className="bg-background"
                />
                <Button type="submit" variant="tactile" disabled={!msgDraft.trim()}>
                  <SendIcon className="size-4 shrink-0" />
                </Button>
              </form>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
