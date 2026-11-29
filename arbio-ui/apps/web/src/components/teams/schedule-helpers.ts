import type {
  ArbioUnit,
  CaseRecord,
  FieldJob,
  PersonRecord,
  Reservation,
  TeamName,
} from "@/data/types"

export const SNAPSHOT_DATE_KEY = "2026-11-28"
export const SNAPSHOT_NOW_MINUTES = 10 * 60 // 10:00 CET

export type CalendarGroupId =
  | "berlin_clean"
  | "vienna_clean"
  | "field_tech"
  | "ops_holds"

export const CALENDAR_GROUPS: readonly {
  id: CalendarGroupId
  label: string
  sublabel: string
  dotClass: string
  pillClass: string
  pillHoverClass: string
}[] = [
  {
    id: "berlin_clean",
    label: "CleanCrew Berlin",
    sublabel: "Olena, Ana",
    dotClass: "bg-emerald-500",
    pillClass:
      "bg-emerald-500/12 text-emerald-950 ring-1 ring-emerald-600/20 dark:bg-emerald-500/20 dark:text-emerald-100 dark:ring-emerald-400/25",
    pillHoverClass: "hover:bg-emerald-500/18 dark:hover:bg-emerald-500/28",
  },
  {
    id: "vienna_clean",
    label: "Sauber & Co Wien",
    sublabel: "Dario, Mirela",
    dotClass: "bg-sky-500",
    pillClass:
      "bg-sky-500/12 text-sky-950 ring-1 ring-sky-600/20 dark:bg-sky-500/20 dark:text-sky-100 dark:ring-sky-400/25",
    pillHoverClass: "hover:bg-sky-500/18 dark:hover:bg-sky-500/28",
  },
  {
    id: "field_tech",
    label: "Technicians & Field",
    sublabel: "Sophie, Kowalczyk, Katharina",
    dotClass: "bg-amber-500",
    pillClass:
      "bg-amber-500/14 text-amber-950 ring-1 ring-amber-600/20 dark:bg-amber-500/20 dark:text-amber-100 dark:ring-amber-400/25",
    pillHoverClass: "hover:bg-amber-500/20 dark:hover:bg-amber-500/28",
  },
  {
    id: "ops_holds",
    label: "Unit Holds & Clashes",
    sublabel: "Pest holds, late exits, double bookings",
    dotClass: "bg-rose-500",
    pillClass:
      "bg-rose-500/12 text-rose-950 ring-1 ring-rose-600/20 dark:bg-rose-500/20 dark:text-rose-100 dark:ring-rose-400/25",
    pillHoverClass: "hover:bg-rose-500/18 dark:hover:bg-rose-500/28",
  },
] as const

export const CALENDAR_GROUP_MAP = new Map(CALENDAR_GROUPS.map((g) => [g.id, g]))

export interface ScheduleEvent {
  id: string
  title: string
  subtitle?: string
  date: string // YYYY-MM-DD
  startMinutes: number // minutes from midnight
  endMinutes: number
  allDay?: boolean
  calendarGroup: CalendarGroupId
  team: TeamName
  assignee: string
  city: string
  unitResourceId?: string
  unitName?: string
  propertyName?: string
  status: "upcoming" | "in_progress" | "blocked" | "done"
  caseId?: string
  jobId?: number
  plannerManaged?: boolean
  notes?: string
}

export interface ScheduleOverride {
  date?: string
  startMinutes?: number
  endMinutes?: number
  assignee?: string
  status?: ScheduleEvent["status"]
}

export type CollisionKind = "person_overlap" | "unit_hold_clash"

export interface ScheduleCollision {
  id: string
  date: string
  kind: CollisionKind
  eventIds: [string, string]
  targetEventId: string
  title: string
  detail: string
  overlapMinutes?: number
  suggestedShiftMinutes?: number
  suggestedAssignee?: string
}

export function toDateKey(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, "0")
  const d = String(date.getDate()).padStart(2, "0")
  return `${y}-${m}-${d}`
}

export function fromDateKey(key: string): Date {
  const [y, m, d] = key.split("-").map(Number)
  return new Date(y || 2026, (m || 11) - 1, d || 28, 12, 0, 0)
}

export function addDaysToKey(key: string, delta: number): string {
  const dt = fromDateKey(key)
  dt.setDate(dt.getDate() + delta)
  return toDateKey(dt)
}

