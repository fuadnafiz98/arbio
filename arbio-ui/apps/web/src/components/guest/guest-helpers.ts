import type {
  AccessCode,
  ArbioUnit,
  CaseRecord,
  Conversation,
  Reservation,
  SmartLockDevice,
} from "@/data/types"

/**
 * Single logged-in guest persona grounded in arbio-bbh-2026:
 * Anna Zielińska (rsv-3eeb36b503f1 · Lindenhof Loft 31 · Berlin).
 */
export const PRIMARY_GUEST_RESERVATION_ID = "rsv-3eeb36b503f1"

/** Luminous yellow-green volumetric cloud palette for OrbKit Shdr21 (light, shadow). */
export const ARBIO_ORB_COLORS = {
  idle: { light: "#fef08a", shadow: "#22c55e" },
  thinking: { light: "#ddf299", shadow: "#10b981" },
  speaking: { light: "#fde047", shadow: "#16a34a" },
} as const

export const ARBIO_ORB_PARAMS = {
  ambient: 0.35,
  shadowLift: 0.9,
  exposure: 1.15,
} as const

export const QUICK_MESSAGE_PROMPTS = [
  { label: "Door code", prompt: "Can you confirm my apartment door code and backup key?" },
  { label: "Late check-out", prompt: "Could we check out 2 hours later today?" },
  { label: "Wi-Fi help", prompt: "Our Wi-Fi is down and I have a work call soon." },
  { label: "Heating update", prompt: "The apartment is still cold — is there any update?" },
  { label: "Extend stay", prompt: "Can I extend my reservation by 3 extra nights?" },
]

export const VOICE_QUICK_PROMPTS = [
  {
    label: "Heating update",
    spoken: "Hi Arbio, the bedroom under the roof is still cold. Any update on the technician?",
  },
  {
    label: "Door code",
    spoken: "Can you read me my apartment door code and backup key instructions?",
  },
  {
    label: "Late check-out",
    spoken: "Could we check out two hours later on Tuesday?",
  },
]

const UNIT_PHOTOS: Record<string, string[]> = {
  "unt-a80ad179fd0b": [
    "/apartments/berlin-loft.jpg",
    "/apartments/berlin-canal.jpg",
    "/apartments/berlin-studio.jpg",
  ],
  "unt-04d1cfc2733a": [
    "/apartments/berlin-studio.jpg",
    "/apartments/berlin-loft.jpg",
  ],
  "unt-6afae923ccc8": [
    "/apartments/berlin-loft.jpg",
    "/apartments/berlin-studio.jpg",
  ],
  "unt-f781c5368a2e": [
    "/apartments/berlin-studio.jpg",
    "/apartments/berlin-canal.jpg",
  ],
  "unt-01c572fed84c": [
    "/apartments/berlin-canal.jpg",
    "/apartments/berlin-loft.jpg",
  ],
  "unt-467bd4d4d64f": [
    "/apartments/berlin-canal.jpg",
    "/apartments/berlin-studio.jpg",
  ],
  "unt-a3bd2dc97b50": [
    "/apartments/vienna-altbau.jpg",
    "/apartments/berlin-loft.jpg",
  ],
  "unt-7c8c5824772c": [
    "/apartments/vienna-altbau.jpg",
    "/apartments/berlin-canal.jpg",
  ],
  "unt-f7264edf7620": [
    "/apartments/vienna-altbau.jpg",
    "/apartments/berlin-loft.jpg",
  ],
  "unt-cab3955b7c25": [
    "/apartments/berlin-studio.jpg",
    "/apartments/vienna-altbau.jpg",
  ],
}

export function getUnitPhotos(unitId?: string): string[] {
  if (!unitId) return ["/apartments/berlin-loft.jpg"]
  return UNIT_PHOTOS[unitId] ?? ["/apartments/berlin-loft.jpg"]
}

const ANNA_AVATAR_URL = "/avatars/anna.jpg"

export function getGuestAvatar(reservationId?: string): string | undefined {
  return reservationId === PRIMARY_GUEST_RESERVATION_ID ? ANNA_AVATAR_URL : undefined
}

export function getHostInfo(city?: string) {
  if (city === "Vienna") {
    return {
      leadName: "Katharina Gruber",
      teamTitle: "Arbio Vienna",
      shortHost: "Arbio Vienna",
      phoneNumber: "+43 1 555 0194",
      avatarUrl: "/avatars/katharina.jpg",
      initials: "KG",
    }
  }
  return {
    leadName: "Lena Richter",
    teamTitle: "Arbio Berlin",
    shortHost: "Arbio Berlin",
    phoneNumber: "+49 30 555 0148",
    avatarUrl: "/avatars/lena.jpg",
    initials: "LR",
  }
}

