import * as React from "react"
import { CalendarIcon, MailIcon } from "@workspace/ui/components/icons"

import { BottomTabBar } from "@/components/bottom-tab-bar"
import {
  buildBreakUiFixture,
  type BreakUiDataset,
} from "@/components/guest/guest-break-fixtures"
import { GuestCallModal } from "@/components/guest/guest-call-modal"
import { GuestHeader, type GuestSwitchOption } from "@/components/guest/guest-header"
import {
  buildGuestNotices,
  buildGuestNotifications,
  buildUserSecondaryStays,
  getGuestAvatar,
  PRIMARY_GUEST_RESERVATION_ID,
  type GuestNotification,
} from "@/components/guest/guest-helpers"
import { GuestHome } from "@/components/guest/guest-home"
import { GuestMessages, type ThreadEntry } from "@/components/guest/guest-messages"
import { GuestVoiceModal } from "@/components/guest/guest-voice-modal"
import { useArbioStore } from "@/data/store"
import type { CallKind, ChatMessage } from "@/data/types"
import { useLocation, useNavigate, useSearchParams } from "@/lib/router"

function parseBreakMode(param: string | null): { mode: BreakUiDataset; showToggle: boolean } {
  if (!import.meta.env.DEV) {
    return { mode: "demo", showToggle: false }
  }
  if (param === "worst" || param === "empty" || param === "one" || param === "demo") {
    return { mode: param, showToggle: true }
  }
  return { mode: "demo", showToggle: false }
}

