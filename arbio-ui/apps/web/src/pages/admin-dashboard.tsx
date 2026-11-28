import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  ArrowRightIcon,
  BadgeCheckIcon,
  ChevronRightIcon,
  CircleAlertIcon,
  InfoIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

import { AdminHeader } from "@/components/admin/admin-header"
import {
  CASE_PRIORITY_META,
  buildAdminDecisions,
  buildAdminNotifications,
  getCaseUnits,
} from "@/components/admin/admin-helpers"
import { useArbioStore } from "@/data/store"
import { Link, navigate } from "@/lib/router"

type CityFilter = "all" | "Berlin" | "Vienna"
type NotifFilter = "all" | "urgent" | "device" | "mail"

const CITY_TABS: readonly { id: CityFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "Berlin", label: "Berlin" },
  { id: "Vienna", label: "Vienna" },
]

const NOTIF_TABS: readonly { id: NotifFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "urgent", label: "Urgent" },
  { id: "device", label: "Devices" },
  { id: "mail", label: "Mail" },
]

const FIELD_PARTNERS: readonly { name: string; city: "Berlin" | "Vienna" }[] = [
  { name: "CleanCrew Berlin", city: "Berlin" },
  { name: "Sauber & Co Wien", city: "Vienna" },
]

const PANEL_SURFACE = "rounded-xl bg-panel"

const SEGMENTED_TRACK = "inline-flex items-center gap-0.5 rounded-lg bg-panel p-1"

const SEGMENTED_ACTIVE =
  "bg-background text-title ring-1 ring-border/70 dark:bg-chip"

const PRESSABLE =
  "transition-transform duration-150 ease-out motion-safe:active:scale-[0.985]"

type KpiChipTone = "destructive" | "warning" | "success" | "brand" | "neutral"

const KPI_CHIP_TONE_CLASS: Record<KpiChipTone, string> = {
  destructive: "bg-destructive-muted text-destructive",
  warning: "bg-warning-muted text-warning",
  success: "bg-success-muted text-success",
  brand: "bg-brand-muted text-title dark:text-brand",
  neutral: "bg-chip text-muted-foreground group-hover:bg-chip-hover",
}

function isUrgentDueLabel(dueLabel: string): boolean {
  const lower = dueLabel.toLowerCase()
  return (
    lower.includes("today 10:") ||
    lower.includes("today 11:") ||
    lower.includes("today 12:") ||
    lower.includes("asap") ||
    lower.includes("at once") ||
    lower.includes("now")
  )
}

