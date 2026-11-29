import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  CameraIcon,
  CheckIcon,
  CircleCheckIcon,
  ClockIcon,
  HouseIcon,
  LinkIcon,
  Loader2Icon,
  LogOutIcon,
  RefreshIcon,
  TriangleAlertIcon,
  UserIcon,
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
  asOfLabel?: string | null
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

const SLOT_STAGE_META: Record<
  SlotDispatchStage,
  {
    label: string
    variant: BadgeVariant
    cardClass: string
    note?: string
  }
> = {
  planned_slot: {
    label: "Planned slot",
    variant: "outline",
    cardClass: "border border-dashed border-border bg-background/60",
    note: "Preplanned window · awaiting release/vacancy",
  },
  released: {
    label: "Released · Offered",
    variant: "warning",
    cardClass: "border border-warning/45 bg-warning/5",
  },
  assigned: {
    label: "Assigned",
    variant: "secondary",
    cardClass: "border border-border bg-background shadow-xs",
  },
  pinned: {
    label: "In Progress · Pinned",
    variant: "brand",
    cardClass: "border border-primary/40 bg-background ring-1 ring-primary/20",
  },
  awaiting_proof: {
    label: "Awaiting proof",
    variant: "warning",
    cardClass: "border border-warning/50 bg-warning/10",
  },
  blocked: {
    label: "Blocked",
    variant: "destructive",
    cardClass: "border border-destructive/40 bg-destructive-muted/40",
  },
  completed: {
    label: "Complete",
    variant: "success",
    cardClass: "border border-success/35 bg-success/5",
  },
}

const WORK_KIND_META: Record<
  PlannerWorkSlot["kind"],
  { label: string; variant: BadgeVariant }
> = {
  repair: { label: "Repair", variant: "warning" },
  turnover: { label: "Turnover Clean", variant: "secondary" },
  prearrival: { label: "Pre-Arrival", variant: "outline" },
  neglected_work: { label: "Aged Task", variant: "destructive" },
  handover: { label: "Handover", variant: "outline" },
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

function formatFloorLabel(floor: number): string {
  if (floor === 0) return "Ground floor"
  return `Floor ${floor}`
}

function formatBedroomsLabel(bedrooms: number): string {
  return bedrooms === 0 ? "Studio" : `${bedrooms} BR`
}

function formatProofType(proofType: string): string {
  return proofType
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase())
}

