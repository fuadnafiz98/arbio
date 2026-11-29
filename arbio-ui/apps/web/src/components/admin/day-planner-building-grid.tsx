import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  CameraIcon,
  CheckIcon,
  CircleCheckIcon,
  ClipboardIcon,
  ClockIcon,
  HistoryIcon,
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
    dotClass: string
    note?: string
  }
> = {
  planned_slot: {
    label: "Planned slot",
    variant: "outline",
    cardClass: "border-2 border-dashed border-border bg-panel/45",
    dotClass: "bg-faint",
    note: "Preplanned window · awaiting release/vacancy",
  },
  released: {
    label: "Released · Offered",
    variant: "warning",
    cardClass: "border border-solid border-warning/55 bg-warning/8 shadow-xs",
    dotClass: "bg-warning",
  },
  assigned: {
    label: "Assigned",
    variant: "secondary",
    cardClass: "border border-solid border-border bg-background shadow-xs",
    dotClass: "bg-foreground/70",
  },
  pinned: {
    label: "In Progress · Pinned",
    variant: "brand",
    cardClass:
      "border-2 border-solid border-primary/50 bg-background shadow-sm ring-1 ring-primary/20",
    dotClass: "bg-brand",
  },
  awaiting_proof: {
    label: "Awaiting proof",
    variant: "warning",
    cardClass: "border border-solid border-warning/60 bg-warning/10 shadow-xs",
    dotClass: "bg-warning",
  },
  blocked: {
    label: "Blocked",
    variant: "destructive",
    cardClass: "border border-solid border-destructive/50 bg-destructive-muted/45",
    dotClass: "bg-destructive",
  },
  completed: {
    label: "Complete",
    variant: "success",
    cardClass: "border border-solid border-success/45 bg-success/8",
    dotClass: "bg-success",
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

function formatMinutesDelta(
  fromIso: string | null | undefined,
  toIso: string | null | undefined
): string | null {
  if (!fromIso || !toIso) return null
  const fromMs = Date.parse(fromIso)
  const toMs = Date.parse(toIso)
  if (Number.isNaN(fromMs) || Number.isNaN(toMs)) return null
  const diffMinutes = Math.round((toMs - fromMs) / 60000)
  if (diffMinutes === 0) return null
  const absMinutes = Math.abs(diffMinutes)
  const hours = Math.floor(absMinutes / 60)
  const mins = absMinutes % 60
  const amount =
    hours > 0 && mins > 0
      ? `${hours}h ${mins}m`
      : hours > 0
        ? `${hours}h`
        : `${mins}m`
  return diffMinutes > 0 ? `+${amount} later` : `-${amount} earlier`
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

  const label = dependency.satisfied
    ? `Dep #${dependency.ticketId} (${kindLabel}) proven`
    : isWaitingOnProof
      ? `Waits for #${dependency.ticketId} (${kindLabel}) · proof`
      : `Waits for #${dependency.ticketId} (${kindLabel})`

  return (
    <Badge
      variant={variant}
      className="h-auto max-w-full gap-1 whitespace-normal py-0.5 text-left font-medium leading-tight"
      title={`${dependency.title} (${dependency.status})`}
    >
      {dependency.satisfied ? (
        <CheckIcon className="size-3 shrink-0" aria-hidden="true" />
      ) : isWaitingOnProof ? (
        <CameraIcon className="size-3 shrink-0" aria-hidden="true" />
      ) : (
        <TriangleAlertIcon className="size-3 shrink-0" aria-hidden="true" />
      )}
      <span className="break-words">{label}</span>
    </Badge>
  )
}

function WorkSlotCard({
  slot,
  city,
  onSelectCase,
  stepIndex,
  totalSteps,
  unlocksTicketIds = [],
}: {
  slot: PlannerWorkSlot
  city?: string | null
  onSelectCase?: (caseId: string) => void
  stepIndex?: number
  totalSteps?: number
  unlocksTicketIds?: number[]
}) {
  const displayCity = slot.sourcePlanItem?.city ?? city
  const stageMeta = SLOT_STAGE_META[slot.stage] ?? SLOT_STAGE_META.planned_slot
  const kindMeta = WORK_KIND_META[slot.kind] ?? WORK_KIND_META.turnover
  const plannedRange = formatTimeRange(slot.plannedStart, slot.plannedEnd, displayCity)
  const windowRange = formatTimeRange(slot.windowStart, slot.windowEnd, displayCity)
  const jobScheduledClock = formatClockTime(slot.sourceJob?.scheduledTime, displayCity)
  const plannedStartClock = formatClockTime(slot.plannedStart, displayCity)
  const slotReadyAt = formatClockTime(slot.readyAt, displayCity)
  const assigneeLabel = formatAssigneeLabel(slot)
  const isUnassigned = assigneeLabel === "Unassigned"

  const hasWindowToPlannedDiff = Boolean(
    plannedRange && windowRange && plannedRange !== windowRange
  )
  const hasJobStartDiff = Boolean(
    !hasWindowToPlannedDiff &&
      jobScheduledClock &&
      plannedStartClock &&
      jobScheduledClock !== plannedStartClock
  )
  const hasScheduleDiff = hasWindowToPlannedDiff || hasJobStartDiff
  const startDeltaLabel = hasWindowToPlannedDiff
    ? formatMinutesDelta(slot.windowStart, slot.plannedStart)
    : null
  const reassignmentBefore = extractReassignmentBeforeLabel(slot, assigneeLabel)

  const { notes: scopeNotes, uncheckedChecklist } = extractSlotScopeNotes(slot)
  const planReason = (slot.sourcePlanItem?.reason ?? slot.reason ?? "").trim() || null
  const planReasonAlreadyInScope = Boolean(
    planReason &&
      scopeNotes.some(
        (note) => normalizeComparableText(note) === normalizeComparableText(planReason)
      )
  )
  const displayReason = planReasonAlreadyInScope ? null : planReason
  const showReasonBlock = Boolean(displayReason || slot.reasonCode)

  const isLockWorkReview = slot.sourceTicket?.kind === "lock_work_review"
  const isOnHoldTicket = slot.ticketStatus.trim().toLowerCase() === "on_hold"
  const hasReoffer = Boolean(slot.offerGeneration && slot.offerGeneration > 1)

  return (
    <div
      data-slot-stage={slot.stage}
      data-ticket-id={slot.ticketId ?? ""}
      className={cn(
        "flex min-w-0 flex-col gap-2 rounded-lg p-3 transition-colors",
        stageMeta.cardClass
      )}
    >
      {/* Top row: Step + Kind + Stage + Ticket/Case ref */}
      <div className="flex flex-wrap items-start justify-between gap-1.5">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          {stepIndex != null && totalSteps != null && totalSteps > 1 ? (
            <span className="inline-flex items-center rounded-md bg-panel px-1.5 py-0.5 font-mono text-[10px] font-semibold text-muted-foreground tabular-nums ring-1 ring-border/70">
              {stepIndex}/{totalSteps}
            </span>
          ) : null}
          <Badge variant={kindMeta.variant}>{kindMeta.label}</Badge>
          <Badge variant={stageMeta.variant}>{stageMeta.label}</Badge>
          {isLockWorkReview ? (
            <Badge variant="outline" className="border-primary/40 text-title">
              Lock review
            </Badge>
          ) : null}
          {isOnHoldTicket && slot.stage !== "completed" ? (
            <Badge variant="warning">On hold</Badge>
          ) : null}
          {slot.isArrivalCritical && slot.stage !== "completed" ? (
            <Badge variant="outline" className="border-warning/40 text-warning">
              Arrival critical
            </Badge>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-2 text-xs text-faint">
          {slot.ticketId !== null ? (
            <span className="font-mono font-medium tabular-nums">#{slot.ticketId}</span>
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
      <div className="min-w-0 space-y-0.5">
        <p className="break-words text-sm font-medium leading-snug text-title">{slot.title}</p>
        {stageMeta.note ? (
          <p className="text-xs text-muted-foreground">{stageMeta.note}</p>
        ) : null}
      </div>

      {/* Dependencies & downstream unlocks */}
      {slot.dependsOn.length > 0 || unlocksTicketIds.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {slot.dependsOn.map((dep) => (
            <DependencyPill
              key={`${slot.id}-dep-${dep.ticketId}`}
              dependency={dep}
              slotStage={slot.stage}
            />
          ))}
          {unlocksTicketIds.map((targetId) => (
            <Badge
              key={`${slot.id}-unlocks-${targetId}`}
              variant="outline"
              className="gap-1 font-normal text-muted-foreground"
            >
              <ArrowRightIcon className="size-3 shrink-0" aria-hidden="true" />
              <span className="tabular-nums">Unlocks #{targetId}</span>
            </Badge>
          ))}
        </div>
      ) : null}

      {/* Before -> After schedule diff when planned slot shifted from its window */}
      {hasScheduleDiff ? (
        <div
          data-slot-diff="schedule"
          className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border border-primary/25 bg-primary/5 px-2.5 py-1.5 text-xs"
        >
          <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-title">
            <HistoryIcon className="size-3 text-primary" aria-hidden="true" />
            <span>Before → After</span>
          </span>
          {hasWindowToPlannedDiff ? (
            <span className="inline-flex flex-wrap items-center gap-1.5 tabular-nums">
              <span className="text-muted-foreground line-through">Window {windowRange}</span>
              <ArrowRightIcon className="size-3 shrink-0 text-faint" aria-hidden="true" />
              <span className="font-semibold text-title">{plannedRange}</span>
              {slot.durationMinutes ? (
                <span className="text-faint">({slot.durationMinutes}m)</span>
              ) : null}
            </span>
          ) : (
            <span className="inline-flex flex-wrap items-center gap-1.5 tabular-nums">
              <span className="text-muted-foreground line-through">Scheduled {jobScheduledClock}</span>
              <ArrowRightIcon className="size-3 shrink-0 text-faint" aria-hidden="true" />
              <span className="font-semibold text-title">{plannedRange ?? plannedStartClock}</span>
            </span>
          )}
          {startDeltaLabel ? (
            <Badge variant="outline" className="border-primary/35 font-mono text-[10px] tabular-nums">
              {startDeltaLabel}
            </Badge>
          ) : null}
        </div>
      ) : null}

      {/* Before -> After reassignment diff when assignee changed */}
      {reassignmentBefore ? (
        <div
          data-slot-diff="assignment"
          className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-md border border-warning/35 bg-warning/8 px-2.5 py-1 text-xs"
        >
          <span className="text-[11px] font-semibold text-warning">Reassigned</span>
          <span className="text-muted-foreground line-through">{reassignmentBefore}</span>
          <ArrowRightIcon className="size-3 shrink-0 text-faint" aria-hidden="true" />
          <span className="font-medium text-title">{assigneeLabel}</span>
        </div>
      ) : null}

      {/* Metadata strip: schedule, assignee, proof */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted-foreground">
        {!hasScheduleDiff ? (
          plannedRange ? (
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
              {slot.durationMinutes ? (
                <span className="text-faint">({slot.durationMinutes}m)</span>
              ) : null}
            </span>
          ) : null
        ) : null}

        <span
          className={cn(
            "inline-flex items-center gap-1",
            isUnassigned ? "text-faint italic" : "text-muted-foreground"
          )}
        >
          <UserIcon className="size-3.5 shrink-0 text-faint" aria-hidden="true" />
          <span className="break-words">{assigneeLabel}</span>
          {hasReoffer ? (
            <span className="rounded bg-panel px-1 py-0.5 font-mono text-[10px] text-faint ring-1 ring-border/60">
              Offer #{slot.offerGeneration}
            </span>
          ) : null}
        </span>

        {slotReadyAt ? (
          <span className="inline-flex items-center gap-1 font-medium text-success tabular-nums">
            <CircleCheckIcon className="size-3.5 shrink-0" aria-hidden="true" />
            <span>Ready by {slotReadyAt}</span>
          </span>
        ) : null}

        {slot.proofType ? (
          <span
            className={cn(
              "inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[11px] font-medium",
              slot.stage === "completed" && slot.hasProof
                ? "bg-success-muted text-success"
                : "bg-panel text-muted-foreground ring-1 ring-border/60"
            )}
          >
            {slot.stage === "completed" && slot.hasProof ? (
              <CircleCheckIcon className="size-3 shrink-0" aria-hidden="true" />
            ) : (
              <CameraIcon className="size-3 shrink-0" aria-hidden="true" />
            )}
            <span>
              {slot.stage === "completed" && slot.hasProof
                ? "Proof verified"
                : `Proof: ${formatProofType(slot.proofType)}`}
            </span>
          </span>
        ) : null}
      </div>

      {/* Updated scope / job notes / checklist instructions */}
      {scopeNotes.length > 0 || uncheckedChecklist.length > 0 ? (
        <div
          data-slot-scope="notes"
          className="space-y-1 rounded-md border-l-2 border-primary/55 bg-panel/75 px-2.5 py-1.5 text-xs leading-relaxed text-foreground"
        >
          <div className="flex items-center gap-1 text-[11px] font-semibold text-title">
            <ClipboardIcon className="size-3 shrink-0 text-primary" aria-hidden="true" />
            <span>Updated scope &amp; notes</span>
          </div>
          {scopeNotes.map((note, idx) => (
            <p key={`${slot.id}-note-${idx}`} className="whitespace-pre-line break-words text-foreground">
              {note}
            </p>
          ))}
          {uncheckedChecklist.length > 0 ? (
            <ul className="list-disc space-y-0.5 pl-4 text-[11px] text-muted-foreground">
              {uncheckedChecklist.slice(0, 3).map((item, idx) => (
                <li key={`${slot.id}-chk-${idx}`} className="break-words">
                  {item}
                </li>
              ))}
              {uncheckedChecklist.length > 3 ? (
                <li className="text-faint">
                  +{uncheckedChecklist.length - 3} more checklist{" "}
                  {uncheckedChecklist.length - 3 === 1 ? "item" : "items"}
                </li>
              ) : null}
            </ul>
          ) : null}
        </div>
      ) : null}

      {/* Reason & reasonCode if present */}
      {showReasonBlock ? (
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
          {displayReason ? <span className="break-words">{displayReason}</span> : null}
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

  // Map upstream ticket -> downstream ticket IDs within this room so connected sequences are clear
  const unlocksByTicketId = new Map<number, number[]>()
  for (const slot of room.slots) {
    if (slot.ticketId == null) continue
    for (const dep of slot.dependsOn) {
      const existing = unlocksByTicketId.get(dep.ticketId) ?? []
      if (!existing.includes(slot.ticketId)) {
        existing.push(slot.ticketId)
        unlocksByTicketId.set(dep.ticketId, existing)
      }
    }
  }
  const hasConnectedChain =
    room.slots.length > 1 && room.slots.some((slot) => slot.dependsOn.length > 0)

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

        {hasConnectedChain ? (
          <div
            aria-label="Connected work sequence"
            className="flex flex-wrap items-center gap-1.5 rounded-lg bg-panel/65 px-2.5 py-1.5 text-[11px] ring-1 ring-border/55"
          >
            <span className="font-semibold uppercase tracking-wide text-faint">Sequence</span>
            {room.slots.map((slot, idx) => {
              const stageMeta = SLOT_STAGE_META[slot.stage] ?? SLOT_STAGE_META.planned_slot
              const kindMeta = WORK_KIND_META[slot.kind] ?? WORK_KIND_META.turnover
              const range =
                formatTimeRange(slot.plannedStart, slot.plannedEnd, room.city) ??
                formatTimeRange(slot.windowStart, slot.windowEnd, room.city)
              return (
                <span key={`${slot.id}-chain`} className="inline-flex items-center gap-1.5">
                  {idx > 0 ? (
                    <ArrowRightIcon className="size-3 shrink-0 text-faint" aria-hidden="true" />
                  ) : null}
                  <span className="inline-flex items-center gap-1 rounded-md bg-background px-1.5 py-0.5 text-title ring-1 ring-border/60">
                    <span
                      className={cn("size-1.5 shrink-0 rounded-full", stageMeta.dotClass)}
                      aria-hidden="true"
                    />
                    {slot.ticketId != null ? (
                      <span className="font-mono text-[10px] text-muted-foreground tabular-nums">
                        #{slot.ticketId}
                      </span>
                    ) : null}
                    <span className="font-medium">{kindMeta.label}</span>
                    {range ? (
                      <span className="font-mono text-[10px] text-faint tabular-nums">
                        {range}
                      </span>
                    ) : null}
                  </span>
                </span>
              )
            })}
          </div>
        ) : null}

        {room.slots.length > 0 ? (
          <div
            className={cn(
              "grid grid-cols-1 gap-2.5",
              room.slots.length > 1 ? "lg:grid-cols-2" : ""
            )}
          >
            {room.slots.map((slot, idx) => (
              <WorkSlotCard
                key={slot.id}
                slot={slot}
                city={room.city}
                onSelectCase={onSelectCase}
                stepIndex={hasConnectedChain ? idx + 1 : undefined}
                totalSteps={hasConnectedChain ? room.slots.length : undefined}
                unlocksTicketIds={
                  slot.ticketId != null ? (unlocksByTicketId.get(slot.ticketId) ?? []) : []
                }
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
          className="inline-block h-3.5 w-6 rounded border-2 border-dashed border-border bg-panel/45"
        />
        <span>
          <strong className="font-medium text-title">Planned Slot</strong> — dashed, preplanned
          window awaiting release
        </span>
      </div>
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="inline-block h-3.5 w-6 rounded border-2 border-solid border-primary/50 bg-background ring-1 ring-primary/20"
        />
        <span>
          <strong className="font-medium text-title">Released / Assigned / Pinned</strong> — solid
          border, actively dispatched
        </span>
      </div>
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="inline-flex items-center rounded border border-primary/30 bg-primary/8 px-1.5 py-0.5 font-mono text-[10px] font-medium text-title"
        >
          Before → After
        </span>
        <span>Shifted schedule or revised scope shown inline</span>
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
