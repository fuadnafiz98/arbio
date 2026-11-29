import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import {
  BoltIcon,
  CircleCheckIcon,
  ClockIcon,
  HistoryIcon,
  TriangleAlertIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { cn } from "@workspace/ui/lib/utils"

import type {
  OperationsPlanRun,
  PlannerWorkSlot,
  PlannerWorkerSummary,
  SlotDispatchStage,
} from "@/lib/peak-season-types"

export interface DayPlannerWorkerRailProps {
  workers: PlannerWorkerSummary[]
  runs: OperationsPlanRun[]
  asOf?: string | null
  loading?: boolean
}

type WorkerRole = PlannerWorkerSummary["role"]

const ROLE_GROUPS: {
  role: WorkerRole
  sectionLabel: string
  badgeLabel: string
}[] = [
  { role: "cleaner", sectionLabel: "Cleaners", badgeLabel: "Cleaner" },
  { role: "technician", sectionLabel: "Technicians", badgeLabel: "Technician" },
  { role: "vendor", sectionLabel: "Vendors", badgeLabel: "Vendor" },
]

const ROLE_BADGE_LABEL: Record<WorkerRole, string> = {
  cleaner: "Cleaner",
  technician: "Technician",
  vendor: "Vendor",
}

const SLOT_STAGE_META: Record<
  SlotDispatchStage,
  {
    label: string
    isPlanned: boolean
    chipClass: string
    tagClass: string
    dotClass: string
  }
> = {
  planned_slot: {
    label: "Planned",
    isPlanned: true,
    chipClass:
      "border border-dashed border-border/90 bg-panel/50 text-muted-foreground",
    tagClass:
      "border border-dashed border-border/80 bg-background/70 text-muted-foreground",
    dotClass: "border border-dashed border-muted-foreground/70 bg-transparent",
  },
  released: {
    label: "Released",
    isPlanned: false,
    chipClass:
      "border border-solid border-border bg-chip/70 text-title dark:bg-chip",
    tagClass: "bg-background text-title ring-1 ring-border/70",
    dotClass: "bg-title",
  },
  assigned: {
    label: "Assigned",
    isPlanned: false,
    chipClass:
      "border border-solid border-title/25 bg-chip text-title dark:bg-chip",
    tagClass: "bg-title text-background",
    dotClass: "bg-title",
  },
  pinned: {
    label: "Pinned",
    isPlanned: false,
    chipClass:
      "border border-solid border-title/35 bg-background text-title ring-1 ring-title/15",
    tagClass: "bg-title text-background",
    dotClass: "bg-success",
  },
  awaiting_proof: {
    label: "Awaiting proof",
    isPlanned: false,
    chipClass:
      "border border-solid border-warning/40 bg-warning-muted/40 text-title",
    tagClass: "bg-warning-muted text-warning",
    dotClass: "bg-warning",
  },
  blocked: {
    label: "Blocked",
    isPlanned: false,
    chipClass:
      "border border-solid border-destructive/40 bg-destructive-muted/40 text-title",
    tagClass: "bg-destructive-muted text-destructive",
    dotClass: "bg-destructive",
  },
  completed: {
    label: "Done",
    isPlanned: false,
    chipClass:
      "border border-solid border-success/35 bg-success-muted/35 text-title",
    tagClass: "bg-success-muted text-success",
    dotClass: "bg-success",
  },
}

const TRIGGER_LABELS: Record<string, string> = {
  checkout: "Checkout",
  departure: "Departure",
  time_off: "Time off",
  decline: "Decline",
  manual_replan: "Manual replan",
  replan: "Replan",
  booking: "Booking",
  arrival: "Arrival",
  fault: "Fault",
  decision: "Decision",
}

function formatTriggerLabel(trigger: string): string {
  const normalized = trigger.trim().toLowerCase()
  if (TRIGGER_LABELS[normalized]) return TRIGGER_LABELS[normalized]
  if (!normalized) return "Plan run"
  return normalized
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase())
}

function getTriggerBadgeVariant(
  trigger: string
): "secondary" | "warning" | "destructive" | "outline" {
  const normalized = trigger.trim().toLowerCase()
  if (normalized === "decline" || normalized === "time_off") return "warning"
  if (normalized === "fault" || normalized === "escalation") return "destructive"
  if (normalized === "manual_replan" || normalized === "replan") return "outline"
  return "secondary"
}

