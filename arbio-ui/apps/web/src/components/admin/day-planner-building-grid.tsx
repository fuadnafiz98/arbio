import * as React from "react"
import { isAssignmentReview } from "@/lib/assignment-review"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  CheckIcon,
  ChevronDownIcon,
  CircleCheckIcon,
  ClockIcon,
  HouseIcon,
  LinkIcon,
  Loader2Icon,
  LogOutIcon,
  RefreshIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

import type {
  DependencyLink,
  PlannerBuildingGroup,
  PlannerRoomRow,
  PlannerWorkSlot,
  ReadinessLevel,
  SlotDispatchStage,
  VacancyState,
} from "@/lib/peak-season-types"

export interface DayPlannerBuildingGridProps {
  buildings: PlannerBuildingGroup[]
  confirmingReservationId: string | null
  confirmErrorByReservation: Record<string, string | null>
  queuedCheckoutReservationIds: Record<string, boolean>
  onConfirmDeparture: (reservationId: string, unitId: string) => void
  onSelectCase?: (caseId: string) => void
  onSelectUnitReplan?: (unitId: string) => void
  replanningUnitId?: string | null
}

type BadgeVariant =
  | "default"
  | "brand"
  | "secondary"
  | "success"
  | "warning"
  | "destructive"
  | "outline"

const READINESS_META: Record<
  ReadinessLevel,
  { label: string; variant: BadgeVariant; dotClass: string }
> = {
  ready: {
    label: "Ready for check-in",
    variant: "success",
    dotClass: "bg-success",
  },
  at_risk: {
    label: "At risk",
    variant: "warning",
    dotClass: "bg-warning",
  },
  blocked: {
    label: "Blocked",
    variant: "destructive",
    dotClass: "bg-destructive",
  },
  in_progress: {
    label: "In progress",
    variant: "brand",
    dotClass: "bg-brand",
  },
  no_arrival: {
    label: "No arrival today",
    variant: "outline",
    dotClass: "bg-faint",
  },
}

const SLOT_STAGE_META: Record<SlotDispatchStage, { label: string; variant: BadgeVariant }> = {
  planned_slot: { label: "Planned", variant: "outline" },
  released: { label: "Offered", variant: "warning" },
  assigned: { label: "Assigned", variant: "secondary" },
  pinned: { label: "In progress", variant: "brand" },
  awaiting_proof: { label: "Awaiting proof", variant: "warning" },
  blocked: { label: "Blocked", variant: "destructive" },
  completed: { label: "Complete", variant: "success" },
}

const WORK_KIND_LABELS: Record<PlannerWorkSlot["kind"], string> = {
  repair: "Repair",
  turnover: "Turnover clean",
  prearrival: "Pre-arrival check",
  neglected_work: "Backlog",
  handover: "Handover",
}

const DEPENDENCY_KIND_LABELS: Record<DependencyLink["kind"], string> = {
  repair: "Repair",
  clean: "Clean",
  decision: "Decision",
  handover: "Handover",
  other: "Task",
}

function resolvePropertyTimeZone(city?: string | null): string {
  const normalized = (city ?? "").trim().toLowerCase()
  if (normalized === "vienna" || normalized === "wien") return "Europe/Vienna"
  return "Europe/Berlin"
}

function formatClockTime(
  value: string | null | undefined,
  city?: string | null
): string | null {
  if (!value) return null
  const trimmed = value.trim()
  if (!trimmed) return null
  // Preserve bare reservation/schedule clock times (e.g. "11:00" or "15:00:00")
  const bareClock = /^(\d{1,2}:\d{2})(?::\d{2})?$/.exec(trimmed)
  if (bareClock) return bareClock[1] ?? trimmed
  const parsed = new Date(trimmed)
  if (!Number.isNaN(parsed.getTime())) {
    try {
      return new Intl.DateTimeFormat("de-DE", {
        timeZone: resolvePropertyTimeZone(city),
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).format(parsed)
    } catch {
      // Fall through to raw fallback
    }
  }
  return trimmed
}

function formatTimeRange(
  start: string | null | undefined,
  end: string | null | undefined,
  city?: string | null
): string | null {
  const s = formatClockTime(start, city)
  const e = formatClockTime(end, city)
  if (s && e) return `${s}–${e}`
  if (s) return `From ${s}`
  if (e) return `Until ${e}`
  return null
}

function formatProofType(proofType: string): string {
  return proofType
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase())
}

