import * as React from "react"
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import {
  CircleAlertIcon,
  CircleCheckIcon,
  CircleHelpIcon,
  ClockIcon,
  FileIcon,
  LinkIcon,
  Loader2Icon,
  RefreshIcon,
  SendIcon,
  TriangleAlertIcon,
  UserIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Textarea } from "@workspace/ui/components/textarea"
import { cn } from "@workspace/ui/lib/utils"

import type { DevActorClaims, DevPersona } from "@/data/types"
import {
  fetchServerEventById,
  postInvestigationReview,
  postOperationalMessageEvent,
} from "@/lib/peak-season-api"
import type {
  EventInvestigation,
  InvestigationReviewAction,
  InvestigationStatus,
  ServerEventRecord,
} from "@/lib/peak-season-types"

export interface OperationalIntakePanelProps {
  adminPersonas: DevPersona[]
  selectedActor: DevActorClaims | null
  events: ServerEventRecord[]
  loading: boolean
  loadError: string | null
  onRefresh: () => void | Promise<void>
  onEventMutated?: () => void | Promise<void>
}

type InvestigationTargetType = "case" | "fault" | "ticket"
type BadgeVariant = "secondary" | "warning" | "outline" | "success"

const INVESTIGATION_STATUS_META: Record<
  string,
  { label: string; variant: BadgeVariant }
> = {
  pending: { label: "Pending", variant: "outline" },
  linked: { label: "Linked", variant: "secondary" },
  act_recommended: { label: "Action Recommended", variant: "warning" },
  needs_clarification: { label: "Needs Clarification", variant: "warning" },
  needs_review: { label: "Needs Review", variant: "warning" },
  no_action: { label: "No Action", variant: "outline" },
  acted: { label: "Acted", variant: "success" },
  resolved: { label: "Resolved", variant: "success" },
}

const REVIEW_ACTION_OPTIONS: {
  value: InvestigationReviewAction
  label: string
  description: string
  notePlaceholder: string
}[] = [
  {
    value: "retry",
    label: "Retry",
    description: "Re-run the investigation with verified or corrected operational context.",
    notePlaceholder: "Enter verified facts, unit/reservation details, or corrections…",
  },
  {
    value: "resolve",
    label: "Resolve (No Action)",
    description: "Close this investigation and record that no further action is needed.",
    notePlaceholder: "Explain why no further operational action is required…",
  },
  {
    value: "link",
    label: "Link to Target",
    description: "Attach this report to an existing case, fault, or ticket.",
    notePlaceholder: "Explain why this report belongs to the linked target…",
  },
  {
    value: "resume",
    label: "Resume",
    description:
      "Resume automated agent handling on the linked case or fault with your verified review note.",
    notePlaceholder: "Provide verified context or clearance note to resume handling…",
  },
]

const TARGET_TYPE_OPTIONS: { value: InvestigationTargetType; label: string }[] = [
  { value: "case", label: "Case" },
  { value: "fault", label: "Fault" },
  { value: "ticket", label: "Ticket" },
]

function getInvestigationStatusMeta(status: InvestigationStatus | null | undefined): {
  label: string
  variant: BadgeVariant
} {
  if (!status) {
    return { label: "Queued", variant: "outline" }
  }
  const known = INVESTIGATION_STATUS_META[status]
  if (known) return known
  const formatted = status
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase())
  return { label: formatted, variant: "outline" }
}

function formatEventTimestamp(value: string): string {
  const parsed = Date.parse(value)
  if (Number.isNaN(parsed)) return value
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(parsed))
}

function getPersonaLabel(
  actor: DevActorClaims | null,
  adminPersonas: DevPersona[]
): string | null {
  if (!actor) return null
  const match = adminPersonas.find((p) => p.claims.sub === actor.sub)
  if (match) return match.label
  return actor.name ?? actor.sub
}

function parseTargetId(raw: string): number | string {
  const trimmed = raw.trim()
  if (/^\d+$/.test(trimmed)) {
    const asNumber = Number(trimmed)
    if (Number.isSafeInteger(asNumber)) return asNumber
  }
  return trimmed
}