const NAME_SUFFIXES = new Set(["jr", "jr.", "sr", "sr.", "ii", "iii", "iv", "v", "phd", "md"])

function firstGrapheme(value: string): string {
  if (!value) return ""
  if (typeof Intl !== "undefined" && "Segmenter" in Intl) {
    const seg = new Intl.Segmenter(undefined, { granularity: "grapheme" })
    for (const part of seg.segment(value)) {
      return part.segment
    }
  }
  return Array.from(value)[0] ?? ""
}

export function getInitials(name: string) {
  const cleaned = name.trim().replace(/\s+/g, " ")
  if (!cleaned) return "G"
  const rawParts = cleaned.split(" ").filter(Boolean)
  const parts = rawParts.filter((p) => !NAME_SUFFIXES.has(p.toLowerCase()))
  const effective = parts.length > 0 ? parts : rawParts

  if (effective.length === 1) {
    const chars = Array.from(effective[0] ?? "")
    return chars.slice(0, 2).join("").toUpperCase() || "G"
  }

  const first = firstGrapheme(effective[0] ?? "")
  const last = firstGrapheme(effective[effective.length - 1] ?? "")
  return `${first}${last}`.toUpperCase() || "G"
}

export function formatBadgeCount(count: number): string {
  if (!Number.isFinite(count) || count <= 0) return ""
  if (count > 99) return "99+"
  return String(Math.floor(count))
}

export function formatNumber(count: number): string {
  if (!Number.isFinite(count)) return "0"
  return new Intl.NumberFormat().format(count)
}

/**
 * Builds the logged-in guest's own realistic upcoming and past stays
 * using real Arbio units from the dataset (no other guests' trips mixed in).
 */
export function buildUserSecondaryStays(primary: Reservation, units: ArbioUnit[]): {
  upcoming: { reservation: Reservation; unit: ArbioUnit; conversation: Conversation }[]
  past: { reservation: Reservation; unit: ArbioUnit; conversation: Conversation }[]
} {
  const viennaUnit = units.find((u) => u.resourceId === "unt-a3bd2dc97b50") ?? units[1]
  const pastBerlinUnit = units.find((u) => u.resourceId === "unt-467bd4d4d64f") ?? units[2]

  const upcoming: { reservation: Reservation; unit: ArbioUnit; conversation: Conversation }[] = []
  const past: { reservation: Reservation; unit: ArbioUnit; conversation: Conversation }[] = []

  if (viennaUnit) {
    const upcomingRsv: Reservation = {
      resourceId: "rsv-anna-vienna-dec18",
      unitResourceId: viennaUnit.resourceId,
      listingName: viennaUnit.name,
      channelName: "direct",
      lifecycleState: "confirmed",
      paymentState: "paid",
      arrivalDate: "2026-12-18",
      departureDate: "2026-12-21",
      checkInTime: "15:00",
      checkOutTime: "11:00",
      totalPrice: 540,
      totalPaid: 540,
      guest: primary.guest,
      guestNotes: "Family pre-Christmas weekend in Vienna.",
      invoiceTo: null,
      nightlyRate: 180,
      extras: [],
    }

    upcoming.push({
      reservation: upcomingRsv,
      unit: viennaUnit,
      conversation: {
        id: "conv-anna-vienna-dec18",
        reservationResourceId: upcomingRsv.resourceId,
        channel: "direct",
        recipientName: primary.guest.fullName,
        hasUnreadMessages: false,
        latestActivityAt: "2026-11-24T14:20:00+01:00",
        messages: [
          {
            id: "msg-anna-vienna-1",
            body: `Hi ${primary.guest.fullName.split(" ")[0]}, your stay at ${viennaUnit.name} (Dec 18 – 21) is confirmed. We will send your personal keypad code and Vienna arrival guide 48 hours before check-in.`,
            isIncoming: false,
            sentBy: "Arbio Vienna",
            sentAt: "2026-11-24T14:20:00+01:00",
          },
        ],
      },
    })
  }

  if (pastBerlinUnit) {
    const pastRsv: Reservation = {
      resourceId: "rsv-anna-berlin-oct10",
      unitResourceId: pastBerlinUnit.resourceId,
      listingName: pastBerlinUnit.name,
      channelName: "airbnbOfficial",
      lifecycleState: "completed",
      paymentState: "paid",
      arrivalDate: "2026-10-10",
      departureDate: "2026-10-14",
      checkInTime: "15:00",
      checkOutTime: "11:00",
      totalPrice: 610,
      totalPaid: 610,
      guest: primary.guest,
      guestNotes: null,
      invoiceTo: null,
      nightlyRate: 152,
      extras: [],
    }

    past.push({
      reservation: pastRsv,
      unit: pastBerlinUnit,
      conversation: {
        id: "conv-anna-berlin-oct10",
        reservationResourceId: pastRsv.resourceId,
        channel: "airbnbOfficial",
        recipientName: primary.guest.fullName,
        hasUnreadMessages: false,
        latestActivityAt: "2026-10-14T11:30:00+01:00",
        messages: [
          {
            id: "msg-anna-past-1",
            body: "Thank you for staying with us at Kanalblick Work and Stay! We hope you had a smooth trip back.",
            isIncoming: false,
            sentBy: "Arbio Berlin",
            sentAt: "2026-10-14T10:15:00+01:00",
          },
          {
            id: "msg-anna-past-2",
            body: "Thanks so much, everything was super clean and easy to check into. See you again soon!",
            isIncoming: true,
            sentBy: null,
            sentAt: "2026-10-14T11:30:00+01:00",
          },
        ],
      },
    })
  }

  return { upcoming, past }
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

export function formatShortDate(isoDate: string): string {
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number)
  if (!y || !m || !d) return isoDate
  return `${MONTHS[m - 1]} ${d}`
}

