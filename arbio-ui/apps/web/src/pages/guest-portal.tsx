import * as React from "react"

import {
  buildBreakUiFixture,
  type BreakUiDataset,
} from "@/components/guest/guest-break-fixtures"
import { GuestCallModal } from "@/components/guest/guest-call-modal"
import { GuestHeader } from "@/components/guest/guest-header"
import {
  buildGuestNotices,
  buildGuestNotifications,
  buildUserSecondaryStays,
  GUEST_AVATAR_URL,
  PRIMARY_GUEST_RESERVATION_ID,
  type GuestNotification,
} from "@/components/guest/guest-helpers"
import { GuestHome } from "@/components/guest/guest-home"
import { GuestMessages, type ThreadEntry } from "@/components/guest/guest-messages"
import { GuestVoiceModal } from "@/components/guest/guest-voice-modal"
import { useArbioStore } from "@/data/store"
import type { CallKind, ChatMessage } from "@/data/types"
import { navigate, useLocation } from "@/lib/router"

function readInitialBreakMode(): { mode: BreakUiDataset; showToggle: boolean } {
  if (!import.meta.env.DEV || typeof window === "undefined") {
    return { mode: "demo", showToggle: false }
  }
  const param = new URLSearchParams(window.location.search).get("data")
  if (param === "worst" || param === "empty" || param === "one" || param === "demo") {
    return { mode: param, showToggle: true }
  }
  return { mode: "demo", showToggle: false }
}

function readRsvFromUrl(): string | null {
  if (typeof window === "undefined") return null
  return new URLSearchParams(window.location.search).get("rsv")
}

export function GuestPortalPage() {
  const { pathname } = useLocation()
  const {
    backendConnected,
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
    grantCaseConsent,
    startCallSession,
    handoffCallSession,
  } = useArbioStore()

  const activeTab: "trips" | "messages" = pathname.startsWith("/guest/messages")
    ? "messages"
    : "trips"

  const initialBreak = React.useMemo(() => readInitialBreakMode(), [])
  const [breakMode, setBreakMode] = React.useState<BreakUiDataset>(initialBreak.mode)
  const [showBreakToggle, setShowBreakToggle] = React.useState(initialBreak.showToggle)

  const requestedRsvId = readRsvFromUrl() || PRIMARY_GUEST_RESERVATION_ID

  const handleSetBreakMode = (next: BreakUiDataset) => {
    setBreakMode(next)
    if (import.meta.env.DEV && typeof window !== "undefined") {
      const url = new URL(window.location.href)
      url.searchParams.set("data", next)
      window.history.replaceState(null, "", url.toString())
    }
  }

  // Single logged-in guest (defaults to Anna Zielińska; supports ?rsv=<id> for E2E scenarios)
  const livePrimaryReservation = React.useMemo(
    () =>
      reservations.find((r) => r.resourceId === requestedRsvId) ??
      reservations.find((r) => r.resourceId === PRIMARY_GUEST_RESERVATION_ID) ??
      reservations[0],
    [reservations, requestedRsvId]
  )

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
      cases,
      smartLocks,
      accessCode: livePrimaryCode,
    })
  }, [livePrimaryReservation, livePrimaryUnit, cases, smartLocks, livePrimaryCode])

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
    threads.filter((t) => !t.isPast && t.conversation?.hasUnreadMessages).length
  const avatarUrl = activeFixture?.avatarUrl ?? GUEST_AVATAR_URL

  const handleSendMessage = React.useCallback(
    async (reservationId: string, body: string, files?: File[]) => {
      const trimmed = body.trim()
      if (!trimmed && (!files || files.length === 0)) return

      if (!activeFixture && reservationId === livePrimaryReservation?.resourceId) {
        await sendGuestMessage(reservationId, trimmed, files)
        return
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
    [activeFixture, livePrimaryReservation?.resourceId, sendGuestMessage, threads]
  )

  const preserveQuery = () => {
    const params = new URLSearchParams()
    const rsv = readRsvFromUrl()
    if (rsv) params.set("rsv", rsv)
    if (import.meta.env.DEV && showBreakToggle) params.set("data", breakMode)
    const str = params.toString()
    return str ? `?${str}` : ""
  }

  const handleTabChange = (tab: "trips" | "messages") => {
    navigate(`${tab === "messages" ? "/guest/messages" : "/guest"}${preserveQuery()}`)
  }

  const handleOpenMessages = (reservationId: string) => {
    setSelectedThreadRsvId(reservationId)
    const conv = conversations.find((c) => c.reservationResourceId === reservationId)
    if (conv?.hasUnreadMessages) {
      markConversationRead(conv.id)
    }
    navigate(`/guest/messages${preserveQuery()}`)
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
    navigate(`${notif.target === "messages" ? "/guest/messages" : "/guest"}${preserveQuery()}`)
  }

  if (!primaryReservation || !primaryUnit) return null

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
        onTabChange={handleTabChange}
        guestReservation={primaryReservation}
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
          onGrantConsent={grantCaseConsent}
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

      {/* Dev-only /break-ui data switcher */}
      {import.meta.env.DEV && showBreakToggle && (
        <div
          role="region"
          aria-label="Break UI dataset toggle"
          className="fixed bottom-3 left-1/2 z-50 flex -translate-x-1/2 items-center gap-0.5 rounded-full bg-neutral-200/95 p-1 font-sans text-xs text-neutral-700 shadow-lg ring-1 ring-black/10 backdrop-blur-sm dark:bg-neutral-800/95 dark:text-neutral-200 dark:ring-white/15"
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
              setBreakMode("demo")
              const url = new URL(window.location.href)
              url.searchParams.delete("data")
              window.history.replaceState(null, "", url.toString())
            }}
            className="ml-0.5 rounded-full px-1.5 py-1 text-neutral-500 hover:text-neutral-900 dark:text-neutral-400"
          >
            ×
          </button>
        </div>
      )}
    </div>
  )
}
