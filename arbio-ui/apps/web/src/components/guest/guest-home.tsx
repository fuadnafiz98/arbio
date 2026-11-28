import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  BadgeCheckIcon,
  ChevronRightIcon,
  CircleAlertIcon,
  InfoIcon,
} from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

import type { ArbioUnit, Reservation } from "@/data/types"
import {
  formatDateRange,
  formatGuestCount,
  formatLifecycleLabel,
  formatNumber,
  formatWeekdayDate,
  getUnitPhotos,
  type GuestNotice,
} from "./guest-helpers"

interface GuestHomeProps {
  currentStay: { reservation: Reservation; unit: ArbioUnit }
  upcomingTrips: { reservation: Reservation; unit: ArbioUnit }[]
  pastTrips: { reservation: Reservation; unit: ArbioUnit }[]
  notices: GuestNotice[]
  onOpenMessages: (reservationId: string) => void
}

export function GuestHome({
  currentStay,
  upcomingTrips,
  pastTrips,
  notices,
  onOpenMessages,
}: GuestHomeProps) {
  const { reservation: activeReservation, unit: activeUnit } = currentStay
  const [showPast, setShowPast] = React.useState(false)
  const [noticeFilter, setNoticeFilter] = React.useState<"all" | "stay" | "building">("all")

  const firstName = activeReservation.guest.fullName.trim().split(/\s+/)[0] || "Guest"
  const activePhotos = getUnitPhotos(activeUnit.resourceId)
  const statusPill = formatLifecycleLabel(
    activeReservation.lifecycleState,
    activeReservation.arrivalDate
  )

  const filteredNotices = React.useMemo(() => {
    if (noticeFilter === "all") return notices
    return notices.filter((n) => n.category === noticeFilter)
  }, [notices, noticeFilter])

  const trimmedHeadline = activeUnit.headline.trim()
  const formattedHeadline = trimmedHeadline
    ? /[.!?]$/.test(trimmedHeadline)
      ? trimmedHeadline
      : `${trimmedHeadline}.`
    : ""

  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain pt-6 pb-[max(2.5rem,env(safe-area-inset-bottom))] sm:py-10">
      <div className="mx-auto max-w-6xl space-y-7 px-4 sm:space-y-8 sm:px-6 lg:px-8">
        {/* Page heading */}
        <header className="space-y-1.5">
          <h1
            dir="auto"
            className="text-2xl font-semibold tracking-tight text-balance text-title [overflow-wrap:anywhere] sm:text-3xl"
          >
            Welcome back, {firstName}
          </h1>
          <p className="max-w-[56ch] text-base text-pretty text-muted-foreground sm:text-sm">
            Your stays and live building notices in one place.
          </p>
        </header>

        {/* Aligned 2-column grid: Trips (left) + Notice Board (right) */}
        <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-12">
          {/* Left column: Current stay + Upcoming trips + Past trips */}
          <div className="min-w-0 space-y-8 lg:col-span-7">
            {/* Current stay */}
            <section aria-labelledby="current-trip-heading" className="space-y-4">
              <div className="flex min-h-8 flex-wrap items-center justify-between gap-x-3 gap-y-1">
                <h2 id="current-trip-heading" className="text-lg font-semibold text-title sm:text-base">
                  Your current stay
                </h2>
                <p className="shrink-0 text-sm text-muted-foreground tabular-nums sm:text-xs">
                  {formatDateRange(activeReservation.arrivalDate, activeReservation.departureDate)}
                </p>
              </div>

              <div className="overflow-hidden rounded-2xl border border-border/80 bg-background dark:border-white/10">
                <div className="grid grid-cols-1 sm:grid-cols-12">
                  {/* Apartment photo */}
                  <div className="relative aspect-[16/10] sm:col-span-5 sm:aspect-auto sm:min-h-64">
                    <img
                      src={activePhotos[0]}
                      alt=""
                      className="size-full object-cover outline-1 -outline-offset-1 outline-black/5 dark:outline-white/10"
                    />
                  </div>

                  {/* Clean stay summary */}
                  <div className="flex min-w-0 flex-col justify-between gap-5 p-4 sm:col-span-7 sm:p-5">
                    <div className="min-w-0 space-y-2.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant={statusPill.tone} className="shrink-0 rounded-full whitespace-nowrap">
                          {statusPill.label}
                        </Badge>
                        {activeUnit.city && (
                          <p className="min-w-0 truncate text-sm text-muted-foreground sm:text-xs">
                            {activeUnit.city}
                          </p>
                        )}
                      </div>
                      <div className="space-y-1">
                        <h3
                          dir="auto"
                          className="text-xl font-semibold tracking-tight text-title [overflow-wrap:anywhere]"
                        >
                          {activeUnit.name}
                        </h3>
                        {formattedHeadline && (
                          <p
                            dir="auto"
                            className="text-base text-pretty text-muted-foreground [overflow-wrap:anywhere] sm:text-sm"
                          >
                            {formattedHeadline}
                          </p>
                        )}
                      </div>
                    </div>

                    {/* Check-in / Checkout */}
                    <div className="grid grid-cols-2 divide-x divide-border/70 rounded-xl bg-panel p-3.5 dark:inset-ring dark:inset-ring-white/5">
                      <div className="min-w-0 space-y-0.5 pr-3">
                        <p className="text-xs text-faint">Check-in</p>
                        <p className="text-sm font-medium text-title tabular-nums">
                          {formatWeekdayDate(activeReservation.arrivalDate)}
                        </p>
                        <p className="text-xs text-muted-foreground tabular-nums">
                          {activeReservation.checkInTime}
                        </p>
                      </div>
                      <div className="min-w-0 space-y-0.5 pl-3">
                        <p className="text-xs text-faint">Checkout</p>
                        <p className="text-sm font-medium text-title tabular-nums">
                          {formatWeekdayDate(activeReservation.departureDate)}
                        </p>
                        <p className="text-xs text-muted-foreground tabular-nums">
                          {activeReservation.checkOutTime}
                        </p>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <p className="min-w-0 flex-1 text-sm text-muted-foreground sm:text-xs">
                        {formatGuestCount(activeReservation)}
                      </p>
                      <Button
                        type="button"
                        variant="default"
                        onClick={() => onOpenMessages(activeReservation.resourceId)}
                        className="shrink-0 transition-transform duration-100 ease-out active:scale-[0.98] max-[360px]:w-full"
                      >
                        Message Arbio
                        <ArrowRightIcon className="size-4 shrink-0" />
                      </Button>
                    </div>
                  </div>
                </div>
              </div>
            </section>

            {/* Upcoming trips */}
            <section aria-labelledby="upcoming-trips-heading" className="space-y-4">
              <div className="flex min-h-8 items-center justify-between gap-3">
                <h2 id="upcoming-trips-heading" className="text-lg font-semibold text-title sm:text-base">
                  Upcoming trips
                </h2>
                <p className="shrink-0 text-sm text-muted-foreground tabular-nums sm:text-xs">
                  {formatNumber(upcomingTrips.length)}{" "}
                  {upcomingTrips.length === 1 ? "trip" : "trips"}
                </p>
              </div>

              {upcomingTrips.length === 0 ? (
                <div className="rounded-2xl border border-border/80 bg-background p-5 text-base text-muted-foreground sm:text-sm dark:border-white/10">
                  No upcoming trips booked yet.
                </div>
              ) : (
                <ul
                  role="list"
                  className="divide-y divide-border/70 rounded-2xl border border-border/80 bg-background dark:border-white/10"
                >
                  {upcomingTrips.map(({ reservation, unit }) => {
                    const pill = formatLifecycleLabel(
                      reservation.lifecycleState,
                      reservation.arrivalDate
                    )
                    return (
                      <li
                        key={reservation.resourceId}
                        className="flex flex-wrap items-center justify-between gap-3.5 p-4"
                      >
                        <div className="flex min-w-0 flex-1 items-start gap-3.5">
                          <img
                            src={getUnitPhotos(unit.resourceId)[0]}
                            alt=""
                            className="size-16 shrink-0 rounded-xl object-cover outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10"
                          />
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge
                                variant={pill.tone}
                                className="shrink-0 rounded-full whitespace-nowrap"
                              >
                                {pill.label}
                              </Badge>
                              <p className="text-xs text-muted-foreground tabular-nums">
                                {formatDateRange(reservation.arrivalDate, reservation.departureDate)}
                                {unit.city ? ` · ${unit.city}` : ""}
                              </p>
                            </div>
                            <p
                              title={unit.name}
                              dir="auto"
                              className="line-clamp-2 text-base font-semibold text-title [overflow-wrap:anywhere] sm:text-sm"
                            >
                              {unit.name}
                            </p>
                            <p className="truncate text-xs text-muted-foreground">
                              {formatGuestCount(reservation)}
                            </p>
                          </div>
                        </div>

                        <Button
                          type="button"
                          variant="tactile-soft"
                          size="sm"
                          onClick={() => onOpenMessages(reservation.resourceId)}
                          className="shrink-0 transition-transform duration-100 ease-out active:scale-[0.97]"
                        >
                          Message
                        </Button>
                      </li>
                    )
                  })}
                </ul>
              )}

              {/* Past trips collapsible */}
              {pastTrips.length > 0 && (
                <div className="space-y-3 pt-1">
                  <button
                    type="button"
                    onClick={() => setShowPast((prev) => !prev)}
                    className="flex min-h-11 w-full items-center justify-between rounded-xl px-1 py-2 text-left text-base font-medium text-muted-foreground transition-colors duration-100 ease-out hover:text-title active:bg-panel/60 sm:min-h-0 sm:py-1.5 sm:text-sm"
                  >
                    <span>Past trips ({formatNumber(pastTrips.length)})</span>
                    <ChevronRightIcon
                      className={cn(
                        "size-4 shrink-0 transition-transform duration-200",
                        showPast && "rotate-90"
                      )}
                    />
                  </button>

                  {showPast && (
                    <ul
                      role="list"
                      className="divide-y divide-border/70 rounded-2xl border border-border/80 bg-background dark:border-white/10"
                    >
                      {pastTrips.map(({ reservation, unit }) => (
                        <li
                          key={reservation.resourceId}
                          className="flex flex-wrap items-center justify-between gap-3 p-4"
                        >
                          <div className="flex min-w-0 flex-1 items-center gap-3.5">
                            <img
                              src={getUnitPhotos(unit.resourceId)[0]}
                              alt=""
                              className="size-12 shrink-0 rounded-xl object-cover outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10"
                            />
                            <div className="min-w-0 flex-1 space-y-0.5">
                              <p
                                title={unit.name}
                                dir="auto"
                                className="truncate text-base font-semibold text-title sm:text-sm"
                              >
                                {unit.name}
                              </p>
                              <p className="text-xs text-muted-foreground tabular-nums">
                                {formatDateRange(reservation.arrivalDate, reservation.departureDate)}
                                {unit.city ? ` · ${unit.city}` : ""}
                              </p>
                            </div>
                          </div>
                          <Button
                            type="button"
                            variant="tactile-soft"
                            size="sm"
                            onClick={() => onOpenMessages(reservation.resourceId)}
                            className="shrink-0 transition-transform duration-100 ease-out active:scale-[0.97]"
                          >
                            View chat
                          </Button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </section>
          </div>

          {/* Right column: Notice Board — aligned header & matching bordered container */}
          <aside aria-labelledby="notice-board-heading" className="min-w-0 space-y-4 lg:col-span-5">
            <div className="flex min-h-8 flex-wrap items-center justify-between gap-2">
              <h2
                id="notice-board-heading"
                className="shrink-0 text-lg font-semibold text-title sm:text-base"
              >
                Notice board
              </h2>

              {/* Horizontally scroll-safe filter pills */}
              <div
                className="flex max-w-full items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
                role="tablist"
                aria-label="Filter notices"
              >
                {(
                  [
                    { id: "all", label: "All" },
                    { id: "stay", label: "My stay" },
                    { id: "building", label: "Building" },
                  ] as const
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={noticeFilter === tab.id}
                    onClick={() => setNoticeFilter(tab.id)}
                    className={cn(
                      "shrink-0 rounded-full px-3 py-1.5 text-sm font-medium transition-[transform,background-color] duration-100 ease-out active:scale-[0.97] sm:py-1 sm:text-xs",
                      noticeFilter === tab.id
                        ? "bg-panel text-title"
                        : "text-muted-foreground hover:bg-panel/60 hover:text-title"
                    )}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-hidden rounded-2xl border border-border/80 bg-background dark:border-white/10">
              {filteredNotices.length === 0 ? (
                <div className="p-6 text-center">
                  <p className="text-base text-muted-foreground sm:text-sm">
                    No notices in this category right now.
                  </p>
                </div>
              ) : (
                <ul role="list" className="divide-y divide-border/70">
                  {filteredNotices.map((notice) => {
                    const toneStyle =
                      notice.tone === "warning"
                        ? {
                            iconClass: "text-amber-600 dark:text-amber-400",
                            badgeClass:
                              "bg-amber-500/12 text-amber-700 dark:bg-amber-400/15 dark:text-amber-300",
                          }
                        : notice.tone === "success"
                          ? {
                              iconClass: "text-emerald-600 dark:text-emerald-400",
                              badgeClass:
                                "bg-emerald-500/12 text-emerald-700 dark:bg-emerald-400/15 dark:text-emerald-300",
                            }
                          : notice.tone === "scheduled"
                            ? {
                                iconClass: "text-sky-600 dark:text-sky-400",
                                badgeClass:
                                  "bg-sky-500/12 text-sky-700 dark:bg-sky-400/15 dark:text-sky-300",
                              }
                            : {
                                iconClass: "text-muted-foreground",
                                badgeClass: "bg-panel text-muted-foreground",
                              }

                    return (
                      <li
                        key={notice.id}
                        className={cn(
                          "space-y-3 p-4 sm:p-5",
                          notice.tone === "warning" && "bg-amber-500/3 dark:bg-amber-400/4"
                        )}
                      >
                        <div className="flex items-start gap-3">
                          <div className="flex h-lh shrink-0 items-center text-base sm:text-sm">
                            {notice.tone === "warning" ? (
                              <CircleAlertIcon
                                className={cn("size-4 shrink-0", toneStyle.iconClass)}
                              />
                            ) : notice.tone === "success" ? (
                              <BadgeCheckIcon
                                className={cn("size-4 shrink-0", toneStyle.iconClass)}
                              />
                            ) : (
                              <InfoIcon className={cn("size-4 shrink-0", toneStyle.iconClass)} />
                            )}
                          </div>
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex items-start justify-between gap-2">
                              <p
                                dir="auto"
                                className="min-w-0 flex-1 text-base font-semibold text-title [overflow-wrap:anywhere] sm:text-sm"
                              >
                                {notice.title}
                              </p>
                              <Badge
                                variant="ghost"
                                title={notice.tag}
                                className={cn(
                                  "max-w-[48%] shrink-0 truncate rounded-full whitespace-nowrap",
                                  toneStyle.badgeClass
                                )}
                              >
                                {notice.tag}
                              </Badge>
                            </div>
                            <p
                              dir="auto"
                              className="text-base text-pretty text-muted-foreground [overflow-wrap:anywhere] sm:text-sm"
                            >
                              {notice.body}
                            </p>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center justify-between gap-2 pl-7">
                          <p
                            title={notice.meta}
                            className="min-w-0 flex-1 truncate text-xs text-faint tabular-nums"
                          >
                            {notice.meta}
                          </p>
                          {notice.actionLabel && notice.reservationId && (
                            <Button
                              type="button"
                              variant={notice.tone === "warning" ? "brand" : "secondary"}
                              size="sm"
                              onClick={() => onOpenMessages(notice.reservationId!)}
                              className="shrink-0 pr-2 pl-3 transition-transform duration-100 ease-out active:scale-[0.97]"
                            >
                              {notice.actionLabel}
                              <ArrowRightIcon className="size-3.5 shrink-0" />
                            </Button>
                          )}
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          </aside>
        </div>
      </div>
    </div>
  )
}