function formatCheckInDeadline(room: PlannerRoomRow): string | null {
  const arrivalTime = formatClockTime(room.arrival?.checkInTime, room.city)
  if (arrivalTime) return `Check-in ${arrivalTime}`
  const fallbackWindowEnd =
    room.slots.find((slot) => slot.isArrivalCritical && slot.windowEnd)?.windowEnd ?? null
  const fallbackClock = formatClockTime(fallbackWindowEnd, room.city)
  if (fallbackClock) return `Check-in ${fallbackClock}`
  if (room.checkInDeadlineLabel) {
    const label = room.checkInDeadlineLabel.trim()
    if (!label) return null
    return label.toLowerCase().includes("check-in") ? label : `Check-in ${label}`
  }
  return null
}

function formatVacancyBadge(
  vacancyState: VacancyState,
  isDepartureQueued: boolean
): { label: string; variant: BadgeVariant } {
  if (vacancyState === "confirmed_vacant") {
    return { label: "Vacancy confirmed", variant: "success" }
  }
  if (isDepartureQueued) {
    return {
      label: "Departure queued · awaiting confirmation…",
      variant: "warning",
    }
  }
  if (vacancyState === "checkout_due") {
    return { label: "Awaiting departure", variant: "warning" }
  }
  if (vacancyState === "empty_unit") {
    return { label: "Empty unit", variant: "outline" }
  }
  if (vacancyState === "occupied") {
    return { label: "Occupied", variant: "secondary" }
  }
  return { label: "Vacancy unconfirmed", variant: "outline" }
}

function formatAssigneeLabel(slot: PlannerWorkSlot): string {
  if (slot.workerLabel && slot.vendorName) {
    if (
      slot.workerLabel.toLowerCase().includes(slot.vendorName.toLowerCase()) ||
      slot.vendorName.toLowerCase().includes(slot.workerLabel.toLowerCase())
    ) {
      return slot.workerLabel
    }
    return `${slot.workerLabel} · ${slot.vendorName}`
  }
  if (slot.workerLabel) return slot.workerLabel
  if (slot.vendorName) return slot.vendorName
  return "Unassigned"
}

function normalizeComparableText(value: string | null | undefined): string {
  return (value ?? "").trim().replace(/\s+/g, " ").toLowerCase()
}

function extractSlotScopeNotes(slot: PlannerWorkSlot): {
  notes: string[]
  uncheckedChecklist: string[]
} {
  const seen = new Set<string>()
  const notes: string[] = []
  const pushUnique = (raw: string | null | undefined) => {
    const trimmed = (raw ?? "").trim()
    if (!trimmed) return
    const key = normalizeComparableText(trimmed)
    if (seen.has(key)) return
    seen.add(key)
    notes.push(trimmed)
  }

  pushUnique(slot.sourceJob?.notes)
  pushUnique(slot.sourceTicket?.vendor_reason)
  pushUnique(slot.sourceTicket?.decision?.summary)
  pushUnique(slot.sourceTicket?.decision?.question)
  pushUnique(slot.sourceJob?.blocker)

  const uncheckedChecklist = Array.isArray(slot.sourceJob?.checklist)
    ? slot.sourceJob.checklist
        .filter((item) => item && !item.done && item.label.trim().length > 0)
        .map((item) => item.label.trim())
    : []

  return { notes, uncheckedChecklist }
}