export function startOfWeekKey(key: string): string {
  const dt = fromDateKey(key)
  const day = dt.getDay() // 0 Sun .. 6 Sat
  const diffToMonday = day === 0 ? -6 : 1 - day
  dt.setDate(dt.getDate() + diffToMonday)
  return toDateKey(dt)
}

export function getWeekDateKeys(anchorKey: string): string[] {
  const monday = startOfWeekKey(anchorKey)
  return Array.from({ length: 7 }, (_, idx) => addDaysToKey(monday, idx))
}

export function formatMinutes(totalMinutes: number): string {
  const clamped = Math.max(0, Math.min(24 * 60, Math.round(totalMinutes)))
  const h = Math.floor(clamped / 60)
  const m = clamped % 60
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`
}

export function formatHourLabel(hour: number): string {
  if (hour === 0) return "12 AM"
  if (hour < 12) return `${hour} AM`
  if (hour === 12) return "12 PM"
  return `${hour - 12} PM`
}

export function formatTimeRange(startMinutes: number, endMinutes: number): string {
  return `${formatMinutes(startMinutes)} – ${formatMinutes(endMinutes)}`
}

export function formatDateShort(key: string): string {
  const dt = fromDateKey(key)
  return dt.toLocaleDateString("en-US", { month: "short", day: "numeric" })
}

export function formatDateLong(key: string): string {
  const dt = fromDateKey(key)
  return dt.toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
    year: "numeric",
  })
}

export function buildMonthGridKeys(monthDate: Date): { key: string; inMonth: boolean }[] {
  const year = monthDate.getFullYear()
  const month = monthDate.getMonth()
  const firstOfMonth = new Date(year, month, 1, 12, 0, 0)
  const weekday = firstOfMonth.getDay()
  const offsetToMon = weekday === 0 ? -6 : 1 - weekday
  const gridStart = new Date(year, month, 1 + offsetToMon, 12, 0, 0)

  return Array.from({ length: 42 }, (_, idx) => {
    const cell = new Date(gridStart)
    cell.setDate(gridStart.getDate() + idx)
    return {
      key: toDateKey(cell),
      inMonth: cell.getMonth() === month,
    }
  })
}

function parseTimeToMinutes(timeStr: string | null | undefined, fallback = 11 * 60): number {
  if (!timeStr) return fallback
  const match = timeStr.match(/(\d{1,2}):(\d{2})/)
  if (!match) return fallback
  const h = Number(match[1])
  const m = Number(match[2])
  if (Number.isNaN(h) || Number.isNaN(m)) return fallback
  return h * 60 + m
}

const calendarDateTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Europe/Berlin",
  dateStyle: "short",
  timeStyle: "short",
})

function calendarParts(timestamp: string | null | undefined) {
  if (!timestamp) return null
  const parsed = new Date(timestamp)
  if (!Number.isFinite(parsed.getTime())) return null
  const [date, time] = calendarDateTime.format(parsed).split(" ")
  return { date: date!, minutes: parseTimeToMinutes(time) }
}

function suggestAlternativeAssignee(
  event: ScheduleEvent,
  allSameDayEvents: ScheduleEvent[],
  people: PersonRecord[]
): string | undefined {
  const cityMatch = event.city === "Vienna" ? "Wien" : "Berlin"
  const desiredType =
    event.calendarGroup === "berlin_clean" || event.calendarGroup === "vienna_clean"
      ? "Cleaner"
      : "Technician"

  const candidates = people
    .filter((p) => {
      if (p.name === event.assignee) return false
      if (p.type !== desiredType && !(desiredType === "Technician" && p.name === "Sophie Wendt")) {
        return false
      }
      const pCity = typeof p.attributes?.city === "string" ? p.attributes.city : ""
      return pCity === cityMatch || pCity === ""
    })
    .map((p) => p.name)

  for (const name of candidates) {
    const busy = allSameDayEvents.some(
      (other) =>
        other.id !== event.id &&
        !other.allDay &&
        other.status !== "done" &&
        other.assignee === name &&
        other.startMinutes < event.endMinutes &&
        event.startMinutes < other.endMinutes
    )
    if (!busy) return name
  }

  return candidates[0]
}

export function buildScheduleEvents(input: {
  jobs: FieldJob[]
  cases: CaseRecord[]
  units: ArbioUnit[]
  reservations: Reservation[]
  overrides: Record<string, ScheduleOverride>
  customEvents: ScheduleEvent[]
  showSampleAppointments?: boolean
}): ScheduleEvent[] {
  const { jobs, cases, units, reservations, overrides, customEvents, showSampleAppointments = true } = input
  const unitById = new Map(units.map((u) => [u.resourceId, u]))
  const events: ScheduleEvent[] = []

  for (const job of jobs) {
    const plannedStart = calendarParts(job.plannedStart)
    const plannedEnd = calendarParts(job.plannedEnd)
    if (job.plannerManaged && (!plannedStart || !plannedEnd)) continue
    const date = plannedStart?.date ?? job.scheduledDate
    if (!date) continue
    if (showSampleAppointments && !plannedStart && (date < "2026-11-23" || date > "2026-12-10")) continue

    const unit = unitById.get(job.unitResourceId)
    const city = unit?.city ?? "Berlin"
    const isHousekeeping = job.department === "housekeeping" || job.department === "cleaning"
    const startMinutes = plannedStart?.minutes ?? parseTimeToMinutes(job.scheduledTime)
    const duration = isHousekeeping ? 120 : 90
    const endMinutes = plannedEnd
      ? plannedEnd.minutes + (plannedEnd.date === date ? 0 : 24 * 60)
      : startMinutes + duration

    const linkedCase = cases.find(
      (cs) => cs.status !== "resolved" && cs.unitResourceIds.includes(job.unitResourceId)
    )
    const nextArrival = reservations.find(
      (r) =>
        r.unitResourceId === job.unitResourceId &&
        r.arrivalDate === date &&
        r.lifecycleState !== "cancelled"
    )

    const calendarGroup: CalendarGroupId = isHousekeeping
      ? city === "Vienna"
        ? "vienna_clean"
        : "berlin_clean"
      : "field_tech"

    events.push({
      id: `job-${job.jobId}`,
      title: isHousekeeping ? `Clean · ${unit?.name ?? job.listingExternalId}` : job.name,
      subtitle: nextArrival
        ? `Next arrival ${nextArrival.checkInTime} (${nextArrival.guest.fullName})`
        : job.alreadyChecked?.[0],
      date,
      startMinutes,
      endMinutes,
      calendarGroup,
      team: isHousekeeping ? "Cleaning Partner" : "Maintenance",
      assignee: job.assignees[0] ?? (isHousekeeping ? "Cleaning Partner" : "Maintenance"),
      city,
      unitResourceId: job.unitResourceId,
      unitName: unit?.name ?? job.listingExternalId,
      propertyName: unit?.propertyName,
      status:
        job.status === "finished"
          ? "done"
          : job.status === "blocked"
            ? "blocked"
            : job.status === "in_progress"
              ? "in_progress"
              : "upcoming",
      caseId: linkedCase?.id,
      jobId: job.jobId,
      plannerManaged: job.plannerManaged,
      notes: job.blocker ?? job.notes ?? job.alreadyChecked?.join(" · "),
    })
  }

  // 2. Real field visits & all-day unit holds from active situations
  const unit = (id: string) => unitById.get(id)

  const scheduledAppointments: ScheduleEvent[] = [
    // Sat 28 Nov — staggered so every timed pill is clean and readable
    {
      id: "visit-s04-heating",
      title: "Boiler room check · Balcony 21",
      subtitle: "Front Building central heating outage",
      date: "2026-11-28",
      startMinutes: 9 * 60 + 30,
      endMinutes: 10 * 60 + 30,
      calendarGroup: "field_tech",
      team: "Property Management",
      assignee: "Sophie Wendt",
      city: "Berlin",
      unitResourceId: "unt-6afae923ccc8",
      unitName: unit("unt-6afae923ccc8")?.name ?? "Lindenhof Balcony 21",
      propertyName: "Lindenhof",
      status: "upcoming",
      caseId: "CAS-04",
      notes: "Check basement boiler room notice & call Hausverwaltung emergency line.",
    },
    {
      id: "visit-s02-lock",
      title: "Lock battery swap · Studio 11",
      subtitle: "9% battery — guest arrives 23:30",
      date: "2026-11-28",
      startMinutes: 13 * 60 + 30,
      endMinutes: 14 * 60 + 30,
      calendarGroup: "field_tech",
      team: "Maintenance",
      assignee: "Sophie Wendt",
      city: "Berlin",
      unitResourceId: "unt-04d1cfc2733a",
      unitName: unit("unt-04d1cfc2733a")?.name ?? "Lindenhof Studio 11",
      propertyName: "Lindenhof",
      status: "upcoming",
      caseId: "CAS-02",
      notes: "Swap 4× AA batteries on sml-a8eb8ee4c426 before 18:00.",
    },
    {
      id: "visit-s06-smoke",
      title: "Smoke detector · Hofgarten 7",
      subtitle: "Replace beeping detector before Berger arrival",
      date: "2026-11-28",
      startMinutes: 14 * 60,
      endMinutes: 15 * 60,
      calendarGroup: "field_tech",
      team: "Property Management",
      assignee: "Katharina Gruber",
      city: "Vienna",
      unitResourceId: "unt-7c8c5824772c",
      unitName: unit("unt-7c8c5824772c")?.name ?? "Hofgarten Family 7",
      propertyName: "Hofgarten",
      status: "upcoming",
      caseId: "CAS-06",
      notes: "Bring spare detector & 9V battery right after Dario finishes cleaning.",
    },
    {
      id: "visit-s01-boiler",
      title: "Boiler F.28 repair · Loft 31",
      subtitle: "Haustechnik Kowalczyk weekend slot",
      date: "2026-11-28",
      startMinutes: 16 * 60,
      endMinutes: 17 * 60 + 30,
      calendarGroup: "field_tech",
      team: "Maintenance",
      assignee: "Haustechnik Kowalczyk",
      city: "Berlin",
      unitResourceId: "unt-a80ad179fd0b",
      unitName: unit("unt-a80ad179fd0b")?.name ?? "Lindenhof Loft 31",
      propertyName: "Lindenhof",
      status: "upcoming",
      caseId: "CAS-01",
      notes: "15°C apartment with 2yo child. 180 EUR weekend call-out surcharge.",
    },
    // All-day hold bars (just like Google Calendar all-day banners)
    {
      id: "hold-s05-late-exit",
      title: "Late exit until 12:30 · Kanalblick Loft",
      subtitle: "Overlaps Olena's 11:30 turnover",
      date: "2026-11-28",
      startMinutes: 11 * 60 + 30,
      endMinutes: 12 * 60 + 30,
      allDay: true,
      calendarGroup: "ops_holds",
      team: "Guest Communication",
      assignee: "Lena Richter",
      city: "Berlin",
      unitResourceId: "unt-01c572fed84c",
      unitName: unit("unt-01c572fed84c")?.name ?? "Kanalblick Loft",
      propertyName: "Kanalblick",
      status: "blocked",
      caseId: "CAS-05",
      notes: "Previous guests stay until 12:30. Shift Olena's clean to 12:30 before 15:00 arrival.",
    },
    {
      id: "hold-s11-pest",
      title: "DO NOT ENTER · Pest Hold (Stadtbahn)",
      subtitle: "Bed bug protocol — block cleaning",
      date: "2026-11-29",
      startMinutes: 9 * 60,
      endMinutes: 18 * 60,
      allDay: true,
      calendarGroup: "ops_holds",
      team: "Property Management",
      assignee: "Katharina Gruber",
      city: "Vienna",
      unitResourceId: "unt-cab3955b7c25",
      unitName: unit("unt-cab3955b7c25")?.name ?? "Stadtbahn Studio",
      propertyName: "Stadtbahn",
      status: "blocked",
      caseId: "CAS-11",
      notes: "Suspected bed bugs. Owner Herbert Lechner must be present for specialist entry.",
    },
    // Mon 30 Nov
    {
      id: "visit-s01-parts",
      title: "Boiler electrode · Loft 31",
      subtitle: "Follow-up part install",
      date: "2026-11-30",
      startMinutes: 8 * 60,
      endMinutes: 9 * 60 + 30,
      calendarGroup: "field_tech",
      team: "Maintenance",
      assignee: "Haustechnik Kowalczyk",
      city: "Berlin",
      unitResourceId: "unt-a80ad179fd0b",
      unitName: unit("unt-a80ad179fd0b")?.name ?? "Lindenhof Loft 31",
      propertyName: "Lindenhof",
      status: "upcoming",
      caseId: "CAS-01",
      notes: "Ignition electrode arrives Monday morning.",
    },
    {
      id: "visit-s03-mould",
      title: "Mould inspection · Garden Flat 02",
      subtitle: "Photo report for Frau Weiß",
      date: "2026-11-30",
      startMinutes: 10 * 60,
      endMinutes: 11 * 60,
      calendarGroup: "field_tech",
      team: "Property Management",
      assignee: "Jonas Albrecht",
      city: "Berlin",
      unitResourceId: "unt-f781c5368a2e",
      unitName: unit("unt-f781c5368a2e")?.name ?? "Lindenhof Garden Flat 02",
      propertyName: "Lindenhof",
      status: "upcoming",
      caseId: "CAS-03",
      notes: "Inspect bathroom ceiling & kids wardrobe post-relocation.",
    },
    // Wed 2 Dec
    {
      id: "visit-s11-pest",
      title: "Pest treatment · Stadtbahn Studio",
      subtitle: "Schädlingsfrei Wien (Visit 1 of 2)",
      date: "2026-12-02",
      startMinutes: 9 * 60 + 30,
      endMinutes: 12 * 60,
      calendarGroup: "field_tech",
      team: "Maintenance",
      assignee: "Schädlingsfrei Wien",
      city: "Vienna",
      unitResourceId: "unt-cab3955b7c25",
      unitName: unit("unt-cab3955b7c25")?.name ?? "Stadtbahn Studio",
      propertyName: "Stadtbahn",
      status: "upcoming",
      caseId: "CAS-11",
      notes: "Joint entry with owner Herbert Lechner. Follow-up in 14 days.",
    },
    // Fri 4 Dec
    {
      id: "hold-s08-double",
      title: "Double Booking · Kanalblick 1.2",
      subtitle: "Robert Kline & Mei Tanaka overlap",
      date: "2026-12-04",
      startMinutes: 14 * 60,
      endMinutes: 16 * 60,
      allDay: true,
      calendarGroup: "ops_holds",
      team: "Central Ops",
      assignee: "Felix Brandt",
      city: "Berlin",
      unitResourceId: "unt-467bd4d4d64f",
      unitName: unit("unt-467bd4d4d64f")?.name ?? "Kanalblick Work and Stay",
      propertyName: "Kanalblick",
      status: "blocked",
      caseId: "CAS-08",
      notes: "Paid Expedia booking overlaps Mei Tanaka. Hold upgrade >48h before arrival.",
    },
  ]

  for (const appt of showSampleAppointments ? scheduledAppointments : []) {
    const linkedCase = appt.caseId ? cases.find((c) => c.id === appt.caseId) : undefined
    events.push({
      ...appt,
      status: linkedCase?.status === "resolved" ? "done" : appt.status,
    })
  }

  // Merge user-created custom events and apply overrides
  return [...events, ...customEvents]
    .map((ev) => {
      const ov = overrides[ev.id]
      if (!ov || ev.plannerManaged) return ev
      const duration = ev.endMinutes - ev.startMinutes
      const nextStart = ov.startMinutes ?? ev.startMinutes
      return {
        ...ev,
        date: ov.date ?? ev.date,
        startMinutes: nextStart,
        endMinutes: ov.endMinutes ?? nextStart + duration,
        assignee: ov.assignee ?? ev.assignee,
        status: ov.status ?? ev.status,
      }
    })
    .sort((a, b) => {
      if (a.date !== b.date) return a.date.localeCompare(b.date)
      if (Boolean(a.allDay) !== Boolean(b.allDay)) return a.allDay ? -1 : 1
      if (a.startMinutes !== b.startMinutes) return a.startMinutes - b.startMinutes
      return a.title.localeCompare(b.title)
    })
}

export function detectScheduleCollisions(
  events: ScheduleEvent[],
  people: PersonRecord[]
): {
  collisions: ScheduleCollision[]
  collisionsByEventId: Map<string, ScheduleCollision[]>
  collisionCountByDate: Map<string, number>
  eventCountByDate: Map<string, number>
} {
  const byDate = new Map<string, ScheduleEvent[]>()
  const eventCountByDate = new Map<string, number>()

  for (const ev of events) {
    eventCountByDate.set(ev.date, (eventCountByDate.get(ev.date) ?? 0) + 1)
    const list = byDate.get(ev.date) ?? []
    list.push(ev)
    byDate.set(ev.date, list)
  }

  const collisions: ScheduleCollision[] = []
  const collisionsByEventId = new Map<string, ScheduleCollision[]>()
  const collisionCountByDate = new Map<string, number>()

  const pushCollision = (col: ScheduleCollision) => {
    collisions.push(col)
    collisionCountByDate.set(col.date, (collisionCountByDate.get(col.date) ?? 0) + 1)
    for (const id of col.eventIds) {
      const existing = collisionsByEventId.get(id) ?? []
      existing.push(col)
      collisionsByEventId.set(id, existing)
    }
  }

  for (const [date, dayEvents] of byDate.entries()) {
    const active = dayEvents.filter((e) => e.status !== "done")

    for (let i = 0; i < active.length; i++) {
      const a = active[i]
      for (let j = i + 1; j < active.length; j++) {
        const b = active[j]

        // 1. Same person double-booked across timed events
        if (
          !a.allDay &&
          !b.allDay &&
          a.assignee &&
          a.assignee === b.assignee &&
          a.startMinutes < b.endMinutes &&
          b.startMinutes < a.endMinutes
        ) {
          const overlapMinutes =
            Math.min(a.endMinutes, b.endMinutes) - Math.max(a.startMinutes, b.startMinutes)
          const shiftNeeded = Math.max(30, Math.ceil((a.endMinutes - b.startMinutes) / 30) * 30)
          const alt = suggestAlternativeAssignee(b, active, people)
          pushCollision({
            id: `col-person-${a.id}-${b.id}`,
            date,
            kind: "person_overlap",
            eventIds: [a.id, b.id],
            targetEventId: b.id,
            title: `${a.assignee} double-booked`,
            detail: `${a.title} (${formatTimeRange(a.startMinutes, a.endMinutes)}) overlaps ${b.title} (${formatTimeRange(b.startMinutes, b.endMinutes)}).`,
            overlapMinutes,
            suggestedShiftMinutes: shiftNeeded,
            suggestedAssignee: alt,
          })
          continue
        }

        // 2. Unit hold conflicts with a cleaning/repair in the same apartment on the same day
        if (
          a.unitResourceId &&
          a.unitResourceId === b.unitResourceId &&
          (a.calendarGroup === "ops_holds" || b.calendarGroup === "ops_holds") &&
          a.calendarGroup !== b.calendarGroup
        ) {
          const hold = a.calendarGroup === "ops_holds" ? a : b
          const job = a.calendarGroup === "ops_holds" ? b : a
          const overlapsTime =
            hold.id === "hold-s11-pest" ||
            (job.startMinutes < hold.endMinutes && hold.startMinutes < job.endMinutes)
          if (overlapsTime) {
            const shiftNeeded =
              hold.id === "hold-s11-pest"
                ? undefined
                : Math.max(30, Math.ceil((hold.endMinutes - job.startMinutes) / 30) * 30)
            pushCollision({
              id: `col-hold-${hold.id}-${job.id}`,
              date,
              kind: "unit_hold_clash",
              eventIds: [hold.id, job.id],
              targetEventId: job.id,
              title: `${hold.unitName ?? "Unit"} hold clash`,
              detail: `${hold.title} conflicts with ${job.assignee}'s ${job.title} (${formatTimeRange(job.startMinutes, job.endMinutes)}).`,
              suggestedShiftMinutes: shiftNeeded,
            })
          }
        }
      }
    }
  }

  return {
    collisions,
    collisionsByEventId,
    collisionCountByDate,
    eventCountByDate,
  }
}