function getRunStatusMeta(status: string): {
  label: string
  variant: "success" | "warning" | "destructive" | "secondary" | "outline"
} {
  const normalized = status.trim().toLowerCase()
  if (
    normalized === "completed" ||
    normalized === "complete" ||
    normalized === "applied" ||
    normalized === "succeeded" ||
    normalized === "ok"
  ) {
    return { label: normalized === "ok" ? "OK" : capitalize(normalized), variant: "success" }
  }
  if (
    normalized === "failed" ||
    normalized === "error" ||
    normalized === "blocked"
  ) {
    return { label: capitalize(normalized), variant: "destructive" }
  }
  if (
    normalized === "running" ||
    normalized === "pending" ||
    normalized === "queued" ||
    normalized === "partial" ||
    normalized === "needs_review"
  ) {
    return { label: capitalize(normalized), variant: "warning" }
  }
  return { label: status ? capitalize(normalized) : "Recorded", variant: "secondary" }
}

function capitalize(value: string): string {
  const cleaned = value.replace(/[_-]+/g, " ").trim()
  if (!cleaned) return ""
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1)
}

function resolvePropertyTimeZone(city?: string | null): string {
  const normalized = (city ?? "").trim().toLowerCase()
  if (normalized === "vienna" || normalized === "wien") return "Europe/Vienna"
  return "Europe/Berlin"
}

