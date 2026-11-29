import * as React from "react"
import { Avatar, AvatarFallback, AvatarImage } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Drawer,
  DrawerContent,
  DrawerHeader,
  DrawerTitle,
} from "@workspace/ui/components/drawer"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import {
  BadgeCheckIcon,
  BellIcon,
  CheckIcon,
  CircleAlertIcon,
  InfoIcon,
} from "@workspace/ui/components/icons"
import { ArbioWordmark } from "@workspace/ui/components/logo"
import { Popover, PopoverContent, PopoverTrigger } from "@workspace/ui/components/popover"
import { SidebarTrigger, useSidebar } from "@workspace/ui/components/sidebar"
import { cn } from "@workspace/ui/lib/utils"

import { ThemeToggle } from "@/components/theme-toggle"
import type { Reservation } from "@/data/types"
import { Link } from "@/lib/router"
import {
  formatBadgeCount,
  formatNumber,
  getInitials,
  type GuestNotification,
} from "./guest-helpers"

export interface GuestSwitchOption {
  reservationId: string
  guestName: string
  unitName: string
}

interface GuestHeaderProps {
  activeTab: "trips" | "messages"
  tabLinks: Record<"trips" | "messages", string>
  guestReservation: Reservation
  guestOptions?: GuestSwitchOption[]
  onSwitchGuest?: (reservationId: string) => void
  avatarUrl?: string
  unreadMessagesCount: number
  notifications: GuestNotification[]
  readNotificationIds: Set<string>
  onMarkNotificationRead: (id: string) => void
  onMarkAllNotificationsRead: () => void
  onNotificationClick: (notification: GuestNotification) => void
}