export function formatWeekdayDate(isoDate: string): string {
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number)
  if (!y || !m || !d) return isoDate
  const date = new Date(Date.UTC(y, m - 1, d))
  return `${WEEKDAYS[date.getUTCDay()]}, ${MONTHS[m - 1]} ${d}`
}

export function formatDateRange(arrival: string, departure: string): string {
  const [ay, am, ad] = arrival.slice(0, 10).split("-").map(Number)
  const [dy, dm, dd] = departure.slice(0, 10).split("-").map(Number)
  if (!ay || !dy) return `${arrival} – ${departure}`
  if (am === dm) return `${MONTHS[am - 1]} ${ad} – ${dd}`
  return `${MONTHS[am - 1]} ${ad} – ${MONTHS[dm - 1]} ${dd}`
}

const BERLIN_TIME_FORMATTER = new Intl.DateTimeFormat("de-DE", {
  timeZone: "Europe/Berlin",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
})

export function formatMessageTime(iso: string): string {
  if (!iso.includes("T")) return iso
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) {
    return iso.split("T")[1]?.slice(0, 5) ?? ""
  }
  return BERLIN_TIME_FORMATTER.format(parsed)
}

export function formatDayDivider(iso: string): string {
  const datePart = iso.slice(0, 10)
  if (datePart === "2026-11-28") return "Today"
  if (datePart === "2026-11-27") return "Yesterday"
  return formatShortDate(datePart)
}

export function formatListTimestamp(iso: string): string {
  const datePart = iso.slice(0, 10)
  if (datePart === "2026-11-28") return formatMessageTime(iso)
  return formatShortDate(datePart)
}

export function formatChannelName(channel: string): string {
  switch (channel) {
    case "airbnbOfficial":
      return "Airbnb"
    case "bookingcom":
      return "Booking.com"
    case "homeaway":
      return "Vrbo"
    case "expedia":
      return "Expedia"
    case "direct":
      return "Arbio Direct"
    default:
      return channel
  }
}

export function formatLifecycleLabel(state: string, arrivalDate: string): {
  label: string
  tone: "brand" | "secondary" | "success" | "outline"
} {
  if (state === "during_stay") return { label: "Current stay", tone: "brand" }
  if (state === "pre_checkin" && arrivalDate === "2026-11-28") {
    return { label: "Arriving today", tone: "success" }
  }
  if (state === "pre_checkin" || state === "confirmed" || state === "booked") {
    return { label: "Upcoming", tone: "secondary" }
  }
  if (state === "completed" || state === "post_checkout") {
    return { label: "Completed", tone: "outline" }
  }
  return { label: state.replace(/_/g, " "), tone: "secondary" }
}

