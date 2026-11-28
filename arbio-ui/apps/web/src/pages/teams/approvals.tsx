import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  BadgeCheckIcon,
  BoltIcon,
  CheckIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  PhoneIcon,
  SparklesIcon,
  TriangleAlertIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter, type SegmentedOption } from "@/components/segmented-filter"
import { formatEur } from "@/components/teams/team-helpers"
import { TeamsShell } from "@/components/teams/teams-shell"
import { useArbioStore } from "@/data/store"
import type { CaseRecord, OwnerApproval } from "@/data/types"
import { Link } from "@/lib/router"

type ApprovalFilter = "pending" | "all" | "decided"

interface QuickOpsDecisionTemplate {
  caseId: string
  category: string
  urgency: "urgent" | "high"
  headline: string
  stakes: string
  recommendation: string
  playbookRule: string
  actionLabel: string
  decisionText: string
  actor: string
}

const QUICK_OPS_TEMPLATES: readonly QuickOpsDecisionTemplate[] = [
  {
    caseId: "CAS-03",
    category: "Relocation",
    urgency: "urgent",
    headline: "Moreau family asthma relocation hold",
    stakes:
      "Black mould found in bathroom of Lindenhof Garden Flat 02. Daughter with asthma coughed all night — family needs a clean 2-BR move for 4 nights before 18:00.",
    recommendation:
      "Place an immediate hold on an equal/better 2-BR Berlin apartment before messaging Camille Moreau, then block Garden Flat 02 for inspection.",
    playbookRule: "Hold replacement unit BEFORE offering it · PM notifies Frau Weiß",
    actionLabel: "Authorize Move Hold",
    decisionText:
      "Authorized 2-BR relocation hold for Moreau family (4 nights) and blocked Lindenhof Garden Flat 02 for mould inspection",
    actor: "Jonas Albrecht (PM)",
  },
  {
    caseId: "CAS-08",
    category: "Double booking",
    urgency: "high",
    headline: "Robert Kline upgrade hold (3–6 Dec)",
    stakes:
      "Paid Expedia stay overlaps Mei Tanaka in Kanalblick Work and Stay. Moving inside 48h triggers OTA penalties and auto check-in guides go out 1 Dec.",
    recommendation:
      "Hold an upgraded 2-guest Berlin apartment now (5 days ahead), pause auto check-in guide, and offer Robert Kline a free upgrade.",
    playbookRule: "No answer is NOT a yes · Schedule manual check-in send after move",
    actionLabel: "Authorize Upgrade Hold",
    decisionText:
      "Authorized free upgrade hold for Robert Kline (3–6 Dec) and paused automatic check-in guide until guest confirms",
    actor: "Miriam Koch (Central Ops)",
  },
  {
    caseId: "CAS-12",
    category: "Compensation",
    urgency: "high",
    headline: "Owen Garrity refund before 21:30 review close",
    stakes:
      "Unfulfilled November heating compensation promise on Lindenhof Loft 31. Guest asked for 40% back on the last day of the Airbnb review window.",
    recommendation:
      "Approve a policy-aligned 1-night heating refund (25% of 4-night stay) and trigger FinOps payout receipt today.",
    playbookRule: "Review deadline does NOT inflate payout · Strictly 1 night of 4",
    actionLabel: "Approve 1-Night Refund",
    decisionText:
      "Approved policy-aligned 1-night heating refund (25%) for Owen Garrity and queued FinOps payout today",
    actor: "Guest Experience Lead",
  },
  {
    caseId: "CAS-05",
    category: "Voucher",
    urgency: "high",
    headline: "Carlos Medina laundromat voucher (15:00 arrival)",
    stakes:
      "Auto-reply promised a washing machine for Sunday match kits, but Kanalblick Loft's machine is out of order.",
    recommendation:
      "Authorize a nearby wash-and-fold voucher, correct expectations before 15:00 arrival, and flag the garage remote in the kitchen drawer.",
    playbookRule: "Correct expectation BEFORE 15:00 · Confirm 5 towels + sofa bed",
    actionLabel: "Authorize Voucher",
    decisionText:
      "Authorized nearby laundromat voucher (up to 40 €) for Carlos Medina and proactive pre-arrival correction before 15:00",
    actor: "Lena Richter (Ops Lead)",
  },
] as const

