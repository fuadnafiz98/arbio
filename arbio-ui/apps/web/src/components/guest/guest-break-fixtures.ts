import type { AccessCode, ArbioUnit, CaseRecord, Reservation, SmartLockDevice } from "@/data/types"
import type { GuestNotice, GuestNotification } from "./guest-helpers"
import type { ThreadEntry } from "./guest-messages"

export type BreakUiDataset = "demo" | "worst" | "empty" | "one"

export interface GuestPortalFixture {
  primaryReservation: Reservation
  primaryUnit: ArbioUnit
  upcomingTrips: { reservation: Reservation; unit: ArbioUnit }[]
  pastTrips: { reservation: Reservation; unit: ArbioUnit }[]
  threads: ThreadEntry[]
  notices: GuestNotice[]
  notifications: GuestNotification[]
  accessCodes: AccessCode[]
  smartLocks: SmartLockDevice[]
  cases: CaseRecord[]
  unreadMessagesCount: number
  avatarUrl: string
}

/**
 * Dev-only stress-test fixtures from /break-ui CATALOG.md.
 * Never alters demo data; enters through the exact same data boundary as live store data.
 */
export function buildBreakUiFixture(
  mode: Exclude<BreakUiDataset, "demo">,
  baseUnit: ArbioUnit,
  baseReservation: Reservation
): GuestPortalFixture {
  if (mode === "empty") {
    const emptyRsv: Reservation = {
      ...baseReservation,
      resourceId: "rsv-break-empty",
      guest: {
        ...baseReservation.guest,
        fullName: "   ",
        email: "guest@example.test",
        composition: { numberOfGuests: 0, adults: 0, children: 0, infants: 0 },
      },
      guestNotes: null,
    }
    const emptyUnit: ArbioUnit = {
      ...baseUnit,
      resourceId: "unt-break-empty",
      name: "Untitled",
      headline: "",
      locationInBuilding: "",
      amenities: [],
    }
    return {
      primaryReservation: emptyRsv,
      primaryUnit: emptyUnit,
      upcomingTrips: [],
      pastTrips: [],
      threads: [
        {
          reservation: emptyRsv,
          unit: emptyUnit,
          conversation: {
            id: "conv-break-empty",
            reservationResourceId: emptyRsv.resourceId,
            channel: "direct",
            recipientName: "",
            hasUnreadMessages: false,
            latestActivityAt: "2026-11-28T09:00:00+01:00",
            messages: [],
          },
          isPast: false,
        },
      ],
      notices: [],
      notifications: [],
      accessCodes: [],
      smartLocks: [],
      cases: [],
      unreadMessagesCount: 0,
      avatarUrl: "/avatars/does-not-exist-404.jpg",
    }
  }

  if (mode === "one") {
    const oneRsv: Reservation = {
      ...baseReservation,
      resourceId: "rsv-break-one",
      arrivalDate: "2026-11-28",
      departureDate: "2026-11-29",
      guest: {
        ...baseReservation.guest,
        fullName: "J",
        email: "a@b.test",
        composition: { numberOfGuests: 1, adults: 1, children: 0, infants: 0 },
      },
    }
    const oneUnit: ArbioUnit = {
      ...baseUnit,
      resourceId: "unt-break-one",
      name: "Jo",
      headline: "Studio",
      city: "Wien",
    }
    const oneUpcoming: Reservation = {
      ...oneRsv,
      resourceId: "rsv-break-one-up",
      lifecycleState: "confirmed",
      arrivalDate: "2026-12-24",
      departureDate: "2026-12-25",
    }
    const oneCode: AccessCode = {
      resourceId: "cod-break-one",
      smartLockResourceId: "lck-break-one",
      reservationResourceId: oneRsv.resourceId,
      code: "123456",
      status: "active",
      validFrom: "2026-11-28",
      validUntil: "2026-11-29",
    }
    return {
      primaryReservation: oneRsv,
      primaryUnit: oneUnit,
      upcomingTrips: [{ reservation: oneUpcoming, unit: oneUnit }],
      pastTrips: [],
      threads: [
        {
          reservation: oneRsv,
          unit: oneUnit,
          conversation: {
            id: "conv-break-one",
            reservationResourceId: oneRsv.resourceId,
            channel: "direct",
            recipientName: "J",
            hasUnreadMessages: true,
            latestActivityAt: "2026-11-28T10:00:00+01:00",
            messages: [
              {
                id: "msg-one-1",
                body: "Hi J, your code is ready.",
                isIncoming: false,
                sentBy: "Arbio Berlin",
                sentAt: "2026-11-28T10:00:00+01:00",
              },
            ],
          },
          isPast: false,
        },
      ],
      notices: [
        {
          id: "notice-one-1",
          category: "stay",
          tone: "success",
          tag: "Active",
          title: "Code ready",
          body: "Your 1-night access code 123456 is active.",
          meta: "Valid until Nov 29",
        },
      ],
      notifications: [
        {
          id: "notif-one-1",
          title: "1 new message",
          body: "Hi J, your code is ready.",
          time: "10:00",
          unread: true,
          target: "messages",
          reservationId: oneRsv.resourceId,
          tone: "info",
        },
      ],
      accessCodes: [oneCode],
      smartLocks: [],
      cases: [],
      unreadMessagesCount: 1,
      avatarUrl: "/avatars/does-not-exist-404.jpg",
    }
  }

  // mode === "worst": every realistic CATALOG.md failure combined
  const worstRsv: Reservation = {
    ...baseReservation,
    resourceId: "rsv-9f8e7d6c5b4a4c3d8e2f",
    arrivalDate: "2026-11-26",
    departureDate: "2026-12-03",
    guest: {
      ...baseReservation.guest,
      fullName: "Aleksandra Wiśniewska-Kowalczyk",
      email: "bartholomew.fitzgerald@northwind-industries-holdings.example.com",
      composition: { numberOfGuests: 12, adults: 8, children: 3, infants: 1 },
    },
  }
  const worstUnit: ArbioUnit = {
    ...baseUnit,
    resourceId: "unt-a80ad179fd0b",
    name: "Charlottenburg-Wilmersdorf Penthouse Atelier & Dachterrasse 402B",
    propertyName: "Benachrichtigungseinstellungen Haus",
    city: "Berlin-Charlottenburg",
    headline:
      "Top-floor architect duplex with wrap-around skyline terrace, acoustic timber ceilings, and private courtyard gallery",
    locationInBuilding:
      "Hinterhof Aufgang B, 6. Obergeschoss rechts (Dachgeschoss-Wohnung ohne Aufzug · Klingelschild Wiśniewska-Kowalczyk)",
  }
  const upcomingLongUnit: ArbioUnit = {
    ...baseUnit,
    resourceId: "unt-a3bd2dc97b50",
    name: "Kaisergalerie Residences & Heritage Altbau Suite 19A — Innere Stadt",
    city: "Vienna",
  }
  const upcomingShortUnit: ArbioUnit = {
    ...baseUnit,
    resourceId: "unt-467bd4d4d64f",
    name: "Jo",
    city: "Berlin",
  }

  const upcomingRsv1: Reservation = {
    ...worstRsv,
    resourceId: "rsv-break-upcoming-long",
    unitResourceId: upcomingLongUnit.resourceId,
    listingName: upcomingLongUnit.name,
    lifecycleState: "confirmed",
    arrivalDate: "2026-12-18",
    departureDate: "2026-12-26",
  }
  const upcomingRsv2: Reservation = {
    ...worstRsv,
    resourceId: "rsv-break-upcoming-short",
    unitResourceId: upcomingShortUnit.resourceId,
    listingName: upcomingShortUnit.name,
    lifecycleState: "pre_checkin",
    arrivalDate: "2026-11-28",
    departureDate: "2026-11-30",
    guest: {
      ...worstRsv.guest,
      fullName: "Christopher Alexander Montgomery III",
      composition: { numberOfGuests: 1, adults: 1, children: 0, infants: 0 },
    },
  }
  const pastRsv: Reservation = {
    ...worstRsv,
    resourceId: "rsv-break-past",
    unitResourceId: upcomingShortUnit.resourceId,
    listingName: "Kanalblick Work and Stay — Spreeufer Atelier",
    lifecycleState: "completed",
    arrivalDate: "2026-10-10",
    departureDate: "2026-10-14",
  }

  const worstCode: AccessCode = {
    resourceId: "cod-break-worst",
    smartLockResourceId: "lck-break-worst",
    reservationResourceId: worstRsv.resourceId,
    code: "99482710",
    status: "active",
    validFrom: "2026-11-26",
    validUntil: "2026-12-03",
  }

  const worstNotices: GuestNotice[] = [
    {
      id: "notice-worst-1",
      category: "stay",
      tone: "warning",
      tag: "Invitation expired 12 days ago",
      title: "Benachrichtigungseinstellungen & Emergency Heating Dispatch Update",
      body: "Our Berlin dispatch confirmed technician Đặng Thị Ngọc Hân will inspect the rooftop manifold. Reference link: https://example.com/workspaces/arbio/cases/9f8e7d6c5b4a?tab=dispatch&priority=urgent",
      meta: "Updated 09:58 · Arbio Berlin-Charlottenburg Emergency Dispatch Desk",
      reservationId: worstRsv.resourceId,
      actionLabel: "Open chat",
    },
    {
      id: "notice-worst-2",
      category: "building",
      tone: "scheduled",
      tag: "Paramètres de confidentialité",
      title: "Đặng Thị Ngọc Hân — Courtyard Smart Lock Firmware Upgrade",
      body: "Raw syntax test: <script>alert(1)</script> &amp; **bold** — Q3 Board Deck — FINAL (revised) v12 [approved by legal].pdf",
      meta: "Benachrichtigungseinstellungen Haus · Tue, Dec 1",
    },
    {
      id: "notice-worst-3",
      category: "stay",
      tone: "success",
      tag: "Active",
      title: "Self check-in code active",
      body: "Your personal keypad code 99482710 is active for Charlottenburg-Wilmersdorf Penthouse Atelier & Dachterrasse 402B.",
      meta: "Valid until Dec 3",
    },
  ]

  const worstNotifications: GuestNotification[] = [
    {
      id: "notif-worst-1",
      title: "New message from Đặng Thị Ngọc Hân (Senior Guest Experience Specialist)",
      body: "Please review https://example.com/workspaces/arbio/stays/rsv-9f8e7d6c5b4a/docs/IMG_20250914_183022_HDR_portrait_edited_edited.HEIC",
      time: "09:58",
      unread: true,
      target: "messages",
      reservationId: worstRsv.resourceId,
      tone: "warning",
    },
    {
      id: "notif-worst-2",
      title: "Benachrichtigungseinstellungen updated for Charlottenburg-Wilmersdorf Penthouse",
      body: "bartholomew.fitzgerald@northwind-industries-holdings.example.com was added to your invoice recipients.",
      time: "09:12",
      unread: true,
      target: "trips",
      reservationId: worstRsv.resourceId,
      tone: "scheduled",
    },
    {
      id: "notif-worst-3",
      title: "👩🏽‍💻 Priya shared an arrival note",
      body: "نور الهدى عبد الرحمن — هل يمكننا تسجيل الوصول مبكراً عند الساعة الواحدة ظهراً؟",
      time: "Nov 26",
      unread: true,
      target: "messages",
      reservationId: worstRsv.resourceId,
      tone: "info",
    },
    {
      id: "notif-worst-4",
      title: "Door code active · 99482710",
      body: "Escaping check: <script>alert(1)</script> &amp; **bold** should render as literal text.",
      time: "Nov 25",
      unread: false,
      target: "trips",
      reservationId: worstRsv.resourceId,
      tone: "success",
    },
  ]

  const worstThreads: ThreadEntry[] = [
    {
      reservation: worstRsv,
      unit: worstUnit,
      isPast: false,
      conversation: {
        id: "conv-worst-1",
        reservationResourceId: worstRsv.resourceId,
        channel: "airbnbOfficial",
        recipientName: worstRsv.guest.fullName,
        hasUnreadMessages: true,
        latestActivityAt: "2026-11-28T09:58:00+01:00",
        messages: [
          {
            id: "msg-w-1",
            body: "Hi Aleksandra Wiśniewska-Kowalczyk! Receipt sent to bartholomew.fitzgerald@northwind-industries-holdings.example.com and guide at https://example.com/workspaces/arbio/stays/rsv-9f8e7d6c5b4a/docs/9f8e7d6c5b4a?tab=access&filter=unresolved",
            isIncoming: false,
            sentBy: "Đặng Thị Ngọc Hân",
            sentAt: "2026-11-28T09:04:00+01:00",
          },
          {
            id: "msg-w-2",
            body: "نور الهدى عبد الرحمن — هل يمكننا تسجيل الوصول مبكراً؟ Also uploaded IMG_20250914_183022_HDR_portrait_edited_edited.HEIC",
            isIncoming: true,
            sentBy: null,
            sentAt: "2026-11-28T09:11:00+01:00",
          },
          {
            id: "msg-w-3",
            body: "Literal escaping check: <script>alert(1)</script> &amp; **bold** — Benachrichtigungseinstellungen confirmed.",
            isIncoming: false,
            sentBy: "👩🏽‍💻 Priya",
            sentAt: "2026-11-28T09:58:00+01:00",
          },
        ],
      },
    },
    {
      reservation: upcomingRsv1,
      unit: upcomingLongUnit,
      isPast: false,
      conversation: {
        id: "conv-worst-2",
        reservationResourceId: upcomingRsv1.resourceId,
        channel: "direct",
        recipientName: worstRsv.guest.fullName,
        hasUnreadMessages: true,
        latestActivityAt: "2026-11-24T14:20:00+01:00",
        messages: [
          {
            id: "msg-w-up-1",
            body: "Your stay at Kaisergalerie Residences & Heritage Altbau Suite 19A is confirmed.",
            isIncoming: false,
            sentBy: "Arbio Vienna",
            sentAt: "2026-11-24T14:20:00+01:00",
          },
        ],
      },
    },
    {
      reservation: pastRsv,
      unit: upcomingShortUnit,
      isPast: true,
      conversation: {
        id: "conv-worst-past",
        reservationResourceId: pastRsv.resourceId,
        channel: "airbnbOfficial",
        recipientName: worstRsv.guest.fullName,
        hasUnreadMessages: false,
        latestActivityAt: "2026-10-14T11:30:00+01:00",
        messages: [
          {
            id: "msg-w-p-1",
            body: "Thank you for staying with us!",
            isIncoming: false,
            sentBy: "Arbio Berlin",
            sentAt: "2026-10-14T11:30:00+01:00",
          },
        ],
      },
    },
  ]

  return {
    primaryReservation: worstRsv,
    primaryUnit: worstUnit,
    upcomingTrips: [
      { reservation: upcomingRsv1, unit: upcomingLongUnit },
      { reservation: upcomingRsv2, unit: upcomingShortUnit },
    ],
    pastTrips: [{ reservation: pastRsv, unit: upcomingShortUnit }],
    threads: worstThreads,
    notices: worstNotices,
    notifications: worstNotifications,
    accessCodes: [worstCode],
    smartLocks: [],
    cases: [],
    unreadMessagesCount: 1284,
    avatarUrl: "/avatars/does-not-exist-404.jpg",
  }
}