function formatCheckInDeadline(room: PlannerRoomRow): string | null {
  if (room.checkInDeadlineLabel) {
    const label = room.checkInDeadlineLabel.trim()
    if (!label) return null
    return label.toLowerCase().includes("check-in") ? label : `Check-in ${label}`
  }
  const arrivalTime = formatClockTime(room.arrival?.checkInTime, room.city)
  return arrivalTime ? `Check-in ${arrivalTime}` : null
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

function DependencyPill({
  dependency,
  slotStage,
}: {
  dependency: DependencyLink
  slotStage: SlotDispatchStage
}) {
  const kindLabel = DEPENDENCY_KIND_LABELS[dependency.kind] ?? "Task"
  const isWaitingOnProof =
    !dependency.satisfied &&
    (dependency.status === "awaiting_proof" || dependency.status === "done_claimed")
  const isHardBlocked =
    !dependency.satisfied &&
    (dependency.status === "blocked" || slotStage === "blocked")

  const variant: BadgeVariant = dependency.satisfied
    ? "success"
    : isHardBlocked
      ? "destructive"
      : "warning"

  const suffix = dependency.satisfied
    ? " · Ready"
    : isWaitingOnProof
      ? " · Waiting on proof"
      : " · Pending"

  return (
    <Badge
      variant={variant}
      className="max-w-full gap-1 font-medium"
      title={`${dependency.title} (${dependency.status})`}
    >
      {dependency.satisfied ? (
        <CheckIcon className="size-3 shrink-0" aria-hidden="true" />
      ) : (
        <TriangleAlertIcon className="size-3 shrink-0" aria-hidden="true" />
      )}
      <span className="truncate">
        Depends on #{dependency.ticketId} ({kindLabel}){suffix}
      </span>
    </Badge>
  )
}

function WorkSlotCard({
  slot,
  city,
  onSelectCase,
}: {
  slot: PlannerWorkSlot
  city?: string | null
  onSelectCase?: (caseId: string) => void
}) {
  const displayCity = slot.sourcePlanItem?.city ?? city
  const stageMeta = SLOT_STAGE_META[slot.stage] ?? SLOT_STAGE_META.planned_slot
  const kindMeta = WORK_KIND_META[slot.kind] ?? WORK_KIND_META.turnover
  const plannedRange = formatTimeRange(slot.plannedStart, slot.plannedEnd, displayCity)
  const windowRange = formatTimeRange(slot.windowStart, slot.windowEnd, displayCity)
  const slotReadyAt = formatClockTime(slot.readyAt, displayCity)
  const assigneeLabel = formatAssigneeLabel(slot)
  const isUnassigned = assigneeLabel === "Unassigned"

  return (
    <div
      data-slot-stage={slot.stage}
      data-ticket-id={slot.ticketId ?? ""}
      className={cn(
        "flex flex-col gap-2 rounded-lg p-3 transition-colors",
        stageMeta.cardClass
      )}
    >
      {/* Top row: Kind + Stage + Ticket/Case ref */}
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={kindMeta.variant}>{kindMeta.label}</Badge>
          <Badge variant={stageMeta.variant}>{stageMeta.label}</Badge>
          {slot.isArrivalCritical && slot.stage !== "completed" ? (
            <Badge variant="outline" className="border-warning/40 text-warning">
              Arrival critical
            </Badge>
          ) : null}
        </div>
        <div className="flex items-center gap-2 text-xs text-faint">
          {slot.ticketId !== null ? (
            <span className="font-mono tabular-nums">#{slot.ticketId}</span>
          ) : null}
          {slot.caseId && onSelectCase ? (
            <button
              type="button"
              onClick={() => onSelectCase(slot.caseId as string)}
              className="inline-flex items-center gap-1 rounded px-1 py-0.5 font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-title focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
              aria-label={`Open linked case ${slot.caseId}`}
            >
              <LinkIcon className="size-3" aria-hidden="true" />
              <span>{slot.caseId}</span>
            </button>
          ) : null}
        </div>
      </div>

      {/* Title & preplanned note */}
      <div className="space-y-0.5">
        <p className="text-sm font-medium leading-snug text-title">{slot.title}</p>
        {stageMeta.note ? (
          <p className="text-xs text-muted-foreground">{stageMeta.note}</p>
        ) : null}
      </div>

      {/* Dependencies */}
      {slot.dependsOn.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {slot.dependsOn.map((dep) => (
            <DependencyPill
              key={`${slot.id}-dep-${dep.ticketId}`}
              dependency={dep}
              slotStage={slot.stage}
            />
          ))}
        </div>
      ) : null}

      {/* Metadata strip: schedule, assignee, proof */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted-foreground">
        {plannedRange ? (
          <span className="inline-flex items-center gap-1 font-medium text-title tabular-nums">
            <ClockIcon className="size-3.5 text-faint" aria-hidden="true" />
            <span>{plannedRange}</span>
            {slot.durationMinutes ? (
              <span className="font-normal text-faint">({slot.durationMinutes}m)</span>
            ) : null}
          </span>
        ) : windowRange ? (
          <span className="inline-flex items-center gap-1 tabular-nums">
            <ClockIcon className="size-3.5 text-faint" aria-hidden="true" />
            <span>Window {windowRange}</span>
          </span>
        ) : null}

        {plannedRange && windowRange && windowRange !== plannedRange ? (
          <span className="text-faint tabular-nums">Window {windowRange}</span>
        ) : null}

        <span
          className={cn(
            "inline-flex items-center gap-1",
            isUnassigned ? "text-faint italic" : "text-muted-foreground"
          )}
        >
          <UserIcon className="size-3.5 text-faint" aria-hidden="true" />
          <span>{assigneeLabel}</span>
        </span>

        {slotReadyAt ? (
          <span className="inline-flex items-center gap-1 font-medium text-success tabular-nums">
            <CircleCheckIcon className="size-3.5" aria-hidden="true" />
            <span>Ready by {slotReadyAt}</span>
          </span>
        ) : null}

        {slot.proofType ? (
          <span
            className={cn(
              "inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[11px] font-medium",
              slot.hasProof
                ? "bg-success-muted text-success"
                : "bg-panel text-muted-foreground ring-1 ring-border/60"
            )}
          >
            {slot.hasProof ? (
              <CircleCheckIcon className="size-3" aria-hidden="true" />
            ) : (
              <CameraIcon className="size-3" aria-hidden="true" />
            )}
            <span>
              {slot.hasProof ? "Proof verified" : `Proof: ${formatProofType(slot.proofType)}`}
            </span>
          </span>
        ) : null}
      </div>

      {/* Reason & reasonCode if present */}
      {slot.reason || slot.reasonCode ? (
        <div
          className={cn(
            "flex flex-wrap items-baseline gap-1.5 rounded-md px-2 py-1 text-xs leading-relaxed",
            slot.stage === "blocked"
              ? "bg-destructive/10 text-destructive"
              : slot.stage === "awaiting_proof" || slot.stage === "released"
                ? "bg-warning-muted/60 text-warning"
                : "bg-panel/80 text-muted-foreground"
          )}
        >
          {slot.reasonCode ? (
            <span className="rounded bg-background/75 px-1.5 py-0.5 font-mono text-[10px] font-medium tracking-wide uppercase ring-1 ring-current/20">
              {slot.reasonCode}
            </span>
          ) : null}
          {slot.reason ? <span>{slot.reason}</span> : null}
        </div>
      ) : null}
    </div>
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
            <span className="text-xs text-faint">
              {formatFloorLabel(room.unit.floor)} · {formatBedroomsLabel(room.unit.bedrooms)}
              {room.unit.locationInBuilding ? ` · ${room.unit.locationInBuilding}` : ""}
            </span>
            <Badge variant={readinessMeta.variant} className="gap-1.5">
              <span
                className={cn("size-1.5 rounded-full", readinessMeta.dotClass)}
                aria-hidden="true"
              />
              <span>{readinessMeta.label}</span>
            </Badge>
            {deadlineLabel ? (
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

          {room.readinessSummary ? (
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

      {/* Dependency & Work Slots Timeline */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-faint">
              Work slots ({room.slots.length})
            </span>
            {room.hasRepairBeforeCleanDependency ? (
              <Badge
                variant={room.hasUnmetDependency ? "warning" : "success"}
                className="gap-1"
              >
                {room.hasUnmetDependency ? (
                  <TriangleAlertIcon className="size-3" aria-hidden="true" />
                ) : (
                  <CircleCheckIcon className="size-3" aria-hidden="true" />
                )}
                <span>
                  {room.hasUnmetDependency
                    ? "Repair before clean · gate active"
                    : "Repair before clean · gate cleared"}
                </span>
              </Badge>
            ) : null}
          </div>
        </div>

        {room.slots.length > 0 ? (
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
            {room.slots.map((slot) => (
              <WorkSlotCard
                key={slot.id}
                slot={slot}
                city={room.city}
                onSelectCase={onSelectCase}
              />
            ))}
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-border/70 bg-panel/40 px-3 py-2.5 text-xs text-muted-foreground">
            No work slots scheduled for this unit today.
          </div>
        )}
      </div>
    </article>
  )
}

function DispatchStageLegend() {
  return (
    <div
      aria-label="Work slot stage legend"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg bg-background/80 px-3 py-2 text-xs text-muted-foreground ring-1 ring-border/50"
    >
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="inline-block h-3.5 w-6 rounded border border-dashed border-border bg-background/60"
        />
        <span>
          <strong className="font-medium text-title">Planned Slot</strong> — preplanned window,
          not yet released
        </span>
      </div>
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="inline-block h-3.5 w-6 rounded border border-primary/40 bg-background ring-1 ring-primary/20"
        />
        <span>
          <strong className="font-medium text-title">Released / Assigned / Pinned</strong> — solid
          surface, actively dispatched
        </span>
      </div>
    </div>
  )
}

export function DayPlannerBuildingGrid({
  buildings,
  asOfLabel,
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
      {asOfLabel ? (
        <div className="flex items-center justify-end text-xs text-faint">
          <span>Plan snapshot as of {asOfLabel}</span>
        </div>
      ) : null}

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

          {/* Planned vs Released/Assigned Legend */}
          <DispatchStageLegend />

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