function extractReassignmentBeforeLabel(
  slot: PlannerWorkSlot,
  currentAssigneeLabel: string
): string | null {
  if (currentAssigneeLabel === "Unassigned") return null
  const currentNorm = normalizeComparableText(currentAssigneeLabel)
  const candidates = [
    slot.sourceTicket?.owner_name,
    Array.isArray(slot.sourceJob?.assignees) ? slot.sourceJob.assignees[0] : null,
  ]
  for (const candidate of candidates) {
    const trimmed = (candidate ?? "").trim()
    if (!trimmed) continue
    const candNorm = normalizeComparableText(trimmed)
    if (
      candNorm !== currentNorm &&
      !currentNorm.includes(candNorm) &&
      !candNorm.includes(currentNorm)
    ) {
      return trimmed
    }
  }
  return null
}

function WorkSlotList({
  slots,
  city,
  onSelectCase,
}: {
  slots: PlannerWorkSlot[]
  city: string
  onSelectCase?: (caseId: string) => void
}) {
  const listRef = React.useRef<HTMLOListElement>(null)
  const previousOrder = React.useRef(new Map<string, number>())

  React.useLayoutEffect(() => {
    const list = listRef.current
    if (!list) return
    const listTop = list.getBoundingClientRect().top
    const rows = Array.from(list.querySelectorAll<HTMLLIElement>(":scope > [data-slot-key]"))
    const positions = new Map(rows.map((row) => [row.dataset.slotKey!, row.getBoundingClientRect().top - listTop]))
    const previous = previousOrder.current
    previousOrder.current = positions

    if (
      previous.size === 0 ||
      [...previous.keys()].join(",") === [...positions.keys()].join(",") ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ) return

    for (const row of rows) {
      const key = row.dataset.slotKey!
      const oldTop = previous.get(key)
      const distance = oldTop == null ? 7 : oldTop - positions.get(key)!
      if (distance === 0) continue
      row.animate(
        [{ transform: `translateY(${distance}px)`, opacity: oldTop == null ? 0 : 1 }, { transform: "none", opacity: 1 }],
        { duration: 340, easing: "cubic-bezier(0.22, 1, 0.36, 1)" }
      )
    }
  })

  return (
    <ol ref={listRef} role="list" aria-label="Work slots" className="relative divide-y divide-border/60">
      {slots.map((slot) => {
        const key = slot.ticketId == null ? slot.id : String(slot.ticketId)
        const displayCity = slot.sourcePlanItem?.city ?? city
        const time = formatTimeRange(slot.plannedStart, slot.plannedEnd, displayCity)
        const priorTime = formatTimeRange(slot.windowStart, slot.windowEnd, displayCity)
        const readyAt = formatClockTime(slot.readyAt, displayCity)
        const assignee = formatAssigneeLabel(slot)
        const previousAssignee = extractReassignmentBeforeLabel(slot, assignee)
        const { notes, uncheckedChecklist } = extractSlotScopeNotes(slot)
        const reason = slot.reason?.trim()
        const dependency = slot.dependsOn.find((item) => !item.satisfied)
        const stage = SLOT_STAGE_META[slot.stage]

        return (
          <li key={key} data-slot-key={key} data-ticket-id={slot.ticketId ?? ""} data-slot-stage={slot.stage} className="bg-background">
            <details className="group">
              <summary className="grid cursor-pointer list-none grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 rounded-md px-2 py-2.5 outline-none hover:bg-panel focus-visible:ring-2 focus-visible:ring-ring/30 [&::-webkit-details-marker]:hidden">
                <div className="min-w-0">
                  <p className="truncate text-base font-medium text-title sm:text-sm">{slot.title}</p>
                  <p className="flex flex-wrap items-center gap-x-1.5 text-sm text-muted-foreground">
                    <span>{time ?? "Unscheduled"}</span>
                    <span aria-hidden="true">·</span>
                    <span>{slot.workerLabel ?? slot.vendorName ?? "Unassigned"}</span>
                    {dependency && (
                      <span className="text-warning">· After {DEPENDENCY_KIND_LABELS[dependency.kind].toLowerCase()}</span>
                    )}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge variant={stage.variant} className="shrink-0">{stage.label}</Badge>
                  <ChevronDownIcon className="size-4 shrink-0 text-muted-foreground group-open:rotate-180" aria-hidden="true" />
                </div>
              </summary>
              <div className="space-y-2 px-2 pb-3 text-base text-muted-foreground sm:text-sm">
                <p className="text-pretty">
                  {WORK_KIND_LABELS[slot.kind]}
                  {slot.ticketId != null ? ` · #${slot.ticketId}` : ""}
                  {slot.isArrivalCritical ? " · Required before arrival" : ""}
                  {isAssignmentReview(slot.sourceTicket?.kind) ? " · Assignment review" : ""}
                  {slot.proofType ? ` · ${slot.hasProof ? "Proof verified" : `Proof: ${formatProofType(slot.proofType)}`}` : ""}
                </p>
                {time && priorTime && priorTime !== time && (
                  <p className="tabular-nums" data-slot-diff="schedule">Booking window {priorTime} · Scheduled {time}</p>
                )}
                {previousAssignee && (
                  <p data-slot-diff="assignment">Originally assigned to {previousAssignee}. Current assignee: {assignee}.</p>
                )}
                {readyAt && <p className="text-success">Ready at {readyAt}</p>}
                {slot.dependsOn.length > 0 && (
                  <ul role="list" className="space-y-1">
                    {slot.dependsOn.map((item) => (
                      <li key={item.ticketId}>{item.satisfied ? "Complete" : "Waiting for"} · #{item.ticketId} {item.title}</li>
                    ))}
                  </ul>
                )}
                {reason && !notes.some((note) => normalizeComparableText(note) === normalizeComparableText(reason)) && <p className="text-pretty">{reason}</p>}
                {(notes.length > 0 || uncheckedChecklist.length > 0) && (
                  <ul role="list" className="space-y-1" data-slot-scope="notes">
                    {[...notes, ...uncheckedChecklist].map((note, index) => <li key={index}>{note}</li>)}
                  </ul>
                )}
                {slot.caseId && onSelectCase && (
                  <Button type="button" variant="ghost" size="xs" onClick={() => onSelectCase(slot.caseId!)}>
                    Open case #{slot.caseId}
                  </Button>
                )}
              </div>
            </details>
          </li>
        )
      })}
    </ol>
  )
}