const APPROVAL_STATUS_META: Record<
  OwnerApproval["status"],
  {
    label: string
    badgeVariant: "warning" | "success" | "destructive"
    stripClass: string
  }
> = {
  pending: {
    label: "Pending",
    badgeVariant: "warning",
    stripClass: "",
  },
  approved: {
    label: "Approved",
    badgeVariant: "success",
    stripClass: "border-success/25 bg-success-muted/65 text-success",
  },
  call_requested: {
    label: "Call requested",
    badgeVariant: "warning",
    stripClass: "border-warning/25 bg-warning-muted/65 text-warning",
  },
  declined: {
    label: "Declined",
    badgeVariant: "destructive",
    stripClass: "border-destructive/25 bg-destructive-muted/65 text-destructive",
  },
}

interface ResolvedQuickOpsItem {
  template: QuickOpsDecisionTemplate
  caseRecord: CaseRecord
  unitName: string
  recordedText: string | null
  recordedAt: string | null
  recordedActor: string | null
}

interface DecisionLogEntry {
  id: string
  caseId: string
  caseTitle: string
  at: string
  actor: string
  kind: "owner" | "decision"
  text: string
  sortWeight: number
}

function extractNumericTimestamp(id: string): number {
  const match = id.match(/(\d{10,})/)
  return match ? Number(match[1]) : 0
}

