import * as React from "react"
import { Button } from "@workspace/ui/components/button"
import {
  ChevronDownIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  ClockIcon,
  Loader2Icon,
  PlayIcon,
  TriangleAlertIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { cn } from "@workspace/ui/lib/utils"

// ---------------------------------------------------------------------------
// 1. VendorJobStartAndDeclineBar
// ---------------------------------------------------------------------------

export interface VendorJobStartAndDeclineBarProps {
  ticketId: number
  rawStatus?: string | null
  canStart: boolean
  canDecline: boolean
  startBlockedHint?: string | null
  onStartJob: (ticketId: number) => Promise<{ ok: boolean; status?: string; error?: string }>
  onDeclineJob: (
    ticketId: number,
    reason: string
  ) => Promise<{ ok: boolean; handedTo?: string; error?: string }>
}

const DECLINE_REASON_CHIPS = [
  "Sick / unwell",
  "Overrun on previous flat",
  "Missing parts / tools",
  "Schedule conflict",
] as const

function formatStartedStatusLabel(status: string): string {
  const normalized = status.trim().toLowerCase()
  if (!normalized || normalized === "in_progress" || normalized === "started") {
    return "Work started · In progress"
  }
  const readable = normalized.replace(/_/g, " ")
  return `Work started · ${readable.charAt(0).toUpperCase()}${readable.slice(1)}`
}

export function VendorJobStartAndDeclineBar(props: VendorJobStartAndDeclineBarProps) {
  return <VendorJobStartAndDeclineBarInner key={props.ticketId} {...props} />
}

function VendorJobStartAndDeclineBarInner({
  ticketId,
  rawStatus,
  canStart,
  canDecline,
  startBlockedHint,
  onStartJob,
  onDeclineJob,
}: VendorJobStartAndDeclineBarProps) {
  const panelId = React.useId()
  const reasonInputId = React.useId()

  const [starting, setStarting] = React.useState(false)
  const [startError, setStartError] = React.useState<string | null>(null)
  const [startedStatus, setStartedStatus] = React.useState<string | null>(null)

  const [declineOpen, setDeclineOpen] = React.useState(false)
  const [declineReason, setDeclineReason] = React.useState("")
  const [declining, setDeclining] = React.useState(false)
  const [declineError, setDeclineError] = React.useState<string | null>(null)
  const [handedTo, setHandedTo] = React.useState<string | null>(null)

  const startInFlightRef = React.useRef(false)
  const declineInFlightRef = React.useRef(false)
  const mountedRef = React.useRef(true)

  React.useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const showStartButton = canStart && !startedStatus && !handedTo
  const showDeclineButton = canDecline && !handedTo

  if (!showStartButton && !showDeclineButton && !startedStatus && !handedTo && !startError) {
    return null
  }

  async function handleStartWork() {
    if (!canStart || starting || declining || startInFlightRef.current || handedTo) {
      return
    }
    startInFlightRef.current = true
    setStarting(true)
    setStartError(null)
    try {
      const res = await onStartJob(ticketId)
      if (!mountedRef.current) return
      if (res.ok) {
        setStartedStatus(res.status?.trim() || "in_progress")
        setDeclineOpen(false)
        setDeclineError(null)
      } else {
        setStartError(res.error?.trim() || "Could not start work on this job.")
      }
    } catch (cause) {
      if (!mountedRef.current) return
      setStartError(
        cause instanceof Error && cause.message.trim()
          ? cause.message
          : "Could not start work on this job."
      )
    } finally {
      startInFlightRef.current = false
      if (mountedRef.current) {
        setStarting(false)
      }
    }
  }

  async function handleDeclineSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canDecline || declining || starting || declineInFlightRef.current || handedTo) {
      return
    }
    const trimmedReason = declineReason.trim()
    if (!trimmedReason) {
      setDeclineError("Choose a quick reason or type why you can't take this job.")
      return
    }
    declineInFlightRef.current = true
    setDeclining(true)
    setDeclineError(null)
    try {
      const res = await onDeclineJob(ticketId, trimmedReason)
      if (!mountedRef.current) return
      if (res.ok) {
        setHandedTo(res.handedTo?.trim() || "operations")
        setDeclineOpen(false)
      } else {
        setDeclineError(res.error?.trim() || "Could not decline and reassign this job.")
      }
    } catch (cause) {
      if (!mountedRef.current) return
      setDeclineError(
        cause instanceof Error && cause.message.trim()
          ? cause.message
          : "Could not decline and reassign this job."
      )
    } finally {
      declineInFlightRef.current = false
      if (mountedRef.current) {
        setDeclining(false)
      }
    }
  }

  return (
    <div
      className="min-w-0 max-w-full space-y-2.5"
      data-ticket-id={ticketId}
      data-raw-status={rawStatus ?? undefined}
    >
      {handedTo ? (
        <div
          role="status"
          className="flex min-w-0 items-start gap-2 rounded-xl border border-border bg-panel px-3 py-2.5 text-sm text-foreground"
        >
          <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-success" />
          <p className="min-w-0 break-words font-medium">
            Returned to {handedTo} for reallocation
          </p>
        </div>
      ) : (
        <>
          {startedStatus ? (
            <div
              role="status"
              className="flex min-w-0 items-start gap-2 rounded-xl border border-success/25 bg-success-muted px-3 py-2.5 text-sm font-medium text-success"
            >
              <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
              <p className="min-w-0 break-words">
                {formatStartedStatusLabel(startedStatus)}
              </p>
            </div>
          ) : null}

          {showStartButton || showDeclineButton ? (
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              {showStartButton ? (
                <Button
                  type="button"
                  variant="brand"
                  size="lg"
                  disabled={starting || declining || Boolean(startBlockedHint)}
                  onClick={() => void handleStartWork()}
                  className="min-h-10 min-w-0 flex-1 whitespace-normal text-center sm:flex-none sm:px-4"
                >
                  {starting ? (
                    <>
                      <Loader2Icon className="size-4 shrink-0 animate-spin" />
                      <span>Starting…</span>
                    </>
                  ) : (
                    <>
                      <PlayIcon className="size-4 shrink-0" />
                      <span>Start Work</span>
                    </>
                  )}
                </Button>
              ) : null}

              {showDeclineButton ? (
                <Button
                  type="button"
                  variant="outline"
                  size="lg"
                  disabled={starting || declining}
                  aria-expanded={declineOpen}
                  aria-controls={panelId}
                  onClick={() => {
                    setDeclineOpen((prev) => !prev)
                    setDeclineError(null)
                  }}
                  className={cn(
                    "min-h-10 min-w-0 flex-1 whitespace-normal text-center sm:flex-none sm:px-4",
                    declineOpen && "border-foreground/25 bg-panel text-title"
                  )}
                >
                  Can&apos;t Take Job
                </Button>
              ) : null}
            </div>
          ) : null}

          {showStartButton && startBlockedHint && !startError ? (
            <div className="flex min-w-0 items-start gap-2 rounded-xl bg-warning-muted px-3 py-2 text-xs text-warning">
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
              <p className="min-w-0 break-words leading-relaxed">{startBlockedHint}</p>
            </div>
          ) : null}

          {startError ? (
            <div
              role="alert"
              className="flex min-w-0 items-start gap-2 rounded-xl border border-destructive/25 bg-destructive-muted px-3 py-2.5 text-sm text-destructive"
            >
              <CircleAlertIcon className="mt-0.5 size-4 shrink-0" />
              <p className="min-w-0 break-words leading-snug">{startError}</p>
            </div>
          ) : null}

          {showDeclineButton && declineOpen ? (
            <form
              id={panelId}
              onSubmit={(event) => void handleDeclineSubmit(event)}
              className="min-w-0 max-w-full space-y-3 rounded-xl border border-border bg-panel p-3.5"
              aria-label="Decline job and return for reassignment"
            >
              <div className="flex min-w-0 items-center justify-between gap-2">
                <p className="min-w-0 truncate text-sm font-semibold text-title">
                  Hand job back for reassignment
                </p>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  disabled={declining}
                  aria-label="Close decline panel"
                  onClick={() => {
                    setDeclineOpen(false)
                    setDeclineError(null)
                  }}
                >
                  <XIcon className="size-3.5" />
                </Button>
              </div>

              <div
                className="flex min-w-0 flex-wrap gap-1.5"
                role="group"
                aria-label="Quick decline reasons"
              >
                {DECLINE_REASON_CHIPS.map((chip) => {
                  const selected = declineReason.trim() === chip
                  return (
                    <button
                      key={chip}
                      type="button"
                      disabled={declining}
                      aria-pressed={selected}
                      onClick={() => {
                        setDeclineReason(chip)
                        if (declineError) setDeclineError(null)
                      }}
                      className={cn(
                        "min-h-8 max-w-full rounded-lg px-2.5 py-1 text-left text-xs font-medium whitespace-normal transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:pointer-events-none disabled:opacity-50",
                        selected
                          ? "bg-primary text-primary-foreground"
                          : "bg-background text-foreground ring-1 ring-border hover:bg-chip"
                      )}
                    >
                      {chip}
                    </button>
                  )
                })}
              </div>

              <div className="min-w-0 space-y-1.5">
                <label
                  htmlFor={reasonInputId}
                  className="block text-xs font-medium text-muted-foreground"
                >
                  Reason
                </label>
                <Input
                  id={reasonInputId}
                  type="text"
                  value={declineReason}
                  disabled={declining}
                  maxLength={500}
                  placeholder="Briefly explain why you can't take this job…"
                  className="h-10 w-full min-w-0 bg-background text-base sm:text-sm"
                  onChange={(event) => {
                    setDeclineReason(event.target.value)
                    if (declineError) setDeclineError(null)
                  }}
                />
              </div>

              {declineError ? (
                <div
                  role="alert"
                  className="flex min-w-0 items-start gap-2 rounded-lg border border-destructive/25 bg-destructive-muted px-3 py-2 text-xs text-destructive"
                >
                  <CircleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                  <p className="min-w-0 break-words leading-snug">{declineError}</p>
                </div>
              ) : null}

              <div className="flex min-w-0 flex-wrap items-center gap-2">
                <Button
                  type="submit"
                  variant="destructive"
                  size="lg"
                  disabled={declining || starting}
                  className="min-h-10 min-w-0 flex-1 whitespace-normal text-center"
                >
                  {declining ? (
                    <>
                      <Loader2Icon className="size-4 shrink-0 animate-spin" />
                      <span>Declining…</span>
                    </>
                  ) : (
                    <span>Confirm Decline &amp; Reassign</span>
                  )}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="lg"
                  disabled={declining}
                  onClick={() => {
                    setDeclineOpen(false)
                    setDeclineError(null)
                  }}
                  className="min-h-10 shrink-0"
                >
                  Cancel
                </Button>
              </div>
            </form>
          ) : null}
        </>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// 2. VendorTimeOffCard
// ---------------------------------------------------------------------------

export interface VendorTimeOffCardProps {
  workerLabel: string
  defaultDate?: string
  defaultOpen?: boolean
  embedded?: boolean
  onClose?: () => void
  onSubmitTimeOff: (payload: {
    from: string
    to: string
    reason: string
  }) => Promise<{ ok: boolean; handedBackCount?: number; error?: string }>
}

type TimeOffPresetId = "rest_of_today" | "next_4_hours" | "tomorrow_all_day"

interface TimeOffPreset {
  id: TimeOffPresetId
  label: string
  defaultReason: string
}

const TIME_OFF_PRESETS: readonly TimeOffPreset[] = [
  {
    id: "rest_of_today",
    label: "Rest of today (sick)",
    defaultReason: "Sick / unwell",
  },
  {
    id: "next_4_hours",
    label: "Next 4 hours",
    defaultReason: "Unavailable for the next 4 hours",
  },
  {
    id: "tomorrow_all_day",
    label: "Tomorrow all day",
    defaultReason: "Unavailable tomorrow",
  },
] as const

function pad2(value: number): string {
  return String(value).padStart(2, "0")
}

function toLocalDateTimeInputValue(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`
}

function parseDateOnly(value?: string): { year: number; month: number; day: number } | null {
  if (!value) return null
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value.trim())
  if (!match) return null
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  if (!Number.isFinite(year) || month < 1 || month > 12 || day < 1 || day > 31) {
    return null
  }
  return { year, month, day }
}

function computePresetWindow(
  preset: TimeOffPresetId,
  defaultDate?: string
): { from: string; to: string } {
  const now = new Date()
  now.setSeconds(0, 0)

  const parsedDefault = parseDateOnly(defaultDate)
  const baseYear = parsedDefault?.year ?? now.getFullYear()
  const baseMonth = parsedDefault?.month ?? now.getMonth() + 1
  const baseDay = parsedDefault?.day ?? now.getDate()

  const isToday =
    baseYear === now.getFullYear() &&
    baseMonth === now.getMonth() + 1 &&
    baseDay === now.getDate()

  if (preset === "tomorrow_all_day") {
    const start = new Date(baseYear, baseMonth - 1, baseDay + 1, 0, 0, 0, 0)
    const end = new Date(baseYear, baseMonth - 1, baseDay + 1, 23, 59, 0, 0)
    return {
      from: toLocalDateTimeInputValue(start),
      to: toLocalDateTimeInputValue(end),
    }
  }

  if (preset === "next_4_hours") {
    const start = isToday
      ? new Date(now.getTime())
      : new Date(baseYear, baseMonth - 1, baseDay, now.getHours(), now.getMinutes(), 0, 0)
    const end = new Date(start.getTime() + 4 * 60 * 60 * 1000)
    return {
      from: toLocalDateTimeInputValue(start),
      to: toLocalDateTimeInputValue(end),
    }
  }

  // "rest_of_today"
  const start = isToday
    ? new Date(now.getTime())
    : new Date(baseYear, baseMonth - 1, baseDay, 8, 0, 0, 0)
  let end = new Date(start.getFullYear(), start.getMonth(), start.getDate(), 23, 59, 0, 0)
  if (end.getTime() <= start.getTime()) {
    end = new Date(start.getTime() + 60 * 60 * 1000)
  }
  return {
    from: toLocalDateTimeInputValue(start),
    to: toLocalDateTimeInputValue(end),
  }
}

export function VendorTimeOffCard({
  workerLabel,
  defaultDate,
  defaultOpen = false,
  embedded = false,
  onClose,
  onSubmitTimeOff,
}: VendorTimeOffCardProps) {
  const panelId = React.useId()
  const fromInputId = React.useId()
  const toInputId = React.useId()
  const reasonInputId = React.useId()

  const [open, setOpen] = React.useState(defaultOpen || embedded)
  const [activePreset, setActivePreset] = React.useState<TimeOffPresetId | null>("rest_of_today")
  const [windowRange, setWindowRange] = React.useState(() =>
    computePresetWindow("rest_of_today", defaultDate)
  )
  const [reason, setReason] = React.useState<string>(TIME_OFF_PRESETS[0].defaultReason)
  const [reasonCustomized, setReasonCustomized] = React.useState(false)
  const [submitting, setSubmitting] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [handedBackCount, setHandedBackCount] = React.useState<number | null>(null)

  const submitInFlightRef = React.useRef(false)
  const mountedRef = React.useRef(true)

  React.useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  function handleSelectPreset(preset: TimeOffPreset) {
    setActivePreset(preset.id)
    setWindowRange(computePresetWindow(preset.id, defaultDate))
    if (!reasonCustomized || !reason.trim()) {
      setReason(preset.defaultReason)
      setReasonCustomized(false)
    }
    if (error) setError(null)
  }

  function handleToggleOpen() {
    setOpen((prev) => {
      const next = !prev
      if (next && activePreset) {
        setWindowRange(computePresetWindow(activePreset, defaultDate))
      }
      return next
    })
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting || submitInFlightRef.current) return

    const trimmedReason = reason.trim()
    if (!trimmedReason) {
      setError("Enter a brief reason before reporting unavailability.")
      return
    }

    const fromDate = new Date(windowRange.from)
    const toDate = new Date(windowRange.to)
    if (Number.isNaN(fromDate.getTime()) || Number.isNaN(toDate.getTime())) {
      setError("Enter valid start and end times for your unavailability window.")
      return
    }
    if (toDate.getTime() <= fromDate.getTime()) {
      setError("End time must be after the start time.")
      return
    }

    submitInFlightRef.current = true
    setSubmitting(true)
    setError(null)
    try {
      const res = await onSubmitTimeOff({
        from: fromDate.toISOString(),
        to: toDate.toISOString(),
        reason: trimmedReason,
      })
      if (!mountedRef.current) return
      if (res.ok) {
        setHandedBackCount(typeof res.handedBackCount === "number" ? res.handedBackCount : 0)
        setOpen(false)
      } else {
        setError(res.error?.trim() || "Could not report unavailability.")
      }
    } catch (cause) {
      if (!mountedRef.current) return
      setError(
        cause instanceof Error && cause.message.trim()
          ? cause.message
          : "Could not report unavailability."
      )
    } finally {
      submitInFlightRef.current = false
      if (mountedRef.current) {
        setSubmitting(false)
      }
    }
  }

  return (
    <section
      aria-label="Report Sick or Unavailable"
      className={cn(
        "min-w-0 max-w-full",
        !embedded && "rounded-xl border border-border bg-panel/60"
      )}
    >
      {!embedded && (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={handleToggleOpen}
          className="flex w-full min-w-0 items-center justify-between gap-2.5 rounded-xl px-3.5 py-3 text-left transition-colors hover:bg-panel focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              aria-hidden="true"
              className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-warning-muted text-warning"
            >
              <ClockIcon className="size-4" />
            </span>
            <div className="min-w-0">
              <span className="block truncate text-sm font-semibold text-title">
                Report Sick / Unavailable
              </span>
              <span className="block truncate text-xs text-muted-foreground">{workerLabel}</span>
            </div>
          </div>
          <ChevronDownIcon
            className={cn(
              "size-4 shrink-0 text-muted-foreground transition-transform duration-200 ease-out",
              open && "rotate-180"
            )}
          />
        </button>
      )}

      {handedBackCount !== null ? (
        <div
          role="status"
          className={cn(
            "mb-3 flex min-w-0 items-start gap-2 rounded-lg border border-success/25 bg-success-muted px-3 py-2 text-xs font-medium text-success",
            !embedded && "mx-3.5"
          )}
        >
          <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0" />
          <p className="min-w-0 break-words leading-snug">
            {handedBackCount === 0
              ? "You’re marked unavailable."
              : `You’re marked unavailable. ${handedBackCount} ${handedBackCount === 1 ? "job" : "jobs"} sent for reassignment.`}
          </p>
        </div>
      ) : null}

      {embedded && handedBackCount !== null ? (
        <Button type="button" size="lg" className="w-full" onClick={onClose}>
          Done
        </Button>
      ) : open || embedded ? (
        <form
          id={panelId}
          onSubmit={(event) => void handleSubmit(event)}
          className={cn(
            "min-w-0 max-w-full space-y-3",
            !embedded && "border-t border-border/70 px-3.5 py-3.5"
          )}
        >
          <div
            className="flex min-w-0 flex-wrap gap-1.5"
            role="group"
            aria-label="Unavailability window presets"
          >
            {TIME_OFF_PRESETS.map((preset) => {
              const selected = activePreset === preset.id
              return (
                <button
                  key={preset.id}
                  type="button"
                  disabled={submitting}
                  aria-pressed={selected}
                  onClick={() => handleSelectPreset(preset)}
                  className={cn(
                    "min-h-8 max-w-full rounded-lg px-2.5 py-1 text-left text-xs font-medium whitespace-normal transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:pointer-events-none disabled:opacity-50",
                    selected
                      ? "bg-primary text-primary-foreground"
                      : "bg-background text-foreground ring-1 ring-border hover:bg-chip"
                  )}
                >
                  {preset.label}
                </button>
              )
            })}
          </div>

          <div className="grid min-w-0 grid-cols-1 gap-2.5 sm:grid-cols-2">
            <div className="min-w-0 space-y-1">
              <label
                htmlFor={fromInputId}
                className="block text-xs font-medium text-muted-foreground"
              >
                From
              </label>
              <Input
                id={fromInputId}
                type="datetime-local"
                value={windowRange.from}
                disabled={submitting}
                required
                className="h-10 w-full min-w-0 bg-background text-base sm:text-sm"
                onChange={(event) => {
                  const nextFrom = event.target.value
                  setWindowRange((prev) => ({ ...prev, from: nextFrom }))
                  setActivePreset(null)
                  if (error) setError(null)
                }}
              />
            </div>
            <div className="min-w-0 space-y-1">
              <label
                htmlFor={toInputId}
                className="block text-xs font-medium text-muted-foreground"
              >
                Until
              </label>
              <Input
                id={toInputId}
                type="datetime-local"
                value={windowRange.to}
                disabled={submitting}
                required
                className="h-10 w-full min-w-0 bg-background text-base sm:text-sm"
                onChange={(event) => {
                  const nextTo = event.target.value
                  setWindowRange((prev) => ({ ...prev, to: nextTo }))
                  setActivePreset(null)
                  if (error) setError(null)
                }}
              />
            </div>
          </div>

          <div className="min-w-0 space-y-1">
            <label
              htmlFor={reasonInputId}
              className="block text-xs font-medium text-muted-foreground"
            >
              Reason
            </label>
            <Input
              id={reasonInputId}
              type="text"
              value={reason}
              disabled={submitting}
              required
              maxLength={500}
              placeholder="e.g. Sick / unwell, urgent personal conflict…"
              className="h-10 w-full min-w-0 bg-background text-base sm:text-sm"
              onChange={(event) => {
                setReason(event.target.value)
                setReasonCustomized(true)
                if (error) setError(null)
              }}
            />
          </div>

          {error ? (
            <div
              role="alert"
              className="flex min-w-0 items-start gap-2 rounded-lg border border-destructive/25 bg-destructive-muted px-3 py-2 text-xs text-destructive"
            >
              <CircleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
              <p className="min-w-0 break-words leading-snug">{error}</p>
            </div>
          ) : null}

          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <Button
              type="submit"
              variant="default"
              size="lg"
              disabled={submitting}
              className="min-h-10 min-w-0 flex-1 whitespace-normal text-center"
            >
              {submitting ? (
                <>
                  <Loader2Icon className="size-4 shrink-0 animate-spin" />
                  <span>Reporting…</span>
                </>
              ) : (
                <span>Confirm Unavailability</span>
              )}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="lg"
              disabled={submitting}
              onClick={() => {
                setOpen(false)
                setError(null)
                onClose?.()
              }}
              className="min-h-10 shrink-0"
            >
              Cancel
            </Button>
          </div>
        </form>
      ) : null}
    </section>
  )
}