function RoomPlannerRow({
  room,
  confirmingReservationId,
  confirmErrorByReservation,
  queuedCheckoutReservationIds,
  onConfirmDeparture,
  onSelectCase,
  onSelectUnitReplan,
  replanningUnitId,
}: {
  room: PlannerRoomRow
  confirmingReservationId: string | null
  confirmErrorByReservation: Record<string, string | null>
  queuedCheckoutReservationIds: Record<string, boolean>
  onConfirmDeparture: (reservationId: string, unitId: string) => void
  onSelectCase?: (caseId: string) => void
  onSelectUnitReplan?: (unitId: string) => void
  replanningUnitId?: string | null
}) {
  const readinessMeta = READINESS_META[room.readiness] ?? READINESS_META.no_arrival
  const deadlineLabel = formatCheckInDeadline(room)
  const readyAtTime = formatClockTime(room.readyAt, room.city)
  const departureId = room.departure?.resourceId ?? null
  const isConfirmedVacant = room.vacancyState === "confirmed_vacant"
  const isDepartureQueued = Boolean(
    departureId && queuedCheckoutReservationIds[departureId] && !isConfirmedVacant
  )
  const isConfirmingDeparture = Boolean(
    departureId && confirmingReservationId === departureId
  )
  const confirmError = departureId
    ? (confirmErrorByReservation[departureId] ?? null)
    : null
  const showConfirmButton = Boolean(
    room.departure &&
      !isConfirmedVacant &&
      (room.vacancyState === "checkout_due" || isDepartureQueued)
  )
  const vacancyBadge = formatVacancyBadge(room.vacancyState, isDepartureQueued)
  const isReplanning = replanningUnitId === room.unit.resourceId
  const departureTime = formatClockTime(room.departure?.checkOutTime, room.city)
  const arrivalTime = formatClockTime(room.arrival?.checkInTime, room.city)
  const vacancyConfirmedTime = formatClockTime(room.vacancyConfirmedAt, room.city)

  return (
    <article
      aria-label={`${room.unit.name} turnover plan`}
      className="flex flex-col gap-3 rounded-xl bg-background p-3.5 ring-1 ring-border/65 sm:p-4"
    >
      {/* Room header */}
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-sm font-semibold tracking-tight text-title">
              {room.unit.name}
            </h4>
            <Badge variant={readinessMeta.variant} className="gap-1.5">
              <span
                className={cn("size-1.5 rounded-full", readinessMeta.dotClass)}
                aria-hidden="true"
              />
              <span>{readinessMeta.label}</span>
            </Badge>
            {deadlineLabel && !room.arrival ? (
              <Badge variant="outline" className="gap-1 font-normal tabular-nums text-muted-foreground">
                <ClockIcon className="size-3" aria-hidden="true" />
                <span>{deadlineLabel}</span>
              </Badge>
            ) : null}
            {readyAtTime ? (
              <Badge
                variant="outline"
                className="gap-1 border-success/35 font-normal tabular-nums text-success"
              >
                <CircleCheckIcon className="size-3" aria-hidden="true" />
                <span>Ready by {readyAtTime}</span>
              </Badge>
            ) : null}
          </div>

          {room.readinessSummary && room.readiness !== "ready" && room.readiness !== "no_arrival" ? (
            <p className="text-xs text-muted-foreground">{room.readinessSummary}</p>
          ) : null}

          {/* Sensor & smart lock alerts */}
          {room.sensorAlerts.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {room.sensorAlerts.map((alert) => {
                const isCritical =
                  alert.toLowerCase().includes("offline") ||
                  alert.toLowerCase().includes("critical") ||
                  alert.toLowerCase().includes("low")
                return (
                  <Badge
                    key={`${room.unit.resourceId}-alert-${alert}`}
                    variant={isCritical ? "destructive" : "warning"}
                    className="gap-1"
                  >
                    <TriangleAlertIcon className="size-3 shrink-0" aria-hidden="true" />
                    <span>{alert}</span>
                  </Badge>
                )
              })}
            </div>
          ) : null}
        </div>

        {/* Right actions: replan unit + linked cases if no arrival strip */}
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          {!room.arrival && room.linkedCases.length > 0 && onSelectCase
            ? room.linkedCases.map((linkedCase) => (
                <Button
                  key={linkedCase.id}
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => onSelectCase(linkedCase.id)}
                  aria-label={`Open case ${linkedCase.id}: ${linkedCase.title}`}
                >
                  <LinkIcon className="size-3" aria-hidden="true" />
                  <span>{linkedCase.id}</span>
                </Button>
              ))
            : null}

          {onSelectUnitReplan ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              disabled={isReplanning}
              onClick={() => onSelectUnitReplan(room.unit.resourceId)}
              aria-label={`Replan work slots for ${room.unit.name}`}
            >
              {isReplanning ? (
                <Loader2Icon className="size-3 animate-spin" aria-hidden="true" />
              ) : (
                <RefreshIcon className="size-3" aria-hidden="true" />
              )}
              <span>{isReplanning ? "Replanning…" : "Replan unit"}</span>
            </Button>
          ) : null}
        </div>
      </div>

      {/* Departure / Vacancy & Arrival Strips */}
      <div
        className={cn(
          "grid grid-cols-1 gap-2",
          room.departure && room.arrival ? "lg:grid-cols-2" : ""
        )}
      >
        {/* Departure & Vacancy strip */}
        {room.departure ? (
          <div
            className={cn(
              "flex flex-col gap-2 rounded-lg p-2.5 ring-1",
              isConfirmedVacant
                ? "bg-success/5 ring-success/25"
                : isDepartureQueued || room.vacancyState === "checkout_due"
                  ? "bg-warning/5 ring-warning/30"
                  : "bg-panel/70 ring-border/60"
            )}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0 space-y-0.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 text-[11px] font-medium uppercase tracking-wide text-faint">
                    <LogOutIcon className="size-3" aria-hidden="true" />
                    <span>Departure</span>
                  </span>
                  <Badge variant={vacancyBadge.variant} className="gap-1">
                    {isConfirmedVacant ? (
                      <CircleCheckIcon className="size-3" aria-hidden="true" />
                    ) : isDepartureQueued ? (
                      <Loader2Icon className="size-3 animate-spin" aria-hidden="true" />
                    ) : null}
                    <span>{vacancyBadge.label}</span>
                  </Badge>
                </div>
                <p className="truncate text-xs font-medium text-title">
                  {room.departure.guest.fullName}
                  {departureTime ? (
                    <span className="ml-1.5 font-normal text-muted-foreground tabular-nums">
                      · Checkout {departureTime}
                    </span>
                  ) : null}
                </p>
                {isConfirmedVacant ? (
                  <p className="text-[11px] text-success">
                    {vacancyConfirmedTime
                      ? `Confirmed vacant at ${vacancyConfirmedTime}`
                      : "Vacancy confirmed · unit ready for turnover release"}
                  </p>
                ) : isDepartureQueued ? (
                  <p className="text-[11px] text-warning">
                    Checkout queued on server · awaiting authoritative vacancy confirmation
                  </p>
                ) : null}
              </div>

              {showConfirmButton && departureId ? (
                <Button
                  type="button"
                  variant="brand"
                  size="sm"
                  disabled={isConfirmingDeparture || isDepartureQueued}
                  onClick={() => onConfirmDeparture(departureId, room.unit.resourceId)}
                  aria-label={`Confirm departed for ${room.departure.guest.fullName} in ${room.unit.name}`}
                >
                  {isConfirmingDeparture ? (
                    <Loader2Icon className="size-3.5 animate-spin" aria-hidden="true" />
                  ) : isDepartureQueued ? (
                    <ClockIcon className="size-3.5" aria-hidden="true" />
                  ) : (
                    <CheckIcon className="size-3.5" aria-hidden="true" />
                  )}
                  <span>
                    {isConfirmingDeparture ? "Confirming…" : "Confirm Departed"}
                  </span>
                </Button>
              ) : null}
            </div>

            {confirmError ? (
              <div
                role="alert"
                className="flex items-start gap-1.5 rounded-md bg-destructive-muted px-2.5 py-1.5 text-xs text-destructive"
              >
                <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                <span>{confirmError}</span>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="flex items-center justify-between gap-2 rounded-lg bg-panel/60 px-2.5 py-2 ring-1 ring-border/50">
            <span className="text-xs text-muted-foreground">No departing stay today</span>
            <Badge variant={vacancyBadge.variant}>{vacancyBadge.label}</Badge>
          </div>
        )}

        {/* Arrival strip */}
        {room.arrival ? (
          <div className="flex flex-col justify-center gap-1.5 rounded-lg bg-panel/70 p-2.5 ring-1 ring-border/60">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0 space-y-0.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 text-[11px] font-medium uppercase tracking-wide text-faint">
                    <ArrowRightIcon className="size-3" aria-hidden="true" />
                    <span>Arrival</span>
                  </span>
                  {arrivalTime ? (
                    <span className="text-xs font-medium text-title tabular-nums">
                      Check-in {arrivalTime}
                    </span>
                  ) : null}
                </div>
                <p className="truncate text-xs font-medium text-title">
                  {room.arrival.guest.fullName}
                  {room.arrival.guest.composition.numberOfGuests > 0 ? (
                    <span className="ml-1.5 font-normal text-muted-foreground">
                      · {room.arrival.guest.composition.numberOfGuests}{" "}
                      {room.arrival.guest.composition.numberOfGuests === 1 ? "guest" : "guests"}
                    </span>
                  ) : null}
                </p>
              </div>

              {room.linkedCases.length > 0 && onSelectCase ? (
                <div className="flex flex-wrap items-center gap-1">
                  {room.linkedCases.map((linkedCase) => (
                    <Button
                      key={linkedCase.id}
                      type="button"
                      variant="outline"
                      size="xs"
                      onClick={() => onSelectCase(linkedCase.id)}
                      aria-label={`Open linked case ${linkedCase.id}: ${linkedCase.title}`}
                    >
                      <LinkIcon className="size-3" aria-hidden="true" />
                      <span>{linkedCase.id}</span>
                    </Button>
                  ))}
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      <div className="border-t border-border/60">
        {room.slots.length > 0 ? (
          <WorkSlotList slots={room.slots} city={room.city} onSelectCase={onSelectCase} />
        ) : (
          <p className="px-2 py-2 text-sm text-muted-foreground">No work scheduled today.</p>
        )}
      </div>
    </article>
  )
}

export function DayPlannerBuildingGrid({
  buildings,
  confirmingReservationId,
  confirmErrorByReservation,
  queuedCheckoutReservationIds,
  onConfirmDeparture,
  onSelectCase,
  onSelectUnitReplan,
  replanningUnitId = null,
}: DayPlannerBuildingGridProps) {
  if (buildings.length === 0) {
    return (
      <section
        aria-label="Building day planner"
        className="rounded-xl bg-panel p-6 text-center ring-1 ring-border/60"
      >
        <p className="text-sm font-medium text-title">No buildings match the current filters</p>
        <p className="mt-1 text-xs text-muted-foreground">
          Adjust the city or readiness filter to inspect same-day turnovers and work slots.
        </p>
      </section>
    )
  }

  return (
    <div className="flex flex-col gap-5">
      {buildings.map((building) => (
        <section
          key={building.buildingKey}
          aria-label={`${building.buildingName} (${building.city})`}
          className="flex flex-col gap-3.5 rounded-xl bg-panel p-4 ring-1 ring-border/60 sm:p-5"
        >
          {/* Building Header */}
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex items-start gap-2.5">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-background text-title ring-1 ring-border/60">
                <HouseIcon className="size-4" aria-hidden="true" />
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-semibold tracking-tight text-title">
                    {building.buildingName}
                  </h3>
                  <Badge variant="outline">{building.city}</Badge>
                  <span className="text-xs text-faint">
                    {building.rooms.length}{" "}
                    {building.rooms.length === 1 ? "unit" : "units"}
                  </span>
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {building.plannedSlotCount} planned{" "}
                  {building.plannedSlotCount === 1 ? "slot" : "slots"} ·{" "}
                  {building.releasedOrAssignedCount} active/dispatched
                </p>
              </div>
            </div>

            {/* Key KPI pills */}
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-1.5 rounded-lg bg-background px-2.5 py-1 text-xs ring-1 ring-border/60">
                <span className="text-muted-foreground">Same-day turnovers</span>
                <span className="font-semibold text-title tabular-nums">
                  {building.sameDayTurnovers}
                </span>
              </div>
              <div className="flex items-center gap-1.5 rounded-lg bg-background px-2.5 py-1 text-xs ring-1 ring-border/60">
                <span className="text-muted-foreground">Confirmed vacant</span>
                <span className="font-semibold text-title tabular-nums">
                  {building.confirmedVacantCount}
                </span>
              </div>
              <div className="flex items-center gap-1.5 rounded-lg bg-background px-2.5 py-1 text-xs ring-1 ring-border/60">
                <span className="text-muted-foreground">Ready for arrival</span>
                <span className="font-semibold text-success tabular-nums">
                  {building.readyForArrivalCount}
                </span>
              </div>
              {building.atRiskCount > 0 ? (
                <Badge variant="warning" className="tabular-nums">
                  {building.atRiskCount} at risk
                </Badge>
              ) : null}
            </div>
          </div>

          {/* Room rows */}
          <div className="flex flex-col gap-3">
            {building.rooms.map((room) => (
              <RoomPlannerRow
                key={room.unit.resourceId}
                room={room}
                confirmingReservationId={confirmingReservationId}
                confirmErrorByReservation={confirmErrorByReservation}
                queuedCheckoutReservationIds={queuedCheckoutReservationIds}
                onConfirmDeparture={onConfirmDeparture}
                onSelectCase={onSelectCase}
                onSelectUnitReplan={onSelectUnitReplan}
                replanningUnitId={replanningUnitId}
              />
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}