export function formatGuestCount(rsv: Reservation): string {
  const { numberOfGuests, adults, children, infants } = rsv.guest.composition
  const parts: string[] = []
  if (adults > 0) parts.push(`${adults} ${adults === 1 ? "adult" : "adults"}`)
  if (children > 0) parts.push(`${children} ${children === 1 ? "child" : "children"}`)
  if (infants > 0) parts.push(`${infants} ${infants === 1 ? "infant" : "infants"}`)
  if (parts.length === 0) return `${numberOfGuests} ${numberOfGuests === 1 ? "guest" : "guests"}`
  return `${numberOfGuests} ${numberOfGuests === 1 ? "guest" : "guests"} · ${parts.join(", ")}`
}

export function formatConfirmationCode(resourceId: string): string {
  return resourceId.replace("rsv-", "ARB-").slice(0, 12).toUpperCase()
}

export interface GuestNotice {
  id: string
  category: "stay" | "building" | "house"
  tone: "info" | "warning" | "success" | "scheduled"
  tag: string
  title: string
  body: string
  meta: string
  reservationId?: string
  actionLabel?: string
}

export function buildGuestNotices({
  reservation,
  unit,
  conversation,
  cases,
  smartLocks,
  accessCode,
}: {
  reservation: Reservation
  unit: ArbioUnit
  conversation?: Conversation
  cases: CaseRecord[]
  smartLocks: SmartLockDevice[]
  accessCode?: AccessCode
}): GuestNotice[] {
  const notices: GuestNotice[] = []
  const hasGuestMessage = conversation
    ? conversation.messages.some((m) => m.isIncoming)
    : true

  const relatedCases = hasGuestMessage
    ? cases.filter(
        (c) =>
          c.reservationResourceIds.includes(reservation.resourceId) ||
          (c.scope === "building" && c.unitResourceIds.includes(unit.resourceId))
      )
    : []

  for (const cs of relatedCases) {
    const rawUpdatedAt = cs.timeline[cs.timeline.length - 1]?.at
    const formattedUpdatedAt = rawUpdatedAt ? formatListTimestamp(rawUpdatedAt) : "today"
    const normalizedTitle = (cs.title ?? "").trim()
    const normalizedGuest = (reservation.guest.fullName ?? "").trim()
    const safeTitle =
      !normalizedTitle || normalizedTitle.toLowerCase() === normalizedGuest.toLowerCase()
        ? "Support update"
        : normalizedTitle

    notices.push({
      id: `notice-case-${cs.id}`,
      category: cs.scope === "building" ? "building" : "stay",
      tone: cs.status === "resolved" ? "success" : cs.priority === "urgent" ? "warning" : "scheduled",
      tag: cs.status === "resolved" ? "Resolved" : cs.priority === "urgent" ? "In progress" : "Update",
      title:
        cs.scope === "building"
          ? `${unit.propertyName} building update`
          : cs.status === "resolved"
            ? "Request resolved"
            : safeTitle,
      body: cs.guestFacingStatus,
      meta: `Updated ${formattedUpdatedAt} · Arbio ${cs.city}`,
      reservationId: reservation.resourceId,
      actionLabel: "Open chat",
    })
  }

  if (relatedCases.length === 0) {
    notices.push({
      id: `notice-welcome-${reservation.resourceId}`,
      category: "stay",
      tone: "info",
      tag: "Welcome",
      title: `Welcome to ${unit.name}`,
      body: "Your check-in instructions, entry codes, and Wi-Fi details are ready in your chat. Reply anytime if you need anything during your stay.",
      meta: `Arbio ${unit.city} · 24/7 Concierge`,
      reservationId: reservation.resourceId,
      actionLabel: "Open chat",
    })
  }

  const unavailableAmenities = unit.amenities.filter((a) => a.status !== "operational")
  if (unavailableAmenities.length > 0) {
    notices.push({
      id: `notice-amenity-${unit.resourceId}`,
      category: "stay",
      tone: "warning",
      tag: "Notice",
      title: "Temporary amenity notice",
      body: `${unavailableAmenities.map((a) => a.name).join(", ")} currently out of service. Message Arbio for a nearby voucher or alternative.`,
      meta: unit.name,
      reservationId: reservation.resourceId,
      actionLabel: "Request voucher",
    })
  }

  const unitDoorLock = smartLocks.find(
    (l) => unit.lockIds.includes(l.resourceId) && l.provider === "vendor_b"
  )
  if (
    reservation.lifecycleState !== "completed" &&
    unitDoorLock &&
    unitDoorLock.batteryLevel !== null &&
    unitDoorLock.batteryLevel <= 15
  ) {
    notices.push({
      id: `notice-lock-${unitDoorLock.resourceId}`,
      category: "stay",
      tone: "scheduled",
      tag: "Scheduled",
      title: "Pre-arrival keypad check scheduled",
      body: `Our local ${unit.city} team is refreshing the battery on ${unitDoorLock.name} today so your personal code works smoothly on arrival.`,
      meta: "Smart access · Automated check",
      reservationId: reservation.resourceId,
      actionLabel: "Open chat",
    })
  } else if (accessCode) {
    const codeDisplay = accessCode.code.startsWith("vault:")
      ? "is active"
      : `${accessCode.code} is active`
    notices.push({
      id: `notice-code-${accessCode.resourceId}`,
      category: "stay",
      tone: "success",
      tag: "Active",
      title: "Self check-in code active",
      body: `Your personal keypad code ${codeDisplay} for ${unit.name}. Enter your code followed by ✓ on the door keypad.`,
      meta: `Valid until ${formatShortDate(reservation.departureDate)}`,
    })
  }

  if (reservation.arrivalDate <= "2026-12-01" && reservation.departureDate > "2026-12-01") {
    notices.push({
      id: `notice-dec1-${reservation.resourceId}`,
      category: "building",
      tone: "scheduled",
      tag: "Scheduled",
      title: "December 1 building code update",
      body: "The main entrance door code refreshes at midnight on Tuesday, Dec 1. Your updated code will be sent automatically to Messages.",
      meta: `${unit.propertyName} · Tue, Dec 1`,
    })
  }

  notices.push({
    id: `notice-house-${unit.resourceId}`,
    category: "house",
    tone: "info",
    tag: "House rules",
    title: "House quiet hours & 24/7 concierge",
    body: "Quiet hours apply daily from 22:00 to 07:00 out of respect for neighbours. Arbio is available around the clock by chat, voice, or phone.",
    meta: `${unit.propertyName} · ${unit.city}`,
  })

  return notices
}

