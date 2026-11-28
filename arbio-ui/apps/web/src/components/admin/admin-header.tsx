import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BadgeCheckIcon,
  BellIcon,
  CircleAlertIcon,
  InfoIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { ArbioWordmark } from "@workspace/ui/components/logo"
import { Popover, PopoverContent, PopoverTrigger } from "@workspace/ui/components/popover"
import { SidebarTrigger, useSidebar } from "@workspace/ui/components/sidebar"
import { cn } from "@workspace/ui/lib/utils"

import { ThemeToggle } from "@/components/theme-toggle"
import { useArbioStore } from "@/data/store"
import { Link, navigate } from "@/lib/router"
import {
  ADMIN_TABS,
  buildAdminNotifications,
  type AdminTabId,
} from "./admin-helpers"

interface AdminHeaderProps {
  activeTab: AdminTabId
  title: string
  actions?: React.ReactNode
}

export function AdminHeader({ activeTab, title, actions }: AdminHeaderProps) {
  const { open: sidebarOpen, isMobile } = useSidebar()
  const showWordmark = !sidebarOpen || isMobile

  const {
    cases,
    conversations,
    smartLocks,
    ownerApprovals,
    emails,
    units,
    reservations,
  } = useArbioStore()

  const [notifOpen, setNotifOpen] = React.useState(false)
  const [readIds, setReadIds] = React.useState<Set<string>>(() => new Set())

  const notifications = React.useMemo(
    () =>
      buildAdminNotifications({
        cases,
        conversations,
        smartLocks,
        ownerApprovals,
        emails,
        units,
        reservations,
      }),
    [cases, conversations, smartLocks, ownerApprovals, emails, units, reservations]
  )

  const unreadCount = notifications.filter((n) => n.unread && !readIds.has(n.id)).length
  const urgentCount = cases.filter((c) => c.priority === "urgent" && c.status !== "resolved").length
  const pendingApprovalCount = ownerApprovals.filter((a) => a.status === "pending").length

  const markAllRead = () => {
    setReadIds(new Set(notifications.map((n) => n.id)))
  }

  return (
    <header className="relative z-10 shrink-0 border-b border-border/70 bg-background">
      <div className="flex h-13 items-center gap-3 px-4 md:px-6">
        {/* Left: Sidebar toggle + wordmark when collapsed + page title */}
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <SidebarTrigger className="-ml-1 shrink-0" />
          {showWordmark && (
            <Link
              href="/admin"
              aria-label="Admin Dashboard"
              className="inline-flex shrink-0 items-center rounded-lg py-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              <ArbioWordmark className="h-[17px] w-auto text-title" />
            </Link>
          )}
          <span className="text-border max-sm:hidden" aria-hidden="true">
            /
          </span>
          <p className="truncate text-sm font-semibold text-title max-sm:hidden">{title}</p>
        </div>

        {/* Center: Mono squircle segmented nav on desktop */}
        <nav
          aria-label="Admin navigation"
          className="hidden items-center gap-0.5 rounded-lg bg-panel p-1 text-sm lg:flex"
        >
          {ADMIN_TABS.map((tab) => {
            const isActive = activeTab === tab.id
            const badgeNum =
              tab.id === "tasks"
                ? urgentCount
                : tab.id === "approvals"
                  ? pendingApprovalCount
                  : 0
            return (
              <Link
                key={tab.id}
                href={tab.href}
                aria-current={isActive ? "page" : undefined}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-3 py-1 font-medium outline-none transition-transform duration-150 ease-out focus-visible:ring-2 focus-visible:ring-ring/25 motion-safe:active:scale-[0.97]",
                  isActive
                    ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                    : "text-muted-foreground hover:text-title"
                )}
              >
                <span>{tab.label}</span>
                {badgeNum > 0 && (
                  <span
                    className={cn(
                      "inline-flex min-w-4.5 items-center justify-center rounded-md px-1 font-mono text-[11px] tabular-nums",
                      tab.id === "tasks"
                        ? "bg-brand text-brand-foreground"
                        : "bg-chip text-muted-foreground dark:bg-chip-hover"
                    )}
                  >
                    {badgeNum}
                  </span>
                )}
              </Link>
            )
          })}
        </nav>

        {/* Right: Actions + Shift badge + Notification bell + Theme */}
        <div className="flex flex-1 items-center justify-end gap-1.5">
          {actions}

          <span
            className={cn(
              "hidden shrink-0 items-center gap-1.5 rounded-lg bg-panel px-2.5 py-1 font-mono text-[11px] whitespace-nowrap text-muted-foreground tabular-nums",
              actions ? "2xl:inline-flex" : "xl:inline-flex"
            )}
          >
            <span className="size-1.5 rounded-full bg-success" aria-hidden="true" />
            SAT 28 NOV · 10:00
          </span>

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
                  className="relative rounded-lg"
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

            <PopoverContent align="end" sideOffset={8} className="w-80 bg-popover p-0 sm:w-96">
              <div className="flex items-center justify-between border-b border-border/70 px-4 py-3">
                <div className="flex items-center gap-2">
                  <p className="text-sm font-semibold text-title">Shift notifications</p>
                  {unreadCount > 0 && (
                    <Badge variant="brand" className="rounded-md font-mono text-[11px]">
                      {unreadCount}
                    </Badge>
                  )}
                </div>
                {unreadCount > 0 && (
                  <button
                    type="button"
                    onClick={markAllRead}
                    className="rounded-md px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-panel hover:text-title"
                  >
                    Mark all read
                  </button>
                )}
              </div>

              <div className="max-h-80 overflow-y-auto">
                {notifications.length === 0 ? (
                  <div className="px-4 py-8 text-center text-sm text-muted-foreground">
                    All clear for this shift.
                  </div>
                ) : (
                  <ul role="list" className="divide-y divide-border/70">
                    {notifications.slice(0, 8).map((item) => {
                      const isUnread = item.unread && !readIds.has(item.id)
                      return (
                        <li key={item.id}>
                          <button
                            type="button"
                            onClick={() => {
                              setReadIds((prev) => new Set(prev).add(item.id))
                              setNotifOpen(false)
                              navigate(item.href)
                            }}
                            className={cn(
                              "flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-panel",
                              isUnread && "bg-panel/60"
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
                            <div className="min-w-0 flex-1 space-y-0.5">
                              <div className="flex items-baseline justify-between gap-2">
                                <p className="truncate text-sm font-medium text-title">
                                  {item.title}
                                </p>
                                <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                                  {item.time}
                                </span>
                              </div>
                              <p className="line-clamp-2 text-xs text-pretty text-muted-foreground">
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

      {/* Mobile / Tablet navigation strip — fits all 4 full labels cleanly on 390px with zero truncation */}
      <nav
        aria-label="Admin mobile navigation"
        className="flex items-center justify-between gap-1 border-t border-border/70 bg-background px-2.5 py-1.5 text-xs lg:hidden"
      >
        {ADMIN_TABS.map((tab) => {
          const isActive = activeTab === tab.id
          const badgeNum =
            tab.id === "tasks" ? urgentCount : tab.id === "approvals" ? pendingApprovalCount : 0
          const shortLabel = tab.id === "tasks" ? "Tasks" : tab.label
          return (
            <Link
              key={tab.id}
              href={tab.href}
              aria-current={isActive ? "page" : undefined}
              className={cn(
                "inline-flex shrink-0 items-center justify-center gap-1 rounded-lg px-2 py-1.5 font-medium whitespace-nowrap",
                isActive
                  ? "bg-panel text-title"
                  : "text-muted-foreground hover:bg-panel hover:text-title"
              )}
            >
              <span>{shortLabel}</span>
              {badgeNum > 0 && (
                <span
                  className={cn(
                    "inline-flex min-w-4 shrink-0 items-center justify-center rounded-md px-1 font-mono text-[10px] tabular-nums",
                    tab.id === "tasks"
                      ? "bg-brand text-brand-foreground"
                      : "bg-chip text-muted-foreground"
                  )}
                >
                  {badgeNum}
                </span>
              )}
            </Link>
          )
        })}
      </nav>
    </header>
  )
}