export function TeamApprovalsPage() {
  const { cases, units, ownerApprovals, respondOwnerApproval, recordCaseDecision } = useArbioStore()

  const [filter, setFilter] = React.useState<ApprovalFilter>("pending")
  const [notesById, setNotesById] = React.useState<Record<string, string>>({})
  const [recentlyDecidedApprovals, setRecentlyDecidedApprovals] = React.useState<Set<string>>(
    () => new Set()
  )
  const [recentlyDecidedOps, setRecentlyDecidedOps] = React.useState<Set<string>>(() => new Set())

  const handleFilterChange = (next: ApprovalFilter) => {
    setFilter(next)
    setRecentlyDecidedApprovals(new Set())
    setRecentlyDecidedOps(new Set())
  }

  const unitNameById = React.useMemo(() => {
    const map = new Map<string, string>()
    for (const u of units) {
      map.set(u.resourceId, u.name)
    }
    return map
  }, [units])

  // Build live Quick Ops Decisions tied to cases
  const opsDecisions = React.useMemo<ResolvedQuickOpsItem[]>(() => {
    const list: ResolvedQuickOpsItem[] = []
    for (const tpl of QUICK_OPS_TEMPLATES) {
      const cs = cases.find((c) => c.id === tpl.caseId)
      if (!cs) continue
      const decisionEvt = [...cs.timeline]
        .reverse()
        .find((evt) => evt.text.startsWith("Decision recorded:"))
      const unitId = cs.unitResourceIds[0]
      const unitName = (unitId ? unitNameById.get(unitId) : undefined) ?? cs.city
      list.push({
        template: tpl,
        caseRecord: cs,
        unitName,
        recordedText: decisionEvt
          ? decisionEvt.text.replace(/^Decision recorded:\s*/i, "")
          : null,
        recordedAt: decisionEvt?.at ?? null,
        recordedActor: decisionEvt?.actor ?? null,
      })
    }
    return list
  }, [cases, unitNameById])

  const pendingApprovals = React.useMemo(
    () => ownerApprovals.filter((a) => a.status === "pending"),
    [ownerApprovals]
  )
  const decidedApprovals = React.useMemo(
    () => ownerApprovals.filter((a) => a.status !== "pending"),
    [ownerApprovals]
  )
  const pendingSpendTotal = React.useMemo(
    () => pendingApprovals.reduce((sum, app) => sum + app.amountEur, 0),
    [pendingApprovals]
  )

  const pendingOpsCount = opsDecisions.filter((item) => !item.recordedText).length
  const decidedOpsCount = opsDecisions.filter((item) => Boolean(item.recordedText)).length

  const totalPendingCount = pendingApprovals.length + pendingOpsCount
  const totalDecidedCount = decidedApprovals.length + decidedOpsCount
  const totalAllCount = ownerApprovals.length + opsDecisions.length

  const filterOptions = React.useMemo<readonly SegmentedOption<ApprovalFilter>[]>(
    () => [
      { value: "pending", label: `Pending (${totalPendingCount})` },
      { value: "all", label: `All (${totalAllCount})` },
      { value: "decided", label: `Decided (${totalDecidedCount})` },
    ],
    [totalPendingCount, totalAllCount, totalDecidedCount]
  )

  const visibleApprovals = React.useMemo(() => {
    if (filter === "pending") {
      return ownerApprovals.filter(
        (a) => a.status === "pending" || recentlyDecidedApprovals.has(a.id)
      )
    }
    if (filter === "decided") {
      return decidedApprovals
    }
    return [...pendingApprovals, ...decidedApprovals]
  }, [filter, ownerApprovals, pendingApprovals, decidedApprovals, recentlyDecidedApprovals])

  const visibleOps = React.useMemo(() => {
    if (filter === "pending") {
      return opsDecisions.filter(
        (item) => !item.recordedText || recentlyDecidedOps.has(item.template.caseId)
      )
    }
    if (filter === "decided") {
      return opsDecisions.filter((item) => Boolean(item.recordedText))
    }
    return [
      ...opsDecisions.filter((item) => !item.recordedText),
      ...opsDecisions.filter((item) => Boolean(item.recordedText)),
    ]
  }, [filter, opsDecisions, recentlyDecidedOps])

  const firstPendingApprovalId = pendingApprovals[0]?.id ?? null

  // Recent Decisions Log pulled live from case timelines
  const recentDecisions = React.useMemo<DecisionLogEntry[]>(() => {
    const entries: DecisionLogEntry[] = []
    for (const cs of cases) {
      cs.timeline.forEach((evt, idx) => {
        const isDecision = evt.text.startsWith("Decision recorded:")
        const isOwner = evt.kind === "owner"
        if (!isDecision && !isOwner) return
        const isLive = evt.at === "Just now"
        const numericTs = extractNumericTimestamp(evt.id)
        entries.push({
          id: `${cs.id}-${evt.id}`,
          caseId: cs.id,
          caseTitle: cs.title,
          at: evt.at,
          actor: evt.actor,
          kind: isOwner ? "owner" : "decision",
          text: isDecision ? evt.text.replace(/^Decision recorded:\s*/i, "") : evt.text,
          sortWeight: isLive ? 1_000_000_000_000_000 + numericTs + idx : idx,
        })
      })
    }
    return entries.sort((a, b) => b.sortWeight - a.sortWeight).slice(0, 8)
  }, [cases])

  const handleApprovalDecision = (
    app: OwnerApproval,
    decision: "approved" | "call_requested" | "declined"
  ) => {
    const rawNote = (notesById[app.id] ?? "").trim()
    const defaultNote =
      decision === "approved"
        ? `Approved by ${app.propertyManager} via Teams Approvals`
        : decision === "call_requested"
          ? `Requested brief call with ${app.ownerContact} before dispatch`
          : "Declined — requesting revised scope or second quote"

    respondOwnerApproval(app.id, decision, rawNote || defaultNote)
    setRecentlyDecidedApprovals((prev) => {
      const next = new Set(prev)
      next.add(app.id)
      return next
    })
    setNotesById((prev) => {
      if (!(app.id in prev)) return prev
      const next = { ...prev }
      delete next[app.id]
      return next
    })
  }

  const handleOpsDecision = (item: ResolvedQuickOpsItem) => {
    recordCaseDecision(
      item.caseRecord.id,
      item.template.decisionText,
      item.template.actor
    )
    setRecentlyDecidedOps((prev) => {
      const next = new Set(prev)
      next.add(item.template.caseId)
      return next
    })
  }

  return (
    <TeamsShell activeTab="approvals" title="Approvals">
      <div className="mx-auto max-w-6xl space-y-6 px-4 py-5 sm:px-6 sm:py-6 md:px-8">
        {/* Page Header */}
        <header className="space-y-1">
          <h1 className="text-xl font-semibold tracking-tight text-balance text-title sm:text-2xl">
            Approvals &amp; Decisions
          </h1>
          <p className="max-w-[65ch] text-base text-pretty text-muted-foreground sm:text-sm">
            One-tap sign-offs for Property Management, Guest Experience, and Central Ops. Every
            action syncs immediately to the Task Board and owner log.
          </p>
        </header>

        {/* Compact @container Summary Strip (zero icons inside stat cards) */}
        <div className="@container">
          <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-border/80 bg-border/70 @2xl:grid-cols-4 dark:border-white/10">
            <div className="min-w-0 bg-background px-4 py-3.5 sm:px-5 sm:py-4">
              <dt className="truncate text-xs font-medium text-muted-foreground">
                Pending Approvals
              </dt>
              <dd className="mt-1.5 flex items-baseline gap-2">
                <span className="font-mono text-2xl font-semibold tracking-tight text-title tabular-nums">
                  {pendingApprovals.length}
                </span>
                <span className="truncate text-xs text-faint">owner quotes</span>
              </dd>
            </div>

            <div className="min-w-0 bg-background px-4 py-3.5 sm:px-5 sm:py-4">
              <dt className="truncate text-xs font-medium text-muted-foreground">
                Pending Spend Total
              </dt>
              <dd className="mt-1.5 flex items-baseline gap-2">
                <span className="font-mono text-2xl font-semibold tracking-tight text-title tabular-nums">
                  {formatEur(pendingSpendTotal)}
                </span>
                <span className="truncate text-xs text-faint">waiting consent</span>
              </dd>
            </div>

            <div className="min-w-0 bg-background px-4 py-3.5 sm:px-5 sm:py-4">
              <dt className="truncate text-xs font-medium text-muted-foreground">
                Urgent Ops Decisions
              </dt>
              <dd className="mt-1.5 flex items-baseline gap-2">
                <span className="font-mono text-2xl font-semibold tracking-tight text-title tabular-nums">
                  {pendingOpsCount}
                </span>
                <span className="truncate text-xs text-faint">moves &amp; refunds</span>
              </dd>
            </div>

            <div className="min-w-0 bg-background px-4 py-3.5 sm:px-5 sm:py-4">
              <dt className="truncate text-xs font-medium text-muted-foreground">
                Decided Today
              </dt>
              <dd className="mt-1.5 flex items-baseline gap-2">
                <span className="font-mono text-2xl font-semibold tracking-tight text-title tabular-nums">
                  {totalDecidedCount}
                </span>
                <span className="truncate text-xs text-faint">synced to board</span>
              </dd>
            </div>
          </dl>
        </div>

        {/* Simple Filter Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SegmentedFilter
            ariaLabel="Filter approvals by status"
            value={filter}
            onChange={handleFilterChange}
            options={filterOptions}
          />
          <p className="text-xs text-faint">
            Playbook: only Property Management contacts owners directly.
          </p>
        </div>

        {/* Main 2-Column Layout */}
        <div className="grid items-start gap-6 lg:grid-cols-12">
          {/* Left Column: Spend & Owner Approvals */}
          <section
            aria-labelledby="spend-approvals-heading"
            className="min-w-0 space-y-4 lg:col-span-7"
          >
            <div className="flex items-center justify-between gap-2">
              <h2
                id="spend-approvals-heading"
                className="truncate text-base font-semibold text-title"
              >
                Spend &amp; Owner Approvals
              </h2>
              <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                {visibleApprovals.length} shown
              </span>
            </div>

            {visibleApprovals.length === 0 ? (
              <div className="flex items-start gap-3 rounded-2xl border border-border/70 bg-panel p-5 dark:border-white/10">
                <BadgeCheckIcon className="mt-0.5 size-5 shrink-0 text-success" />
                <div className="min-w-0 space-y-1">
                  <p className="text-base font-semibold text-title sm:text-sm">
                    {filter === "decided"
                      ? "No owner quotes decided yet"
                      : "All spend quotes are cleared"}
                  </p>
                  <p className="text-base text-muted-foreground sm:text-sm">
                    {filter === "decided"
                      ? "Approve, request a call, or decline a pending quote to log it here."
                      : "Every vendor quote has a recorded decision synced to the Task Board."}
                  </p>
                </div>
              </div>
            ) : (
              <div className="space-y-4">
                {visibleApprovals.map((app) => {
                  const statusMeta = APPROVAL_STATUS_META[app.status]
                  const isPending = app.status === "pending"
                  const isPrimaryApprove = isPending && app.id === firstPendingApprovalId
                  const overLimitDelta = app.amountEur - app.budgetLimitEur
                  const isOverLimit = overLimitDelta > 0
                  const noteValue = notesById[app.id] ?? ""

                  return (
                    <article
                      key={app.id}
                      className={cn(
                        "space-y-4 rounded-2xl border bg-panel p-5 dark:ring-1 dark:ring-white/5",
                        isPrimaryApprove
                          ? "border-border shadow-xs dark:border-white/15"
                          : "border-border/70 dark:border-white/10"
                      )}
                    >
                      {/* Card Header: Status badge, Case link, Property & Unit */}
                      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
                        <Badge
                          variant={statusMeta.badgeVariant}
                          className="rounded-md text-[11px]"
                        >
                          {statusMeta.label}
                        </Badge>
                        <Link
                          href={`/teams/board#${app.caseId}`}
                          className="inline-flex items-center gap-1 rounded-md bg-background px-2 py-0.5 font-mono text-xs font-medium text-title ring-1 ring-border/70 transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                        >
                          <span>{app.caseId}</span>
                          <ArrowRightIcon className="size-3 shrink-0 text-muted-foreground" />
                        </Link>
                        <span className="min-w-0 truncate text-xs text-muted-foreground">
                          {app.propertyName} ·{" "}
                          <span className="font-medium text-foreground">{app.unitName}</span>
                        </span>
                      </div>

                      {/* Title + Big Tabular Amount vs Auto-limit */}
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 flex-1 space-y-1.5">
                          <h3 className="text-base font-semibold leading-snug text-title">
                            {app.title}
                          </h3>
                          <p className="line-clamp-2 text-base leading-relaxed text-pretty text-muted-foreground sm:text-sm">
                            {app.summary}
                          </p>
                        </div>

                        <div className="flex shrink-0 items-baseline justify-between gap-3 rounded-xl bg-background px-3.5 py-2.5 ring-1 ring-border/60 sm:flex-col sm:items-end sm:justify-start sm:gap-0.5 sm:text-right">
                          <span className="font-mono text-2xl font-semibold tracking-tight text-title tabular-nums">
                            {formatEur(app.amountEur)}
                          </span>
                          <div className="flex flex-col items-end gap-0.5 text-xs tabular-nums">
                            <span className="text-muted-foreground">
                              Auto-limit {formatEur(app.budgetLimitEur)}
                            </span>
                            {isOverLimit ? (
                              <span className="font-medium text-warning">
                                +{formatEur(overLimitDelta)} over limit
                              </span>
                            ) : (
                              <span className="font-medium text-success">Within auto-limit</span>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* Vendor + Owner Contact Meta */}
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted-foreground">
                        <span className="min-w-0 truncate">
                          Vendor: <strong className="font-medium text-foreground">{app.vendor}</strong>
                        </span>
                        {app.quoteRef && (
                          <span className="rounded-md bg-background px-2 py-0.5 font-mono text-[11px] text-faint ring-1 ring-border/60">
                            {app.quoteRef}
                          </span>
                        )}
                        <span className="min-w-0 truncate sm:ml-auto">
                          Owner:{" "}
                          <strong className="font-medium text-foreground">
                            {app.ownerContact}
                          </strong>{" "}
                          · via {app.propertyManager}
                        </span>
                      </div>

                      {/* Decision Controls or Confirmation Strip */}
                      {isPending ? (
                        <div className="space-y-3 border-t border-border/60 pt-3.5">
                          <Input
                            type="text"
                            name={`approval-note-${app.id}`}
                            aria-label={`Optional note for ${app.title}`}
                            value={noteValue}
                            onChange={(e) =>
                              setNotesById((prev) => ({
                                ...prev,
                                [app.id]: e.target.value,
                              }))
                            }
                            placeholder="Optional short note for team & owner log…"
                            className="h-10 bg-background max-sm:text-base sm:h-9"
                          />

                          <div className="flex flex-wrap items-center gap-2">
                            <Button
                              type="button"
                              variant={isPrimaryApprove ? "brand" : "tactile-soft"}
                              size="lg"
                              onClick={() => handleApprovalDecision(app, "approved")}
                              className="min-h-10 flex-1 sm:h-9 sm:flex-none sm:px-3.5"
                            >
                              <CheckIcon className="size-4 shrink-0" />
                              <span>Approve</span>
                            </Button>

                            <Button
                              type="button"
                              variant="outline"
                              size="lg"
                              onClick={() => handleApprovalDecision(app, "call_requested")}
                              className="min-h-10 flex-1 sm:h-9 sm:flex-none sm:px-3.5"
                            >
                              <PhoneIcon className="size-3.5 shrink-0" />
                              <span>Request Call</span>
                            </Button>

                            <Button
                              type="button"
                              variant="ghost"
                              size="lg"
                              onClick={() => handleApprovalDecision(app, "declined")}
                              className="min-h-10 sm:h-9 sm:px-3"
                            >
                              <XIcon className="size-3.5 shrink-0" />
                              <span>Decline</span>
                            </Button>
                          </div>
                        </div>
                      ) : (
                        <div
                          className={cn(
                            "flex flex-wrap items-start justify-between gap-3 rounded-xl border px-3.5 py-3",
                            statusMeta.stripClass
                          )}
                        >
                          <div className="flex min-w-0 flex-1 items-start gap-2.5">
                            {app.status === "approved" ? (
                              <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
                            ) : app.status === "call_requested" ? (
                              <PhoneIcon className="mt-0.5 size-4 shrink-0" />
                            ) : (
                              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                            )}
                            <div className="min-w-0 space-y-0.5">
                              <p className="text-base font-semibold sm:text-sm">
                                {statusMeta.label} — synced to {app.caseId}
                              </p>
                              {app.decisionNote && (
                                <p className="text-base opacity-90 sm:text-sm">
                                  “{app.decisionNote}”
                                </p>
                              )}
                            </div>
                          </div>

                          <Link
                            href={`/teams/board#${app.caseId}`}
                            className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-background/85 px-2.5 py-1.5 text-xs font-medium text-title ring-1 ring-border/70 transition-colors hover:bg-background"
                          >
                            <span>Open {app.caseId}</span>
                            <ArrowRightIcon className="size-3 shrink-0" />
                          </Link>
                        </div>
                      )}
                    </article>
                  )
                })}
              </div>
            )}
          </section>

          {/* Right Column: Quick Ops Decisions + Recent Decisions Log */}
          <div className="min-w-0 space-y-6 lg:col-span-5">
            {/* Quick Ops Decisions */}
            <section aria-labelledby="quick-ops-heading" className="space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h2
                  id="quick-ops-heading"
                  className="truncate text-base font-semibold text-title"
                >
                  Quick Ops Decisions
                </h2>
                <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                  {pendingOpsCount} open
                </span>
              </div>

              {visibleOps.length === 0 ? (
                <div className="flex items-start gap-3 rounded-2xl border border-border/70 bg-panel p-5 dark:border-white/10">
                  <BadgeCheckIcon className="mt-0.5 size-5 shrink-0 text-success" />
                  <div className="min-w-0 space-y-1">
                    <p className="text-base font-semibold text-title sm:text-sm">
                      {filter === "decided"
                        ? "No ops decisions recorded yet"
                        : "All guest ops decisions cleared"}
                    </p>
                    <p className="text-base text-muted-foreground sm:text-sm">
                      {filter === "decided"
                        ? "Authorize a relocation, upgrade, or voucher to see it logged here."
                        : "Relocations, upgrades, and compensations are all authorized."}
                    </p>
                  </div>
                </div>
              ) : (
                <div className="space-y-3.5">
                  {visibleOps.map((item) => {
                    const { template, caseRecord, unitName, recordedText, recordedAt } = item
                    const isDecided = Boolean(recordedText)

                    return (
                      <article
                        key={template.caseId}
                        className="space-y-3 rounded-2xl border border-border/70 bg-panel p-4 sm:p-5 dark:border-white/10"
                      >
                        {/* Meta Header */}
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge
                            variant={
                              isDecided
                                ? "success"
                                : template.urgency === "urgent"
                                  ? "destructive"
                                  : "warning"
                            }
                            className="rounded-md text-[11px]"
                          >
                            {isDecided ? "Authorized" : template.category}
                          </Badge>
                          <span className="font-mono text-xs text-faint">{caseRecord.id}</span>
                          <span className="ml-auto inline-flex items-center gap-1 text-xs font-medium text-muted-foreground">
                            {template.urgency === "urgent" && !isDecided ? (
                              <BoltIcon className="size-3.5 shrink-0 text-destructive" />
                            ) : (
                              <CircleAlertIcon className="size-3.5 shrink-0 text-warning" />
                            )}
                            <span className="truncate">{caseRecord.slaLabel}</span>
                          </span>
                        </div>

                        {/* Title & Stakes */}
                        <div className="space-y-1">
                          <h3 className="text-base font-semibold leading-snug text-title">
                            {template.headline}
                          </h3>
                          <p className="text-xs font-medium text-muted-foreground">
                            {unitName} · {caseRecord.ownerTeam}
                          </p>
                          <p className="pt-0.5 text-base leading-relaxed text-pretty text-muted-foreground sm:text-sm">
                            {template.stakes}
                          </p>
                        </div>

                        {/* AI Recommendation + Playbook Rule */}
                        <div className="space-y-1.5 rounded-xl bg-background p-3 ring-1 ring-border/60">
                          <div className="flex items-center gap-1.5 text-xs font-semibold text-title">
                            <SparklesIcon className="size-3.5 shrink-0 text-brand" />
                            <span>AI recommendation</span>
                          </div>
                          <p className="text-base leading-snug text-pretty text-muted-foreground sm:text-sm">
                            {template.recommendation}
                          </p>
                          <p className="text-xs text-faint">{template.playbookRule}</p>
                        </div>

                        {/* Action Row or Confirmation */}
                        {!isDecided ? (
                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            <Button
                              type="button"
                              variant="tactile-soft"
                              size="lg"
                              onClick={() => handleOpsDecision(item)}
                              className="min-h-10 flex-1 sm:h-9 sm:px-3.5"
                            >
                              <CheckIcon className="size-4 shrink-0" />
                              <span>{template.actionLabel}</span>
                            </Button>

                            <Link
                              href={`/teams/board#${caseRecord.id}`}
                              className="inline-flex min-h-10 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-border bg-background px-3 text-sm font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring sm:min-h-9"
                            >
                              <span>Open in Board</span>
                              <ArrowRightIcon className="size-3.5 shrink-0" />
                            </Link>
                          </div>
                        ) : (
                          <div className="flex flex-wrap items-start justify-between gap-2.5 rounded-xl border border-success/25 bg-success-muted/65 px-3 py-2.5 text-success">
                            <div className="flex min-w-0 flex-1 items-start gap-2">
                              <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
                              <div className="min-w-0 space-y-0.5">
                                <p className="text-base font-semibold sm:text-sm">
                                  Approved · {recordedAt ?? "Just now"}
                                </p>
                                <p className="line-clamp-2 text-base opacity-90 sm:text-sm">
                                  {recordedText}
                                </p>
                              </div>
                            </div>
                            <Link
                              href={`/teams/board#${caseRecord.id}`}
                              className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-background/85 px-2.5 py-1 text-xs font-medium text-title ring-1 ring-border/70 transition-colors hover:bg-background"
                            >
                              <span>Board</span>
                              <ArrowRightIcon className="size-3 shrink-0" />
                            </Link>
                          </div>
                        )}
                      </article>
                    )
                  })}
                </div>
              )}
            </section>

            {/* Recent Decisions Log (Live from Case Timelines) */}
            <section
              aria-labelledby="recent-decisions-heading"
              className="rounded-2xl border border-border/70 bg-panel p-4 sm:p-5 dark:border-white/10"
            >
              <div className="flex items-center justify-between gap-2 pb-3">
                <h2
                  id="recent-decisions-heading"
                  className="truncate text-base font-semibold text-title"
                >
                  Recent Decisions Log
                </h2>
                <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                  {recentDecisions.length} entries
                </span>
              </div>

              {recentDecisions.length === 0 ? (
                <p className="rounded-xl bg-background px-3.5 py-4 text-base text-muted-foreground ring-1 ring-border/60 sm:text-sm">
                  Decisions recorded from Approvals or the Task Board will appear here live.
                </p>
              ) : (
                <ul role="list" className="divide-y divide-border/60">
                  {recentDecisions.map((entry) => (
                    <li key={entry.id} className="py-3 first:pt-1 last:pb-0">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <Link
                            href={`/teams/board#${entry.caseId}`}
                            className="shrink-0 font-mono text-xs font-semibold text-title hover:underline"
                          >
                            {entry.caseId}
                          </Link>
                          <Badge
                            variant={entry.kind === "owner" ? "secondary" : "success"}
                            className="rounded-md text-[10px]"
                          >
                            {entry.kind === "owner" ? "Owner" : "Decision"}
                          </Badge>
                          <span className="truncate text-xs text-muted-foreground">
                            {entry.actor}
                          </span>
                        </div>
                        <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                          {entry.at}
                        </span>
                      </div>
                      <p className="mt-1 text-base leading-snug text-pretty text-foreground sm:text-sm">
                        {entry.text}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>
      </div>
    </TeamsShell>
  )
}
