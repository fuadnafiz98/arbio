import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BadgeCheckIcon,
  BellIcon,
  BoltIcon,
  CalendarIcon,
  CircleAlertIcon,
  ClipboardIcon,
  FrameIcon,
  InfoIcon,
  LayersIcon,
  Settings2Icon,
} from "@workspace/ui/components/icons"
import { ArbioWordmark } from "@workspace/ui/components/logo"
import { Popover, PopoverContent, PopoverTrigger } from "@workspace/ui/components/popover"
import { SidebarTrigger, useSidebar } from "@workspace/ui/components/sidebar"
import { cn } from "@workspace/ui/lib/utils"

import { ThemeToggle } from "@/components/theme-toggle"
import { useArbioStore } from "@/data/store"
import { Link, navigate } from "@/lib/router"
import {
  buildTeamNotifications,
  TEAMS_TABS,
  type TeamNotification,
  type TeamsRouteId,
} from "./team-helpers"

const TAB_ICONS: Record<TeamsRouteId, React.ComponentType<{ className?: string }>> = {
  dashboard: FrameIcon,
  board: LayersIcon,
  calendar: CalendarIcon,
  technician: Settings2Icon,
  cleaner: ClipboardIcon,
  approvals: BadgeCheckIcon,
}

interface TeamsShellProps {
  activeTab: TeamsRouteId
  title: string
  actions?: React.ReactNode
  children: React.ReactNode
  /** Set true when the page manages its own internal scrolling (e.g. Kanban board). */
  fullBleed?: boolean
}