/**
 * Standard Google Calendar column-splitting algorithm for timed events inside a single day column.
 */
export function layoutDayColumnEvents(
  timedEvents: ScheduleEvent[]
): { event: ScheduleEvent; col: number; colCount: number }[] {
  const sorted = [...timedEvents].sort(
    (a, b) => a.startMinutes - b.startMinutes || b.endMinutes - a.endMinutes
  )
  const placed: { event: ScheduleEvent; col: number; groupId: number }[] = []
  const colEnds: number[] = []
  let groupId = 0
  let groupEnd = -1

  for (const ev of sorted) {
    if (ev.startMinutes >= groupEnd) {
      groupId += 1
      colEnds.length = 0
      groupEnd = ev.endMinutes
    } else {
      groupEnd = Math.max(groupEnd, ev.endMinutes)
    }

    let col = colEnds.findIndex((end) => end <= ev.startMinutes)
    if (col === -1) {
      col = colEnds.length
      colEnds.push(ev.endMinutes)
    } else {
      colEnds[col] = ev.endMinutes
    }

    placed.push({ event: ev, col, groupId })
  }

  const maxCols = new Map<number, number>()
  for (const item of placed) {
    maxCols.set(item.groupId, Math.max(maxCols.get(item.groupId) ?? 0, item.col + 1))
  }

  return placed.map((item) => ({
    event: item.event,
    col: item.col,
    colCount: maxCols.get(item.groupId) ?? 1,
  }))
}