export function GuestHeader({
  activeTab,
  tabLinks,
  guestReservation,
  guestOptions,
  onSwitchGuest,
  avatarUrl,
  unreadMessagesCount,
  notifications,
  readNotificationIds,
  onMarkNotificationRead,
  onMarkAllNotificationsRead,
  onNotificationClick,
}: GuestHeaderProps) {
  const [notifOpen, setNotifOpen] = React.useState(false)
  const { open: sidebarOpen, isMobile } = useSidebar()
  const showWordmark = !sidebarOpen || isMobile

  const unreadNotifCount = notifications.filter(
    (n) => n.unread && !readNotificationIds.has(n.id)
  ).length

  const trimmedName = guestReservation.guest.fullName.trim()
  const displayFullName = trimmedName || guestReservation.guest.email || "Guest"
  const unreadMsgBadge = formatBadgeCount(unreadMessagesCount)

  const notificationListBody = (
    <div className="max-h-[min(22rem,55dvh)] overflow-y-auto overscroll-contain sm:max-h-80">
      {notifications.length === 0 ? (
        <div className="px-4 py-8 text-center">
          <p className="text-base text-muted-foreground sm:text-sm">
            You are all caught up for this stay.
          </p>
        </div>
      ) : (
        <ul role="list" className="divide-y divide-border/60">
          {notifications.map((item) => {
            const isUnread = item.unread && !readNotificationIds.has(item.id)
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => {
                    onMarkNotificationRead(item.id)
                    onNotificationClick(item)
                    setNotifOpen(false)
                  }}
                  className={cn(
                    "flex w-full items-start gap-3 px-4 py-3.5 text-left transition-colors duration-100 ease-out hover:bg-panel/70 active:bg-panel sm:py-3",
                    isUnread && "bg-panel/40"
                  )}
                >
                  <div className="flex h-lh shrink-0 items-center text-base sm:text-sm">
                    {item.tone === "warning" ? (
                      <CircleAlertIcon className="size-4 shrink-0 text-amber-600 dark:text-amber-400" />
                    ) : item.tone === "success" ? (
                      <BadgeCheckIcon className="size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                    ) : item.tone === "scheduled" ? (
                      <InfoIcon className="size-4 shrink-0 text-sky-600 dark:text-sky-400" />
                    ) : (
                      <InfoIcon className="size-4 shrink-0 text-muted-foreground" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1 space-y-1 sm:space-y-0.5">
                    <div className="flex items-start justify-between gap-2">
                      <p
                        dir="auto"
                        className="line-clamp-2 min-w-0 flex-1 text-base font-medium text-title [overflow-wrap:anywhere] sm:text-sm"
                      >
                        {item.title}
                      </p>
                      <p className="shrink-0 pt-0.5 font-mono text-xs text-faint tabular-nums">
                        {item.time}
                      </p>
                    </div>
                    <p
                      dir="auto"
                      className="line-clamp-2 text-sm text-pretty text-muted-foreground [overflow-wrap:anywhere] sm:text-xs"
                    >
                      {item.body}
                    </p>
                  </div>
                  {isUnread && (
                    <div className="flex h-lh shrink-0 items-center text-base sm:text-sm">
                      <span
                        aria-label="Unread"
                        className="size-2 rounded-full bg-brand-foreground dark:bg-brand"
                      />
                    </div>
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )

  const notificationBellButton = (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      aria-label={
        unreadNotifCount > 0
          ? `Notifications (${formatNumber(unreadNotifCount)} unread)`
          : "Notifications"
      }
      onClick={isMobile ? () => setNotifOpen(true) : undefined}
      className="relative rounded-full transition-transform duration-100 ease-out active:scale-95"
    >
      <span
        className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
        aria-hidden="true"
      />
      <BellIcon className="size-4 shrink-0" />
      {unreadNotifCount > 0 && (
        <span
          aria-hidden="true"
          className="absolute top-1.5 right-1.5 size-2 rounded-full bg-destructive ring-2 ring-background"
        />
      )}
    </Button>
  )

  return (
    <header className="shrink-0 border-b border-border/70 bg-background pt-[env(safe-area-inset-top,0px)]">
      <div className="flex h-14 items-center gap-2 px-4 sm:gap-3 md:px-6">
        {/* Left: Sidebar toggle + Arbio / Guest */}
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <SidebarTrigger className="-ml-1.5 shrink-0" />
          {showWordmark && (
            <Link
              href={tabLinks.trips}
              aria-label="Arbio Guest Home"
              className="inline-flex shrink-0 items-center rounded-md py-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              <ArbioWordmark className="h-[18px] w-auto text-title" />
            </Link>
          )}
          {showWordmark && (
            <span className="text-border" aria-hidden="true">
              /
            </span>
          )}
          <span className="truncate text-sm font-medium text-title">Guest</span>
        </div>

        {/* Center: Clean text-only navigation links (true page center) */}
        <nav
          aria-label="Guest navigation"
          className="flex items-center gap-1 text-sm max-lg:hidden"
        >
          <Link
            href={tabLinks.trips}
            aria-current={activeTab === "trips" ? "page" : undefined}
            className={cn(
              "rounded-full px-4 py-1.5 font-medium transition-colors duration-100 ease-out outline-none focus-visible:ring-2 focus-visible:ring-ring/30 active:scale-[0.98]",
              activeTab === "trips"
                ? "bg-panel text-title"
                : "text-muted-foreground hover:bg-panel/60 hover:text-title"
            )}
          >
            Trips
          </Link>
          <Link
            href={tabLinks.messages}
            aria-current={activeTab === "messages" ? "page" : undefined}
            className={cn(
              "inline-flex items-center gap-2 rounded-full px-4 py-1.5 font-medium transition-colors duration-100 ease-out outline-none focus-visible:ring-2 focus-visible:ring-ring/30 active:scale-[0.98]",
              activeTab === "messages"
                ? "bg-panel text-title"
                : "text-muted-foreground hover:bg-panel/60 hover:text-title"
            )}
          >
            Messages
            {unreadMsgBadge && (
              <div className="flex h-5 min-w-5 items-center justify-center rounded-full bg-brand px-1.5 font-mono text-[0.6875rem] text-brand-foreground tabular-nums">
                {unreadMsgBadge}
              </div>
            )}
          </Link>
        </nav>

        {/* Right: Notification Bell + Single User Account + Theme Toggle */}
        <div className="flex shrink-0 items-center justify-end gap-1.5 md:flex-1">
          {/* Mobile: native swipe-to-dismiss bottom Drawer; Desktop: anchored Popover */}
          {isMobile ? (
            <>
              {notificationBellButton}
              <Drawer
                open={notifOpen}
                onOpenChange={setNotifOpen}
                swipeDirection="down"
                showSwipeHandle
              >
                <DrawerContent className="pb-[max(0.75rem,env(safe-area-inset-bottom))]">
                  <DrawerHeader className="flex flex-row items-center justify-between gap-2 border-b border-border/70 px-4 pt-3 pb-3 text-left">
                    <div className="flex min-w-0 items-center gap-2">
                      <DrawerTitle className="text-base font-semibold text-title">
                        Notifications
                      </DrawerTitle>
                      {unreadNotifCount > 0 && (
                        <Badge
                          variant="brand"
                          className="shrink-0 rounded-full font-mono text-[0.6875rem] tabular-nums"
                        >
                          {formatNumber(unreadNotifCount)} new
                        </Badge>
                      )}
                    </div>
                    {unreadNotifCount > 0 && (
                      <button
                        type="button"
                        onClick={onMarkAllNotificationsRead}
                        className="relative shrink-0 rounded-lg px-2.5 py-1.5 text-sm font-medium text-muted-foreground transition-colors duration-100 ease-out hover:bg-panel hover:text-title active:bg-panel"
                      >
                        <span
                          className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                          aria-hidden="true"
                        />
                        Mark all read
                      </button>
                    )}
                  </DrawerHeader>
                  {notificationListBody}
                </DrawerContent>
              </Drawer>
            </>
          ) : (
            <Popover open={notifOpen} onOpenChange={setNotifOpen}>
              <PopoverTrigger render={notificationBellButton} />

              <PopoverContent
                align="end"
                sideOffset={8}
                className="w-96 max-w-[calc(100vw-2rem)] p-0"
              >
                <div className="flex items-center justify-between gap-2 border-b border-border/70 px-4 py-3">
                  <div className="flex min-w-0 items-center gap-2">
                    <p className="text-sm font-semibold text-title">Notifications</p>
                    {unreadNotifCount > 0 && (
                      <Badge
                        variant="brand"
                        className="shrink-0 rounded-full font-mono text-[0.6875rem] tabular-nums"
                      >
                        {formatNumber(unreadNotifCount)} new
                      </Badge>
                    )}
                  </div>
                  {unreadNotifCount > 0 && (
                    <button
                      type="button"
                      onClick={onMarkAllNotificationsRead}
                      className="shrink-0 rounded-md px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-panel hover:text-title"
                    >
                      Mark all read
                    </button>
                  )}
                </div>
                {notificationListBody}
              </PopoverContent>
            </Popover>
          )}

          {/* Single logged-in Guest account menu */}
          <DropdownMenu>
            <DropdownMenuTrigger
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Account menu for ${displayFullName}`}
                  className="relative rounded-full p-0 transition-transform duration-100 ease-out active:scale-95"
                />
              }
            >
              <span
                className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                aria-hidden="true"
              />
              <Avatar className="size-7 shrink-0 rounded-full outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
                <AvatarImage src={avatarUrl} alt="" />
                <AvatarFallback className="bg-panel text-[0.6875rem] font-semibold text-title">
                  {getInitials(displayFullName)}
                </AvatarFallback>
              </Avatar>
            </DropdownMenuTrigger>

            <DropdownMenuContent
              align="end"
              sideOffset={8}
              className="w-64 max-w-[calc(100vw-2rem)]"
            >
              <DropdownMenuGroup>
                <DropdownMenuLabel className="flex items-start gap-2.5 py-2">
                  <Avatar className="size-8 shrink-0 rounded-full outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
                    <AvatarImage src={avatarUrl} alt="" />
                    <AvatarFallback className="bg-panel text-xs font-semibold text-title">
                      {getInitials(displayFullName)}
                    </AvatarFallback>
                  </Avatar>
                  <div className="min-w-0 flex-1">
                    <p
                      title={displayFullName}
                      className="truncate text-sm font-medium text-title"
                    >
                      {displayFullName}
                    </p>
                    <p
                      title={guestReservation.guest.email}
                      className="text-xs font-normal text-muted-foreground [overflow-wrap:anywhere]"
                    >
                      {guestReservation.guest.email}
                    </p>
                  </div>
                </DropdownMenuLabel>
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuItem render={<Link href={tabLinks.trips} />}>My trips</DropdownMenuItem>
              <DropdownMenuItem render={<Link href={tabLinks.messages} />}>Messages</DropdownMenuItem>
              {guestOptions && guestOptions.length > 1 && onSwitchGuest && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">
                      Switch guest
                    </DropdownMenuLabel>
                    {guestOptions.map((option) => {
                      const isCurrent = option.reservationId === guestReservation.resourceId
                      return (
                        <DropdownMenuItem
                          key={option.reservationId}
                          onClick={() => onSwitchGuest(option.reservationId)}
                          className="flex items-center justify-between gap-2"
                        >
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-xs font-medium text-title">
                              {option.guestName}
                            </span>
                            <span className="block truncate text-[11px] text-muted-foreground">
                              {option.unitName}
                            </span>
                          </span>
                          {isCurrent && (
                            <CheckIcon className="size-3.5 shrink-0 text-title" aria-hidden="true" />
                          )}
                        </DropdownMenuItem>
                      )
                    })}
                  </DropdownMenuGroup>
                </>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem render={<Link href="/inbox" />}>
                Open Operations Inbox
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>

          <ThemeToggle className="-mr-2" />
        </div>
      </div>
    </header>
  )
}