function isTargetType(value: string): value is InvestigationTargetType {
  return value === "case" || value === "fault" || value === "ticket"
}

function getInvestigationSignature(
  investigation: EventInvestigation | null | undefined
): string {
  return JSON.stringify(investigation ?? null)
}

function isResumeEligibleTarget(
  target: EventInvestigation["target"] | null | undefined
): target is { type: "case" | "fault"; id: number | string } {
  if (!target) return false
  if (target.type !== "case" && target.type !== "fault") return false
  return target.id != null && String(target.id).trim() !== ""
}

interface InvestigationReviewFormProps {
  event: ServerEventRecord
  actor: DevActorClaims | null
  onInvestigationUpdated: (
    eventId: number,
    investigation: EventInvestigation | null
  ) => void
  onReviewed: () => Promise<void>
}

function InvestigationReviewForm({
  event,
  actor,
  onInvestigationUpdated,
  onReviewed,
}: InvestigationReviewFormProps) {
  const formId = React.useId()
  const linkedTarget = event.investigation?.target ?? null
  const canResume = isResumeEligibleTarget(linkedTarget)

  const initialTargetType: InvestigationTargetType =
    linkedTarget?.type && isTargetType(linkedTarget.type)
      ? linkedTarget.type
      : "case"

  const [action, setAction] = React.useState<InvestigationReviewAction>("retry")
  const [note, setNote] = React.useState("")
  const [targetType, setTargetType] =
    React.useState<InvestigationTargetType>(initialTargetType)
  const [targetId, setTargetId] = React.useState(
    linkedTarget?.id != null ? String(linkedTarget.id) : ""
  )
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [successMessage, setSuccessMessage] = React.useState<string | null>(null)
  const inFlightRef = React.useRef(false)

  const effectiveAction: InvestigationReviewAction =
    action === "resume" && !canResume ? "retry" : action

  const selectedOption =
    REVIEW_ACTION_OPTIONS.find((opt) => opt.value === effectiveAction) ??
    REVIEW_ACTION_OPTIONS[0]

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (inFlightRef.current || saving) return

    if (!actor) {
      setError("Select an admin actor before submitting an investigation review.")
      return
    }

    const trimmedNote = note.trim()
    if (!trimmedNote) {
      setError("A review note is required.")
      return
    }

    const trimmedTargetId = targetId.trim()
    if (effectiveAction === "link" && !trimmedTargetId) {
      setError("Enter a target ID to link this investigation.")
      return
    }

    if (effectiveAction === "resume" && !canResume) {
      setError(
        "Link this investigation to an open case or fault before resuming automated handling."
      )
      return
    }

    inFlightRef.current = true
    setSaving(true)
    setError(null)
    setSuccessMessage(null)

    try {
      const result = await postInvestigationReview(event.id, actor, {
        action: effectiveAction,
        note: trimmedNote,
        ...(effectiveAction === "link"
          ? {
              target: {
                type: targetType,
                id: parseTargetId(trimmedTargetId),
              },
            }
          : {}),
      })

      if (result.investigation !== undefined) {
        onInvestigationUpdated(event.id, result.investigation)
      }

      const nextStatus = result.investigation?.status ?? result.status
      const actionLabel =
        effectiveAction === "retry"
          ? "Retry queued"
          : effectiveAction === "resolve"
            ? "Resolved (no action)"
            : effectiveAction === "resume"
              ? `Resumed ${linkedTarget?.type ?? "target"} #${linkedTarget?.id ?? ""}`
              : `Linked to ${targetType} #${trimmedTargetId}`

      setSuccessMessage(
        nextStatus
          ? `${actionLabel} — status is now ${nextStatus.replaceAll("_", " ")}.`
          : `${actionLabel} for event #${event.id}.`
      )
      setNote("")
      if (effectiveAction !== "link") {
        setTargetId(
          result.investigation?.target?.id != null
            ? String(result.investigation.target.id)
            : ""
        )
      }
      await onReviewed()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Investigation review failed.")
    } finally {
      inFlightRef.current = false
      setSaving(false)
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="space-y-3 rounded-lg border border-border/70 bg-muted/30 p-3"
      aria-label={`Review investigation for event #${event.id}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Investigation Review
        </span>
        <div
          role="group"
          aria-label={`Review action for event #${event.id}`}
          className="flex flex-wrap items-center gap-1.5"
        >
          {REVIEW_ACTION_OPTIONS.map((option) => {
            const active = effectiveAction === option.value
            const optionDisabled =
              saving || (option.value === "resume" && !canResume)
            return (
              <Button
                key={option.value}
                type="button"
                size="xs"
                variant={active ? "default" : "outline"}
                aria-pressed={active}
                disabled={optionDisabled}
                title={
                  option.value === "resume" && !canResume
                    ? "Link this investigation to an open case or fault first to enable Resume."
                    : undefined
                }
                onClick={() => {
                  setAction(option.value)
                  setError(null)
                }}
              >
                {option.label}
              </Button>
            )
          })}
        </div>
      </div>

      <p className="text-xs text-muted-foreground">{selectedOption.description}</p>

      {!canResume ? (
        <p className="text-[11px] text-muted-foreground">
          <span className="font-medium text-foreground">Resume</span> unlocks once this
          investigation is linked to an open case or fault.
        </p>
      ) : effectiveAction === "resume" && linkedTarget ? (
        <p className="text-[11px] text-muted-foreground">
          Target to resume:{" "}
          <span className="font-mono font-medium text-foreground">
            {linkedTarget.type} #{linkedTarget.id}
          </span>
        </p>
      ) : null}

      {effectiveAction === "link" && (
        <div className="grid gap-2.5 sm:grid-cols-[160px_1fr]">
          <div className="space-y-1">
            <Label htmlFor={`${formId}-target-type`} className="text-xs">
              Target type
            </Label>
            <NativeSelect
              id={`${formId}-target-type`}
              size="sm"
              className="w-full"
              value={targetType}
              disabled={saving}
              onChange={(e) => {
                const value = e.target.value
                if (isTargetType(value)) {
                  setTargetType(value)
                }
              }}
            >
              {TARGET_TYPE_OPTIONS.map((opt) => (
                <NativeSelectOption key={opt.value} value={opt.value}>
                  {opt.label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>

          <div className="space-y-1">
            <Label htmlFor={`${formId}-target-id`} className="text-xs">
              Target ID
            </Label>
            <Input
              id={`${formId}-target-id`}
              value={targetId}
              disabled={saving}
              onChange={(e) => setTargetId(e.target.value)}
              placeholder={`Enter ${targetType} ID (numeric or string, e.g. 42)`}
              className="h-7 text-xs sm:text-sm"
            />
          </div>
        </div>
      )}

      <div className="space-y-1">
        <Label htmlFor={`${formId}-note`} className="text-xs">
          Review note <span className="text-destructive">*</span>
        </Label>
        <Input
          id={`${formId}-note`}
          value={note}
          disabled={saving}
          required
          aria-invalid={error != null && !note.trim() ? true : undefined}
          onChange={(e) => setNote(e.target.value)}
          placeholder={selectedOption.notePlaceholder}
        />
      </div>

      {error && (
        <Alert variant="destructive" role="alert">
          <CircleAlertIcon />
          <AlertTitle>Review failed</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {successMessage && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-start gap-2 rounded-lg border border-success/30 bg-success-muted px-2.5 py-2 text-xs text-success"
        >
          <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
          <span>{successMessage}</span>
        </div>
      )}

      <div className="flex items-center justify-end gap-2">
        <Button type="submit" size="sm" disabled={saving || !actor}>
          {saving ? (
            <>
              <Loader2Icon className="size-3.5 animate-spin" />
              <span>Saving…</span>
            </>
          ) : (
            <span>Save Review</span>
          )}
        </Button>
      </div>
    </form>
  )
}

export function OperationalIntakePanel({
  adminPersonas,
  selectedActor,
  events,
  loading,
  loadError,
  onRefresh,
  onEventMutated,
}: OperationalIntakePanelProps) {
  const reportTextId = React.useId()
  const reportedById = React.useId()

  const activeActor = selectedActor ?? adminPersonas[0]?.claims ?? null
  const activeActorLabel = getPersonaLabel(activeActor, adminPersonas)

  const [reportText, setReportText] = React.useState("")
  const [reportedBy, setReportedBy] = React.useState("")
  const [submitting, setSubmitting] = React.useState(false)
  const [submitError, setSubmitError] = React.useState<string | null>(null)
  const [submitSuccess, setSubmitSuccess] = React.useState<string | null>(null)
  const submitInFlightRef = React.useRef(false)

  // Immediate server-synced local overlays for review mutations & per-row GET /events/{id}
  const [updatedInvestigationsByEventId, setUpdatedInvestigationsByEventId] =
    React.useState<
      Record<
        number,
        { investigation: EventInvestigation | null; baselineSignature: string }
      >
    >({})
  const [refreshedEventsById, setRefreshedEventsById] = React.useState<
    Record<number, { record: ServerEventRecord; baselineSignature: string }>
  >({})
  const [refreshingDetailEventId, setRefreshingDetailEventId] = React.useState<
    number | null
  >(null)
  const [detailErrorByEventId, setDetailErrorByEventId] = React.useState<
    Record<number, string | null>
  >({})

  const operationalEvents = React.useMemo(() => {
    const merged = events.map((rawEvent) => {
      const incomingSignature = getInvestigationSignature(rawEvent.investigation)
      const detailOverride = refreshedEventsById[rawEvent.id]
      const baseEvent =
        detailOverride && detailOverride.baselineSignature === incomingSignature
          ? detailOverride.record
          : rawEvent

      const reviewOverride = updatedInvestigationsByEventId[rawEvent.id]
      if (reviewOverride && reviewOverride.baselineSignature === incomingSignature) {
        return {
          ...baseEvent,
          investigation: reviewOverride.investigation,
        }
      }
      return baseEvent
    })

    return merged
      .filter(
        (event) =>
          event.investigation != null || event.kind === "operational_message"
      )
      .sort((a, b) => {
        const aTime = Date.parse(a.at)
        const bTime = Date.parse(b.at)
        if (!Number.isNaN(aTime) && !Number.isNaN(bTime) && bTime !== aTime) {
          return bTime - aTime
        }
        return b.id - a.id
      })
  }, [events, refreshedEventsById, updatedInvestigationsByEventId])

  const handleInvestigationUpdated = React.useCallback(
    (eventId: number, investigation: EventInvestigation | null) => {
      const rawEvent = events.find((item) => item.id === eventId)
      const baselineSignature = getInvestigationSignature(rawEvent?.investigation)
      setUpdatedInvestigationsByEventId((prev) => ({
        ...prev,
        [eventId]: { investigation, baselineSignature },
      }))
    },
    [events]
  )

  const handleRefreshEventDetail = React.useCallback(
    async (event: ServerEventRecord) => {
      if (refreshingDetailEventId === event.id) return
      if (!activeActor) {
        setDetailErrorByEventId((prev) => ({
          ...prev,
          [event.id]: "Select an admin actor to refresh event details.",
        }))
        return
      }

      setRefreshingDetailEventId(event.id)
      setDetailErrorByEventId((prev) => ({ ...prev, [event.id]: null }))

      try {
        const freshEvent = await fetchServerEventById(event.id, activeActor)
        const rawEvent = events.find((item) => item.id === event.id)
        const baselineSignature = getInvestigationSignature(rawEvent?.investigation)
        setRefreshedEventsById((prev) => ({
          ...prev,
          [event.id]: { record: freshEvent, baselineSignature },
        }))
        setUpdatedInvestigationsByEventId((prev) => ({
          ...prev,
          [event.id]: {
            investigation: freshEvent.investigation ?? null,
            baselineSignature,
          },
        }))
      } catch (err) {
        setDetailErrorByEventId((prev) => ({
          ...prev,
          [event.id]:
            err instanceof Error
              ? err.message
              : `Failed to refresh detail for event #${event.id}.`,
        }))
      } finally {
        setRefreshingDetailEventId((current) =>
          current === event.id ? null : current
        )
      }
    },
    [activeActor, events, refreshingDetailEventId]
  )

  const handlePanelRefresh = React.useCallback(async () => {
    await Promise.resolve(onRefresh())
    setRefreshedEventsById({})
    setUpdatedInvestigationsByEventId({})
    setDetailErrorByEventId({})
  }, [onRefresh])

  const triggerMutationRefresh = React.useCallback(async () => {
    const tasks: Promise<unknown>[] = []
    if (onEventMutated) {
      tasks.push(Promise.resolve(onEventMutated()))
    }
    tasks.push(Promise.resolve(onRefresh()))
    await Promise.allSettled(tasks)
  }, [onEventMutated, onRefresh])

  const handleSubmitReport = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (submitInFlightRef.current || submitting) return

    if (!activeActor) {
      setSubmitError("Select an admin actor before submitting a report.")
      return
    }

    const trimmedText = reportText.trim()
    if (!trimmedText) {
      setSubmitError("Enter an operational report before submitting.")
      return
    }

    const trimmedBy = reportedBy.trim()

    submitInFlightRef.current = true
    setSubmitting(true)
    setSubmitError(null)
    setSubmitSuccess(null)

    try {
      const res = await postOperationalMessageEvent(activeActor, {
        text: trimmedText,
        ...(trimmedBy ? { by: trimmedBy } : {}),
        sender_type: "staff",
      })

      setReportText("")
      setSubmitSuccess(
        res.duplicate
          ? `Report #${res.event_id} queued for investigation (duplicate event)`
          : `Report #${res.event_id} queued for investigation`
      )
      await triggerMutationRefresh()
    } catch (err) {
      setSubmitError(
        err instanceof Error ? err.message : "Failed to submit operational report."
      )
    } finally {
      submitInFlightRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="border-b">
          <CardTitle>Submit Operational Report</CardTitle>
          <CardDescription>
            Log an unexpected field report, utility notice, building alert, or
            contradiction for automated operational investigation.
          </CardDescription>
          {activeActorLabel && (
            <CardAction>
              <Badge variant="outline" className="gap-1">
                <UserIcon className="size-3" />
                <span>{activeActorLabel}</span>
              </Badge>
            </CardAction>
          )}
        </CardHeader>

        <CardContent>
          <form onSubmit={handleSubmitReport} className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor={reportTextId}>Operational report</Label>
              <Textarea
                id={reportTextId}
                aria-label="Operational report text"
                value={reportText}
                disabled={submitting}
                rows={3}
                aria-invalid={submitError != null && !reportText.trim() ? true : undefined}
                onChange={(e) => setReportText(e.target.value)}
                placeholder="Paste an unexpected operational report, utility notice, building alert, or contradiction…"
              />
            </div>

            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="flex-1 space-y-1.5">
                <Label htmlFor={reportedById}>
                  Reported by{" "}
                  <span className="font-normal text-muted-foreground">(optional)</span>
                </Label>
                <Input
                  id={reportedById}
                  value={reportedBy}
                  disabled={submitting}
                  onChange={(e) => setReportedBy(e.target.value)}
                  placeholder={
                    activeActorLabel
                      ? `e.g. ${activeActorLabel} or Building Concierge`
                      : "e.g. Building Concierge, Utility Desk, Cleaner"
                  }
                />
              </div>

              <Button
                type="submit"
                disabled={submitting || !activeActor}
                className="sm:w-auto"
              >
                {submitting ? (
                  <>
                    <Loader2Icon className="size-4 animate-spin" />
                    <span>Submitting…</span>
                  </>
                ) : (
                  <>
                    <SendIcon className="size-4" />
                    <span>Submit Report</span>
                  </>
                )}
              </Button>
            </div>

            {!activeActor && (
              <Alert variant="destructive">
                <CircleAlertIcon />
                <AlertTitle>No admin actor selected</AlertTitle>
                <AlertDescription>
                  Choose an admin persona to submit reports or review investigations.
                </AlertDescription>
              </Alert>
            )}

            {submitError && (
              <Alert variant="destructive">
                <CircleAlertIcon />
                <AlertTitle>Submission failed</AlertTitle>
                <AlertDescription>{submitError}</AlertDescription>
              </Alert>
            )}

            {submitSuccess && (
              <div
                role="status"
                aria-live="polite"
                className="flex items-start gap-2 rounded-lg border border-success/30 bg-success-muted px-3 py-2 text-sm text-success"
              >
                <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
                <span>{submitSuccess}</span>
              </div>
            )}
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="border-b">
          <CardTitle className="flex items-center gap-2">
            <span>Operational Investigations</span>
            <Badge variant="secondary" className="font-mono tabular-nums">
              {operationalEvents.length}
            </Badge>
          </CardTitle>
          <CardDescription>
            Server-projected investigation outcomes, clarification requests, and
            staff review actions.
          </CardDescription>
          <CardAction>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={loading}
              onClick={() => {
                void handlePanelRefresh()
              }}
            >
              <RefreshIcon className={cn("size-3.5", loading && "animate-spin")} />
              <span>{loading ? "Refreshing…" : "Refresh"}</span>
            </Button>
          </CardAction>
        </CardHeader>

        <CardContent className="space-y-3">
          {loadError && (
            <Alert variant="destructive">
              <CircleAlertIcon />
              <AlertTitle>Could not load operational events</AlertTitle>
              <AlertDescription>{loadError}</AlertDescription>
            </Alert>
          )}

          {loading && operationalEvents.length === 0 ? (
            <div className="flex items-center gap-2 rounded-lg border border-dashed border-border px-4 py-6 text-sm text-muted-foreground">
              <Loader2Icon className="size-4 animate-spin" />
              <span>Loading operational investigations…</span>
            </div>
          ) : operationalEvents.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
              No operational reports or investigations recorded yet. Submit a report
              above to start an investigation.
            </div>
          ) : (
            <div className="space-y-3">
              {operationalEvents.map((event) => {
                const investigation = event.investigation ?? null
                const statusMeta = getInvestigationStatusMeta(
                  investigation?.status ?? event.status
                )
                const statusValue = investigation?.status ?? event.status
                const isRefreshingDetail = refreshingDetailEventId === event.id
                const detailError = detailErrorByEventId[event.id] ?? null

                return (
                  <article
                    key={event.id}
                    data-event-id={event.id}
                    data-investigation-status={statusValue}
                    className="space-y-3 rounded-xl border border-border/80 bg-background p-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                        <span className="font-mono font-semibold text-title tabular-nums">
                          #{event.id}
                        </span>
                        <span className="inline-flex items-center gap-1" title={event.at}>
                          <ClockIcon className="size-3.5" />
                          <span>{formatEventTimestamp(event.at)}</span>
                        </span>
                        {event.by && (
                          <span className="inline-flex items-center gap-1">
                            <UserIcon className="size-3.5" />
                            <span>{event.by}</span>
                          </span>
                        )}
                        {event.sender_type && (
                          <Badge variant="outline" className="text-[11px]">
                            {event.sender_type}
                          </Badge>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          size="xs"
                          variant="ghost"
                          disabled={isRefreshingDetail || !activeActor}
                          onClick={() => {
                            void handleRefreshEventDetail(event)
                          }}
                          aria-label={`Refresh detail for event #${event.id}`}
                        >
                          <RefreshIcon
                            className={cn(
                              "size-3",
                              isRefreshingDetail && "animate-spin"
                            )}
                            aria-hidden="true"
                          />
                          <span>
                            {isRefreshingDetail ? "Refreshing…" : "Refresh detail"}
                          </span>
                        </Button>
                        <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
                      </div>
                    </div>

                    {detailError && (
                      <Alert variant="destructive" role="alert">
                        <CircleAlertIcon />
                        <AlertTitle>Could not refresh event detail</AlertTitle>
                        <AlertDescription>{detailError}</AlertDescription>
                      </Alert>
                    )}

                    {event.text && (
                      <div className="rounded-lg bg-muted/40 px-3 py-2 text-sm whitespace-pre-wrap break-words text-foreground">
                        {event.text}
                      </div>
                    )}

                    {event.error && (
                      <Alert variant="destructive">
                        <TriangleAlertIcon />
                        <AlertTitle>Processing error</AlertTitle>
                        <AlertDescription>{event.error}</AlertDescription>
                      </Alert>
                    )}

                    {investigation ? (
                      <div className="space-y-2.5 text-sm">
                        {investigation.summary && (
                          <div className="space-y-0.5">
                            <p className="text-xs font-semibold text-muted-foreground uppercase">
                              Summary
                            </p>
                            <p className="text-foreground">{investigation.summary}</p>
                          </div>
                        )}

                        {investigation.why && (
                          <div className="space-y-0.5">
                            <p className="text-xs font-semibold text-muted-foreground uppercase">
                              Reasoning
                            </p>
                            <p className="text-muted-foreground">{investigation.why}</p>
                          </div>
                        )}

                        {investigation.question && (
                          <div className="flex items-start gap-2.5 rounded-lg border border-warning/35 bg-warning-muted px-3 py-2.5 text-sm text-foreground">
                            <CircleHelpIcon className="mt-0.5 size-4 shrink-0 text-warning" />
                            <div className="space-y-0.5">
                              <p className="text-xs font-semibold text-warning uppercase">
                                Clarification needed
                              </p>
                              <p>{investigation.question}</p>
                            </div>
                          </div>
                        )}

                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          {investigation.owner_ref && (
                            <span className="inline-flex items-center gap-1 rounded-md border border-border/70 bg-muted/40 px-2 py-0.5 text-muted-foreground">
                              <UserIcon className="size-3" />
                              <span>Owner:</span>
                              <strong className="font-medium text-foreground">
                                {investigation.owner_ref}
                              </strong>
                            </span>
                          )}

                          {investigation.target && (
                            <span className="inline-flex items-center gap-1 rounded-md border border-border/70 bg-muted/40 px-2 py-0.5 text-muted-foreground">
                              <LinkIcon className="size-3" />
                              <span>Linked target:</span>
                              <strong className="font-mono font-medium text-foreground">
                                {investigation.target.type} #{investigation.target.id}
                              </strong>
                            </span>
                          )}

                          {investigation.ticket_id != null && (
                            <span className="inline-flex items-center gap-1 rounded-md border border-border/70 bg-muted/40 px-2 py-0.5 font-mono text-muted-foreground">
                              Ticket #{investigation.ticket_id}
                            </span>
                          )}
                        </div>

                        {investigation.evidence.length > 0 && (
                          <div className="space-y-1.5">
                            <p className="text-xs font-semibold text-muted-foreground uppercase">
                              Evidence ({investigation.evidence.length})
                            </p>
                            <ul className="space-y-1">
                              {investigation.evidence.map((item, idx) => (
                                <li
                                  key={`${item.ref}-${idx}`}
                                  className="flex items-start gap-2 rounded-md bg-muted/35 px-2.5 py-1.5 text-xs"
                                >
                                  <FileIcon className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
                                  <div className="min-w-0">
                                    <span className="font-mono font-medium text-foreground">
                                      {item.ref}
                                    </span>
                                    <span className="text-muted-foreground">: </span>
                                    <span className="text-muted-foreground">
                                      {item.summary}
                                    </span>
                                  </div>
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    ) : (
                      <p className="text-xs text-muted-foreground">
                        Investigation queued — refresh to check for server projection
                        updates.
                      </p>
                    )}

                    <InvestigationReviewForm
                      event={event}
                      actor={activeActor}
                      onInvestigationUpdated={handleInvestigationUpdated}
                      onReviewed={triggerMutationRefresh}
                    />
                  </article>
                )
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