export function AdminDashboardPage() {
  const {
    cases,
    units,
    reservations,
    conversations,
    smartLocks,
    jobs,
    ownerApprovals,
    emails,
    toggleCaseTask,
    respondOwnerApproval,
  } = useArbioStore()

  const [cityFilter, setCityFilter] = React.useState<CityFilter>("all")
  const [notifFilter, setNotifFilter] = React.useState<NotifFilter>("all")
  const [readNotifIds, setReadNotifIds] = React.useState<Set<string>>(() => new Set())
  const [showAllNotifs, setShowAllNotifs] = React.useState(false)
  const [toggledTaskKeys, setToggledTaskKeys] = React.useState<Set<string>>(() => new Set())

  const matchesCity = React.useCallback(
    (city?: string) => cityFilter === "all" || city === cityFilter,
    [cityFilter]
  )

  // Filtered datasets for the active city
  const cityUnits = React.useMemo(
    () => units.filter((u) => matchesCity(u.city)),
    [units, matchesCity]
  )

  const cityUnitIds = React.useMemo(
    () => new Set(cityUnits.map((u) => u.resourceId)),
    [cityUnits]
  )

  const cityCases = React.useMemo(
    () => cases.filter((c) => matchesCity(c.city)),
    [cases, matchesCity]
  )

  const openCases = React.useMemo(
    () => cityCases.filter((c) => c.status !== "resolved"),
    [cityCases]
  )

  const urgentOpenCases = React.useMemo(
    () => openCases.filter((c) => c.priority === "urgent"),
    [openCases]
  )

  const resolvedCasesCount = cityCases.length - openCases.length

  const cityOwnerApprovals = React.useMemo(
    () =>
      ownerApprovals.filter((app) => {
        const unitCity = units.find((u) => u.resourceId === app.unitResourceId)?.city
        const caseCity = cases.find((c) => c.id === app.caseId)?.city
        return matchesCity(unitCity ?? caseCity)
      }),
    [ownerApprovals, units, cases, matchesCity]
  )

  const pendingOwnerApprovals = React.useMemo(
    () => cityOwnerApprovals.filter((a) => a.status === "pending"),
    [cityOwnerApprovals]
  )

  const pendingOwnerTotalEur = React.useMemo(
    () => pendingOwnerApprovals.reduce((sum, a) => sum + a.amountEur, 0),
    [pendingOwnerApprovals]
  )

  const topPendingApproval = React.useMemo(() => {
    if (pendingOwnerApprovals.length === 0) return null
    return [...pendingOwnerApprovals].sort((a, b) => b.amountEur - a.amountEur)[0] ?? null
  }, [pendingOwnerApprovals])

  const cityDecisions = React.useMemo(
    () => buildAdminDecisions(cases, units).filter((d) => matchesCity(d.city)),
    [cases, units, matchesCity]
  )

  const cityConversations = React.useMemo(
    () =>
      conversations.filter((conv) => {
        const rsv = reservations.find((r) => r.resourceId === conv.reservationResourceId)
        if (!rsv) return cityFilter === "all"
        return cityUnitIds.has(rsv.unitResourceId)
      }),
    [conversations, reservations, cityUnitIds, cityFilter]
  )

  const unreadGuestThreadsCount = React.useMemo(
    () => cityConversations.filter((c) => c.hasUnreadMessages).length,
    [cityConversations]
  )

  const cityJobs = React.useMemo(
    () => jobs.filter((j) => cityUnitIds.has(j.unitResourceId)),
    [jobs, cityUnitIds]
  )

  const openFieldJobs = React.useMemo(
    () => cityJobs.filter((j) => j.status !== "finished"),
    [cityJobs]
  )

  const inProgressFieldJobsCount = React.useMemo(
    () => openFieldJobs.filter((j) => j.status === "in_progress").length,
    [openFieldJobs]
  )

  const cityLocks = React.useMemo(
    () =>
      smartLocks.filter((lock) =>
        cityUnits.some((u) => u.lockIds.includes(lock.resourceId))
      ),
    [smartLocks, cityUnits]
  )

  const lowBatteryLocks = React.useMemo(
    () =>
      cityLocks
        .filter((l) => l.batteryLevel !== null && l.batteryLevel <= 15)
        .sort((a, b) => (a.batteryLevel ?? 100) - (b.batteryLevel ?? 100)),
    [cityLocks]
  )

  // Prioritized "Needs Attention" cases (top 5 non-resolved, sorted by priority then contradiction)
  const prioritizedCases = React.useMemo(() => {
    return [...openCases]
      .sort((a, b) => {
        const prioDiff = CASE_PRIORITY_META[a.priority].order - CASE_PRIORITY_META[b.priority].order
        if (prioDiff !== 0) return prioDiff
        const aContra = a.contradiction ? 0 : 1
        const bContra = b.contradiction ? 0 : 1
        return aContra - bContra
      })
      .slice(0, 5)
  }, [openCases])

  // Live interactive urgent tasks checklist from urgent/high open cases
  const urgentTaskItems = React.useMemo(() => {
    const items: {
      key: string
      caseId: string
      casePriority: "urgent" | "high"
      unitLabel: string
      task: (typeof cases)[number]["tasks"][number]
    }[] = []

    const eligibleCases = [...openCases]
      .filter((c) => c.priority === "urgent" || c.priority === "high")
      .sort((a, b) => CASE_PRIORITY_META[a.priority].order - CASE_PRIORITY_META[b.priority].order)

    for (const cs of eligibleCases) {
      const linkedUnits = getCaseUnits(cs, units)
      const unitLabel = linkedUnits[0]?.name ?? cs.city
      for (const task of cs.tasks) {
        const key = `${cs.id}:${task.id}`
        if (!task.done || toggledTaskKeys.has(key)) {
          items.push({
            key,
            caseId: cs.id,
            casePriority: cs.priority === "urgent" ? "urgent" : "high",
            unitLabel,
            task,
          })
        }
      }
    }

    return items.slice(0, 6)
  }, [openCases, units, toggledTaskKeys])

  const openUrgentTasksCount = React.useMemo(
    () =>
      openCases
        .filter((c) => c.priority === "urgent" || c.priority === "high")
        .reduce((sum, c) => sum + c.tasks.filter((t) => !t.done).length, 0),
    [openCases]
  )

  // Notifications feed powered by buildAdminNotifications
  const cityNotifications = React.useMemo(() => {
    const all = buildAdminNotifications({
      cases,
      conversations,
      smartLocks,
      ownerApprovals,
      emails,
      units,
      reservations,
    })
    return all.filter((item) => cityFilter === "all" || !item.city || item.city === cityFilter)
  }, [cases, conversations, smartLocks, ownerApprovals, emails, units, reservations, cityFilter])

  const filteredNotifications = React.useMemo(() => {
    if (notifFilter === "all") return cityNotifications
    return cityNotifications.filter((n) => n.category === notifFilter)
  }, [cityNotifications, notifFilter])

  const visibleNotifications = showAllNotifs
    ? filteredNotifications
    : filteredNotifications.slice(0, 6)

  const unreadNotifCount = React.useMemo(
    () => cityNotifications.filter((n) => n.unread && !readNotifIds.has(n.id)).length,
    [cityNotifications, readNotifIds]
  )

  const markAllNotificationsRead = () => {
    setReadNotifIds(new Set(cityNotifications.map((n) => n.id)))
  }

  const handleToggleTask = (caseId: string, taskId: string) => {
    const key = `${caseId}:${taskId}`
    setToggledTaskKeys((prev) => new Set(prev).add(key))
    toggleCaseTask(caseId, taskId)
  }

  const activePartners = React.useMemo(
    () => FIELD_PARTNERS.filter((p) => cityFilter === "all" || p.city === cityFilter),
    [cityFilter]
  )

  const handledApprovalsCount = cityOwnerApprovals.filter((a) => a.status !== "pending").length
  const totalPendingApprovals = pendingOwnerApprovals.length + cityDecisions.length
  const primaryLowLock = lowBatteryLocks[0] ?? null

  const kpiMetrics: readonly {
    label: string
    value: string
    href: string
    chipLabel: string
    chipTone: KpiChipTone
    valueAlert?: boolean
  }[] = [
    {
      label: "Urgent open",
      value: String(urgentOpenCases.length),
      href: "/admin/tasks",
      chipLabel:
        urgentOpenCases.length > 0
          ? `${openCases.length} open ${openCases.length === 1 ? "case" : "cases"} total`
          : "No urgent escalations",
      chipTone: urgentOpenCases.length > 0 ? "destructive" : "success",
      valueAlert: urgentOpenCases.length > 0,
    },
    {
      label: "Pending approvals",
      value: String(totalPendingApprovals),
      href: "/admin/approvals",
      chipLabel:
        pendingOwnerTotalEur > 0
          ? `€${pendingOwnerTotalEur.toLocaleString("de-DE")} pending`
          : `${cityDecisions.length} ops · 0 quotes`,
      chipTone: pendingOwnerTotalEur > 0 ? "warning" : "neutral",
    },
    {
      label: "Unread guest threads",
      value: String(unreadGuestThreadsCount),
      href: "/inbox",
      chipLabel:
        unreadGuestThreadsCount > 0
          ? `of ${cityConversations.length} active threads`
          : `${cityConversations.length} active · all read`,
      chipTone: unreadGuestThreadsCount > 0 ? "brand" : "success",
    },
    {
      label: "Open field jobs",
      value: String(openFieldJobs.length),
      href: "/admin/operations",
      chipLabel: primaryLowLock
        ? `${primaryLowLock.name} · ${primaryLowLock.batteryLevel}%`
        : `${inProgressFieldJobsCount} in progress · locks ok`,
      chipTone: primaryLowLock ? "destructive" : "success",
    },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background">
      <AdminHeader activeTab="dashboard" title="Dashboard" />

      <div className="min-h-0 flex-1 overflow-y-auto bg-background py-6 sm:py-8">
        <div className="mx-auto max-w-6xl space-y-7 px-4 sm:px-6 lg:px-8">
          {/* Page header */}
          <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div className="min-w-0 space-y-1">
              <h1 className="text-2xl font-semibold tracking-tight text-balance text-title sm:text-3xl">
                Operations Dashboard
              </h1>
              <p className="text-base text-pretty text-muted-foreground sm:text-sm">
                Saturday, Nov 28 · Berlin &amp; Vienna shift overview
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div
                className={SEGMENTED_TRACK}
                role="tablist"
                aria-label="Filter dashboard by city"
              >
                {CITY_TABS.map((tab) => {
                  const isSelected = cityFilter === tab.id
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={isSelected}
                      onClick={() => setCityFilter(tab.id)}
                      className={cn(
                        "rounded-[calc(var(--radius-lg)-3px)] px-3 py-1 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                        PRESSABLE,
                        isSelected ? SEGMENTED_ACTIVE : "text-muted-foreground hover:text-title"
                      )}
                    >
                      {tab.label}
                    </button>
                  )
                })}
              </div>

              <Button
                variant="brand"
                nativeButton={false}
                render={<Link href="/admin/tasks" />}
              >
                Open Task Board
                <ArrowRightIcon className="size-4 shrink-0" />
              </Button>
            </div>
          </header>

          {/* KPI stats strip — solid Mono panel, clickable cells, container-queried, zero icons */}
          <section aria-label="Shift overview metrics" className="@container">
            <div
              className={cn(
                PANEL_SURFACE,
                "grid grid-cols-2 overflow-hidden @2xl:grid-cols-4"
              )}
            >
              {kpiMetrics.map((metric, idx) => (
                <Link
                  key={metric.label}
                  href={metric.href}
                  className={cn(
                    "group flex min-w-0 flex-col justify-between p-4 outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30 sm:p-5",
                    PRESSABLE,
                    idx === 1 && "border-l border-border/70",
                    idx === 2 && "border-t border-border/70 @2xl:border-t-0 @2xl:border-l",
                    idx === 3 && "border-t border-l border-border/70 @2xl:border-t-0"
                  )}
                >
                  <span className="truncate font-mono text-[11px] font-medium uppercase tracking-wide text-faint">
                    {metric.label}
                  </span>
                  <span
                    className={cn(
                      "mt-2 font-mono text-3xl font-semibold tracking-tight tabular-nums",
                      metric.valueAlert ? "text-destructive" : "text-title"
                    )}
                  >
                    {metric.value}
                  </span>
                  <span className="mt-2.5 flex min-w-0">
                    <span
                      className={cn(
                        "inline-flex max-w-full items-center truncate rounded-md px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums",
                        KPI_CHIP_TONE_CLASS[metric.chipTone]
                      )}
                    >
                      {metric.chipLabel}
                    </span>
                  </span>
                </Link>
              ))}
            </div>
          </section>

          {/* Main 2-column content */}
          <div className="grid items-start gap-7 lg:grid-cols-12">
            {/* Left column: Needs Attention + Pending Approvals callout + Urgent Tasks */}
            <div className="min-w-0 space-y-7 lg:col-span-7">
              {/* Needs Attention */}
              <section aria-labelledby="needs-attention-heading" className="space-y-3.5">
                <div className="flex min-h-8 items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <h2
                      id="needs-attention-heading"
                      className="text-base font-semibold text-title"
                    >
                      Needs attention
                    </h2>
                    <span className="rounded-md bg-panel px-2 py-0.5 font-mono text-[11px] font-medium text-muted-foreground tabular-nums">
                      {openCases.length}
                    </span>
                  </div>
                  <Link
                    href="/admin/tasks"
                    className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-muted-foreground hover:text-title"
                  >
                    <span>View all on Task Board</span>
                    <ArrowRightIcon className="size-3.5 shrink-0" />
                  </Link>
                </div>

                {/* Pending Owner Approvals callout — solid Mono warning-muted squircle */}
                {pendingOwnerApprovals.length > 0 && topPendingApproval && (
                  <div className="rounded-xl bg-warning-muted px-4 py-3.5 sm:px-5">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                      <div className="flex min-w-0 items-start gap-2.5">
                        <div className="flex h-lh shrink-0 items-center text-sm">
                          <CircleAlertIcon className="size-4 shrink-0 text-warning" />
                        </div>
                        <div className="min-w-0 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-base font-semibold tracking-tight text-title tabular-nums">
                              €{pendingOwnerTotalEur.toLocaleString("de-DE")}
                            </span>
                            <Badge
                              variant="warning"
                              className="rounded-md bg-background text-warning ring-1 ring-border/60"
                            >
                              {pendingOwnerApprovals.length}{" "}
                              {pendingOwnerApprovals.length === 1
                                ? "owner quote pending"
                                : "owner quotes pending"}
                            </Badge>
                          </div>
                          <p className="line-clamp-2 text-xs text-pretty text-muted-foreground sm:truncate">
                            Top:{" "}
                            <span className="font-medium text-foreground">
                              {topPendingApproval.title}
                            </span>{" "}
                            · {topPendingApproval.unitName} ·{" "}
                            <span className="font-mono tabular-nums">
                              €{topPendingApproval.amountEur.toLocaleString("de-DE")}
                            </span>
                          </p>
                        </div>
                      </div>

                      <div className="flex flex-wrap shrink-0 items-center gap-2 sm:flex-nowrap">
                        <Button
                          type="button"
                          variant="tactile-soft"
                          size="sm"
                          onClick={() =>
                            respondOwnerApproval(
                              topPendingApproval.id,
                              "approved",
                              "Approved via Operations Dashboard"
                            )
                          }
                        >
                          Approve €{topPendingApproval.amountEur.toLocaleString("de-DE")}
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          nativeButton={false}
                          render={<Link href="/admin/approvals" />}
                        >
                          Review all
                        </Button>
                      </div>
                    </div>
                  </div>
                )}

                {prioritizedCases.length === 0 ? (
                  <div
                    className={cn(
                      PANEL_SURFACE,
                      "p-6 text-center text-sm text-muted-foreground"
                    )}
                  >
                    All cases in {cityFilter === "all" ? "Berlin & Vienna" : cityFilter} are
                    resolved.
                  </div>
                ) : (
                  <ul
                    role="list"
                    className={cn(PANEL_SURFACE, "space-y-2 p-2")}
                  >
                    {prioritizedCases.map((cs) => {
                      const priorityMeta = CASE_PRIORITY_META[cs.priority]
                      const linkedUnits = getCaseUnits(cs, units)
                      const primaryUnitName = linkedUnits[0]?.name ?? cs.city
                      const isUrgent = cs.priority === "urgent"

                      return (
                        <li
                          key={cs.id}
                          className="rounded-lg bg-background p-4 ring-1 ring-border/60"
                        >
                          <div className="min-w-0 space-y-2">
                            {/* Line 1: Key anchor title + right-aligned Open button */}
                            <div className="flex items-start justify-between gap-3">
                              <p className="min-w-0 flex-1 break-words text-sm leading-snug font-semibold text-title">
                                {cs.title}
                              </p>
                              <Button
                                variant="tactile-soft"
                                size="sm"
                                nativeButton={false}
                                render={<Link href={`/admin/tasks#${cs.id}`} />}
                                className="shrink-0"
                              >
                                Open
                              </Button>
                            </div>

                            {/* Line 2: Structured scannable facts strip */}
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                              <Badge variant={priorityMeta.badgeVariant} className="rounded-md">
                                {priorityMeta.label}
                              </Badge>
                              <span className="font-mono font-medium text-faint tabular-nums">
                                {cs.id}
                              </span>
                              <span className="font-medium text-foreground">
                                {primaryUnitName} · {cs.city}
                              </span>
                              <span aria-hidden="true" className="text-faint">
                                ·
                              </span>
                              <span className="text-muted-foreground">{cs.ownerTeam}</span>
                              <span aria-hidden="true" className="text-faint">
                                ·
                              </span>
                              <span
                                className={cn(
                                  "font-mono tabular-nums",
                                  isUrgent ? "font-medium text-destructive" : "text-faint"
                                )}
                              >
                                {cs.slaLabel}
                              </span>
                            </div>

                            {/* Line 3: Single sharpest signal */}
                            {cs.contradiction ? (
                              <div className="flex min-w-0 items-start gap-2 rounded-lg bg-warning-muted px-2.5 py-1.5 text-xs font-medium text-warning">
                                <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                                <span className="min-w-0 flex-1 line-clamp-1">{cs.contradiction}</span>
                              </div>
                            ) : (
                              <p className="line-clamp-1 text-xs text-muted-foreground">
                                <span className="font-medium text-foreground">Next:</span>{" "}
                                {cs.aiNextMove}
                              </p>
                            )}
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </section>

              {/* Urgent Tasks live interactive checklist */}
              <section aria-labelledby="urgent-tasks-heading" className="space-y-3.5">
                <div className="flex min-h-8 items-center justify-between gap-3">
                  <h2 id="urgent-tasks-heading" className="text-base font-semibold text-title">
                    Urgent tasks
                  </h2>
                  <span className="rounded-md bg-panel px-2.5 py-0.5 font-mono text-[11px] font-medium text-muted-foreground tabular-nums">
                    {openUrgentTasksCount} open
                  </span>
                </div>

                {urgentTaskItems.length === 0 ? (
                  <div
                    className={cn(
                      PANEL_SURFACE,
                      "p-6 text-center text-sm text-muted-foreground"
                    )}
                  >
                    No open urgent or high-priority tasks remaining.
                  </div>
                ) : (
                  <ul
                    role="list"
                    className={cn(PANEL_SURFACE, "divide-y divide-border/70 overflow-hidden")}
                  >
                    {urgentTaskItems.map(({ key, caseId, casePriority, unitLabel, task }) => {
                      const inputId = `dash-task-${caseId}-${task.id}`
                      const dueIsUrgent =
                        !task.done &&
                        (casePriority === "urgent" || isUrgentDueLabel(task.dueLabel))

                      return (
                        <li
                          key={key}
                          className="flex items-start justify-between gap-3 px-4 py-3.5 sm:px-5"
                        >
                          <div className="flex min-w-0 flex-1 items-start gap-3">
                            <div className="flex h-lh shrink-0 items-center text-sm">
                              <Checkbox
                                id={inputId}
                                checked={task.done}
                                onCheckedChange={() => handleToggleTask(caseId, task.id)}
                                aria-label={task.title}
                              />
                            </div>
                            <div className="min-w-0 flex-1 space-y-1.5">
                              <div className="flex items-start gap-2">
                                <span
                                  aria-hidden="true"
                                  className={cn(
                                    "mt-1.5 size-2 shrink-0 rounded-full",
                                    task.done
                                      ? "bg-border"
                                      : casePriority === "urgent"
                                        ? "bg-destructive"
                                        : "bg-warning"
                                  )}
                                />
                                <label
                                  htmlFor={inputId}
                                  className={cn(
                                    "block cursor-pointer text-sm font-medium leading-snug",
                                    task.done
                                      ? "text-muted-foreground line-through"
                                      : "text-title"
                                  )}
                                >
                                  {task.title}
                                </label>
                              </div>

                              <div className="flex flex-wrap items-center gap-2 pl-4 text-xs">
                                <span
                                  className={cn(
                                    "inline-flex items-center rounded-md px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums",
                                    dueIsUrgent
                                      ? "bg-destructive-muted text-destructive"
                                      : "bg-background text-muted-foreground ring-1 ring-border/60"
                                  )}
                                >
                                  {task.dueLabel}
                                </span>
                                <Badge variant="secondary" className="rounded-md">
                                  {task.team}
                                </Badge>
                                <span className="truncate text-muted-foreground">{unitLabel}</span>
                              </div>
                            </div>
                          </div>

                          <Link
                            href={`/admin/tasks#${caseId}`}
                            className={cn(
                              "inline-flex shrink-0 items-center gap-1 rounded-md bg-background px-2.5 py-1 font-mono text-[11px] font-medium text-foreground ring-1 ring-border/60 tabular-nums hover:bg-chip-hover",
                              PRESSABLE
                            )}
                          >
                            <span>{caseId}</span>
                            <ChevronRightIcon className="size-3 shrink-0 text-faint" />
                          </Link>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </section>
            </div>

            {/* Right column: Notifications feed + Compact Shift Health */}
            <aside className="min-w-0 space-y-7 lg:col-span-5">
              {/* Notifications feed */}
              <section aria-labelledby="notifications-heading" className="space-y-3.5">
                <div className="flex min-h-8 items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <h2
                      id="notifications-heading"
                      className="text-base font-semibold text-title"
                    >
                      Notifications
                    </h2>
                    {unreadNotifCount > 0 ? (
                      <Badge variant="destructive" className="rounded-md font-mono tabular-nums">
                        {unreadNotifCount} unread
                      </Badge>
                    ) : (
                      <span className="rounded-md bg-panel px-2 py-0.5 font-mono text-[11px] font-medium text-muted-foreground">
                        Caught up
                      </span>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={markAllNotificationsRead}
                    disabled={unreadNotifCount === 0}
                    className={cn(
                      "rounded-md px-2.5 py-1 text-xs font-medium text-muted-foreground outline-none hover:bg-panel hover:text-title focus-visible:ring-2 focus-visible:ring-ring/30 disabled:pointer-events-none disabled:opacity-40",
                      PRESSABLE
                    )}
                  >
                    Mark all read
                  </button>
                </div>

                {/* Recessed Mono segmented filter on solid bg-background */}
                <div className="flex items-center justify-between gap-2">
                  <div
                    className={SEGMENTED_TRACK}
                    role="tablist"
                    aria-label="Filter notifications"
                  >
                    {NOTIF_TABS.map((tab) => {
                      const isSelected = notifFilter === tab.id
                      return (
                        <button
                          key={tab.id}
                          type="button"
                          role="tab"
                          aria-selected={isSelected}
                          onClick={() => {
                            setNotifFilter(tab.id)
                            setShowAllNotifs(false)
                          }}
                          className={cn(
                            "rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                            PRESSABLE,
                            isSelected
                              ? SEGMENTED_ACTIVE
                              : "text-muted-foreground hover:text-title"
                          )}
                        >
                          {tab.label}
                        </button>
                      )
                    })}
                  </div>

                  <span className="font-mono text-[11px] text-faint tabular-nums">
                    {filteredNotifications.length}
                  </span>
                </div>

                <div className={cn(PANEL_SURFACE, "overflow-hidden")}>
                  {visibleNotifications.length === 0 ? (
                    <div className="p-6 text-center text-sm text-muted-foreground">
                      No notifications in this category right now.
                    </div>
                  ) : (
                    <ul role="list" className="divide-y divide-border/70">
                      {visibleNotifications.map((item) => {
                        const isUnread = item.unread && !readNotifIds.has(item.id)
                        return (
                          <li key={item.id}>
                            <button
                              type="button"
                              onClick={() => {
                                setReadNotifIds((prev) => new Set(prev).add(item.id))
                                navigate(item.href)
                              }}
                              className={cn(
                                "flex w-full items-start gap-3 px-4 py-3.5 text-left outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30",
                                isUnread ? "bg-panel" : "bg-panel opacity-70 hover:opacity-100"
                              )}
                            >
                              <div className="flex h-lh shrink-0 items-center text-sm">
                                {item.tone === "destructive" ? (
                                  <TriangleAlertIcon className="size-4 shrink-0 text-destructive" />
                                ) : item.tone === "warning" ? (
                                  <CircleAlertIcon className="size-4 shrink-0 text-warning" />
                                ) : item.tone === "success" ? (
                                  <BadgeCheckIcon className="size-4 shrink-0 text-success" />
                                ) : (
                                  <InfoIcon className="size-4 shrink-0 text-muted-foreground" />
                                )}
                              </div>

                              <div className="min-w-0 flex-1 space-y-1">
                                <div className="flex items-center justify-between gap-2">
                                  <div className="flex min-w-0 items-center gap-1.5">
                                    {isUnread && (
                                      <span
                                        aria-hidden="true"
                                        className="size-1.5 shrink-0 rounded-full bg-title dark:bg-brand"
                                      />
                                    )}
                                    <p
                                      className={cn(
                                        "truncate text-sm",
                                        isUnread
                                          ? "font-semibold text-title"
                                          : "font-medium text-muted-foreground"
                                      )}
                                    >
                                      {item.title}
                                    </p>
                                  </div>
                                  <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                                    {item.time}
                                  </span>
                                </div>
                                <p className="line-clamp-2 text-xs leading-relaxed text-pretty text-muted-foreground">
                                  {item.body}
                                </p>
                              </div>
                            </button>
                          </li>
                        )
                      })}
                    </ul>
                  )}

                  {filteredNotifications.length > 6 && (
                    <div className="border-t border-border/70 px-4 py-2.5 text-center">
                      <button
                        type="button"
                        onClick={() => setShowAllNotifs((prev) => !prev)}
                        className={cn(
                          "rounded-md px-3 py-1 text-xs font-medium text-muted-foreground hover:bg-chip hover:text-title",
                          PRESSABLE
                        )}
                      >
                        {showAllNotifs
                          ? "Show fewer"
                          : `Show all ${filteredNotifications.length} notifications`}
                      </button>
                    </div>
                  )}
                </div>
              </section>

              {/* Compact Shift Health */}
              <section aria-labelledby="shift-health-heading" className="space-y-3.5">
                <div className="flex min-h-8 items-center justify-between gap-3">
                  <h2 id="shift-health-heading" className="text-base font-semibold text-title">
                    Shift health
                  </h2>
                  <span className="font-mono text-xs text-faint">
                    {cityFilter === "all" ? "Berlin · Vienna" : cityFilter}
                  </span>
                </div>

                <ul
                  role="list"
                  className={cn(PANEL_SURFACE, "divide-y divide-border/70 overflow-hidden")}
                >
                  <li>
                    <Link
                      href="/admin/operations"
                      className="group flex items-center justify-between gap-3 px-4 py-3.5 outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <p className="text-sm font-medium text-title">Smart lock batteries</p>
                        <p className="truncate text-xs text-muted-foreground">
                          {lowBatteryLocks.length > 0
                            ? lowBatteryLocks
                                .map((l) => `${l.name} (${l.batteryLevel}%)`)
                                .join(" · ")
                            : `${cityLocks.length} locks online & healthy`}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <Badge
                          variant={lowBatteryLocks.length > 0 ? "destructive" : "success"}
                          className="rounded-md font-mono tabular-nums"
                        >
                          {primaryLowLock
                            ? `${primaryLowLock.batteryLevel}% critical`
                            : "Healthy"}
                        </Badge>
                        <ChevronRightIcon className="size-4 shrink-0 text-faint" />
                      </div>
                    </Link>
                  </li>

                  <li>
                    <Link
                      href="/admin/operations"
                      className="group flex items-center justify-between gap-3 px-4 py-3.5 outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <p className="text-sm font-medium text-title">Active field partners</p>
                        <p className="truncate text-xs text-muted-foreground">
                          {activePartners.map((p) => p.name).join(" · ")} · {openFieldJobs.length}{" "}
                          open
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <Badge
                          variant="secondary"
                          className="rounded-md font-mono tabular-nums group-hover:bg-chip-hover"
                        >
                          {activePartners.length}{" "}
                          {activePartners.length === 1 ? "partner active" : "partners active"}
                        </Badge>
                        <ChevronRightIcon className="size-4 shrink-0 text-faint" />
                      </div>
                    </Link>
                  </li>

                  <li>
                    <Link
                      href="/admin/approvals"
                      className="group flex items-center justify-between gap-3 px-4 py-3.5 outline-none hover:bg-chip focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <p className="text-sm font-medium text-title">Owner quotes &amp; sign-offs</p>
                        <p className="truncate text-xs text-muted-foreground">
                          {resolvedCasesCount} resolved · {handledApprovalsCount} signed off
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <Badge
                          variant={
                            pendingOwnerApprovals.length > 0
                              ? "warning"
                              : totalPendingApprovals > 0
                                ? "secondary"
                                : "success"
                          }
                          className={cn(
                            "rounded-md font-mono tabular-nums",
                            pendingOwnerApprovals.length === 0 &&
                              totalPendingApprovals > 0 &&
                              "group-hover:bg-chip-hover"
                          )}
                        >
                          {pendingOwnerApprovals.length > 0
                            ? `${pendingOwnerApprovals.length} ${pendingOwnerApprovals.length === 1 ? "quote" : "quotes"} pending`
                            : totalPendingApprovals > 0
                              ? `${totalPendingApprovals} ops pending`
                              : "All clear"}
                        </Badge>
                        <ChevronRightIcon className="size-4 shrink-0 text-faint" />
                      </div>
                    </Link>
                  </li>
                </ul>
              </section>
            </aside>
          </div>
        </div>
      </div>
    </div>
  )
}