export function GuestPortalPage() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const {
    backendConnected,
    bootstrapLoaded,
    reservations,
    units,
    accessCodes,
    smartLocks,
    conversations,
    cases,
    agentRunsByReservation,
    sendGuestMessage,
    sendGuestVoiceNote,
    markConversationRead,
    triggerRemoteUnlock,
    triggerRemoteUnlockAsync,
    startCallSession,
    handoffCallSession,
  } = useArbioStore()

  const activeTab: "trips" | "messages" = pathname.startsWith("/guest/messages")
    ? "messages"
    : "trips"

  const urlBreak = parseBreakMode(searchParams.get("data"))
  const [breakModeOverride, setBreakModeOverride] = React.useState<BreakUiDataset | null>(null)
  const [showBreakToggle, setShowBreakToggle] = React.useState(urlBreak.showToggle)
  const breakMode: BreakUiDataset = breakModeOverride ?? urlBreak.mode

  const GUEST_STORAGE_KEY = "arbio_active_guest_rsv"
  const urlRsvParam = searchParams.get("rsv")
  const [savedRsvId, setSavedRsvId] = React.useState<string>(() => {
    if (typeof window === "undefined") return PRIMARY_GUEST_RESERVATION_ID
    return window.sessionStorage.getItem(GUEST_STORAGE_KEY) || PRIMARY_GUEST_RESERVATION_ID
  })
  const requestedRsvId = urlRsvParam || savedRsvId || PRIMARY_GUEST_RESERVATION_ID

  const handleSetBreakMode = (next: BreakUiDataset) => {
    setBreakModeOverride(next)
    if (import.meta.env.DEV) {
      const nextParams = new URLSearchParams(searchParams)
      nextParams.set("data", next)
      setSearchParams(nextParams, { replace: true })
    }
  }

  const waitingForRequestedReservation =
    !backendConnected &&
    requestedRsvId !== PRIMARY_GUEST_RESERVATION_ID &&
    !reservations.some((r) => r.resourceId === requestedRsvId)

  // Single logged-in guest (clean switch via avatar menu; supports ?rsv= for links)
  const livePrimaryReservation = React.useMemo(
    () =>
      reservations.find((r) => r.resourceId === requestedRsvId) ??
      reservations.find((r) => r.resourceId === PRIMARY_GUEST_RESERVATION_ID) ??
      reservations[0],
    [reservations, requestedRsvId]
  )

  const guestSwitchOptions = React.useMemo<GuestSwitchOption[]>(() => {
    const unitById = new Map(units.map((u) => [u.resourceId, u]))
    const priorityOrder = [
      PRIMARY_GUEST_RESERVATION_ID,
      "rsv-03585cf0370c",
      "rsv-02979f46a940",
      "rsv-c3c3c18f9dec",
    ]
    const seen = new Set<string>()
    const ordered = [
      ...priorityOrder
        .map((id) => reservations.find((r) => r.resourceId === id))
        .filter((r): r is NonNullable<typeof r> => Boolean(r)),
      ...reservations.filter((r) => r.lifecycleState === "checked_in"),
    ]
    const options: GuestSwitchOption[] = []
    for (const rsv of ordered) {
      if (seen.has(rsv.resourceId)) continue
      seen.add(rsv.resourceId)
      options.push({
        reservationId: rsv.resourceId,
        guestName: rsv.guest.fullName,
        unitName: unitById.get(rsv.unitResourceId)?.name ?? "Apartment",
      })
      if (options.length >= 6) break
    }
    return options
  }, [reservations, units])

  const livePrimaryUnit = React.useMemo(
    () => units.find((u) => u.resourceId === livePrimaryReservation?.unitResourceId),
    [units, livePrimaryReservation]
  )

  const secondaryStays = React.useMemo(() => {
    if (!livePrimaryReservation) return { upcoming: [], past: [] }
    return buildUserSecondaryStays(livePrimaryReservation, units)
  }, [livePrimaryReservation, units])

  const [secondaryMessages, setSecondaryMessages] = React.useState<Record<string, ChatMessage[]>>(
    {}
  )

  const [selectedThreadRsvId, setSelectedThreadRsvId] = React.useState(requestedRsvId)
  const [draft, setDraft] = React.useState("")
  const [readNotifIds, setReadNotifIds] = React.useState<Set<string>>(() => new Set())
  const [voiceModalOpen, setVoiceModalOpen] = React.useState(false)
  const [voiceModalKind, setVoiceModalKind] = React.useState<CallKind>("ai_voice")
  const [callModalOpen, setCallModalOpen] = React.useState(false)
  const [modalRsvId, setModalRsvId] = React.useState(requestedRsvId)

  const handleSwitchGuest = React.useCallback(
    (nextRsvId: string) => {
      setSavedRsvId(nextRsvId)
      setSelectedThreadRsvId(nextRsvId)
      setModalRsvId(nextRsvId)
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(GUEST_STORAGE_KEY, nextRsvId)
      }
      if (urlRsvParam) {
        const nextParams = new URLSearchParams(searchParams)
        nextParams.delete("rsv")
        setSearchParams(nextParams, { replace: true })
      }
    },
    [searchParams, setSearchParams, urlRsvParam]
  )

  const livePrimaryCode = accessCodes.find(
    (c) => c.reservationResourceId === livePrimaryReservation?.resourceId && c.status !== "expired"
  )
  const livePrimaryConversation = conversations.find(
    (c) => c.reservationResourceId === livePrimaryReservation?.resourceId
  )

  const liveThreads = React.useMemo<ThreadEntry[]>(() => {
    if (!livePrimaryReservation || !livePrimaryUnit) return []

    return [
      {
        reservation: livePrimaryReservation,
        unit: livePrimaryUnit,
        conversation: livePrimaryConversation,
        isPast: false,
      },
      ...secondaryStays.upcoming.map(({ reservation, unit, conversation }) => ({
        reservation,
        unit,
        conversation: {
          ...conversation,
          messages: [
            ...conversation.messages,
            ...(secondaryMessages[reservation.resourceId] ?? []),
          ],
        },
        isPast: false,
      })),
      ...secondaryStays.past.map(({ reservation, unit, conversation }) => ({
        reservation,
        unit,
        conversation: {
          ...conversation,
          messages: [
            ...conversation.messages,
            ...(secondaryMessages[reservation.resourceId] ?? []),
          ],
        },
        isPast: true,
      })),
    ]
  }, [
    livePrimaryReservation,
    livePrimaryUnit,
    livePrimaryConversation,
    secondaryStays,
    secondaryMessages,
  ])

  const liveNotices = React.useMemo(() => {
    if (!livePrimaryReservation || !livePrimaryUnit) return []
    return buildGuestNotices({
      reservation: livePrimaryReservation,
      unit: livePrimaryUnit,
      conversation: livePrimaryConversation,
      cases,
      smartLocks,
      accessCode: livePrimaryCode,
    })
  }, [
    livePrimaryReservation,
    livePrimaryUnit,
    livePrimaryConversation,
    cases,
    smartLocks,
    livePrimaryCode,
  ])

  const liveNotifications = React.useMemo(() => {
    if (!livePrimaryReservation || !livePrimaryUnit) return []
    return buildGuestNotifications({
      reservation: livePrimaryReservation,
      unit: livePrimaryUnit,
      conversation: livePrimaryConversation,
      cases,
      accessCode: livePrimaryCode,
    })
  }, [
    livePrimaryReservation,
    livePrimaryUnit,
    livePrimaryConversation,
    cases,
    livePrimaryCode,
  ])

  const activeFixture = React.useMemo(() => {
    if (!import.meta.env.DEV || breakMode === "demo" || !livePrimaryReservation || !livePrimaryUnit) {
      return null
    }
    return buildBreakUiFixture(breakMode, livePrimaryUnit, livePrimaryReservation)
  }, [breakMode, livePrimaryReservation, livePrimaryUnit])

  const primaryReservation = activeFixture?.primaryReservation ?? livePrimaryReservation
  const primaryUnit = activeFixture?.primaryUnit ?? livePrimaryUnit
  const threads = activeFixture?.threads ?? liveThreads
  const notices = activeFixture?.notices ?? liveNotices
  const notifications = activeFixture?.notifications ?? liveNotifications
  const effectiveAccessCodes = activeFixture?.accessCodes ?? accessCodes
  const effectiveSmartLocks = activeFixture?.smartLocks ?? smartLocks
  const effectiveCases = activeFixture?.cases ?? cases
  const upcomingTrips =
    activeFixture?.upcomingTrips ??
    secondaryStays.upcoming.map(({ reservation, unit }) => ({ reservation, unit }))
  const pastTrips =
    activeFixture?.pastTrips ??
    secondaryStays.past.map(({ reservation, unit }) => ({ reservation, unit }))
  const unreadMessagesCount =
    activeFixture?.unreadMessagesCount ??
    (bootstrapLoaded
      ? threads.filter((t) => !t.isPast && t.conversation?.hasUnreadMessages).length
      : 0)
  const avatarUrl = activeFixture?.avatarUrl ?? getGuestAvatar(primaryReservation?.resourceId)

  const handleSendMessage = React.useCallback(
    async (reservationId: string, body: string, files?: File[]) => {
      const trimmed = body.trim()
      if (!trimmed && (!files || files.length === 0)) return

      if (!activeFixture) {
        if (urlRsvParam && !backendConnected) {
          throw new Error("The inbox is reconnecting. Try sending again in a moment.")
        }
        if (backendConnected || reservationId === livePrimaryReservation?.resourceId) {
          return sendGuestMessage(reservationId, trimmed, files)
        }
      }

      const nowIso = new Date().toISOString()
      const target = threads.find((t) => t.reservation.resourceId === reservationId)
      const replyBody = `Thanks for reaching out about ${target?.unit.name ?? "your stay"}. Our ${target?.unit.city ?? "local"} team has noted your message and will follow up shortly.`

      setSecondaryMessages((prev) => ({
        ...prev,
        [reservationId]: [
          ...(prev[reservationId] ?? []),
          {
            id: `msg-sec-g-${Date.now()}`,
            body: trimmed || "Sent a photo",
            isIncoming: true,
            sentBy: null,
            sentAt: nowIso,
          },
          {
            id: `msg-sec-a-${Date.now() + 1}`,
            body: replyBody,
            isIncoming: false,
            sentBy: `Arbio ${target?.unit.city ?? ""}`.trim(),
            sentAt: nowIso,
          },
        ],
      }))
    },
    [activeFixture, backendConnected, livePrimaryReservation?.resourceId, sendGuestMessage, threads, urlRsvParam]
  )

  const tabParams = new URLSearchParams()
  if (urlRsvParam) tabParams.set("rsv", urlRsvParam)
  if (import.meta.env.DEV && showBreakToggle) tabParams.set("data", breakMode)
  const guestQuery = tabParams.size > 0 ? `?${tabParams}` : ""
  const tabLinks = {
    trips: `/guest${guestQuery}`,
    messages: `/guest/messages${guestQuery}`,
  }

  const handleOpenMessages = (reservationId: string) => {
    setSelectedThreadRsvId(reservationId)
    const conv = conversations.find((c) => c.reservationResourceId === reservationId)
    if (conv?.hasUnreadMessages) {
      markConversationRead(conv.id)
    }
    navigate(tabLinks.messages)
  }

  const handleOpenVoice = (reservationId: string, kind: CallKind = "ai_voice") => {
    setModalRsvId(reservationId)
    setVoiceModalKind(kind)
    setVoiceModalOpen(true)
  }

  const handleOpenCall = (reservationId: string) => {
    setModalRsvId(reservationId)
    setCallModalOpen(true)
  }

  const handleMarkNotificationRead = (id: string) => {
    setReadNotifIds((prev) => {
      const next = new Set(prev)
      next.add(id)
      return next
    })
  }

  const handleMarkAllNotificationsRead = () => {
    setReadNotifIds((prev) => {
      const next = new Set(prev)
      for (const n of notifications) next.add(n.id)
      return next
    })
  }

  const handleNotificationClick = (notif: GuestNotification) => {
    setSelectedThreadRsvId(notif.reservationId)
    navigate(notif.target === "messages" ? tabLinks.messages : tabLinks.trips)
  }

  if (waitingForRequestedReservation || !primaryReservation || !primaryUnit) {
    return <div className="flex min-h-0 flex-1 bg-background" />
  }

  const effectiveSelectedRsvId = threads.some(
    (t) => t.reservation.resourceId === selectedThreadRsvId
  )
    ? selectedThreadRsvId
    : primaryReservation.resourceId

  const modalThread =
    threads.find((t) => t.reservation.resourceId === modalRsvId) ?? threads[0]
  const modalCode = effectiveAccessCodes.find(
    (c) => c.reservationResourceId === modalThread?.reservation.resourceId && c.status !== "expired"
  )

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background">
      <GuestHeader
        activeTab={activeTab}
        tabLinks={tabLinks}
        guestReservation={primaryReservation}
        guestOptions={activeFixture ? undefined : guestSwitchOptions}
        onSwitchGuest={activeFixture ? undefined : handleSwitchGuest}
        avatarUrl={avatarUrl}
        unreadMessagesCount={unreadMessagesCount}
        notifications={notifications}
        readNotificationIds={readNotifIds}
        onMarkNotificationRead={handleMarkNotificationRead}
        onMarkAllNotificationsRead={handleMarkAllNotificationsRead}
        onNotificationClick={handleNotificationClick}
      />

      {activeTab === "messages" ? (
        <GuestMessages
          threads={threads}
          selectedReservationId={effectiveSelectedRsvId}
          onSelectReservation={setSelectedThreadRsvId}
          accessCodes={effectiveAccessCodes}
          smartLocks={effectiveSmartLocks}
          cases={effectiveCases}
          backendConnected={backendConnected}
          agentRun={agentRunsByReservation[effectiveSelectedRsvId]}
          onSendMessage={handleSendMessage}
          onSendVoiceNote={sendGuestVoiceNote}
          onMarkRead={markConversationRead}
          onRemoteUnlock={triggerRemoteUnlock}
          onRemoteUnlockAsync={triggerRemoteUnlockAsync}
          onOpenVoice={handleOpenVoice}
          onOpenCall={handleOpenCall}
          draft={draft}
          onDraftChange={setDraft}
        />
      ) : (
        <GuestHome
          currentStay={{ reservation: primaryReservation, unit: primaryUnit }}
          upcomingTrips={upcomingTrips}
          pastTrips={pastTrips}
          notices={notices}
          onOpenMessages={handleOpenMessages}
        />
      )}

      {/* Dev-only /break-ui data switcher */}
      {import.meta.env.DEV && showBreakToggle && (
        <div
          role="region"
          aria-label="Break UI dataset toggle"
          className="my-2 flex shrink-0 items-center self-center gap-0.5 rounded-full bg-neutral-200/95 p-1 font-sans text-xs text-neutral-700 shadow-lg ring-1 ring-black/10 backdrop-blur-sm dark:bg-neutral-800/95 dark:text-neutral-200 dark:ring-white/15"
        >
          {(
            [
              { id: "demo", label: "Demo" },
              { id: "worst", label: "Worst" },
              { id: "empty", label: "Empty" },
              { id: "one", label: "One" },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => handleSetBreakMode(item.id)}
              className={
                breakMode === item.id
                  ? "shrink-0 rounded-full bg-white px-2.5 py-1 font-medium whitespace-nowrap text-neutral-900 shadow-xs dark:bg-neutral-100 dark:text-neutral-900"
                  : "shrink-0 rounded-full px-2.5 py-1 font-medium whitespace-nowrap text-neutral-600 hover:text-neutral-900 dark:text-neutral-300"
              }
            >
              {item.label}
            </button>
          ))}
          <button
            type="button"
            aria-label="Hide dataset toggle"
            onClick={() => {
              setShowBreakToggle(false)
              setBreakModeOverride(null)
              const nextParams = new URLSearchParams(searchParams)
              nextParams.delete("data")
              setSearchParams(nextParams, { replace: true })
            }}
            className="ml-0.5 rounded-full px-1.5 py-1 text-neutral-500 hover:text-neutral-900 dark:text-neutral-400"
          >
            ×
          </button>
        </div>
      )}

      <BottomTabBar
        ariaLabel="Guest bottom navigation"
        activeTab={activeTab}
        tabs={[
          { id: "trips", label: "Trips", icon: CalendarIcon, href: tabLinks.trips },
          {
            id: "messages",
            label: "Messages",
            icon: MailIcon,
            href: tabLinks.messages,
            badge: unreadMessagesCount,
            badgeTone: "destructive",
          },
        ]}
      />

      {modalThread && (
        <>
          <GuestVoiceModal
            open={voiceModalOpen}
            onOpenChange={setVoiceModalOpen}
            reservation={modalThread.reservation}
            unit={modalThread.unit}
            accessCode={modalCode}
            initialCallKind={voiceModalKind}
            backendConnected={backendConnected}
            onStartSession={startCallSession}
            onHandoffSession={handoffCallSession}
            onSwitchToCall={() => setCallModalOpen(true)}
            onSyncTranscript={(rsvId, text) => void handleSendMessage(rsvId, text)}
          />
          <GuestCallModal
            open={callModalOpen}
            onOpenChange={setCallModalOpen}
            reservation={modalThread.reservation}
            unit={modalThread.unit}
            backendConnected={backendConnected}
            onStartSession={startCallSession}
          />
        </>
      )}
    </div>
  )
}