function formatClockTime(iso: string | null | undefined, city?: string | null): string | null {
  if (!iso) return null
  const trimmed = iso.trim()
  if (!trimmed) return null

  // Preserve bare HH:mm reservation/schedule clock times directly
  const bareClock = /^(\d{1,2}:\d{2})(?::\d{2})?$/.exec(trimmed)
  if (bareClock) return bareClock[1] ?? null

  const date = new Date(trimmed)
  if (Number.isNaN(date.getTime())) {
    return trimmed
  }

  return new Intl.DateTimeFormat("de-DE", {
    timeZone: resolvePropertyTimeZone(city),
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date)
}

function formatShortTimestamp(iso: string | null | undefined, city?: string | null): string {
  if (!iso) return "—"
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return formatClockTime(iso, city) ?? iso
  }

  return new Intl.DateTimeFormat("en-GB", {
    timeZone: resolvePropertyTimeZone(city),
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date)
}

function formatSlotWindow(slot: PlannerWorkSlot): string {
  const start = formatClockTime(slot.plannedStart ?? slot.windowStart)
  const end = formatClockTime(slot.plannedEnd ?? slot.windowEnd)

  if (start && end) return `${start}–${end}`
  if (start && slot.durationMinutes) return `${start} (${slot.durationMinutes}m)`
  if (start) return start
  if (end) return `by ${end}`
  if (slot.durationMinutes) return `${slot.durationMinutes}m`
  return "Unscheduled"
}

function getSlotUnitLabel(slot: PlannerWorkSlot): string {
  return (
    slot.sourcePlanItem?.unit_name?.trim() ||
    slot.sourceTicket?.unit_name?.trim() ||
    slot.unitId
  )
}

function compareSlotsByTime(a: PlannerWorkSlot, b: PlannerWorkSlot): number {
  const aKey = a.plannedStart ?? a.windowStart ?? ""
  const bKey = b.plannedStart ?? b.windowStart ?? ""
  if (aKey && bKey && aKey !== bKey) return aKey.localeCompare(bKey)
  if (aKey && !bKey) return -1
  if (!aKey && bKey) return 1
  return a.title.localeCompare(b.title)
}

function getWorkerOrderedSlots(worker: PlannerWorkerSummary): PlannerWorkSlot[] {
  const seen = new Set<string>()
  const active = [...worker.assignedSlots].sort(compareSlotsByTime)
  const planned = [...worker.plannedSlots].sort(compareSlotsByTime)
  const combined: PlannerWorkSlot[] = []

  for (const slot of [...active, ...planned]) {
    if (seen.has(slot.id)) continue
    seen.add(slot.id)
    combined.push(slot)
  }

  return combined
}

function WorkerSlotChip({ slot }: { slot: PlannerWorkSlot }) {
  const meta = SLOT_STAGE_META[slot.stage] ?? SLOT_STAGE_META.planned_slot
  const timeWindow = formatSlotWindow(slot)
  const unitLabel = getSlotUnitLabel(slot)

  return (
    <li
      data-worker-slot-stage={slot.stage}
      className={cn(
        "rounded-md px-2.5 py-1.5 text-xs transition-colors",
        meta.chipClass
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex min-w-0 items-center gap-1.5 font-mono text-[11px] tabular-nums">
          <span
            aria-hidden="true"
            className={cn("size-1.5 shrink-0 rounded-full", meta.dotClass)}
          />
          <span className="truncate">{timeWindow}</span>
        </span>
        <span
          className={cn(
            "inline-flex shrink-0 items-center rounded-full px-1.5 py-0.5 text-[10px] leading-none font-medium",
            meta.tagClass
          )}
        >
          {meta.label}
        </span>
      </div>

      <div className="mt-1 flex items-baseline justify-between gap-2">
        <span
          className={cn(
            "truncate font-medium",
            meta.isPlanned ? "text-muted-foreground" : "text-title"
          )}
          title={`${unitLabel} — ${slot.title}`}
        >
          {unitLabel}
        </span>
        {slot.isArrivalCritical ? (
          <span className="shrink-0 font-mono text-[10px] text-warning">
            Arrival
          </span>
        ) : null}
      </div>

      <p
        className="truncate text-[11px] text-muted-foreground"
        title={slot.title}
      >
        {slot.title}
      </p>
    </li>
  )
}

function WorkerCard({ worker }: { worker: PlannerWorkerSummary }) {
  const orderedSlots = React.useMemo(
    () => getWorkerOrderedSlots(worker),
    [worker]
  )
  const unavailableReason = worker.unavailableReason?.trim() || null
  const showVendorSubtitle =
    Boolean(worker.vendorName?.trim()) &&
    worker.vendorName?.trim().toLowerCase() !== worker.name.trim().toLowerCase()

  return (
    <li className="rounded-lg bg-background p-3 ring-1 ring-border/60">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h4 className="truncate text-sm font-medium text-title">
            {worker.name}
          </h4>
          {showVendorSubtitle ? (
            <p className="truncate text-xs text-muted-foreground">
              {worker.vendorName}
            </p>
          ) : null}
        </div>
        <Badge variant="outline" className="shrink-0 text-[11px]">
          {ROLE_BADGE_LABEL[worker.role]}
        </Badge>
      </div>

      {unavailableReason ? (
        <div className="mt-2">
          <Badge
            variant="destructive"
            className="h-auto max-w-full justify-start gap-1.5 rounded-md px-2 py-1 text-[11px] leading-snug whitespace-normal"
          >
            <TriangleAlertIcon className="size-3 shrink-0" aria-hidden="true" />
            <span>Unavailable: {unavailableReason}</span>
          </Badge>
        </div>
      ) : null}

      <dl className="mt-2.5 grid grid-cols-3 gap-1.5 rounded-md bg-panel p-1.5 text-center">
        <div className="rounded bg-background px-1.5 py-1 ring-1 ring-border/50">
          <dt className="text-[10px] font-medium text-muted-foreground">
            Assigned / Active
          </dt>
          <dd
            className={cn(
              "mt-0.5 font-mono text-xs font-semibold tabular-nums",
              worker.assignedSlots.length > 0
                ? "text-title"
                : "text-muted-foreground"
            )}
          >
            {worker.assignedSlots.length}
          </dd>
        </div>

        <div className="rounded border border-dashed border-border/80 bg-panel/60 px-1.5 py-1">
          <dt className="text-[10px] font-medium text-muted-foreground">
            Planned Slots
          </dt>
          <dd className="mt-0.5 font-mono text-xs font-semibold text-muted-foreground tabular-nums">
            {worker.plannedSlots.length}
          </dd>
        </div>

        <div className="rounded bg-background px-1.5 py-1 ring-1 ring-border/50">
          <dt className="text-[10px] font-medium text-muted-foreground">
            Done
          </dt>
          <dd
            className={cn(
              "mt-0.5 font-mono text-xs font-semibold tabular-nums",
              worker.completedCount > 0
                ? "text-success"
                : "text-muted-foreground"
            )}
          >
            {worker.completedCount}
          </dd>
        </div>
      </dl>

      {worker.blockedCount > 0 ? (
        <p className="mt-1.5 flex items-center gap-1 font-mono text-[11px] text-destructive tabular-nums">
          <TriangleAlertIcon className="size-3 shrink-0" aria-hidden="true" />
          <span>
            {worker.blockedCount}{" "}
            {worker.blockedCount === 1 ? "blocked slot" : "blocked slots"}
          </span>
        </p>
      ) : null}

      {orderedSlots.length > 0 ? (
        <ul
          aria-label={`Allocated slots for ${worker.name}`}
          className="mt-2.5 space-y-1.5"
        >
          {orderedSlots.map((slot) => (
            <WorkerSlotChip key={slot.id} slot={slot} />
          ))}
        </ul>
      ) : (
        <p className="mt-2.5 rounded-md border border-dashed border-border/70 px-2.5 py-2 text-[11px] text-muted-foreground">
          No active or planned slots in this window.
        </p>
      )}
    </li>
  )
}

function WorkerRailSkeleton() {
  return (
    <div className="space-y-2.5" aria-busy="true" aria-label="Loading workers">
      {[0, 1].map((index) => (
        <div
          key={index}
          className="rounded-lg bg-background p-3 ring-1 ring-border/60"
        >
          <div className="flex items-center justify-between gap-2">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-5 w-16 rounded-full" />
          </div>
          <div className="mt-2.5 grid grid-cols-3 gap-1.5">
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-full" />
          </div>
          <div className="mt-2.5 space-y-1.5">
            <Skeleton className="h-12 w-full" />
          </div>
        </div>
      ))}
    </div>
  )
}

function RunLogSkeleton() {
  return (
    <div className="space-y-2" aria-busy="true" aria-label="Loading planner runs">
      {[0, 1].map((index) => (
        <div
          key={index}
          className="rounded-lg bg-background p-2.5 ring-1 ring-border/60"
        >
          <div className="flex items-center justify-between gap-2">
            <Skeleton className="h-5 w-24 rounded-full" />
            <Skeleton className="h-4 w-16" />
          </div>
          <Skeleton className="mt-2 h-3.5 w-full" />
        </div>
      ))}
    </div>
  )
}

export function DayPlannerWorkerRail({
  workers,
  runs,
  asOf,
  loading = false,
}: DayPlannerWorkerRailProps) {
  const workersHeadingId = React.useId()
  const runsHeadingId = React.useId()

  const groupedWorkers = React.useMemo(() => {
    return ROLE_GROUPS.map((group) => ({
      ...group,
      items: workers.filter((worker) => worker.role === group.role),
    })).filter((group) => group.items.length > 0)
  }, [workers])

  const totals = React.useMemo(() => {
    let assigned = 0
    let planned = 0
    let done = 0
    for (const worker of workers) {
      assigned += worker.assignedSlots.length
      planned += worker.plannedSlots.length
      done += worker.completedCount
    }
    return { assigned, planned, done }
  }, [workers])

  const sortedRuns = React.useMemo(() => {
    return [...runs].sort((a, b) => {
      const aTime = Date.parse(a.created_at)
      const bTime = Date.parse(b.created_at)
      if (!Number.isNaN(aTime) && !Number.isNaN(bTime) && aTime !== bTime) {
        return bTime - aTime
      }
      const lexical = b.created_at.localeCompare(a.created_at)
      if (lexical !== 0) return lexical
      return b.id - a.id
    })
  }, [runs])

  const asOfLabel = formatClockTime(asOf)

  return (
    <aside
      aria-label="Shared workers and allocation planner log"
      className="flex flex-col gap-4"
    >
      {/* Section 1: Shared Workers & Allocation Balance */}
      <section
        aria-labelledby={workersHeadingId}
        className="overflow-hidden rounded-xl bg-panel"
      >
        <div className="border-b border-border/60 px-3.5 py-3">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <h2
                id={workersHeadingId}
                className="flex items-center gap-1.5 text-sm font-semibold text-title"
              >
                <UsersIcon
                  className="size-4 shrink-0 text-muted-foreground"
                  aria-hidden="true"
                />
                <span className="truncate">Shared Workers & Allocation Balance</span>
              </h2>
              {asOfLabel ? (
                <p className="mt-0.5 flex items-center gap-1 font-mono text-[11px] text-muted-foreground tabular-nums">
                  <ClockIcon className="size-3 shrink-0" aria-hidden="true" />
                  <span>As of {asOfLabel}</span>
                </p>
              ) : null}
            </div>
            <Badge
              variant="secondary"
              className="shrink-0 font-mono text-[11px] tabular-nums"
            >
              {workers.length}
            </Badge>
          </div>

          {workers.length > 0 ? (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 text-[11px] text-muted-foreground">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="inline-flex items-center gap-1.5">
                  <span
                    aria-hidden="true"
                    className="inline-block h-2.5 w-3.5 rounded-xs border border-solid border-title/30 bg-chip"
                  />
                  <span>
                    Active{" "}
                    <strong className="font-mono font-semibold text-title tabular-nums">
                      {totals.assigned}
                    </strong>
                  </span>
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span
                    aria-hidden="true"
                    className="inline-block h-2.5 w-3.5 rounded-xs border border-dashed border-border bg-background"
                  />
                  <span>
                    Planned{" "}
                    <strong className="font-mono font-semibold text-title tabular-nums">
                      {totals.planned}
                    </strong>
                  </span>
                </span>
              </div>
              <span className="inline-flex items-center gap-1 font-mono tabular-nums">
                <CircleCheckIcon
                  className="size-3 text-success"
                  aria-hidden="true"
                />
                <span>{totals.done} done</span>
              </span>
            </div>
          ) : null}
        </div>

        <div className="p-3">
          {loading && workers.length === 0 ? (
            <WorkerRailSkeleton />
          ) : workers.length === 0 ? (
            <div className="rounded-lg bg-background px-3.5 py-6 text-center ring-1 ring-border/60">
              <p className="text-xs text-muted-foreground">
                No workers allocated for this plan window yet.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {groupedWorkers.map((group) => (
                <div key={group.role}>
                  <div className="mb-2 flex items-center justify-between px-0.5">
                    <h3 className="text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                      {group.sectionLabel}
                    </h3>
                    <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                      {group.items.length}
                    </span>
                  </div>
                  <ul
                    aria-label={group.sectionLabel}
                    className="space-y-2.5"
                  >
                    {group.items.map((worker) => (
                      <WorkerCard key={worker.key} worker={worker} />
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* Section 2: Allocation Runs & Replan Log */}
      <section
        aria-labelledby={runsHeadingId}
        className="overflow-hidden rounded-xl bg-panel"
      >
        <div className="flex items-center justify-between gap-2 border-b border-border/60 px-3.5 py-3">
          <h2
            id={runsHeadingId}
            className="flex items-center gap-1.5 text-sm font-semibold text-title"
          >
            <HistoryIcon
              className="size-4 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
            <span className="truncate">Allocation Runs & Replan Log</span>
          </h2>
          <Badge
            variant="secondary"
            className="shrink-0 font-mono text-[11px] tabular-nums"
          >
            {sortedRuns.length}
          </Badge>
        </div>

        <div className="p-3">
          {loading && sortedRuns.length === 0 ? (
            <RunLogSkeleton />
          ) : sortedRuns.length === 0 ? (
            <div className="rounded-lg bg-background px-3.5 py-6 text-center ring-1 ring-border/60">
              <p className="text-xs text-muted-foreground">
                No planner runs recorded yet — trigger a replan or confirm a
                departure.
              </p>
            </div>
          ) : (
            <ol
              aria-label="Recent allocation planner runs"
              className="space-y-2"
            >
              {sortedRuns.map((run) => {
                const statusMeta = getRunStatusMeta(run.status)
                const unitCount = run.unit_ids.length

                return (
                  <li
                    key={run.id}
                    className="rounded-lg bg-background p-2.5 ring-1 ring-border/60"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge
                          variant={getTriggerBadgeVariant(run.trigger)}
                          className="text-[11px]"
                        >
                          <BoltIcon className="size-3" aria-hidden="true" />
                          <span>{formatTriggerLabel(run.trigger)}</span>
                        </Badge>
                        <Badge
                          variant={statusMeta.variant}
                          className="text-[11px]"
                        >
                          {statusMeta.label}
                        </Badge>
                      </div>

                      <time
                        dateTime={run.created_at}
                        title={run.created_at}
                        className="font-mono text-[11px] text-muted-foreground tabular-nums"
                      >
                        {formatShortTimestamp(run.created_at)}
                      </time>
                    </div>

                    {run.summary ? (
                      <p className="mt-1.5 text-xs leading-relaxed text-title">
                        {run.summary}
                      </p>
                    ) : null}

                    <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[11px] text-muted-foreground tabular-nums">
                      <span>
                        {unitCount} {unitCount === 1 ? "unit" : "units"} affected
                      </span>
                      {run.model ? (
                        <span className="truncate" title={run.model}>
                          {run.model}
                        </span>
                      ) : null}
                    </div>
                  </li>
                )
              })}
            </ol>
          )}
        </div>
      </section>
    </aside>
  )
}