export interface GuestNotification {
  id: string
  title: string
  body: string
  time: string
  unread: boolean
  target: "messages" | "trips"
  reservationId: string
  tone: "info" | "warning" | "success" | "scheduled"
}

export function buildGuestNotifications({
  reservation,
  unit,
  conversation,
  cases,
  accessCode,
}: {
  reservation: Reservation
  unit: ArbioUnit
  conversation?: Conversation
  cases: CaseRecord[]
  accessCode?: AccessCode
}): GuestNotification[] {
  const items: GuestNotification[] = []

  const latestHostMsg = [...(conversation?.messages ?? [])].reverse().find((m) => !m.isIncoming)
  if (latestHostMsg) {
    items.push({
      id: `notif-msg-${latestHostMsg.id}`,
      title: `New message from ${latestHostMsg.sentBy ?? "Arbio"}`,
      body: latestHostMsg.body.slice(0, 110) + (latestHostMsg.body.length > 110 ? "…" : ""),
      time: formatListTimestamp(latestHostMsg.sentAt),
      unread: true,
      target: "messages",
      reservationId: reservation.resourceId,
      tone: "info",
    })
  }

  const hasGuestMessage = conversation
    ? conversation.messages.some((m) => m.isIncoming)
    : true
  const activeCase = hasGuestMessage
    ? cases.find(
        (c) =>
          c.reservationResourceIds.includes(reservation.resourceId) ||
          (c.scope === "building" && c.unitResourceIds.includes(unit.resourceId))
      )
    : undefined
  if (activeCase) {
    const rawTime = activeCase.timeline[activeCase.timeline.length - 1]?.at
    items.push({
      id: `notif-case-${activeCase.id}`,
      title:
        activeCase.status === "resolved"
          ? `Resolved: ${unit.name}`
          : `Update for ${unit.name}`,
      body: activeCase.guestFacingStatus,
      time: rawTime ? formatListTimestamp(rawTime) : "Today",
      unread: activeCase.status !== "resolved",
      target: "trips",
      reservationId: reservation.resourceId,
      tone: activeCase.priority === "urgent" ? "warning" : "info",
    })
  }

  if (accessCode) {
    const codePrefix = accessCode.code.startsWith("vault:")
      ? "Your personal door code"
      : `Code ${accessCode.code}`
    items.push({
      id: `notif-access-${accessCode.resourceId}`,
      title: "Check-in guide & door code ready",
      body: `${codePrefix} is active for ${unit.name} (${formatDateRange(reservation.arrivalDate, reservation.departureDate)}).`,
      time: formatShortDate(reservation.arrivalDate),
      unread: false,
      target: "trips",
      reservationId: reservation.resourceId,
      tone: "success",
    })
  }

  return items
}