export function TeamsShell({
  activeTab,
  title,
  actions,
  children,
  fullBleed = false,
}: TeamsShellProps) {
  const {
    cases,
    jobs,
    ownerApprovals,
    smartLocks,
    units,
    conversations,
    readNotificationIds,
    markNotificationRead,
    markAllNotificationsRead,
  } = useArbioStore()
  const { open: sidebarOpen, isMobile } = useSidebar()
  const [notifOpen, setNotifOpen] = React.useState(false)
  const readIds = React.useMemo(() => new Set(readNotificationIds), [readNotificationIds])

  const notifications = React.useMemo(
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

  const unreadCount = notifications.filter((n) => n.unread && !readIds.has(n.id)).length
  const urgentCount = cases.filter((c) => c.priority === "urgent" && c.status !== "resolved").length
  const techOpenCount = jobs.filter(
    (j) => j.department === "maintenance" && j.status !== "finished"
  ).length
  const cleanerOpenCount = jobs.filter(
    (j) => j.department === "housekeeping" && j.status !== "finished"
  ).length
  const pendingApprovalsCount = ownerApprovals.filter((a) => a.status === "pending").length

  const tabCounts: Partial<Record<TeamsRouteId, { count: number; urgent?: boolean }>> = {
    dashboard: unreadCount > 0 ? { count: unreadCount, urgent: urgentCount > 0 } : undefined,
    board: urgentCount > 0 ? { count: urgentCount, urgent: true } : undefined,
    technician: techOpenCount > 0 ? { count: techOpenCount } : undefined,
    cleaner: cleanerOpenCount > 0 ? { count: cleanerOpenCount } : undefined,
    approvals:
      pendingApprovalsCount > 0 ? { count: pendingApprovalsCount, urgent: true } : undefined,
  }

  const showWordmark = !sidebarOpen || isMobile

  const handleNotificationSelect = (item: TeamNotification) => {
    markNotificationRead(item.id)
    setNotifOpen(false)
    navigate(item.targetHref)
  }

  const handleMarkAllRead = () => {
    markAllNotificationsRead(notifications.map((n) => n.id))
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background">
      {/* Top Header — calm 3-zone layout (ui-design/navigation.md) */}
      <header className="shrink-0 border-b border-border/70 bg-background pt-[env(safe-area-inset-top)]">
        <div className="flex h-14 items-center gap-3 px-4 md:px-6">
          {/* Left: Sidebar toggle + page title */}
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <SidebarTrigger className="relative -ml-1 shrink-0" />
            {showWordmark ? (
              <Link
                href="/teams/dashboard"
                aria-label="Teams Dashboard"
                className="inline-flex shrink-0 items-center gap-2 rounded-md py-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
              >
                <ArbioWordmark className="h-[17px] w-auto text-title" />
                <span className="hidden text-xs text-faint sm:inline">/ {title}</span>
              </Link>
            ) : (
              <span className="truncate text-sm font-semibold text-title">{title}</span>
            )}
          </div>

          {/* Center: Text-only desktop role navigation (no icons in header nav) */}
          <nav
            aria-label="Teams workspace navigation"
            className="hidden items-center gap-1 text-sm lg:flex"
          >
            {TEAMS_TABS.map((tab) => {
              const active = tab.id === activeTab
              const badge = tabCounts[tab.id]
              return (
                <Link
                  key={tab.id}
                  href={tab.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 font-medium whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                    active
                      ? "bg-panel text-title"
                      : "text-muted-foreground hover:bg-panel/60 hover:text-title"
                  )}
                >
                  <span>{tab.label}</span>
                  {badge && badge.count > 0 && (
                    <span
                      className={cn(
                        "inline-flex min-w-5 items-center justify-center rounded-full px-1.5 py-0.5 font-mono text-[11px] leading-none tabular-nums",
                        badge.urgent
                          ? "bg-destructive-muted text-destructive"
                          : "bg-secondary text-muted-foreground"
                      )}
                    >
                      {badge.count}
                    </span>
                  )}
                </Link>
              )
            })}
          </nav>

          {/* Right: Actions + Notification Bell + Theme */}
          <div className="flex flex-1 items-center justify-end gap-1.5">
            {actions}

            <Popover open={notifOpen} onOpenChange={setNotifOpen}>
              <PopoverTrigger
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={
                      unreadCount > 0 ? `Notifications (${unreadCount} unread)` : "Notifications"
                    }
                    className="relative rounded-full"
                  />
                }
              >
                <span
                  className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                  aria-hidden="true"
                />
                <BellIcon className="size-4 shrink-0" />
                {unreadCount > 0 && (
                  <span
                    aria-hidden="true"
                    className="absolute top-1.5 right-1.5 size-2 rounded-full bg-destructive ring-2 ring-background"
                  />
                )}
              </PopoverTrigger>

              <PopoverContent align="end" sideOffset={8} className="w-[min(22rem,calc(100vw-2rem))] p-0 sm:w-96">
                <div className="flex items-center justify-between border-b border-border/70 px-4 py-3">
                  <div className="flex items-center gap-2">
                    <p className="text-sm font-semibold text-title">Team Alerts</p>
                    {unreadCount > 0 && (
                      <Badge variant="destructive" className="rounded-full font-mono text-[11px]">
                        {unreadCount} new
                      </Badge>
                    )}
                  </div>
                  {unreadCount > 0 && (
                    <button
                      type="button"
                      onClick={handleMarkAllRead}
                      className="rounded-md px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-panel hover:text-title"
                    >
                      Mark all read
                    </button>
                  )}
                </div>

                <div className="max-h-80 overflow-y-auto overscroll-contain">
                  {notifications.length === 0 ? (
                    <div className="px-4 py-8 text-center text-sm text-muted-foreground">
                      Everything is calm. No active alerts.
                    </div>
                  ) : (
                    <ul role="list" className="divide-y divide-border/60">
                      {notifications.slice(0, 8).map((item) => {
                        const isUnread = item.unread && !readIds.has(item.id)
                        return (
                          <li key={item.id}>
                            <button
                              type="button"
                              onClick={() => handleNotificationSelect(item)}
                              className={cn(
                                "flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-panel/70 active:bg-panel",
                                isUnread && "bg-panel/40"
                              )}
                            >
                              <span className="mt-0.5 shrink-0">
                                {item.severity === "urgent" ? (
                                  <BoltIcon className="size-4 text-destructive" />
                                ) : item.severity === "warning" ? (
                                  <CircleAlertIcon className="size-4 text-warning" />
                                ) : (
                                  <InfoIcon className="size-4 text-muted-foreground" />
                                )}
                              </span>
                              <div className="min-w-0 flex-1 space-y-0.5">
                                <div className="flex items-center justify-between gap-2">
                                  <p className="truncate text-sm font-medium text-title">
                                    {item.title}
                                  </p>
                                  <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                                    {item.timeLabel}
                                  </span>
                                </div>
                                <p className="line-clamp-2 text-xs text-muted-foreground">
                                  {item.body}
                                </p>
                              </div>
                            </button>
                          </li>
                        )
                      })}
                    </ul>
                  )}
                </div>
              </PopoverContent>
            </Popover>

            <ThemeToggle />
          </div>
        </div>
      </header>

      {/* Main Content */}
      {fullBleed ? (
        <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">{children}</main>
      ) : (
        <main className="min-h-0 min-w-0 flex-1 overflow-x-hidden overflow-y-auto overscroll-contain">
          {children}
        </main>
      )}

      {/* Mobile Native Bottom Tab Bar (< lg) */}
      <nav
        aria-label="Teams mobile navigation"
        className="shrink-0 border-t border-border/70 bg-background/95 backdrop-blur-md pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        <div className="grid grid-cols-6 px-1 py-1">
          {TEAMS_TABS.map((tab) => {
            const Icon = TAB_ICONS[tab.id]
            const active = tab.id === activeTab
            const badge = tabCounts[tab.id]
            return (
              <Link
                key={tab.id}
                href={tab.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "relative flex min-h-12 flex-col items-center justify-center gap-0.5 rounded-xl px-1 py-1.5 text-[11px] font-medium transition-transform duration-100 ease-out active:scale-[0.95]",
                  active ? "text-title" : "text-muted-foreground"
                )}
              >
                <span className="relative inline-flex items-center justify-center">
                  <Icon className={cn("size-5 shrink-0", active ? "text-title" : "text-muted-foreground")} />
                  {badge && badge.count > 0 && (
                    <span
                      className={cn(
                        "absolute -top-1.5 -right-2.5 flex min-w-4 items-center justify-center rounded-full px-1 font-mono text-[10px] leading-4 tabular-nums",
                        badge.urgent
                          ? "bg-destructive text-white"
                          : "bg-title text-background"
                      )}
                    >
                      {badge.count}
                    </span>
                  )}
                </span>
                <span className="truncate">{tab.shortLabel}</span>
              </Link>
            )
          })}
        </div>
      </nav>
    </div>
  )
}
