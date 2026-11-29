import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Calendar, CalendarDayButton } from "@workspace/ui/components/calendar"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import {
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  ClockIcon,
  FilterIcon,
  PenIcon,
  PlusIcon,
  TriangleAlertIcon,
  UserIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@workspace/ui/components/sheet"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter } from "@/components/segmented-filter"
import {
  addDaysToKey,
  buildMonthGridKeys,
  buildScheduleEvents,
  CALENDAR_GROUP_MAP,
  CALENDAR_GROUPS,
  detectScheduleCollisions,
  formatDateLong,
  formatDateShort,
  formatHourLabel,
  formatMinutes,
  formatTimeRange,
  fromDateKey,
  getWeekDateKeys,
  layoutDayColumnEvents,
  SNAPSHOT_DATE_KEY,
  SNAPSHOT_NOW_MINUTES,
  toDateKey,
  type CalendarGroupId,
  type ScheduleEvent,
  type ScheduleOverride,
} from "@/components/teams/schedule-helpers"
import { formatUnitAddress } from "@/components/teams/team-helpers"
import { useArbioStore } from "@/data/store"
import type { DevActorClaims } from "@/data/types"

type CalendarView = "day" | "week" | "month" | "schedule"

const VIEW_OPTIONS = [
  { value: "day", label: "Day" },
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
  { value: "schedule", label: "List" },
] as const

const START_HOUR = 7
const END_HOUR = 23
const MIN_MINUTES = START_HOUR * 60
const MAX_MINUTES = END_HOUR * 60
const HOUR_HEIGHT = 84
const SNAP_MINUTES = 15
const HOURS = Array.from({ length: END_HOUR - START_HOUR }, (_, i) => START_HOUR + i)

const CALENDAR_STORAGE_KEY = "arbio-calendar-v1"

interface PersistedCalendarState {
  overrides?: Record<string, ScheduleOverride>
  customEvents?: ScheduleEvent[]
}

function loadPersistedCalendarState(): PersistedCalendarState {
  if (typeof window === "undefined") return {}
  try {
    const raw = window.localStorage.getItem(CALENDAR_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as PersistedCalendarState
    return parsed && typeof parsed === "object" ? parsed : {}
  } catch {
    return {}
  }
}

type TimegridDrag =
  | {
      mode: "create"
      dateKey: string
      anchorMinutes: number
      currentMinutes: number
      startX: number
      startY: number
      moved: boolean
    }
  | {
      mode: "move"
      event: ScheduleEvent
      grabOffsetMinutes: number
      targetDateKey: string
      targetStartMinutes: number
      startX: number
      startY: number
      moved: boolean
    }
  | {
      mode: "resize"
      event: ScheduleEvent
      targetEndMinutes: number
      startY: number
      moved: boolean
    }

function snapToStep(minutes: number): number {
  const snapped = Math.round(minutes / SNAP_MINUTES) * SNAP_MINUTES
  return Math.max(MIN_MINUTES, Math.min(MAX_MINUTES, snapped))
}

function parseTimeInput(value: string, fallbackMinutes: number): number {
  const [h, m] = value.split(":").map(Number)
  if (Number.isNaN(h) || Number.isNaN(m)) return fallbackMinutes
  return Math.max(MIN_MINUTES, Math.min(MAX_MINUTES, h * 60 + m))
}

function defaultGroupsForRole(role: "technician" | "cleaner"): Set<CalendarGroupId> {
  if (role === "technician") {
    return new Set<CalendarGroupId>(["field_tech", "ops_holds"])
  }
  return new Set<CalendarGroupId>(["berlin_clean", "vienna_clean", "ops_holds"])
}

export interface VendorCalendarViewProps {
  role: "technician" | "cleaner"
  cityFilter?: "all" | "Berlin" | "Vienna"
  vendorActor?: DevActorClaims
  onOpenTicket?: (target: { kind: "case"; caseId: string } | { kind: "job"; jobId: number }) => void
}

/**
 * Tested Google-Calendar-style schedule view adapted from TeamCalendarPage:
 * - Shares `buildScheduleEvents`, `detectScheduleCollisions`, and `arbio-calendar-v1` persistence
 * - Pre-scoped to Technician (`field_tech` + `ops_holds`) or Cleaner (`berlin_clean`, `vienna_clean`, `ops_holds`)
 * - Full Day / Week / Month / List views, drag-to-move/resize/create, and 1-tap jump into Ticket & Proof
 */
export function VendorCalendarView({
  role,
  cityFilter = "all",
  vendorActor,
  onOpenTicket,
}: VendorCalendarViewProps) {
  const { jobs, cases, units, reservations, people, backendConnected, bootstrapFailed, completeJob, recordCaseDecision } =
    useArbioStore()

  const [view, setView] = React.useState<CalendarView>(() =>
    typeof window !== "undefined" && window.innerWidth < 768 ? "day" : "week"
  )
  const [selectedDateKey, setSelectedDateKey] = React.useState<string>(SNAPSHOT_DATE_KEY)
  const [displayMonth, setDisplayMonth] = React.useState<Date>(() =>
    fromDateKey(SNAPSHOT_DATE_KEY)
  )
  const [enabledGroups, setEnabledGroups] = React.useState<Set<CalendarGroupId>>(() =>
    defaultGroupsForRole(role)
  )
  const [selectedMember, setSelectedMember] = React.useState<string>("all")
  const [overrides, setOverrides] = React.useState<Record<string, ScheduleOverride>>(
    () => loadPersistedCalendarState().overrides ?? {}
  )
  const [customEvents, setCustomEvents] = React.useState<ScheduleEvent[]>(
    () => loadPersistedCalendarState().customEvents ?? []
  )
  const [activeEventId, setActiveEventId] = React.useState<string | null>(null)
  const [completingEventId, setCompletingEventId] = React.useState<string | null>(null)
  const [sheetError, setSheetError] = React.useState<string | null>(null)
  const [mobileRailOpen, setMobileRailOpen] = React.useState(false)

  React.useEffect(() => {
    if (typeof window === "undefined") return
    try {
      window.localStorage.setItem(
        CALENDAR_STORAGE_KEY,
        JSON.stringify({ overrides, customEvents })
      )
    } catch {
      // Ignore storage quota errors
    }
  }, [overrides, customEvents])

  // Quick-create event dialog
  const [createOpen, setCreateOpen] = React.useState(false)
  const [newTitle, setNewTitle] = React.useState("")
  const [newDate, setNewDate] = React.useState(SNAPSHOT_DATE_KEY)
  const [newStartTime, setNewStartTime] = React.useState("14:00")
  const [newEndTime, setNewEndTime] = React.useState("15:00")
  const [newGroup, setNewGroup] = React.useState<CalendarGroupId>(() =>
    role === "technician"
      ? "field_tech"
      : cityFilter === "Vienna"
        ? "vienna_clean"
        : "berlin_clean"
  )
  const [newAssignee, setNewAssignee] = React.useState(
    role === "technician" ? "Sophie Wendt" : "Dario Lukić"
  )
  const [newUnitId, setNewUnitId] = React.useState(units[0]?.resourceId ?? "")

  // Interactive drag state (create / move / resize on timegrid)
  const [drag, setDrag] = React.useState<TimegridDrag | null>(null)
  const dragRef = React.useRef<TimegridDrag | null>(null)
  const monthDragEventIdRef = React.useRef<string | null>(null)
  const [monthDropDateKey, setMonthDropDateKey] = React.useState<string | null>(null)

  const timegridScrollRef = React.useRef<HTMLDivElement | null>(null)
  const dayColumnsRef = React.useRef<HTMLDivElement | null>(null)

  React.useEffect(() => {
    if ((view === "week" || view === "day") && timegridScrollRef.current) {
      timegridScrollRef.current.scrollTop = (8.5 - START_HOUR) * HOUR_HEIGHT
    }
  }, [view])

  const selectedDate = React.useMemo(() => fromDateKey(selectedDateKey), [selectedDateKey])

  const allEvents = React.useMemo(
    () =>
      buildScheduleEvents({
        jobs,
        cases,
        units,
        reservations,
        overrides,
        customEvents,
        showSampleAppointments: bootstrapFailed && !backendConnected,
      }),
    [jobs, cases, units, reservations, overrides, customEvents, backendConnected, bootstrapFailed]
  )

  const visibleEvents = React.useMemo(() => {
    return allEvents.filter((ev) => {
      if (!enabledGroups.has(ev.calendarGroup)) return false
      if (cityFilter !== "all" && ev.city !== cityFilter) return false
      if (selectedMember !== "all" && ev.assignee !== selectedMember) return false
      return true
    })
  }, [allEvents, enabledGroups, cityFilter, selectedMember])

  const { collisions, collisionsByEventId, collisionCountByDate, eventCountByDate } =
    React.useMemo(
      () => detectScheduleCollisions(visibleEvents, people),
      [visibleEvents, people]
    )

  const staffRoster = React.useMemo(
    () =>
      people
        .filter((p) => p.type === "Cleaner" || p.type === "Technician" || p.type === "Employee")
        .map((p) => ({
          name: p.name,
          role: p.description ?? p.type,
        })),
    [people]
  )

  const memberFilterList = React.useMemo(() => {
    const set = new Set<string>()
    for (const ev of allEvents) {
      if (enabledGroups.has(ev.calendarGroup) && ev.assignee) set.add(ev.assignee)
    }
    return [...set].sort((a, b) => a.localeCompare(b))
  }, [allEvents, enabledGroups])

  const weekKeys = React.useMemo(() => getWeekDateKeys(selectedDateKey), [selectedDateKey])
  const activeTimegridKeys = React.useMemo(
    () => (view === "week" ? weekKeys : [selectedDateKey]),
    [view, weekKeys, selectedDateKey]
  )
  const monthCells = React.useMemo(() => buildMonthGridKeys(displayMonth), [displayMonth])

  const eventsByDate = React.useMemo(() => {
    const map = new Map<string, ScheduleEvent[]>()
    for (const ev of visibleEvents) {
      const arr = map.get(ev.date) ?? []
      arr.push(ev)
      map.set(ev.date, arr)
    }
    return map
  }, [visibleEvents])

  const upcomingGrouped = React.useMemo(() => {
    const dates = [...eventsByDate.keys()]
      .filter((k) => k >= selectedDateKey)
      .sort()
    return dates.map((dateKey) => ({
      dateKey,
      events: eventsByDate.get(dateKey) ?? [],
    }))
  }, [eventsByDate, selectedDateKey])

  const upNextStops = React.useMemo(() => {
    return visibleEvents
      .filter(
        (ev) =>
          !ev.allDay &&
          ev.status !== "done" &&
          (ev.date > SNAPSHOT_DATE_KEY ||
            (ev.date === SNAPSHOT_DATE_KEY && ev.endMinutes > SNAPSHOT_NOW_MINUTES))
      )
      .slice(0, 4)
  }, [visibleEvents])

  const nextCollisionDate = React.useMemo(() => {
    const dates = [...collisionCountByDate.keys()].sort()
    if (dates.length === 0) return null
    return dates.find((d) => d > selectedDateKey) ?? dates[0]
  }, [collisionCountByDate, selectedDateKey])

  const activeEvent = React.useMemo(
    () => allEvents.find((e) => e.id === activeEventId) ?? null,
    [allEvents, activeEventId]
  )
  const activeEventUnit = React.useMemo(
    () =>
      activeEvent?.unitResourceId
        ? units.find((u) => u.resourceId === activeEvent.unitResourceId)
        : undefined,
    [activeEvent, units]
  )
  const activeEventCollisions = React.useMemo(
    () => (activeEvent ? collisionsByEventId.get(activeEvent.id) ?? [] : []),
    [activeEvent, collisionsByEventId]
  )

  const selectDate = React.useCallback((key: string) => {
    setSelectedDateKey(key)
    setDisplayMonth(fromDateKey(key))
  }, [])

  const openCreateRange = React.useCallback(
    (dateKey: string, startMin: number, endMin: number) => {
      const safeStart = Math.max(MIN_MINUTES, Math.min(MAX_MINUTES - 30, startMin))
      const safeEnd = Math.max(safeStart + 30, Math.min(MAX_MINUTES, endMin))
      setNewDate(dateKey)
      setNewStartTime(formatMinutes(safeStart))
      setNewEndTime(formatMinutes(safeEnd))
      setNewTitle("")
      if (selectedMember !== "all") {
        setNewAssignee(selectedMember)
      }
      setCreateOpen(true)
    },
    [selectedMember]
  )

  const commitEventTiming = React.useCallback(
    (ev: ScheduleEvent, nextDate: string, nextStart: number, nextEnd: number) => {
      setOverrides((prev) => ({
        ...prev,
        [ev.id]: {
          ...prev[ev.id],
          date: nextDate,
          startMinutes: nextStart,
          endMinutes: nextEnd,
        },
      }))
      if (ev.caseId) {
        recordCaseDecision(
          ev.caseId,
          `Scheduled "${ev.title}" for ${formatDateShort(nextDate)} ${formatTimeRange(nextStart, nextEnd)}`,
          role === "technician" ? "Technician Calendar" : "Cleaner Calendar"
        )
      }
      toast.add({
        title: `${formatDateShort(nextDate)} · ${formatTimeRange(nextStart, nextEnd)}`,
        description: ev.title,
        type: "success",
      })
    },
    [recordCaseDecision, role]
  )

  // Global pointer tracking for smooth drag-to-create, drag-to-move, drag-to-resize
  const isDragging = drag !== null
  React.useEffect(() => {
    if (!isDragging) return

    const minutesFromClientY = (clientY: number) => {
      const el = dayColumnsRef.current
      if (!el) return MIN_MINUTES
      const rect = el.getBoundingClientRect()
      const relY = Math.max(0, Math.min(rect.height, clientY - rect.top))
      return snapToStep(MIN_MINUTES + (relY / HOUR_HEIGHT) * 60)
    }

    const dateKeyFromClientX = (clientX: number, fallback: string) => {
      const el = dayColumnsRef.current
      if (!el || activeTimegridKeys.length === 0) return fallback
      const children = Array.from(el.children)
      if (children.length === activeTimegridKeys.length) {
        for (let i = 0; i < children.length; i++) {
          const childRect = children[i]!.getBoundingClientRect()
          if (clientX >= childRect.left && clientX <= childRect.right) {
            return activeTimegridKeys[i] ?? fallback
          }
        }
        const firstRect = children[0]!.getBoundingClientRect()
        if (clientX < firstRect.left) return activeTimegridKeys[0] ?? fallback
        return activeTimegridKeys[activeTimegridKeys.length - 1] ?? fallback
      }
      const rect = el.getBoundingClientRect()
      const relX = Math.max(0, Math.min(rect.width - 1, clientX - rect.left))
      const idx = Math.min(
        activeTimegridKeys.length - 1,
        Math.floor((relX / rect.width) * activeTimegridKeys.length)
      )
      return activeTimegridKeys[idx] ?? fallback
    }

    const onPointerMove = (e: PointerEvent) => {
      const cur = dragRef.current
      if (!cur) return

      if (cur.mode === "create") {
        const moved =
          cur.moved ||
          Math.abs(e.clientY - cur.startY) > 4 ||
          Math.abs(e.clientX - cur.startX) > 4
        const currentMinutes = minutesFromClientY(e.clientY)
        const next: TimegridDrag = { ...cur, currentMinutes, moved }
        dragRef.current = next
        setDrag(next)
      } else if (cur.mode === "move") {
        const moved =
          cur.moved ||
          Math.abs(e.clientY - cur.startY) > 5 ||
          Math.abs(e.clientX - cur.startX) > 5
        if (!moved) return
        const duration = cur.event.endMinutes - cur.event.startMinutes
        const pointerMin = minutesFromClientY(e.clientY)
        const rawStart = pointerMin - cur.grabOffsetMinutes
        const targetStartMinutes = Math.max(
          MIN_MINUTES,
          Math.min(MAX_MINUTES - duration, snapToStep(rawStart))
        )
        const targetDateKey = dateKeyFromClientX(e.clientX, cur.targetDateKey)
        const next: TimegridDrag = {
          ...cur,
          targetDateKey,
          targetStartMinutes,
          moved: true,
        }
        dragRef.current = next
        setDrag(next)
      } else if (cur.mode === "resize") {
        const moved = cur.moved || Math.abs(e.clientY - cur.startY) > 3
        const pointerMin = minutesFromClientY(e.clientY)
        const targetEndMinutes = Math.max(
          cur.event.startMinutes + 30,
          Math.min(MAX_MINUTES, pointerMin)
        )
        const next: TimegridDrag = { ...cur, targetEndMinutes, moved }
        dragRef.current = next
        setDrag(next)
      }
    }

    const onPointerUp = () => {
      const cur = dragRef.current
      dragRef.current = null
      setDrag(null)
      if (!cur) return

      if (cur.mode === "create") {
        if (!cur.moved) {
          openCreateRange(cur.dateKey, cur.anchorMinutes, cur.anchorMinutes + 60)
        } else {
          const startMin = Math.min(cur.anchorMinutes, cur.currentMinutes)
          const endMin = Math.max(startMin + 30, Math.max(cur.anchorMinutes, cur.currentMinutes))
          openCreateRange(cur.dateKey, startMin, endMin)
        }
      } else if (cur.mode === "move") {
        if (!cur.moved) {
          setActiveEventId(cur.event.id)
        } else {
          const duration = cur.event.endMinutes - cur.event.startMinutes
          const changed =
            cur.targetDateKey !== cur.event.date ||
            cur.targetStartMinutes !== cur.event.startMinutes
          if (changed) {
            commitEventTiming(
              cur.event,
              cur.targetDateKey,
              cur.targetStartMinutes,
              cur.targetStartMinutes + duration
            )
          }
        }
      } else if (cur.mode === "resize") {
        if (cur.moved && cur.targetEndMinutes !== cur.event.endMinutes) {
          commitEventTiming(
            cur.event,
            cur.event.date,
            cur.event.startMinutes,
            cur.targetEndMinutes
          )
        }
      }
    }

    window.addEventListener("pointermove", onPointerMove)
    window.addEventListener("pointerup", onPointerUp)
    window.addEventListener("pointercancel", onPointerUp)
    return () => {
      window.removeEventListener("pointermove", onPointerMove)
      window.removeEventListener("pointerup", onPointerUp)
      window.removeEventListener("pointercancel", onPointerUp)
    }
  }, [isDragging, activeTimegridKeys, openCreateRange, commitEventTiming])

  const startCreateDrag = React.useCallback(
    (dateKey: string, e: React.PointerEvent<HTMLDivElement>) => {
      if (e.button !== 0 || e.pointerType === "touch") return
      const el = dayColumnsRef.current
      if (!el) return
      const rect = el.getBoundingClientRect()
      const relY = Math.max(0, Math.min(rect.height, e.clientY - rect.top))
      const anchorMinutes = snapToStep(MIN_MINUTES + (relY / HOUR_HEIGHT) * 60)
      const next: TimegridDrag = {
        mode: "create",
        dateKey,
        anchorMinutes,
        currentMinutes: anchorMinutes + 60,
        startX: e.clientX,
        startY: e.clientY,
        moved: false,
      }
      dragRef.current = next
      setDrag(next)
    },
    []
  )

  const startMoveDrag = React.useCallback(
    (ev: ScheduleEvent, e: React.PointerEvent<HTMLButtonElement>) => {
      if (e.button !== 0) return
      e.stopPropagation()
      // On touch devices, tapping an event opens its sheet cleanly without hijacking vertical scroll
      if (e.pointerType === "touch" || ev.plannerManaged) {
        setActiveEventId(ev.id)
        return
      }
      const el = dayColumnsRef.current
      if (!el) return
      const rect = el.getBoundingClientRect()
      const relY = Math.max(0, Math.min(rect.height, e.clientY - rect.top))
      const pointerMin = MIN_MINUTES + (relY / HOUR_HEIGHT) * 60
      const grabOffsetMinutes = Math.max(0, pointerMin - ev.startMinutes)
      const next: TimegridDrag = {
        mode: "move",
        event: ev,
        grabOffsetMinutes,
        targetDateKey: ev.date,
        targetStartMinutes: ev.startMinutes,
        startX: e.clientX,
        startY: e.clientY,
        moved: false,
      }
      dragRef.current = next
      setDrag(next)
    },
    []
  )

  const startResizeDrag = React.useCallback(
    (ev: ScheduleEvent, e: React.PointerEvent<HTMLDivElement>) => {
      if (e.button !== 0 || e.pointerType === "touch" || ev.plannerManaged) return
      e.stopPropagation()
      const next: TimegridDrag = {
        mode: "resize",
        event: ev,
        targetEndMinutes: ev.endMinutes,
        startY: e.clientY,
        moved: false,
      }
      dragRef.current = next
      setDrag(next)
    },
    []
  )

  const toggleGroup = (id: CalendarGroupId) => {
    setEnabledGroups((prev) => {
      const next = new Set(prev)
      if (next.has(id)) {
        if (next.size > 1) next.delete(id)
      } else {
        next.add(id)
      }
      return next
    })
  }

  const stepRange = (dir: -1 | 1) => {
    if (view === "day") {
      selectDate(addDaysToKey(selectedDateKey, dir))
    } else if (view === "week" || view === "schedule") {
      selectDate(addDaysToKey(selectedDateKey, dir * 7))
    } else {
      const next = new Date(displayMonth)
      next.setMonth(next.getMonth() + dir)
      setDisplayMonth(next)
      setSelectedDateKey(toDateKey(new Date(next.getFullYear(), next.getMonth(), 1, 12, 0, 0)))
    }
  }

  const handleCreateEvent = (e: React.FormEvent) => {
    e.preventDefault()
    if (!newTitle.trim()) return
    const startMinutes = parseTimeInput(newStartTime, 14 * 60)
    const endMinutes = Math.max(
      startMinutes + 30,
      parseTimeInput(newEndTime, startMinutes + 60)
    )
    const unit = units.find((u) => u.resourceId === newUnitId)
    const created: ScheduleEvent = {
      id: `custom-${customEvents.length + 1}-${newDate}-${startMinutes}`,
      title: newTitle.trim(),
      date: newDate,
      startMinutes,
      endMinutes,
      calendarGroup: newGroup,
      team:
        newGroup === "field_tech"
          ? "Maintenance"
          : newGroup === "ops_holds"
            ? "Property Management"
            : "Cleaning Partner",
      assignee: newAssignee,
      city: unit?.city ?? "Berlin",
      unitResourceId: unit?.resourceId,
      unitName: unit?.name,
      propertyName: unit?.propertyName,
      status: "upcoming",
    }
    setCustomEvents((prev) => [...prev, created])
    setCreateOpen(false)
    selectDate(newDate)
    toast.add({
      title: "Event scheduled",
      description: `${created.title} · ${formatDateShort(newDate)} ${formatTimeRange(startMinutes, endMinutes)}`,
      type: "success",
    })
  }

  const handleShiftEvent = (eventId: string, deltaMinutes: number) => {
    const target = allEvents.find((e) => e.id === eventId)
    if (!target || target.plannerManaged) return
    const duration = target.endMinutes - target.startMinutes
    const nextStart = Math.max(
      MIN_MINUTES,
      Math.min(MAX_MINUTES - duration, target.startMinutes + deltaMinutes)
    )
    commitEventTiming(target, target.date, nextStart, nextStart + duration)
  }

  const handleReassignEvent = (eventId: string, assignee: string) => {
    const target = allEvents.find((e) => e.id === eventId)
    if (!target || target.plannerManaged || !assignee) return
    setOverrides((prev) => ({
      ...prev,
      [eventId]: {
        ...prev[eventId],
        assignee,
      },
    }))
    if (target.caseId) {
      recordCaseDecision(
        target.caseId,
        `Reassigned "${target.title}" to ${assignee}`,
        role === "technician" ? "Technician Calendar" : "Cleaner Calendar"
      )
    }
    toast.add({
      title: `Reassigned to ${assignee}`,
      description: target.title,
      type: "success",
    })
  }

  const handleToggleDone = async (ev: ScheduleEvent) => {
    if (completingEventId === ev.id) return
    setSheetError(null)
    const nextDone = ev.status !== "done"
    if (ev.jobId && nextDone) {
      const targetJob = jobs.find((j) => j.jobId === ev.jobId)
      if (targetJob?.ticketId != null) {
        const quoteBlocked =
          targetJob.rawStatus === "on_hold" ||
          targetJob.rawStatus === "cancelled" ||
          Boolean(targetJob.quoteRequired && targetJob.costEstimateEur == null) ||
          Boolean(targetJob.entryRequired)
        if (quoteBlocked) {
          setActiveEventId(null)
          onOpenTicket?.({ kind: "job", jobId: ev.jobId })
          return
        }
        const hasPhoto = (targetJob.proofLogs ?? []).some((log) =>
          (log.attachments ?? []).some((att) => att.kind === "image" && Boolean(att.url))
        )
        if (
          (targetJob.proofType === "photo" && !hasPhoto) ||
          targetJob.proofType === "staff_note"
        ) {
          setActiveEventId(null)
          onOpenTicket?.({ kind: "job", jobId: ev.jobId })
          return
        }
        setCompletingEventId(ev.id)
        let failureMsg: string | null = null
        let missingProof = false
        const renderedOfferGeneration = targetJob.plannerManaged
          ? (targetJob.offerGeneration ?? null)
          : undefined
        try {
          const ok = await completeJob(
            ev.jobId,
            targetJob.plannerManaged
              ? undefined
              : `Completed from ${role === "technician" ? "Technician" : "Cleaner"} Calendar`,
            {
              actorOverride: vendorActor,
              ...(renderedOfferGeneration !== undefined
                ? { offerGeneration: renderedOfferGeneration }
                : {}),
              startedAt: targetJob.startedAt ?? null,
              onResult: (res) => {
                if (!res.ok) {
                  failureMsg = res.message ?? "Could not mark this ticket done."
                  missingProof = Boolean(res.missingProof)
                }
              },
            }
          )
          if (!ok) {
            if (missingProof && onOpenTicket) {
              setActiveEventId(null)
              onOpenTicket({ kind: "job", jobId: ev.jobId })
            } else {
              setSheetError(failureMsg ?? "Could not mark this ticket done.")
            }
            return
          }
        } finally {
          setCompletingEventId((prev) => (prev === ev.id ? null : prev))
        }
      } else {
        setCompletingEventId(ev.id)
        try {
          const ok = await completeJob(
            ev.jobId,
            `Completed from ${role === "technician" ? "Technician" : "Cleaner"} Calendar`,
            { actorOverride: vendorActor }
          )
          if (!ok) return
        } finally {
          setCompletingEventId((prev) => (prev === ev.id ? null : prev))
        }
      }
    }
    setOverrides((prev) => ({
      ...prev,
      [ev.id]: {
        ...prev[ev.id],
        status: nextDone ? "done" : "upcoming",
      },
    }))
    if (nextDone) {
      setActiveEventId(null)
    }
  }

  const toolbarTitle =
    view === "day"
      ? formatDateShort(selectedDateKey)
      : view === "week"
        ? `${formatDateShort(weekKeys[0])} – ${formatDateShort(weekKeys[6])}`
        : displayMonth.toLocaleDateString("en-US", { month: "long", year: "numeric" })

  const toolbarTitleLong =
    view === "day"
      ? formatDateLong(selectedDateKey)
      : view === "week"
        ? `${formatDateShort(weekKeys[0])} – ${formatDateShort(weekKeys[6])}, 2026`
        : displayMonth.toLocaleDateString("en-US", { month: "long", year: "numeric" })

  const renderCalendarSidebar = () => (
    <div className="flex flex-col gap-5">
      <div>
        <Calendar
          mode="single"
          selected={selectedDate}
          month={displayMonth}
          onMonthChange={setDisplayMonth}
          onSelect={(d) => {
            if (d) {
              selectDate(toDateKey(d))
              setMobileRailOpen(false)
            }
          }}
          className="w-full p-0 [--cell-size:--spacing(6.5)]"
          components={{
            DayButton: (dayProps) => {
              const key = toDateKey(dayProps.day.date)
              const hasCol = (collisionCountByDate.get(key) ?? 0) > 0
              const hasEv = (eventCountByDate.get(key) ?? 0) > 0
              return (
                <CalendarDayButton {...dayProps} className="relative gap-0.5 text-xs">
                  <span>{dayProps.day.date.getDate()}</span>
                  {(hasCol || hasEv) && (
                    <span
                      aria-hidden="true"
                      className={cn(
                        "size-1 rounded-full",
                        hasCol
                          ? "bg-destructive"
                          : dayProps.modifiers.selected
                            ? "bg-primary-foreground"
                            : "bg-muted-foreground/60"
                      )}
                    />
                  )}
                </CalendarDayButton>
              )
            },
          }}
        />
      </div>

      <div className="space-y-2 border-t border-border/60 pt-4">
        <Label htmlFor="vendor-cal-member-filter" className="text-xs font-medium text-muted-foreground">
          Assignee
        </Label>
        <NativeSelect
          id="vendor-cal-member-filter"
          name="vendor-cal-member-filter"
          value={selectedMember}
          onChange={(e) => setSelectedMember(e.target.value)}
          className="w-full bg-background max-sm:text-base"
        >
          <NativeSelectOption value="all">All assignees</NativeSelectOption>
          {memberFilterList.map((name) => (
            <NativeSelectOption key={name} value={name}>
              {name}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>

      <div className="space-y-2.5 border-t border-border/60 pt-4">
        <p className="text-xs font-medium text-muted-foreground">Calendars</p>
        <ul role="list" className="space-y-2">
          {CALENDAR_GROUPS.map((group) => {
            const checked = enabledGroups.has(group.id)
            return (
              <li key={group.id}>
                <label className="flex cursor-pointer items-center gap-2.5 rounded-lg py-0.5 text-sm text-foreground">
                  <Checkbox checked={checked} onCheckedChange={() => toggleGroup(group.id)} />
                  <span className={cn("size-2 shrink-0 rounded-full", group.dotClass)} />
                  <span className="min-w-0 flex-1 truncate">{group.label}</span>
                </label>
              </li>
            )
          })}
        </ul>
      </div>

      <div className="space-y-2.5 border-t border-border/60 pt-4">
        <div className="flex items-center justify-between">
          <p className="text-xs font-medium text-muted-foreground">Up next</p>
          {collisions.length > 0 && nextCollisionDate && (
            <button
              type="button"
              onClick={() => {
                selectDate(nextCollisionDate)
                setView("day")
                setMobileRailOpen(false)
              }}
              className="text-xs font-medium text-destructive hover:underline"
            >
              {collisions.length} clashes
            </button>
          )}
        </div>
        <ul role="list" className="space-y-1.5">
          {upNextStops.map((ev) => {
            const group = CALENDAR_GROUP_MAP.get(ev.calendarGroup)
            const hasCol = (collisionsByEventId.get(ev.id)?.length ?? 0) > 0
            return (
              <li key={ev.id}>
                <button
                  type="button"
                  onClick={() => {
                    selectDate(ev.date)
                    setActiveEventId(ev.id)
                    setMobileRailOpen(false)
                  }}
                  className="flex w-full items-start gap-2 rounded-lg p-1.5 text-left hover:bg-panel"
                >
                  <span
                    className={cn(
                      "mt-1.5 size-2 shrink-0 rounded-full",
                      hasCol ? "bg-destructive" : group?.dotClass ?? "bg-foreground"
                    )}
                  />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-medium text-title">{ev.title}</p>
                    <p className="truncate font-mono text-[11px] text-muted-foreground tabular-nums">
                      {formatDateShort(ev.date)} · {formatMinutes(ev.startMinutes)}
                    </p>
                  </div>
                </button>
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )

  const hasAnyAllDay = activeTimegridKeys.some((k) =>
    (eventsByDate.get(k) ?? []).some((e) => e.allDay)
  )

  const laidOutByDate = React.useMemo(() => {
    const map = new Map<string, ReturnType<typeof layoutDayColumnEvents>>()
    for (const key of activeTimegridKeys) {
      const timed = (eventsByDate.get(key) ?? []).filter((e) => !e.allDay)
      map.set(key, layoutDayColumnEvents(timed))
    }
    return map
  }, [activeTimegridKeys, eventsByDate])

  const weekGridTemplateColumns = React.useMemo(() => {
    if (activeTimegridKeys.length !== 7) return undefined
    const dayStats = activeTimegridKeys.map((key) => {
      const list = laidOutByDate.get(key) ?? []
      const cols = list.reduce((max, item) => Math.max(max, item.colCount), 0)
      const hasShortOverlap = list.some(
        (item) => item.colCount >= 2 && item.event.endMinutes - item.event.startMinutes <= 60
      )
      return { cols, hasShortOverlap }
    })
    const hasOverlap = dayStats.some((d) => d.cols >= 2)
    if (!hasOverlap) return undefined
    return dayStats
      .map(({ cols, hasShortOverlap }) => {
        if (cols === 0) return "minmax(0, 0.58fr)"
        if (cols === 1) return "minmax(0, 1.1fr)"
        const base = cols * 0.94
        const boosted = hasShortOverlap ? base + 0.95 : base
        return `minmax(0, ${boosted.toFixed(2)}fr)`
      })
      .join(" ")
  }, [activeTimegridKeys, laidOutByDate])

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      {/* Calendar Top Toolbar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/70 bg-background px-4 py-2 sm:px-6">
        <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            aria-label="Open calendar filters"
            onClick={() => setMobileRailOpen(true)}
            className="relative lg:hidden"
          >
            <span
              className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,2.75rem)] -translate-1/2"
              aria-hidden="true"
            />
            <FilterIcon className="size-4 shrink-0" />
          </Button>

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => selectDate(SNAPSHOT_DATE_KEY)}
          >
            Today
          </Button>

          <div className="flex items-center">
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Previous"
              onClick={() => stepRange(-1)}
              className="relative"
            >
              <span
                className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,2.75rem)] -translate-1/2"
                aria-hidden="true"
              />
              <ChevronLeftIcon className="size-4 shrink-0" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Next"
              onClick={() => stepRange(1)}
              className="relative"
            >
              <span
                className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,2.75rem)] -translate-1/2"
                aria-hidden="true"
              />
              <ChevronRightIcon className="size-4 shrink-0" />
            </Button>
          </div>

          <h2 className="truncate text-sm font-semibold tracking-tight text-title sm:text-base">
            <span className="sm:hidden">{toolbarTitle}</span>
            <span className="hidden sm:inline">{toolbarTitleLong}</span>
          </h2>
        </div>

        <div className="flex w-full items-center justify-between gap-2 sm:w-auto sm:justify-end">
          {collisions.length > 0 && nextCollisionDate && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                selectDate(nextCollisionDate)
                setView("day")
              }}
              className="hidden text-destructive hover:bg-destructive-muted hover:text-destructive md:inline-flex"
            >
              <TriangleAlertIcon className="size-3.5 shrink-0" />
              {collisions.length} {collisions.length === 1 ? "clash" : "clashes"}
            </Button>
          )}

          <SegmentedFilter
            ariaLabel="Calendar view"
            value={view}
            onChange={setView}
            options={VIEW_OPTIONS}
          />

          <Button
            type="button"
            variant="brand"
            size="sm"
            aria-label="New scheduled task"
            onClick={() => openCreateRange(selectedDateKey, 14 * 60, 15 * 60)}
          >
            <PlusIcon className="size-3.5 shrink-0" />
            <span className="max-sm:hidden">New</span>
          </Button>
        </div>
      </div>

      {/* Main Two-Pane Calendar Shell */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside className="flex w-52 shrink-0 flex-col overflow-y-auto overscroll-contain border-r border-border/70 bg-background p-2.5 max-lg:hidden xl:w-56 xl:p-3">
          {renderCalendarSidebar()}
        </aside>

        <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background">
          {(view === "week" || view === "day") && (
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              {/* Sticky Day Headers */}
              <div className="flex shrink-0 border-b border-border/70 bg-background">
                <div className="flex w-11 shrink-0 items-end justify-end pr-1.5 pb-2 font-mono text-[10px] text-faint">
                  CET
                </div>

                <div
                  style={
                    weekGridTemplateColumns
                      ? { gridTemplateColumns: weekGridTemplateColumns }
                      : undefined
                  }
                  className={cn(
                    "grid min-w-0 flex-1 divide-x divide-border/50",
                    !weekGridTemplateColumns &&
                      (activeTimegridKeys.length === 7 ? "grid-cols-7" : "grid-cols-1")
                  )}
                >
                  {activeTimegridKeys.map((key) => {
                    const dt = fromDateKey(key)
                    const isToday = key === SNAPSHOT_DATE_KEY
                    const colCount = collisionCountByDate.get(key) ?? 0
                    return (
                      <button
                        key={key}
                        type="button"
                        onClick={() => {
                          selectDate(key)
                          if (activeTimegridKeys.length === 7) setView("day")
                        }}
                        className="flex flex-col items-center gap-1 py-2 text-center hover:bg-panel/40"
                      >
                        <div className="flex items-center gap-1">
                          <span
                            className={cn(
                              "font-mono text-[11px] font-medium tracking-wide uppercase",
                              isToday ? "text-title" : "text-muted-foreground"
                            )}
                          >
                            {dt.toLocaleDateString("en-US", { weekday: "short" })}
                          </span>
                          {colCount > 0 && (
                            <span
                              title={`${colCount} collision(s)`}
                              className="size-1.5 rounded-full bg-destructive"
                            />
                          )}
                        </div>
                        <div
                          className={cn(
                            "flex size-7 items-center justify-center rounded-full font-mono text-xs font-semibold tabular-nums sm:size-8 sm:text-sm",
                            isToday ? "bg-title text-background" : "text-title"
                          )}
                        >
                          {dt.getDate()}
                        </div>
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* All-Day / Holds Strip */}
              {hasAnyAllDay && (
                <div className="flex shrink-0 border-b border-border/70 bg-panel/25">
                  <div className="flex w-11 shrink-0 items-center justify-end pr-1.5 font-mono text-[10px] text-faint">
                    Hold
                  </div>
                  <div
                    style={
                      weekGridTemplateColumns
                        ? { gridTemplateColumns: weekGridTemplateColumns }
                        : undefined
                    }
                    className={cn(
                      "grid min-w-0 flex-1 divide-x divide-border/50",
                      !weekGridTemplateColumns &&
                        (activeTimegridKeys.length === 7 ? "grid-cols-7" : "grid-cols-1")
                    )}
                  >
                    {activeTimegridKeys.map((key) => {
                      const allDayEvents = (eventsByDate.get(key) ?? []).filter((e) => e.allDay)
                      return (
                        <div key={key} className="min-w-0 space-y-1 p-1">
                          {allDayEvents.map((ev) => {
                            const group = CALENDAR_GROUP_MAP.get(ev.calendarGroup)
                            return (
                              <button
                                key={ev.id}
                                type="button"
                                title={ev.title}
                                onClick={() => setActiveEventId(ev.id)}
                                className={cn(
                                  "block w-full rounded-md px-1.5 py-1 text-left text-[11px] leading-tight font-medium [overflow-wrap:anywhere]",
                                  group?.pillClass,
                                  group?.pillHoverClass,
                                  ev.status === "done" && "line-through opacity-50"
                                )}
                              >
                                {ev.title}
                              </button>
                            )
                          })}
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Scrollable Hourly Grid */}
              <div
                ref={timegridScrollRef}
                className="min-h-0 flex-1 overflow-y-auto overscroll-contain select-none"
              >
                <div
                  className="relative flex"
                  style={{ height: `${HOURS.length * HOUR_HEIGHT}px` }}
                >
                  {/* Time Axis */}
                  <div className="w-11 shrink-0">
                    {HOURS.map((hour, idx) => (
                      <div
                        key={hour}
                        className="relative pr-2 text-right font-mono text-[11px] text-faint tabular-nums"
                        style={{ height: `${HOUR_HEIGHT}px` }}
                      >
                        {idx > 0 && (
                          <span className="relative -top-2">{formatHourLabel(hour)}</span>
                        )}
                      </div>
                    ))}
                  </div>

                  {/* Interactive Day Columns */}
                  <div
                    ref={dayColumnsRef}
                    style={
                      weekGridTemplateColumns
                        ? { gridTemplateColumns: weekGridTemplateColumns }
                        : undefined
                    }
                    className={cn(
                      "grid min-w-0 flex-1 divide-x divide-border/50 border-l border-border/50",
                      !weekGridTemplateColumns &&
                        (activeTimegridKeys.length === 7 ? "grid-cols-7" : "grid-cols-1"),
                      drag?.mode === "move" && "cursor-grabbing",
                      drag?.mode === "resize" && "cursor-ns-resize",
                      drag?.mode === "create" && "cursor-crosshair"
                    )}
                  >
                    {activeTimegridKeys.map((key) => {
                      const isToday = key === SNAPSHOT_DATE_KEY
                      const laidOut = laidOutByDate.get(key) ?? []

                      const createGhost =
                        drag?.mode === "create" && drag.dateKey === key
                          ? {
                              start: Math.min(drag.anchorMinutes, drag.currentMinutes),
                              end: Math.max(
                                Math.min(drag.anchorMinutes, drag.currentMinutes) + 30,
                                Math.max(drag.anchorMinutes, drag.currentMinutes)
                              ),
                            }
                          : null

                      const moveGhost =
                        drag?.mode === "move" && drag.moved && drag.targetDateKey === key
                          ? {
                              event: drag.event,
                              start: drag.targetStartMinutes,
                              end:
                                drag.targetStartMinutes +
                                (drag.event.endMinutes - drag.event.startMinutes),
                            }
                          : null

                      return (
                        <div
                          key={key}
                          onPointerDown={(e) => startCreateDrag(key, e)}
                          className="relative min-w-0 cursor-cell"
                        >
                          {HOURS.map((hour) => (
                            <div
                              key={hour}
                              className="pointer-events-none border-b border-border/45"
                              style={{ height: `${HOUR_HEIGHT}px` }}
                            >
                              <div className="h-1/2 border-b border-dashed border-border/25" />
                            </div>
                          ))}

                          {isToday && !backendConnected && (
                            <div
                              aria-hidden="true"
                              className="pointer-events-none absolute inset-x-0 z-20 flex items-center"
                              style={{
                                top: `${((SNAPSHOT_NOW_MINUTES - MIN_MINUTES) / 60) * HOUR_HEIGHT}px`,
                              }}
                            >
                              <span className="-ml-1.5 size-2.5 rounded-full bg-destructive" />
                              <div className="h-0.5 flex-1 bg-destructive" />
                            </div>
                          )}

                          {laidOut.map(({ event: ev, col, colCount }) => {
                            const group = CALENDAR_GROUP_MAP.get(ev.calendarGroup)
                            const isBeingMoved =
                              drag?.mode === "move" && drag.moved && drag.event.id === ev.id
                            const isBeingResized =
                              drag?.mode === "resize" && drag.event.id === ev.id
                            const displayEnd = isBeingResized
                              ? drag.targetEndMinutes
                              : ev.endMinutes
                            const hasCol =
                              (collisionsByEventId.get(ev.id)?.length ?? 0) > 0 &&
                              ev.status !== "done"

                            const clampedStart = Math.max(MIN_MINUTES, ev.startMinutes)
                            const clampedEnd = Math.min(
                              MAX_MINUTES,
                              Math.max(clampedStart + 30, displayEnd)
                            )
                            const topPx = ((clampedStart - MIN_MINUTES) / 60) * HOUR_HEIGHT
                            const heightPx = Math.max(
                              42,
                              ((clampedEnd - clampedStart) / 60) * HOUR_HEIGHT - 2
                            )
                            const widthPct = 100 / colCount
                            const leftPct = col * widthPct

                            const isWeekView = activeTimegridKeys.length === 7
                            const isNarrowWeekLane = isWeekView && colCount >= 2
                            const isTightWeekLane = isWeekView && colCount >= 3

                            return (
                              <button
                                key={ev.id}
                                type="button"
                                data-slot="calendar-event"
                                title={`${ev.title} · ${formatTimeRange(ev.startMinutes, displayEnd)}${ev.assignee ? ` · ${ev.assignee}` : ""}`}
                                onPointerDown={(e) => startMoveDrag(ev, e)}
                                style={{
                                  top: `${topPx + 1}px`,
                                  height: `${heightPx}px`,
                                  left: isWeekView
                                    ? `calc(${leftPct}% + 1.5px)`
                                    : `calc(${leftPct}% + 3px)`,
                                  width: isWeekView
                                    ? `calc(${widthPct}% - 3px)`
                                    : `calc(${widthPct}% - 6px)`,
                                }}
                                className={cn(
                                  "group absolute z-10 flex flex-col justify-start overflow-hidden rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
                                  ev.plannerManaged ? "cursor-pointer" : "cursor-grab active:cursor-grabbing",
                                  isNarrowWeekLane
                                    ? "px-1 py-0.5"
                                    : isWeekView
                                      ? "px-1.5 py-1"
                                      : "px-2.5 py-1.5",
                                  hasCol
                                    ? "bg-destructive-muted text-title ring-1 ring-destructive/50 hover:bg-destructive-muted/90"
                                    : cn(group?.pillClass, group?.pillHoverClass),
                                  ev.status === "done" && "opacity-50",
                                  isBeingMoved && "opacity-30",
                                  isBeingResized && "z-30 ring-2 ring-title/40"
                                )}
                              >
                                <div className="flex min-w-0 items-start justify-between gap-0.5">
                                  <p
                                    data-slot="calendar-event-title"
                                    className={cn(
                                      "min-w-0 leading-[1.15] font-semibold [overflow-wrap:anywhere]",
                                      isTightWeekLane
                                        ? "text-[9.5px]"
                                        : isNarrowWeekLane
                                          ? "text-[10px]"
                                          : isWeekView
                                            ? "text-[11px]"
                                            : "text-xs",
                                      ev.status === "done" && "line-through"
                                    )}
                                  >
                                    {ev.title}
                                  </p>
                                  {hasCol && !isWeekView && (
                                    <TriangleAlertIcon className="mt-0.5 size-3 shrink-0 text-destructive" />
                                  )}
                                </div>
                                <p
                                  data-slot="calendar-event-time"
                                  className={cn(
                                    "mt-0.5 flex flex-wrap font-sans leading-[1.1] opacity-80 tabular-nums",
                                    isWeekView ? "text-[9.5px] tracking-tight" : "text-[11px]"
                                  )}
                                >
                                  <span className="whitespace-nowrap">
                                    {formatMinutes(ev.startMinutes)}–
                                  </span>
                                  <span className="whitespace-nowrap">
                                    {formatMinutes(displayEnd)}
                                  </span>
                                </p>
                                {!isWeekView && heightPx >= 80 && (
                                  <p className="mt-0.5 truncate text-[11px] leading-tight opacity-75">
                                    {ev.assignee}
                                    {ev.city ? ` · ${ev.city}` : ""}
                                  </p>
                                )}

                                {!ev.plannerManaged && <div
                                  role="separator"
                                  aria-orientation="horizontal"
                                  aria-label={`Resize ${ev.title}`}
                                  onPointerDown={(e) => startResizeDrag(ev, e)}
                                  className="absolute inset-x-0 bottom-0 h-2.5 cursor-ns-resize touch-none"
                                >
                                  <div className="mx-auto mt-1 h-0.5 w-6 rounded-full bg-current opacity-0 group-hover:opacity-35" />
                                </div>}
                              </button>
                            )
                          })}

                          {createGhost && (
                            <div
                              aria-hidden="true"
                              style={{
                                top: `${((createGhost.start - MIN_MINUTES) / 60) * HOUR_HEIGHT + 1}px`,
                                height: `${Math.max(30, ((createGhost.end - createGhost.start) / 60) * HOUR_HEIGHT - 3)}px`,
                              }}
                              className="pointer-events-none absolute inset-x-1 z-30 flex flex-col justify-start overflow-hidden rounded-md bg-brand/20 px-2 py-1 text-title ring-1 ring-brand"
                            >
                              <p className="truncate text-xs leading-4 font-semibold">New event</p>
                              <p className="truncate font-mono text-[11px] leading-4 tabular-nums">
                                {formatTimeRange(createGhost.start, createGhost.end)}
                              </p>
                            </div>
                          )}

                          {moveGhost && (
                            <div
                              aria-hidden="true"
                              style={{
                                top: `${((moveGhost.start - MIN_MINUTES) / 60) * HOUR_HEIGHT + 1}px`,
                                height: `${Math.max(34, ((moveGhost.end - moveGhost.start) / 60) * HOUR_HEIGHT - 3)}px`,
                              }}
                              className="pointer-events-none absolute inset-x-1 z-30 flex flex-col justify-start overflow-hidden rounded-md bg-title px-2 py-1 text-background shadow-float"
                            >
                              <p className="truncate text-xs leading-4 font-semibold">
                                {moveGhost.event.title}
                              </p>
                              <p className="truncate font-mono text-[11px] leading-4 opacity-80 tabular-nums">
                                {formatTimeRange(moveGhost.start, moveGhost.end)}
                              </p>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Month View */}
          {view === "month" && (
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <div className="grid shrink-0 grid-cols-7 border-b border-border/70 text-center font-mono text-[11px] font-medium text-muted-foreground uppercase">
                {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => (
                  <div key={d} className="py-2">
                    {d}
                  </div>
                ))}
              </div>
              <div className="grid min-h-0 flex-1 grid-cols-7 grid-rows-6 divide-x divide-y divide-border/50 overflow-y-auto">
                {monthCells.map(({ key, inMonth }) => {
                  const dt = fromDateKey(key)
                  const dayList = eventsByDate.get(key) ?? []
                  const isToday = key === SNAPSHOT_DATE_KEY
                  const isSelected = key === selectedDateKey
                  const isDropTarget = monthDropDateKey === key

                  return (
                    <div
                      key={key}
                      onClick={() => openCreateRange(key, 11 * 60, 12 * 60)}
                      onDragOver={(e) => {
                        e.preventDefault()
                        if (monthDropDateKey !== key) setMonthDropDateKey(key)
                      }}
                      onDragLeave={() => {
                        if (monthDropDateKey === key) setMonthDropDateKey(null)
                      }}
                      onDrop={(e) => {
                        e.preventDefault()
                        setMonthDropDateKey(null)
                        const evId =
                          e.dataTransfer.getData("text/plain") || monthDragEventIdRef.current
                        monthDragEventIdRef.current = null
                        const dragged = allEvents.find((item) => item.id === evId)
                        if (dragged && dragged.date !== key) {
                          commitEventTiming(dragged, key, dragged.startMinutes, dragged.endMinutes)
                        }
                      }}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault()
                          openCreateRange(key, 11 * 60, 12 * 60)
                        }
                      }}
                      className={cn(
                        "flex min-h-20 min-w-0 flex-col gap-1 p-1 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30 sm:min-h-24 sm:p-1.5",
                        !inMonth && "bg-panel/25 text-faint",
                        isSelected && "bg-panel/45",
                        isDropTarget && "bg-brand-muted/60 ring-1 ring-brand ring-inset"
                      )}
                    >
                      <div className="flex justify-center">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            selectDate(key)
                            setView("day")
                          }}
                          className={cn(
                            "flex size-6 items-center justify-center rounded-full font-mono text-xs font-semibold tabular-nums",
                            isToday
                              ? "bg-title text-background"
                              : inMonth
                                ? "text-title hover:bg-panel"
                                : "text-faint"
                          )}
                        >
                          {dt.getDate()}
                        </button>
                      </div>

                      <div className="space-y-0.5 overflow-hidden">
                        {dayList.slice(0, 3).map((ev) => {
                          const group = CALENDAR_GROUP_MAP.get(ev.calendarGroup)
                          const hasCol =
                            (collisionsByEventId.get(ev.id)?.length ?? 0) > 0 &&
                            ev.status !== "done"
                          return (
                            <button
                              key={ev.id}
                              type="button"
                              draggable={!ev.plannerManaged}
                              onDragStart={(e) => {
                                monthDragEventIdRef.current = ev.id
                                e.dataTransfer.setData("text/plain", ev.id)
                                e.dataTransfer.effectAllowed = "move"
                              }}
                              onDragEnd={() => {
                                monthDragEventIdRef.current = null
                                setMonthDropDateKey(null)
                              }}
                              onClick={(e) => {
                                e.stopPropagation()
                                setActiveEventId(ev.id)
                              }}
                              className={cn(
                                "flex w-full items-center gap-1 truncate rounded px-1 py-0.5 text-left text-[10px] font-medium sm:px-1.5 sm:text-[11px]",
                                ev.plannerManaged ? "cursor-pointer" : "cursor-grab active:cursor-grabbing",
                                hasCol
                                  ? "bg-destructive-muted text-destructive"
                                  : cn(group?.pillClass, group?.pillHoverClass),
                                ev.status === "done" && "line-through opacity-50"
                              )}
                            >
                              {!ev.allDay && (
                                <span className="shrink-0 font-mono text-[10px] opacity-70 tabular-nums max-sm:hidden">
                                  {formatMinutes(ev.startMinutes)}
                                </span>
                              )}
                              <span className="truncate">{ev.title}</span>
                            </button>
                          )
                        })}
                        {dayList.length > 3 && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              selectDate(key)
                              setView("day")
                            }}
                            className="px-1 text-[10px] font-medium text-muted-foreground hover:text-title sm:text-[11px]"
                          >
                            +{dayList.length - 3} more
                          </button>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {/* List / Schedule View */}
          {view === "schedule" && (
            <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
              {upcomingGrouped.length === 0 ? (
                <div className="flex h-full items-center justify-center p-8 text-sm text-muted-foreground">
                  No upcoming events match the selected filters.
                </div>
              ) : (
                <div className="divide-y divide-border/60">
                  {upcomingGrouped.map(({ dateKey, events: list }) => {
                    const dt = fromDateKey(dateKey)
                    const isToday = dateKey === SNAPSHOT_DATE_KEY
                    return (
                      <div
                        key={dateKey}
                        className="grid gap-3 px-4 py-4 sm:grid-cols-[8rem_1fr] md:px-6"
                      >
                        <div className="flex items-center gap-2 sm:items-start sm:pt-1">
                          <div
                            className={cn(
                              "flex size-8 shrink-0 items-center justify-center rounded-full font-mono text-sm font-semibold tabular-nums",
                              isToday ? "bg-title text-background" : "text-title"
                            )}
                          >
                            {dt.getDate()}
                          </div>
                          <div className="font-mono text-xs text-muted-foreground uppercase">
                            {dt.toLocaleDateString("en-US", { month: "short", weekday: "short" })}
                          </div>
                        </div>

                        <ul role="list" className="min-w-0 space-y-1">
                          {list.map((ev) => {
                            const group = CALENDAR_GROUP_MAP.get(ev.calendarGroup)
                            const evCols = collisionsByEventId.get(ev.id) ?? []
                            const hasCol = evCols.length > 0 && ev.status !== "done"
                            const primaryCol = evCols[0]
                            return (
                              <li
                                key={ev.id}
                                className="flex flex-wrap items-center justify-between gap-2 rounded-lg px-2.5 py-2 hover:bg-panel/60"
                              >
                                <button
                                  type="button"
                                  onClick={() => setActiveEventId(ev.id)}
                                  className="flex min-w-0 flex-1 items-center gap-3 text-left"
                                >
                                  <span
                                    className={cn(
                                      "size-2.5 shrink-0 rounded-full",
                                      hasCol ? "bg-destructive" : group?.dotClass
                                    )}
                                  />
                                  <span className="w-24 shrink-0 font-mono text-xs text-muted-foreground tabular-nums sm:w-28">
                                    {ev.allDay
                                      ? "All day"
                                      : formatTimeRange(ev.startMinutes, ev.endMinutes)}
                                  </span>
                                  <div className="min-w-0 flex-1">
                                    <p
                                      className={cn(
                                        "truncate text-sm font-medium text-title",
                                        ev.status === "done" && "line-through opacity-50"
                                      )}
                                    >
                                      {ev.title}
                                    </p>
                                    <p className="truncate text-xs text-muted-foreground">
                                      {ev.assignee}
                                      {ev.city ? ` · ${ev.city}` : ""}
                                    </p>
                                  </div>
                                </button>

                                {hasCol && primaryCol && (
                                  <div className="flex shrink-0 items-center gap-1.5">
                                    <Badge variant="destructive" className="rounded-md text-[11px]">
                                      Clash
                                    </Badge>
                                    {!ev.plannerManaged && primaryCol.suggestedShiftMinutes && (
                                      <Button
                                        type="button"
                                        variant="tactile-soft"
                                        size="xs"
                                        onClick={() =>
                                          handleShiftEvent(
                                            primaryCol.targetEventId,
                                            primaryCol.suggestedShiftMinutes ?? 60
                                          )
                                        }
                                      >
                                        Shift +{primaryCol.suggestedShiftMinutes}m
                                      </Button>
                                    )}
                                  </div>
                                )}
                              </li>
                            )
                          })}
                        </ul>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {/* Mobile Left Filter Drawer (< lg) */}
      <Sheet open={mobileRailOpen} onOpenChange={setMobileRailOpen}>
        <SheetContent
          side="left"
          className="flex h-dvh w-80 max-w-[85vw] flex-col overflow-y-auto overscroll-contain p-5 pb-[calc(1.5rem+env(safe-area-inset-bottom))]"
        >
          <SheetHeader className="p-0 pb-4">
            <SheetTitle>Calendar Filters</SheetTitle>
            <SheetDescription>Pick a date or filter schedules.</SheetDescription>
          </SheetHeader>
          {renderCalendarSidebar()}
        </SheetContent>
      </Sheet>

      {/* Event Detail Sheet */}
      <Sheet open={Boolean(activeEvent)} onOpenChange={(open) => !open && setActiveEventId(null)}>
        <SheetContent
          side="right"
          className="flex h-dvh w-full flex-col gap-0 overflow-hidden p-0 data-[side=right]:sm:max-w-md"
        >
          {activeEvent && (
            <>
              <SheetHeader className="border-b border-border/70 p-5 pr-12 text-left">
                <div className="flex items-center gap-2">
                  <span
                    className={cn(
                      "size-2.5 shrink-0 rounded-full",
                      CALENDAR_GROUP_MAP.get(activeEvent.calendarGroup)?.dotClass
                    )}
                  />
                  <span className="text-xs font-medium text-muted-foreground">
                    {CALENDAR_GROUP_MAP.get(activeEvent.calendarGroup)?.label}
                  </span>
                </div>
                <SheetTitle className="mt-1 text-lg font-semibold text-title">
                  {activeEvent.title}
                </SheetTitle>
                <SheetDescription className="text-sm text-muted-foreground">
                  {formatDateLong(activeEvent.date)}
                  {" · "}
                  {activeEvent.allDay
                    ? "All day hold"
                    : formatTimeRange(activeEvent.startMinutes, activeEvent.endMinutes)}
                </SheetDescription>
              </SheetHeader>

              <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain p-5 pb-[calc(1.5rem+env(safe-area-inset-bottom))]">
                {activeEventCollisions.length > 0 && activeEvent.status !== "done" && (
                  <div className="space-y-3 rounded-xl bg-destructive-muted p-4 ring-1 ring-destructive/25">
                    <div className="flex items-center gap-2 text-sm font-semibold text-destructive">
                      <TriangleAlertIcon className="size-4 shrink-0" />
                      Schedule conflict detected
                    </div>
                    {activeEventCollisions.map((col) => (
                      <div key={col.id} className="space-y-2.5">
                        <p className="text-sm text-foreground">{col.detail}</p>
                        <div className="flex flex-wrap gap-2">
                          {!activeEvent.plannerManaged && col.suggestedShiftMinutes && (
                            <Button
                              type="button"
                              variant="tactile-soft"
                              size="sm"
                              onClick={() =>
                                handleShiftEvent(
                                  col.targetEventId,
                                  col.suggestedShiftMinutes ?? 60
                                )
                              }
                            >
                              <ClockIcon className="size-3.5 shrink-0" />
                              Shift +{col.suggestedShiftMinutes}m
                            </Button>
                          )}
                          {!activeEvent.plannerManaged && col.suggestedAssignee && (
                            <Button
                              type="button"
                              variant="tactile-soft"
                              size="sm"
                              onClick={() =>
                                handleReassignEvent(col.targetEventId, col.suggestedAssignee!)
                              }
                            >
                              <UserIcon className="size-3.5 shrink-0" />
                              Swap to {col.suggestedAssignee}
                            </Button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <dl className="space-y-3 text-sm">
                  {activeEvent.unitName && (
                    <div>
                      <dt className="text-xs text-faint">Apartment</dt>
                      <dd className="font-medium text-title">
                        {activeEvent.unitName} · {activeEvent.city}
                      </dd>
                      {activeEventUnit && (
                        <dd className="text-xs text-muted-foreground">
                          {formatUnitAddress(activeEventUnit)}
                        </dd>
                      )}
                    </div>
                  )}
                  {activeEvent.notes && (
                    <div>
                      <dt className="text-xs text-faint">Notes</dt>
                      <dd className="text-sm text-pretty text-foreground">{activeEvent.notes}</dd>
                    </div>
                  )}
                </dl>

                {!activeEvent.allDay && !activeEvent.plannerManaged && (
                  <div className="space-y-2 border-t border-border/60 pt-4">
                    <Label className="text-xs text-muted-foreground">Reschedule</Label>
                    <div className="grid grid-cols-3 gap-2">
                      <Button
                        type="button"
                        variant="tactile-soft"
                        onClick={() => handleShiftEvent(activeEvent.id, -30)}
                      >
                        -30 min
                      </Button>
                      <Button
                        type="button"
                        variant="tactile-soft"
                        onClick={() => handleShiftEvent(activeEvent.id, 30)}
                      >
                        +30 min
                      </Button>
                      <Button
                        type="button"
                        variant="tactile-soft"
                        onClick={() => handleShiftEvent(activeEvent.id, 60)}
                      >
                        +1 hour
                      </Button>
                    </div>
                  </div>
                )}

                <div className="space-y-1.5">
                  <Label htmlFor="vendor-ev-sheet-assignee">Assigned to</Label>
                  <NativeSelect
                    id="vendor-ev-sheet-assignee"
                    name="vendor-ev-sheet-assignee"
                    value={activeEvent.assignee}
                    disabled={activeEvent.plannerManaged}
                    onChange={(e) => handleReassignEvent(activeEvent.id, e.target.value)}
                    className="w-full bg-background max-sm:text-base"
                  >
                    {!staffRoster.some((s) => s.name === activeEvent.assignee) && (
                      <NativeSelectOption value={activeEvent.assignee}>
                        {activeEvent.assignee}
                      </NativeSelectOption>
                    )}
                    {staffRoster.map((person) => (
                      <NativeSelectOption key={person.name} value={person.name}>
                        {person.name} — {person.role}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                </div>

                <div className="space-y-2 border-t border-border/60 pt-4">
                  {sheetError && (
                    <p
                      role="alert"
                      className="rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive"
                    >
                      {sheetError}
                    </p>
                  )}
                  <Button
                    type="button"
                    variant="brand"
                    disabled={completingEventId === activeEvent.id}
                    className="min-h-11 w-full sm:min-h-9"
                    onClick={() => void handleToggleDone(activeEvent)}
                  >
                    <CheckIcon className="size-4 shrink-0" />
                    {completingEventId === activeEvent.id
                      ? "Finishing…"
                      : activeEvent.status === "done"
                        ? "Reopen task"
                        : "Mark done"}
                  </Button>

                  {onOpenTicket && (activeEvent.caseId || activeEvent.jobId) && (
                    <Button
                      type="button"
                      variant="tactile-soft"
                      className="min-h-11 w-full sm:min-h-9"
                      onClick={() => {
                        const caseId = activeEvent.caseId
                        const jobId = activeEvent.jobId
                        setActiveEventId(null)
                        if (caseId) {
                          onOpenTicket({ kind: "case", caseId })
                        } else if (jobId) {
                          onOpenTicket({ kind: "job", jobId })
                        }
                      }}
                    >
                      <PenIcon className="size-4 shrink-0" />
                      Open Ticket &amp; Proof
                    </Button>
                  )}
                </div>
              </div>
            </>
          )}
        </SheetContent>
      </Sheet>

      {/* Quick Create Event Dialog */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New scheduled visit</DialogTitle>
            <DialogDescription>
              {formatDateLong(newDate)} · {newStartTime} – {newEndTime}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateEvent} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="vendor-new-ev-title">Title</Label>
              <Input
                id="vendor-new-ev-title"
                name="vendor-new-ev-title"
                autoFocus
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder={
                  role === "technician"
                    ? "e.g., Check boiler pressure & lock battery"
                    : "e.g., Deep clean balcony & linen restock"
                }
                className="max-sm:text-base"
                required
              />
            </div>
            <div className="grid grid-cols-3 gap-2.5">
              <div className="space-y-1.5">
                <Label htmlFor="vendor-new-ev-date">Date</Label>
                <Input
                  id="vendor-new-ev-date"
                  name="vendor-new-ev-date"
                  type="date"
                  value={newDate}
                  onChange={(e) => setNewDate(e.target.value)}
                  className="max-sm:text-base"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="vendor-new-ev-start">Start</Label>
                <Input
                  id="vendor-new-ev-start"
                  name="vendor-new-ev-start"
                  type="time"
                  value={newStartTime}
                  onChange={(e) => setNewStartTime(e.target.value)}
                  className="max-sm:text-base"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="vendor-new-ev-end">End</Label>
                <Input
                  id="vendor-new-ev-end"
                  name="vendor-new-ev-end"
                  type="time"
                  value={newEndTime}
                  onChange={(e) => setNewEndTime(e.target.value)}
                  className="max-sm:text-base"
                  required
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="vendor-new-ev-cal">Calendar</Label>
                <NativeSelect
                  id="vendor-new-ev-cal"
                  name="vendor-new-ev-cal"
                  value={newGroup}
                  onChange={(e) => setNewGroup(e.target.value as CalendarGroupId)}
                  className="w-full max-sm:text-base"
                >
                  {CALENDAR_GROUPS.map((g) => (
                    <NativeSelectOption key={g.id} value={g.id}>
                      {g.label}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="vendor-new-ev-assignee">Assignee</Label>
                <NativeSelect
                  id="vendor-new-ev-assignee"
                  name="vendor-new-ev-assignee"
                  value={newAssignee}
                  onChange={(e) => setNewAssignee(e.target.value)}
                  className="w-full max-sm:text-base"
                >
                  {staffRoster.map((p) => (
                    <NativeSelectOption key={p.name} value={p.name}>
                      {p.name}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="vendor-new-ev-unit">Apartment</Label>
              <NativeSelect
                id="vendor-new-ev-unit"
                name="vendor-new-ev-unit"
                value={newUnitId}
                onChange={(e) => setNewUnitId(e.target.value)}
                className="w-full max-sm:text-base"
              >
                {units.map((u) => (
                  <NativeSelectOption key={u.resourceId} value={u.resourceId}>
                    {u.name} ({u.city})
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </div>
            <DialogFooter>
              <Button type="button" variant="tactile-soft" onClick={() => setCreateOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" variant="brand">
                Save
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
