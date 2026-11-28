import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  BadgeCheckIcon,
  BellIcon,
  BoltIcon,
  CheckIcon,
  CircleAlertIcon,
  ClipboardIcon,
  InfoIcon,
  Settings2Icon,
  TriangleAlertIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter, type SegmentedOption } from "@/components/segmented-filter"
import {
  buildTeamNotifications,
  formatEur,
  getInitials,
  type TeamNotification,
} from "@/components/teams/team-helpers"
import { TeamsShell } from "@/components/teams/teams-shell"
import { useArbioStore } from "@/data/store"
import type { CasePriority, PersonRecord } from "@/data/types"
import { Link } from "@/lib/router"

type CityFilter = "all" | "Berlin" | "Vienna"
type NotifFilter = "all" | "urgent" | "approval" | "field"

const CITY_OPTIONS: readonly SegmentedOption<CityFilter>[] = [
  { value: "all", label: "All" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
]

const NOTIF_OPTIONS: readonly SegmentedOption<NotifFilter>[] = [
  { value: "all", label: "All" },
  { value: "urgent", label: "Urgent" },
  { value: "approval", label: "Approvals" },
  { value: "field", label: "Field" },
]

const PRIORITY_RANK: Record<CasePriority, number> = {
  urgent: 0,
  high: 1,
  medium: 2,
  low: 3,
}

const PRIORITY_META: Record<
  CasePriority,
  { label: string; variant: "destructive" | "warning" | "secondary" | "outline" }
> = {
  urgent: { label: "Urgent", variant: "destructive" },
  high: { label: "High", variant: "warning" },
  medium: { label: "Medium", variant: "secondary" },
  low: { label: "Low", variant: "outline" },
}

const ON_SHIFT_ROSTER_NAMES = [
  "Lena Hartmann",
  "Sophie Wendt",
  "Katharina Gruber",
  "Felix Brandt",
  "Olena Shevchenko",
  "Dario Lukić",
  "Haustechnik Kowalczyk",
] as const

function formatRosterCity(person: PersonRecord): string {
  const raw = typeof person.attributes?.city === "string" ? person.attributes.city : ""
  if (raw === "Wien") return "Vienna"
  return raw || "Remote"
}

function formatRosterShiftPill(person: PersonRecord): {
  label: string
  variant: "success" | "warning" | "secondary"
} {
  const availability =
    typeof person.attributes?.availability === "string"
      ? person.attributes.availability.toLowerCase()
      : ""

  if (availability.includes("07:00 to 15:00")) {
    return { label: "07:00–15:00", variant: "success" }
  }
  if (availability.includes("09:00 to 17:00")) {
    return { label: "09:00–17:00", variant: "success" }
  }
  if (availability.includes("emergency")) {
    return { label: "Emergency call", variant: "warning" }
  }
  if (availability.includes("on call")) {
    return { label: "On call", variant: "warning" }
  }
  if (availability.includes("weekend") || availability.includes("every day")) {
    return { label: "On shift", variant: "success" }
  }
  return { label: "Active", variant: "secondary" }
}

function formatRosterRole(person: PersonRecord): string {
  if (!person.description) return person.type
  const firstSentence = person.description.split(".")[0]?.trim()
  return firstSentence || person.type
}

function renderNotifIcon(item: TeamNotification) {
  if (item.severity === "urgent") {
    return item.category === "field" ? (
      <TriangleAlertIcon className="size-4 shrink-0 text-destructive" />
    ) : (
      <BoltIcon className="size-4 shrink-0 text-destructive" />
    )
  }
  if (item.severity === "warning") {
    return <CircleAlertIcon className="size-4 shrink-0 text-warning" />
  }
  return <InfoIcon className="size-4 shrink-0 text-muted-foreground" />
}

export function TeamDashboardPage() {
  const {
    cases,
    jobs,
    ownerApprovals,
    smartLocks,
    units,
    conversations,
    people,
    readNotificationIds,
    markNotificationRead,
    markAllNotificationsRead,
    updateCaseStatus,
    respondOwnerApproval,
  } = useArbioStore()

  const [cityFilter, setCityFilter] = React.useState<CityFilter>("all")
  const [notifFilter, setNotifFilter] = React.useState<NotifFilter>("all")
  const readNotifIds = React.useMemo(() => new Set(readNotificationIds), [readNotificationIds])
  const [showAllTasks, setShowAllTasks] = React.useState(false)
  const [showAllNotifs, setShowAllNotifs] = React.useState(false)

  // Live metrics (global shift overview)
  const openCases = React.useMemo(
    () => cases.filter((c) => c.status !== "resolved"),
    [cases]
  )

  const urgentNowCount = React.useMemo(
    () => openCases.filter((c) => c.priority === "urgent").length,
    [openCases]
  )

  const pendingApprovals = React.useMemo(
    () => ownerApprovals.filter((a) => a.status === "pending"),
    [ownerApprovals]
  )

  const pendingApprovalsEur = React.useMemo(
    () => pendingApprovals.reduce((sum, a) => sum + a.amountEur, 0),
    [pendingApprovals]
  )

  const openFieldJobs = React.useMemo(
    () => jobs.filter((j) => j.status !== "finished"),
    [jobs]
  )

  const techOpenCount = React.useMemo(
    () => openFieldJobs.filter((j) => j.department === "maintenance").length,
    [openFieldJobs]
  )

  const cleanerOpenCount = React.useMemo(
    () => openFieldJobs.filter((j) => j.department === "housekeeping").length,
    [openFieldJobs]
  )

  const blockedFieldCount = React.useMemo(
    () => openFieldJobs.filter((j) => j.status === "blocked").length,
    [openFieldJobs]
  )

  const lowBatteryLock = React.useMemo(
    () =>
      smartLocks
        .filter((l) => l.batteryLevel !== null && l.batteryLevel <= 15)
        .sort((a, b) => (a.batteryLevel ?? 100) - (b.batteryLevel ?? 100))[0] ?? null,
    [smartLocks]
  )

  const guestsWaitingCount = React.useMemo(
    () => conversations.filter((c) => c.hasUnreadMessages).length,
    [conversations]
  )

  // Pending approvals indexed by caseId for quick 1-tap approve on urgent rows
  const pendingApprovalByCase = React.useMemo(() => {
    const map = new Map<string, (typeof pendingApprovals)[number]>()
    for (const app of pendingApprovals) {
      const existing = map.get(app.caseId)
      if (!existing || app.amountEur < existing.amountEur) {
        map.set(app.caseId, app)
      }
    }
    return map
  }, [pendingApprovals])

  // Needs Attention Now: non-resolved cases filtered by city, sorted urgent first
  const attentionCases = React.useMemo(() => {
    return openCases
      .filter((c) => cityFilter === "all" || c.city === cityFilter)
      .sort((a, b) => {
        const prioDiff = PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority]
        if (prioDiff !== 0) return prioDiff
        const aHasApp = pendingApprovalByCase.has(a.id) ? 0 : 1
        const bHasApp = pendingApprovalByCase.has(b.id) ? 0 : 1
        if (aHasApp !== bHasApp) return aHasApp - bHasApp
        const aContra = a.contradiction ? 0 : 1
        const bContra = b.contradiction ? 0 : 1
        return aContra - bContra
      })
  }, [openCases, cityFilter, pendingApprovalByCase])

  const visibleAttentionCases = showAllTasks ? attentionCases : attentionCases.slice(0, 6)

  // Live Notifications Feed
  const allNotifications = React.useMemo(
    () =>
      buildTeamNotifications({
        cases,
        jobs,
        ownerApprovals,
        smartLocks,
        units,
        conversations,
      }),
    [cases, jobs, ownerApprovals, smartLocks, units, conversations]
  )

  const filteredNotifications = React.useMemo(() => {
    if (notifFilter === "all") return allNotifications
    if (notifFilter === "urgent") {
      return allNotifications.filter(
        (n) => n.severity === "urgent" || n.category === "urgent"
      )
    }
    return allNotifications.filter((n) => n.category === notifFilter)
  }, [allNotifications, notifFilter])

  const visibleNotifications = showAllNotifs
    ? filteredNotifications
    : filteredNotifications.slice(0, 6)

  const unreadCount = React.useMemo(
    () => allNotifications.filter((n) => n.unread && !readNotifIds.has(n.id)).length,
    [allNotifications, readNotifIds]
  )

  const markRead = React.useCallback(
    (id: string) => {
      markNotificationRead(id)
    },
    [markNotificationRead]
  )

  const markAllRead = React.useCallback(() => {
    markAllNotificationsRead(allNotifications.map((n) => n.id))
  }, [allNotifications, markAllNotificationsRead])

  // On Shift Right Now roster
  const shiftRoster = React.useMemo(() => {
    const byName = new Map(people.map((p) => [p.name, p]))
    return ON_SHIFT_ROSTER_NAMES.map((name) => byName.get(name)).filter(
      (p): p is PersonRecord => Boolean(p)
    )
  }, [people])

  const kpiMetrics = [
    {
      label: "Urgent now",
      value: String(urgentNowCount),
      detail: `of ${openCases.length} open ${openCases.length === 1 ? "task" : "tasks"}`,
      alert: urgentNowCount > 0,
    },
    {
      label: "Needs approval",
      value: String(pendingApprovals.length),
      detail:
        pendingApprovals.length > 0
          ? `${formatEur(pendingApprovalsEur)} awaiting decision`
          : "All owner quotes cleared",
      alert: pendingApprovals.length > 0,
    },
    {
      label: "Field jobs open",
      value: String(openFieldJobs.length),
      detail: blockedFieldCount > 0
        ? `${blockedFieldCount} blocked · ${techOpenCount} tech · ${cleanerOpenCount} clean`
        : lowBatteryLock
          ? `${lowBatteryLock.name} at ${lowBatteryLock.batteryLevel}%`
          : `${techOpenCount} tech · ${cleanerOpenCount} clean`,
      alert: blockedFieldCount > 0 || Boolean(lowBatteryLock),
    },
    {
      label: "Guests waiting",
      value: String(guestsWaitingCount),
      detail: `of ${conversations.length} active threads`,
      alert: false,
    },
  ]

  const rolePortals = [
    {
      id: "technician",
      label: "Technician",
      subtitle: "Locks & repairs",
      href: "/teams/technician",
      count: techOpenCount,
      urgent: Boolean(lowBatteryLock) || blockedFieldCount > 0,
      Icon: Settings2Icon,
    },
    {
      id: "cleaner",
      label: "Cleaner",
      subtitle: "Turnovers today",
      href: "/teams/cleaner",
      count: cleanerOpenCount,
      urgent: false,
      Icon: ClipboardIcon,
    },
    {
      id: "approvals",
      label: "Approvals",
      subtitle: "Owner & budget",
      href: "/teams/approvals",
      count: pendingApprovals.length,
      urgent: pendingApprovals.length > 0,
      Icon: BadgeCheckIcon,
    },
  ]

  return (
    <TeamsShell activeTab="dashboard" title="Team Dashboard">
      <div className="py-6 sm:py-8">
        <div className="mx-auto max-w-6xl space-y-8 px-4 sm:px-6 lg:px-8">
          {/* Page Header — single primary CTA on the entire page */}
          <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div className="min-w-0 space-y-1.5">
              <h1 className="text-2xl font-semibold tracking-tight text-balance text-title sm:text-3xl">
                Good morning, Lena
              </h1>
              <p className="text-base text-pretty text-muted-foreground sm:text-sm">
                Saturday 28 Nov · Berlin &amp; Vienna shift
              </p>
            </div>

            <div className="flex shrink-0 items-center">
              <Button
                variant="brand"
                nativeButton={false}
                render={<Link href="/teams/board" />}
              >
                Open Task Board
                <ArrowRightIcon className="size-4 shrink-0" />
              </Button>
            </div>
          </header>

          {/* KPI Stats Strip — container-queried, divider-separated, zero icons */}
          <section aria-label="Shift overview metrics" className="@container">
            <dl className="grid grid-cols-1 rounded-2xl border border-border/70 bg-background p-5 dark:border-white/10 dark:shadow-none @md:grid-cols-2 @3xl:grid-cols-4">
              {kpiMetrics.map((metric, idx) => (
                <div
                  key={metric.label}
                  className={cn(
                    "min-w-0",
                    idx === 0 && "pb-4 @md:pr-5 @md:pb-5 @3xl:pr-5 @3xl:pb-0",
                    idx === 1 &&
                      "border-t border-border/70 py-4 dark:border-white/10 @md:border-t-0 @md:border-l @md:pt-0 @md:pb-5 @md:pl-5 @3xl:px-5 @3xl:py-0",
                    idx === 2 &&
                      "border-t border-border/70 py-4 dark:border-white/10 @md:pt-5 @md:pr-5 @md:pb-0 @3xl:border-t-0 @3xl:border-l @3xl:px-5 @3xl:py-0",
                    idx === 3 &&
                      "border-t border-border/70 pt-4 dark:border-white/10 @md:border-l @md:pt-5 @md:pl-5 @3xl:border-t-0 @3xl:py-0 @3xl:pl-5"
                  )}
                >
                  <dt className="truncate text-xs font-medium text-muted-foreground">
                    {metric.label}
                  </dt>
                  <dd className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-title tabular-nums @3xl:text-3xl">
                    {metric.value}
                  </dd>
                  <p
                    className={cn(
                      "mt-1 truncate text-xs",
                      metric.alert ? "font-medium text-destructive" : "text-muted-foreground"
                    )}
                  >
                    {metric.detail}
                  </p>
                </div>
              ))}
            </dl>
          </section>

          {/* Main 2-column layout (single column on mobile) */}
          <div className="grid min-w-0 items-start gap-8 lg:grid-cols-12">
            {/* Left column: Needs Attention Now + Quick Role Portals */}
            <div className="min-w-0 space-y-8 lg:col-span-7">
              {/* Needs Attention Now */}
              <section aria-labelledby="needs-attention-heading" className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-2">
                    <h2
                      id="needs-attention-heading"
                      className="text-base font-semibold text-balance text-title"
                    >
                      Needs attention now
                    </h2>
                    <span className="font-mono text-xs text-faint tabular-nums">
                      {attentionCases.length}
                    </span>
                  </div>

                  <SegmentedFilter
                    value={cityFilter}
                    onChange={(next) => {
                      setCityFilter(next)
                      setShowAllTasks(false)
                    }}
                    options={CITY_OPTIONS}
                    ariaLabel="Filter tasks by city"
                    compact
                  />
                </div>

                {visibleAttentionCases.length === 0 ? (
                  <div className="rounded-2xl border border-border/70 bg-background p-6 text-center dark:border-white/10 dark:shadow-none">
                    <p className="text-base text-muted-foreground sm:text-sm">
                      All tasks in {cityFilter === "all" ? "Berlin & Vienna" : cityFilter} are
                      resolved.
                    </p>
                  </div>
                ) : (
                  <div className="overflow-hidden rounded-2xl border border-border/70 bg-background dark:border-white/10 dark:shadow-none">
                    <ul role="list" className="divide-y divide-border/70 dark:divide-white/10">
                      {visibleAttentionCases.map((cs) => {
                        const prio = PRIORITY_META[cs.priority]
                        const primaryUnit = units.find((u) =>
                          cs.unitResourceIds.includes(u.resourceId)
                        )
                        const unitLabel = primaryUnit?.name ?? cs.city
                        const linkedApproval = pendingApprovalByCase.get(cs.id)
                        const canQuickResolve =
                          !linkedApproval &&
                          (cs.priority === "medium" ||
                            cs.priority === "low" ||
                            cs.tasks.every((t) => t.done))

                        return (
                          <li
                            key={cs.id}
                            className="flex flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:px-5"
                          >
                            <div className="min-w-0 flex-1 space-y-1">
                              {/* Line 1: Case ID + Priority badge + title */}
                              <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 sm:flex-nowrap">
                                <span className="shrink-0 font-mono text-xs font-medium text-faint tabular-nums">
                                  {cs.id}
                                </span>
                                <Badge
                                  variant={prio.variant}
                                  className="shrink-0 rounded-full"
                                >
                                  {prio.label}
                                </Badge>
                                <Link
                                  href={`/teams/board#${cs.id}`}
                                  className="basis-full text-base font-medium leading-snug text-title hover:underline sm:min-w-0 sm:basis-auto sm:truncate sm:text-sm"
                                >
                                  {cs.title}
                                </Link>
                              </div>

                              {/* Line 2: Unit + City + Owner team */}
                              <p className="truncate text-sm text-muted-foreground">
                                {unitLabel} · {cs.city} · {cs.ownerTeam}
                              </p>
                            </div>

                            {/* Single quick 1-tap action */}
                            <div className="flex shrink-0 items-center justify-start sm:justify-end">
                              {linkedApproval ? (
                                <Button
                                  type="button"
                                  variant="tactile-soft"
                                  size="sm"
                                  onClick={() =>
                                    respondOwnerApproval(
                                      linkedApproval.id,
                                      "approved",
                                      "Approved from Team Dashboard"
                                    )
                                  }
                                >
                                  <CheckIcon className="size-3.5 shrink-0" />
                                  Approve {formatEur(linkedApproval.amountEur)}
                                </Button>
                              ) : canQuickResolve ? (
                                <Button
                                  type="button"
                                  variant="tactile-soft"
                                  size="sm"
                                  onClick={() => updateCaseStatus(cs.id, "resolved")}
                                >
                                  <CheckIcon className="size-3.5 shrink-0" />
                                  Resolve
                                </Button>
                              ) : (
                                <Button
                                  variant="tactile-soft"
                                  size="sm"
                                  nativeButton={false}
                                  render={<Link href={`/teams/board#${cs.id}`} />}
                                >
                                  Open task
                                </Button>
                              )}
                            </div>
                          </li>
                        )
                      })}
                    </ul>

                    {attentionCases.length > 6 && (
                      <div className="border-t border-border/70 px-4 py-2.5 text-center dark:border-white/10">
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setShowAllTasks((prev) => !prev)}
                          className="text-muted-foreground hover:text-title"
                        >
                          {showAllTasks
                            ? "Show fewer tasks"
                            : `Show all ${attentionCases.length} open tasks`}
                        </Button>
                      </div>
                    )}
                  </div>
                )}
              </section>

              {/* Quick Role Portals */}
              <section aria-labelledby="role-portals-heading" className="space-y-4">
                <h2
                  id="role-portals-heading"
                  className="text-base font-semibold text-balance text-title"
                >
                  Jump to team view
                </h2>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {rolePortals.map(({ id, label, subtitle, href, count, urgent, Icon }) => (
                    <Link
                      key={id}
                      href={href}
                      className="group flex items-center justify-between gap-3 rounded-2xl border border-border/70 bg-background p-4 transition-colors hover:bg-panel/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring dark:border-white/10 dark:shadow-none"
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-panel text-title dark:ring-1 dark:ring-white/5">
                          <Icon className="size-4 shrink-0" />
                        </span>
                        <div className="min-w-0">
                          <p className="truncate text-base font-medium text-title sm:text-sm">
                            {label}
                          </p>
                          <p className="truncate text-xs text-muted-foreground">{subtitle}</p>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        <Badge
                          variant={
                            count === 0 ? "secondary" : urgent ? "destructive" : "secondary"
                          }
                          className="shrink-0 rounded-full font-mono tabular-nums"
                        >
                          {count}
                        </Badge>
                        <ArrowRightIcon className="size-3.5 shrink-0 text-faint transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-title" />
                      </div>
                    </Link>
                  ))}
                </div>
              </section>
            </div>

            {/* Right column: Live Notifications Feed + On Shift Right Now */}
            <aside className="min-w-0 space-y-8 lg:col-span-5">
              {/* Live Notifications Feed */}
              <section aria-labelledby="live-notifications-heading" className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <BellIcon className="size-4 shrink-0 text-muted-foreground" />
                    <h2
                      id="live-notifications-heading"
                      className="text-base font-semibold text-balance text-title"
                    >
                      Live notifications
                    </h2>
                    {unreadCount > 0 && (
                      <Badge
                        variant="destructive"
                        className="shrink-0 rounded-full font-mono tabular-nums"
                      >
                        {unreadCount}
                      </Badge>
                    )}
                  </div>

                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={markAllRead}
                    disabled={unreadCount === 0}
                    className="text-muted-foreground hover:text-title"
                  >
                    Mark all read
                  </Button>
                </div>

                <SegmentedFilter
                  value={notifFilter}
                  onChange={(next) => {
                    setNotifFilter(next)
                    setShowAllNotifs(false)
                  }}
                  options={NOTIF_OPTIONS}
                  ariaLabel="Filter live notifications"
                  compact
                />

                <div className="overflow-hidden rounded-2xl border border-border/70 bg-background dark:border-white/10 dark:shadow-none">
                  {visibleNotifications.length === 0 ? (
                    <div className="p-6 text-center">
                      <p className="text-base text-muted-foreground sm:text-sm">
                        No alerts in this filter right now.
                      </p>
                    </div>
                  ) : (
                    <ul role="list" className="divide-y divide-border/70 dark:divide-white/10">
                      {visibleNotifications.map((item) => {
                        const isUnread = item.unread && !readNotifIds.has(item.id)
                        return (
                          <li
                            key={item.id}
                            className={cn(
                              "space-y-2.5 p-4 transition-colors",
                              isUnread && "bg-panel/35"
                            )}
                          >
                            <div className="flex items-start gap-3">
                              <div className="flex h-lh shrink-0 items-center text-sm">
                                {renderNotifIcon(item)}
                              </div>

                              <div className="min-w-0 flex-1 space-y-1">
                                <div className="flex items-center justify-between gap-2">
                                  <div className="flex min-w-0 items-center gap-1.5">
                                    {isUnread && (
                                      <span
                                        aria-label="Unread"
                                        className={cn(
                                          "size-1.5 shrink-0 rounded-full",
                                          item.severity === "urgent"
                                            ? "bg-destructive"
                                            : "bg-brand"
                                        )}
                                      />
                                    )}
                                    <p className="truncate text-base font-medium text-title sm:text-sm">
                                      {item.title}
                                    </p>
                                  </div>
                                  <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                                    {item.timeLabel}
                                  </span>
                                </div>

                                <p className="line-clamp-2 text-base text-pretty text-muted-foreground sm:text-sm">
                                  {item.body}
                                </p>
                              </div>
                            </div>

                            <div className="flex items-center justify-between gap-3 pl-7">
                              <span className="truncate text-xs text-faint">
                                {[item.unitName, item.city].filter(Boolean).join(" · ") ||
                                  "Operations"}
                              </span>

                              <Link
                                href={item.targetHref}
                                onClick={() => markRead(item.id)}
                                className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-title transition-colors hover:bg-panel focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                              >
                                <span>{item.actionLabel ?? "Open"}</span>
                                <ArrowRightIcon className="size-3 shrink-0" />
                              </Link>
                            </div>
                          </li>
                        )
                      })}
                    </ul>
                  )}

                  {filteredNotifications.length > 6 && (
                    <div className="border-t border-border/70 px-4 py-2.5 text-center dark:border-white/10">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => setShowAllNotifs((prev) => !prev)}
                        className="text-muted-foreground hover:text-title"
                      >
                        {showAllNotifs
                          ? "Show fewer alerts"
                          : `Show all ${filteredNotifications.length} alerts`}
                      </Button>
                    </div>
                  )}
                </div>
              </section>

              {/* On Shift Right Now */}
              <section aria-labelledby="on-shift-heading" className="space-y-4">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-2">
                    <UsersIcon className="size-4 shrink-0 text-muted-foreground" />
                    <h2
                      id="on-shift-heading"
                      className="text-base font-semibold text-balance text-title"
                    >
                      On shift right now
                    </h2>
                  </div>
                  <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                    {shiftRoster.length} active
                  </span>
                </div>

                <ul
                  role="list"
                  className="divide-y divide-border/70 overflow-hidden rounded-2xl border border-border/70 bg-background dark:divide-white/10 dark:border-white/10 dark:shadow-none"
                >
                  {shiftRoster.map((person) => {
                    const city = formatRosterCity(person)
                    const shiftPill = formatRosterShiftPill(person)
                    return (
                      <li
                        key={person._id}
                        className="flex items-center justify-between gap-3 px-4 py-3"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <span
                            aria-hidden="true"
                            className="flex size-8 shrink-0 items-center justify-center rounded-full bg-panel font-mono text-xs font-medium text-title dark:ring-1 dark:ring-white/5"
                          >
                            {getInitials(person.name)}
                          </span>
                          <div className="min-w-0">
                            <p className="truncate text-base font-medium text-title sm:text-sm">
                              {person.name}
                            </p>
                            <p className="truncate text-xs text-muted-foreground">
                              {formatRosterRole(person)} · {city}
                            </p>
                          </div>
                        </div>

                        <Badge
                          variant={shiftPill.variant}
                          className="shrink-0 rounded-full"
                        >
                          {shiftPill.label}
                        </Badge>
                      </li>
                    )
                  })}
                </ul>
              </section>
            </aside>
          </div>
        </div>
      </div>
    </TeamsShell>
  )
}
