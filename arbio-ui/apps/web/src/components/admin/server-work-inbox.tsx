import { isAssignmentReview } from "@/lib/assignment-review"
import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BadgeCheckIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  CircleCheckIcon,
  ClockIcon,
  ImageIcon,
  InfoIcon,
  LinkIcon,
  RefreshIcon,
  ShareIcon,
  SparklesIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { cn } from "@workspace/ui/lib/utils"

import type { DevActorClaims, DevPersona } from "@/data/types"
import { fetchServerTicketDetail } from "@/lib/peak-season-api"
import type {
  ServerTicketDecisionOption,
  ServerTicketDetail,
  ServerTicketRecord,
} from "@/lib/peak-season-types"

export interface ServerWorkInboxProps {
  adminPersonas: DevPersona[]
  standaloneHandovers: ServerTicketRecord[]
  teamDecisions: ServerTicketRecord[]
  openServerTickets: ServerTicketRecord[]
  loading: boolean
  loadError: string | null
  onRefresh: () => void | Promise<void>
  onCompleteHandover: (
    ticketId: number,
    note: string,
    actor: DevActorClaims,
    expectedOwnerRef?: string | null
  ) => Promise<{ ok: boolean; status?: string; error?: string }>
  onDecideTicket: (
    ticketId: number,
    payload: { option_id?: string; answer?: string; note?: string },
    actor: DevActorClaims
  ) => Promise<{ ok: boolean; status?: string; error?: string }>
}

const TEAM_SLUG_LABELS: Record<string, string> = {
  guest_communication: "Guest Communication",
  property_management: "Property Management",
  property_management_de: "Property Management (DE)",
  property_management_at: "Property Management (AT)",
  central_ops: "Central Ops",
  maintenance: "Maintenance",
  guest_experience: "Guest Experience",
  finops: "FinOps",
  cleaning: "Cleaning Partner",
}

const LOCK_WORK_TYPE_LABELS: Record<string, string> = {
  interior_lock: "Interior lock",
  exterior_lock: "Exterior lock",
  unknown_lock: "Unknown lock",
}

const PROOF_KIND_LABELS: Record<string, string> = {
  staff_note: "Staff note",
  photo: "Photo",
  reading: "Reading",
  device_reading: "Device reading",
  guest_confirms: "Guest confirmation",
  decided: "Decision",
}

interface AssignmentRouteCoverage {
  team: string | null
  eligible: boolean | null
  onShiftCount: number | null
  nextAvailableAt: string | null
}

interface AssignmentRouteInitial {
  team: string | null
  status: string | null
  reason: string | null
  lessonId: number | null
  sourceTicketId: number | null
  coverage: AssignmentRouteCoverage | null
}

interface AssignmentRouteRecord {
  propertyId: string | null
  workType: string | null
  initial: AssignmentRouteInitial | null
}

interface ParsedProofItem {
  kind: string
  note: string | null
  photoUrls: string[]
  byRole: string | null
  by: string | null
  at: string | null
  match: boolean | null
  ok: boolean | null
  handle: string | null
  rawSummary: string | null
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null
  return value as Record<string, unknown>
}

function readOptionalString(value: unknown): string | null {
  if (typeof value !== "string") return null
  const trimmed = value.trim()
  return trimmed || null
}

function readOptionalNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value
  return null
}

function isSafeHttpOrRelativeUrl(url: string): boolean {
  return /^https?:\/\//i.test(url) || url.startsWith("/")
}

function isSafeImageSrc(url: string): boolean {
  return isSafeHttpOrRelativeUrl(url) || /^data:image\/(png|jpe?g|webp|gif);/i.test(url)
}

function formatWorkTypeLabel(workType: string): string {
  const normalized = workType.trim().toLowerCase()
  if (LOCK_WORK_TYPE_LABELS[normalized]) return LOCK_WORK_TYPE_LABELS[normalized]
  return normalized
    .split("_")
    .filter(Boolean)
    .map((part) => (part[0] ? part[0].toUpperCase() + part.slice(1) : part))
    .join(" ")
}

function formatProofKindLabel(kind: string): string {
  const normalized = kind.trim().toLowerCase()
  if (PROOF_KIND_LABELS[normalized]) return PROOF_KIND_LABELS[normalized]
  if (!normalized) return "Evidence"
  return normalized
    .split("_")
    .filter(Boolean)
    .map((part) => (part[0] ? part[0].toUpperCase() + part.slice(1) : part))
    .join(" ")
}

function formatPhotoLinkLabel(url: string, index: number): string {
  try {
    const parsed = new URL(url, "https://arbio.local")
    const segment = parsed.pathname.split("/").filter(Boolean).pop()
    if (segment) return decodeURIComponent(segment)
  } catch {
    // Fall back to numbered label if URL cannot be parsed
  }
  return `Photo ${index + 1}`
}

function parseAssignmentRoute(
  brief: ServerTicketDetail["brief"]
): AssignmentRouteRecord | null {
  const briefObj = asRecord(brief)
  if (!briefObj) return null
  const routeObj = asRecord(briefObj.assignment_route)
  if (!routeObj) return null

  const propertyId = readOptionalString(routeObj.property_id)
  const workType = readOptionalString(routeObj.work_type)
  const initialObj = asRecord(routeObj.initial)

  let initial: AssignmentRouteInitial | null = null
  if (initialObj) {
    const coverageObj = asRecord(initialObj.coverage)
    const coverage: AssignmentRouteCoverage | null = coverageObj
      ? {
          team: readOptionalString(coverageObj.team),
          eligible: typeof coverageObj.eligible === "boolean" ? coverageObj.eligible : null,
          onShiftCount: Array.isArray(coverageObj.on_shift)
            ? coverageObj.on_shift.length
            : null,
          nextAvailableAt: readOptionalString(coverageObj.next_available_at),
        }
      : null

    initial = {
      team: readOptionalString(initialObj.team),
      status: readOptionalString(initialObj.status),
      reason: readOptionalString(initialObj.reason),
      lessonId: readOptionalNumber(initialObj.lesson_id),
      sourceTicketId: readOptionalNumber(initialObj.source_ticket_id),
      coverage,
    }
  }

  if (!propertyId && !workType && !initial) return null
  return { propertyId, workType, initial }
}

function parseProofItems(rawProof: unknown): ParsedProofItem[] {
  if (!Array.isArray(rawProof)) return []

  const items: ParsedProofItem[] = []
  for (const entry of rawProof) {
    if (typeof entry === "string") {
      const trimmed = entry.trim()
      if (!trimmed) continue
      items.push({
        kind: "evidence",
        note: null,
        photoUrls: [],
        byRole: null,
        by: null,
        at: null,
        match: null,
        ok: null,
        handle: null,
        rawSummary: trimmed,
      })
      continue
    }

    const obj = asRecord(entry)
    if (!obj) continue

    const kind = readOptionalString(obj.kind) ?? "evidence"
    const note =
      readOptionalString(obj.note) ??
      readOptionalString(obj.text) ??
      readOptionalString(obj.summary)

    const urlSet = new Set<string>()
    const singleUrl = readOptionalString(obj.url)
    if (singleUrl) urlSet.add(singleUrl)
    if (Array.isArray(obj.urls)) {
      for (const candidate of obj.urls) {
        const clean = readOptionalString(candidate)
        if (clean) urlSet.add(clean)
      }
    }
    const photoUrls = Array.from(urlSet)

    const byRole = readOptionalString(obj.by_role)
    const by = readOptionalString(obj.by)
    const at = readOptionalString(obj.at)
    const match = typeof obj.match === "boolean" ? obj.match : null
    const ok = typeof obj.ok === "boolean" ? obj.ok : null
    const handle = readOptionalString(obj.handle)

    const hasStructuredContent = Boolean(
      note || photoUrls.length > 0 || match !== null || ok !== null || handle
    )
    let rawSummary: string | null = null
    if (!hasStructuredContent) {
      const fallbackParts = Object.entries(obj)
        .filter(([key]) => !["kind", "by_role", "by", "at"].includes(key))
        .map(([key, val]) => {
          if (val == null) return null
          if (typeof val === "string" || typeof val === "number" || typeof val === "boolean") {
            return `${key}: ${String(val)}`
          }
          return null
        })
        .filter((part): part is string => Boolean(part))
      rawSummary = fallbackParts.length > 0 ? fallbackParts.join(" · ") : null
    }

    items.push({
      kind,
      note,
      photoUrls,
      byRole,
      by,
      at,
      match,
      ok,
      handle,
      rawSummary,
    })
  }

  return items
}

function formatOwnerTeamLabel(
  ownerRef: string | null | undefined,
  fallback?: string | null
): string {
  const slug = (ownerRef ?? "").trim().toLowerCase()
  if (slug && TEAM_SLUG_LABELS[slug]) return TEAM_SLUG_LABELS[slug]
  if (fallback && fallback.trim()) return fallback.trim()
  if (!slug) return "Operations"
  return slug
    .split("_")
    .filter(Boolean)
    .map((part) => (part[0] ? part[0].toUpperCase() + part.slice(1) : part))
    .join(" ")
}

function isHandoverCompletedStatus(status: string): boolean {
  const normalized = status.trim().toLowerCase()
  return normalized === "proven" || normalized === "closed"
}

function isDecisionCompletedStatus(status: string): boolean {
  const normalized = status.trim().toLowerCase()
  return (
    normalized === "proven" ||
    normalized === "closed" ||
    normalized === "decided" ||
    normalized === "resolved" ||
    normalized === "answered"
  )
}

function getTicketStatusBadgeVariant(
  status: string
): "success" | "destructive" | "warning" | "secondary" {
  const normalized = status.trim().toLowerCase()
  if (
    normalized === "proven" ||
    normalized === "closed" ||
    normalized === "decided" ||
    normalized === "resolved" ||
    normalized === "complete"
  ) {
    return "success"
  }
  if (normalized === "blocked" || normalized === "escalated" || normalized === "failed") {
    return "destructive"
  }
  if (
    normalized === "open" ||
    normalized === "pending" ||
    normalized === "waiting" ||
    normalized === "done_claimed" ||
    normalized === "awaiting_proof" ||
    normalized === "offered"
  ) {
    return "warning"
  }
  return "secondary"
}

function resolveDisplayTimeZone(hint?: string | null): string {
  if (hint && /vienna|wien/i.test(hint)) {
    return "Europe/Vienna"
  }
  return "Europe/Berlin"
}

function formatTimestamp(
  value: string | null | undefined,
  timeZoneHint?: string | null
): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const timeZone = resolveDisplayTimeZone(timeZoneHint)
  try {
    return new Intl.DateTimeFormat("en-GB", {
      timeZone,
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(date)
  } catch {
    return value
  }
}

function getDecisionOptionLabel(option: ServerTicketDecisionOption): string {
  return option.label?.trim() || option.title?.trim() || option.id
}

function getDecisionOptionDescription(option: ServerTicketDecisionOption): string | null {
  const text = option.description?.trim() || option.summary?.trim() || ""
  return text || null
}

function getRequiredTeamRef(ticket: ServerTicketRecord): string | null {
  if (ticket.owner_type === "team" && ticket.owner_ref) {
    return ticket.owner_ref
  }
  return null
}

interface HandoverOutcome {
  status: string
  actorName: string
  note: string
  ticket?: ServerTicketRecord
}

interface DecisionOutcome {
  status: string
  actorName: string
  choiceLabel: string
  note?: string
  ticket?: ServerTicketRecord
}

function ProofEvidenceList({
  items,
  proofType,
  timeZoneHint,
  heading,
  emptyLabel,
  ticketId,
}: {
  items: ParsedProofItem[]
  proofType?: string | null
  timeZoneHint?: string | null
  heading: string
  emptyLabel?: string
  ticketId: number
}) {
  if (items.length === 0) {
    if (!emptyLabel) return null
    return (
      <div data-ticket-proof={ticketId} className="space-y-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <p className="font-medium text-foreground">{heading}</p>
          {proofType ? (
            <span className="font-mono text-[10px] text-faint">({proofType})</span>
          ) : null}
        </div>
        <p className="text-muted-foreground">{emptyLabel}</p>
      </div>
    )
  }

  return (
    <div data-ticket-proof={ticketId} className="min-w-0 space-y-1.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <p className="font-medium text-foreground">{heading}</p>
        <Badge variant="success" className="rounded-md font-mono text-[10px]">
          {items.length}
        </Badge>
        {proofType ? (
          <span className="font-mono text-[10px] text-faint">required: {proofType}</span>
        ) : null}
      </div>
      <ul className="space-y-1.5" role="list">
        {items.map((item, idx) => {
          const timestampLabel = formatTimestamp(item.at, timeZoneHint)
          const kindLabel = formatProofKindLabel(item.kind)
          const isPhoto = item.kind.toLowerCase() === "photo" || item.photoUrls.length > 0
          return (
            <li
              key={`${item.kind}-${item.at ?? idx}-${idx}`}
              className="min-w-0 space-y-1.5 rounded-md border border-border/50 bg-panel/60 px-2.5 py-2"
            >
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Badge variant="secondary" className="rounded-md font-mono text-[10px]">
                  {isPhoto ? <ImageIcon className="size-3 shrink-0" aria-hidden="true" /> : null}
                  <span>{kindLabel}</span>
                </Badge>
                {item.match !== null && (
                  <Badge
                    variant={item.match ? "success" : "destructive"}
                    className="rounded-md font-mono text-[10px]"
                  >
                    {item.match ? "Matched" : "Mismatch"}
                  </Badge>
                )}
                {item.ok !== null && (
                  <Badge
                    variant={item.ok ? "success" : "warning"}
                    className="rounded-md font-mono text-[10px]"
                  >
                    {item.ok ? "Verified" : "Unverified"}
                  </Badge>
                )}
                {item.byRole ? (
                  <span className="font-mono text-[10px] text-faint">{item.byRole}</span>
                ) : null}
                {item.by ? (
                  <span className="min-w-0 break-all text-[11px] text-muted-foreground">
                    by {item.by}
                  </span>
                ) : null}
                {timestampLabel ? (
                  <span className="font-mono text-[10px] text-faint">{timestampLabel}</span>
                ) : null}
              </div>

              {item.note && (
                <p className="whitespace-pre-line break-words text-pretty text-foreground">
                  {item.note}
                </p>
              )}

              {item.handle && (
                <p className="break-all font-mono text-[11px] text-muted-foreground">
                  Handle: {item.handle}
                </p>
              )}

              {item.photoUrls.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-0.5">
                  {item.photoUrls.map((url, photoIdx) => {
                    const label = formatPhotoLinkLabel(url, photoIdx)
                    const canOpenLink = isSafeHttpOrRelativeUrl(url)
                    const canPreviewImage = isSafeImageSrc(url)
                    return (
                      <div
                        key={`${url}-${photoIdx}`}
                        className="min-w-0 max-w-full space-y-1 rounded-md border border-border/60 bg-background p-1.5"
                      >
                        {canPreviewImage ? (
                          <img
                            src={url}
                            alt={`Completion proof photo ${photoIdx + 1} for ticket #${ticketId}`}
                            loading="lazy"
                            className="h-16 w-24 max-w-full rounded object-cover bg-muted"
                          />
                        ) : null}
                        {canOpenLink ? (
                          <a
                            href={url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex max-w-44 items-center gap-1 text-[11px] font-medium text-primary underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                          >
                            <span className="truncate">{label}</span>
                            <ShareIcon className="size-3 shrink-0" aria-hidden="true" />
                          </a>
                        ) : (
                          <span className="block max-w-44 truncate font-mono text-[11px] text-muted-foreground">
                            {label}
                          </span>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}

              {item.rawSummary && (
                <p className="break-words font-mono text-[11px] text-muted-foreground">
                  {item.rawSummary}
                </p>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function SourceTicketPreview({
  panelId,
  sourceTicketId,
  detail,
  loading,
  error,
  onRetry,
}: {
  panelId: string
  sourceTicketId: number
  detail: ServerTicketDetail | undefined
  loading: boolean
  error: string | null | undefined
  onRetry: () => void
}) {
  const sourceProofItems = React.useMemo(
    () => parseProofItems(detail?.proof),
    [detail?.proof]
  )
  const sourceTimeZoneHint = detail?.unit_name ?? detail?.unit_id
  const sourceOwnerLabel = detail
    ? formatOwnerTeamLabel(detail.owner_ref, detail.owner_name)
    : null
  const showSourceOwnerSlug = Boolean(
    detail?.owner_ref &&
      sourceOwnerLabel &&
      detail.owner_ref.trim().toLowerCase() !== sourceOwnerLabel.trim().toLowerCase()
  )

  return (
    <div
      id={panelId}
      role="region"
      aria-label={`Source ticket #${sourceTicketId}`}
      data-source-ticket-panel={sourceTicketId}
      className="min-w-0 max-w-full space-y-2 rounded-md border border-border/70 bg-panel/80 px-2.5 py-2 text-xs"
    >
      {loading && !detail ? (
        <p role="status" aria-live="polite" className="text-muted-foreground">
          Loading source ticket #{sourceTicketId}…
        </p>
      ) : error && !detail ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-destructive-muted px-2.5 py-2 text-xs text-destructive"
        >
          <div className="flex min-w-0 items-start gap-1.5">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span className="break-words">{error}</span>
          </div>
          <Button type="button" variant="ghost" size="xs" onClick={onRetry}>
            Retry
          </Button>
        </div>
      ) : detail ? (
        <div className="min-w-0 space-y-2">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 flex-1 space-y-0.5">
              <p className="break-words font-semibold text-title">
                <span className="font-mono text-[11px] text-faint">#{detail.id}</span> ·{" "}
                {detail.title}
              </p>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
                <span>
                  Owner:{" "}
                  <span className="font-medium text-foreground">{sourceOwnerLabel}</span>
                  {showSourceOwnerSlug ? (
                    <span className="font-mono text-faint"> ({detail.owner_ref})</span>
                  ) : null}
                </span>
                {detail.unit_name || detail.unit_id ? (
                  <span className="break-words">· {detail.unit_name ?? detail.unit_id}</span>
                ) : null}
              </div>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5">
              {isAssignmentReview(detail.kind) && (
                <Badge variant="outline" className="rounded-md font-mono text-[10px]">
                  Assignment review
                </Badge>
              )}
              <Badge
                variant={getTicketStatusBadgeVariant(detail.status)}
                className="rounded-md font-mono text-[10px]"
              >
                {detail.status}
              </Badge>
            </div>
          </div>

          <ProofEvidenceList
            items={sourceProofItems}
            proofType={detail.proof_type}
            timeZoneHint={sourceTimeZoneHint}
            heading="Persisted proof observations"
            emptyLabel={`No persisted proof observations recorded on source ticket #${detail.id}.`}
            ticketId={detail.id}
          />
        </div>
      ) : null}
    </div>
  )
}

function TicketDetailsPanel({
  panelId,
  ticket,
  detail,
  loading,
  error,
  onRetry,
  ticketDetailsById,
  ticketDetailLoadingById,
  ticketDetailErrorById,
  onLoadSourceTicket,
}: {
  panelId: string
  ticket: ServerTicketRecord
  detail: ServerTicketDetail | undefined
  loading: boolean
  error: string | null | undefined
  onRetry: () => void
  ticketDetailsById: Record<number, ServerTicketDetail>
  ticketDetailLoadingById: Record<number, boolean>
  ticketDetailErrorById: Record<number, string | null>
  onLoadSourceTicket: (sourceTicketId: number) => void
}) {
  const [expandedSourceTicketId, setExpandedSourceTicketId] = React.useState<number | null>(
    null
  )
  const effectiveKind = detail?.kind ?? ticket.kind
  const isPlanningCapacity = effectiveKind === "planning_capacity"
  const brief = detail?.brief
  const timeZoneHint =
    detail?.unit_name ?? detail?.unit_id ?? ticket.unit_name ?? ticket.unit_id
  const leadName = brief?.lead_name?.trim() || null
  const workDeadlineLabel = formatTimestamp(brief?.work_deadline, timeZoneHint)
  const dueAtLabel = formatTimestamp(detail?.due_at, timeZoneHint)
  const blockers = Array.isArray(brief?.blockers) ? brief.blockers : []
  const nextActionText = brief?.next_action?.trim() || brief?.body?.trim() || null
  const bulletinText = brief?.bulletin?.trim() || null
  const showBulletin = Boolean(bulletinText && bulletinText !== nextActionText)
  const assignmentRoute = React.useMemo(() => parseAssignmentRoute(brief), [brief])
  const proofItems = React.useMemo(() => parseProofItems(detail?.proof), [detail?.proof])
  const sourceTicketId = assignmentRoute?.initial?.sourceTicketId ?? null
  const sourceExpanded = sourceTicketId != null && expandedSourceTicketId === sourceTicketId

  const sourcePanelId =
    sourceTicketId != null ? `source-ticket-${ticket.id}-${sourceTicketId}` : undefined

  const handleToggleSourceTicket = React.useCallback(() => {
    if (sourceTicketId == null) return
    const nextOpen = !sourceExpanded
    setExpandedSourceTicketId(nextOpen ? sourceTicketId : null)
    if (nextOpen && !ticketDetailsById[sourceTicketId]) {
      onLoadSourceTicket(sourceTicketId)
    }
  }, [onLoadSourceTicket, sourceExpanded, sourceTicketId, ticketDetailsById])

  const hasBriefContent = Boolean(
    leadName ||
      workDeadlineLabel ||
      dueAtLabel ||
      blockers.length > 0 ||
      nextActionText ||
      showBulletin ||
      assignmentRoute ||
      proofItems.length > 0
  )

  const initialRoute = assignmentRoute?.initial ?? null
  const initialStatus = initialRoute?.status ?? null
  const initialTeamLabel = initialRoute?.team
    ? formatOwnerTeamLabel(initialRoute.team, undefined)
    : null
  const nextAvailableLabel = formatTimestamp(
    initialRoute?.coverage?.nextAvailableAt,
    timeZoneHint
  )

  return (
    <div
      id={panelId}
      role="region"
      aria-label={`Details for ticket #${ticket.id}`}
      data-ticket-details-panel={ticket.id}
      className="min-w-0 max-w-full space-y-2.5 overflow-x-clip rounded-lg border border-border/60 bg-background px-3 py-2.5 text-xs"
    >
      {loading && !detail ? (
        <p role="status" aria-live="polite" className="text-muted-foreground">
          Loading details…
        </p>
      ) : error && !detail ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-destructive-muted px-2.5 py-2 text-xs text-destructive"
        >
          <div className="flex min-w-0 items-start gap-1.5">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span className="break-words">{error}</span>
          </div>
          <Button type="button" variant="ghost" size="xs" onClick={onRetry}>
            Retry
          </Button>
        </div>
      ) : detail ? (
        <div className="min-w-0 space-y-2.5">
          {(leadName || workDeadlineLabel || dueAtLabel) && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-muted-foreground">
              {leadName ? (
                <span className="break-words">
                  <span className="font-medium text-foreground">Lead:</span> {leadName}
                </span>
              ) : null}
              {workDeadlineLabel ? (
                <span className="inline-flex items-center gap-1">
                  <span className="font-medium text-foreground">Work deadline:</span>{" "}
                  <span className="font-mono text-[11px]">{workDeadlineLabel}</span>
                </span>
              ) : null}
              {dueAtLabel ? (
                <span className="inline-flex items-center gap-1">
                  <span className="font-medium text-foreground">Due:</span>{" "}
                  <span className="font-mono text-[11px]">{dueAtLabel}</span>
                </span>
              ) : null}
            </div>
          )}

          {assignmentRoute && (
            <div
              data-assignment-route={ticket.id}
              className="min-w-0 space-y-2 rounded-md border border-border/60 bg-panel/60 px-2.5 py-2"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <p className="font-medium text-foreground">Assignment route</p>
                <div className="flex flex-wrap items-center gap-1.5">
                  {initialRoute?.lessonId != null && (
                    <Badge variant="success" className="rounded-md font-mono text-[10px]">
                      <BadgeCheckIcon className="size-3 shrink-0" aria-hidden="true" />
                      <span>Approved lesson #{initialRoute.lessonId}</span>
                    </Badge>
                  )}
                  {initialStatus && (
                    <Badge
                      variant={
                        initialStatus.toLowerCase() === "open"
                          ? "success"
                          : initialStatus.toLowerCase() === "on_hold"
                            ? "warning"
                            : getTicketStatusBadgeVariant(initialStatus)
                      }
                      className="rounded-md font-mono text-[10px]"
                    >
                      initial: {initialStatus}
                    </Badge>
                  )}
                </div>
              </div>

              <dl className="grid min-w-0 grid-cols-1 gap-x-4 gap-y-1.5 text-[11px] sm:grid-cols-2">
                {assignmentRoute.propertyId && (
                  <div className="min-w-0">
                    <dt className="inline font-medium text-foreground">Property: </dt>
                    <dd className="inline break-all font-mono text-muted-foreground">
                      {assignmentRoute.propertyId}
                    </dd>
                  </div>
                )}
                {assignmentRoute.workType && (
                  <div className="min-w-0">
                    <dt className="inline font-medium text-foreground">Work type: </dt>
                    <dd className="inline text-muted-foreground">
                      <span>{formatWorkTypeLabel(assignmentRoute.workType)}</span>{" "}
                      <span className="font-mono text-[10px] text-faint">
                        ({assignmentRoute.workType})
                      </span>
                    </dd>
                  </div>
                )}
                {initialStatus && (
                  <div className="min-w-0">
                    <dt className="inline font-medium text-foreground">Initial status: </dt>
                    <dd className="inline font-mono text-muted-foreground">{initialStatus}</dd>
                  </div>
                )}
                {initialTeamLabel && initialRoute?.team && (
                  <div className="min-w-0">
                    <dt className="inline font-medium text-foreground">Initial team: </dt>
                    <dd className="inline break-words text-muted-foreground">
                      {initialTeamLabel}{" "}
                      <span className="font-mono text-[10px] text-faint">
                        ({initialRoute.team})
                      </span>
                    </dd>
                  </div>
                )}
                {initialRoute?.lessonId != null && (
                  <div className="min-w-0">
                    <dt className="inline font-medium text-foreground">Operating lesson: </dt>
                    <dd className="inline font-mono text-muted-foreground">
                      #{initialRoute.lessonId}
                    </dd>
                  </div>
                )}
                {initialRoute?.coverage && (
                  <div className="min-w-0">
                    <dt className="inline font-medium text-foreground">Coverage check: </dt>
                    <dd className="inline break-words text-muted-foreground">
                      {initialRoute.coverage.eligible === false
                        ? "Not eligible"
                        : initialRoute.coverage.onShiftCount === 0
                          ? `Eligible · 0 on shift${nextAvailableLabel ? ` (next ${nextAvailableLabel})` : ""}`
                          : initialRoute.coverage.onShiftCount != null
                            ? `Eligible · ${initialRoute.coverage.onShiftCount} on shift`
                            : "Eligible"}
                    </dd>
                  </div>
                )}
              </dl>

              {initialRoute?.reason && (
                <p className="break-words text-pretty text-muted-foreground">
                  <span className="font-medium text-foreground">Reason:</span>{" "}
                  {initialRoute.reason}
                </p>
              )}

              {sourceTicketId != null && sourcePanelId && (
                <div className="min-w-0 space-y-2 border-t border-border/50 pt-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] text-muted-foreground">
                      <span className="font-medium text-foreground">Source ticket:</span>{" "}
                      <span className="font-mono">#{sourceTicketId}</span>
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      aria-expanded={sourceExpanded}
                      aria-controls={sourcePanelId}
                      data-inspect-source-ticket={sourceTicketId}
                      onClick={handleToggleSourceTicket}
                    >
                      <LinkIcon className="size-3 shrink-0" aria-hidden="true" />
                      <span>
                        {sourceExpanded
                          ? `Hide source ticket #${sourceTicketId}`
                          : `Inspect source ticket #${sourceTicketId}`}
                      </span>
                      {sourceExpanded ? (
                        <ChevronUpIcon className="size-3 shrink-0" aria-hidden="true" />
                      ) : (
                        <ChevronDownIcon className="size-3 shrink-0" aria-hidden="true" />
                      )}
                    </Button>
                  </div>

                  {sourceExpanded && (
                    <SourceTicketPreview
                      panelId={sourcePanelId}
                      sourceTicketId={sourceTicketId}
                      detail={ticketDetailsById[sourceTicketId]}
                      loading={Boolean(ticketDetailLoadingById[sourceTicketId])}
                      error={ticketDetailErrorById[sourceTicketId]}
                      onRetry={() => onLoadSourceTicket(sourceTicketId)}
                    />
                  )}
                </div>
              )}
            </div>
          )}

          {blockers.length > 0 && (
            <div className="min-w-0 space-y-1">
              <p className="font-medium text-foreground">Blocked jobs</p>
              <ul className="space-y-1">
                {blockers.map((blocker) => (
                  <li
                    key={`${blocker.ticket_id}-${blocker.title}`}
                    className="min-w-0 rounded-md border border-border/50 bg-panel/60 px-2.5 py-1.5"
                  >
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                      <span className="font-mono text-[11px] font-semibold text-title">
                        #{blocker.ticket_id}
                      </span>
                      <span className="break-words font-medium text-title">{blocker.title}</span>
                      {blocker.duration_minutes != null ? (
                        <span className="font-mono text-[11px] text-faint">
                          {blocker.duration_minutes} min
                        </span>
                      ) : null}
                    </div>
                    {blocker.reason ? (
                      <p className="mt-0.5 break-words text-muted-foreground">{blocker.reason}</p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {nextActionText && (
            <div className="min-w-0 space-y-0.5">
              <p className="font-medium text-foreground">Next action</p>
              <p className="whitespace-pre-line break-words text-pretty text-muted-foreground">
                {nextActionText}
              </p>
            </div>
          )}

          {showBulletin && (
            <div className="min-w-0 space-y-0.5">
              <p className="font-medium text-foreground">Bulletin</p>
              <p className="whitespace-pre-line break-words text-pretty text-muted-foreground">
                {bulletinText}
              </p>
            </div>
          )}

          {proofItems.length > 0 && (
            <ProofEvidenceList
              items={proofItems}
              proofType={detail.proof_type}
              timeZoneHint={timeZoneHint}
              heading="Persisted proof"
              ticketId={ticket.id}
            />
          )}

          {!hasBriefContent && (
            <p className="text-muted-foreground">
              No additional brief details recorded for ticket #{ticket.id}.
            </p>
          )}

          {isPlanningCapacity && (
            <div className="flex items-start gap-1.5 rounded-md border border-border/60 bg-panel/70 px-2.5 py-1.5 text-[11px] text-muted-foreground">
              <InfoIcon className="mt-0.5 size-3.5 shrink-0 text-faint" aria-hidden="true" />
              <span className="break-words">
                Completing this handover logs the cover decision — the flat still requires actual
                pre-arrival/turnover proof to be marked ready.
              </span>
            </div>
          )}
        </div>
      ) : null}
    </div>
  )
}

export function ServerWorkInbox({
  adminPersonas,
  standaloneHandovers,
  teamDecisions,
  openServerTickets,
  loading,
  loadError,
  onRefresh,
  onCompleteHandover,
  onDecideTicket,
}: ServerWorkInboxProps) {
  // Decision card state (strictly in-memory, zero localStorage)
  const [decisionNotes, setDecisionNotes] = React.useState<Record<number, string>>({})
  const [decisionStaffSubByTicket, setDecisionStaffSubByTicket] = React.useState<
    Record<number, string>
  >({})
  const [decisionSubmitting, setDecisionSubmitting] = React.useState<{
    ticketId: number
    choiceKey: string
  } | null>(null)
  const decisionInFlightRef = React.useRef<Set<number>>(new Set())
  const [decisionErrorByTicket, setDecisionErrorByTicket] = React.useState<
    Record<number, string | null>
  >({})
  const [decisionResultByTicket, setDecisionResultByTicket] = React.useState<
    Record<number, DecisionOutcome>
  >({})

  // Standalone handover card state (strictly in-memory, zero localStorage)
  const [handoverNotes, setHandoverNotes] = React.useState<Record<number, string>>({})
  const [handoverStaffSubByTicket, setHandoverStaffSubByTicket] = React.useState<
    Record<number, string>
  >({})
  const [handoverSubmittingId, setHandoverSubmittingId] = React.useState<number | null>(null)
  const handoverInFlightRef = React.useRef<Set<number>>(new Set())
  const [handoverErrorByTicket, setHandoverErrorByTicket] = React.useState<
    Record<number, string | null>
  >({})
  const [handoverResultByTicket, setHandoverResultByTicket] = React.useState<
    Record<number, HandoverOutcome>
  >({})

  // On-demand server ticket detail cache (strictly in-memory, zero localStorage)
  const [expandedTicketIds, setExpandedTicketIds] = React.useState<Record<number, boolean>>({})
  const [ticketDetailsById, setTicketDetailsById] = React.useState<
    Record<number, ServerTicketDetail>
  >({})
  const [ticketDetailLoadingById, setTicketDetailLoadingById] = React.useState<
    Record<number, boolean>
  >({})
  const [ticketDetailErrorById, setTicketDetailErrorById] = React.useState<
    Record<number, string | null>
  >({})
  const ticketDetailInFlightRef = React.useRef<Set<number>>(new Set())

  const [refreshing, setRefreshing] = React.useState(false)

  const handleRefreshClick = React.useCallback(async () => {
    if (refreshing || loading) return
    setRefreshing(true)
    try {
      await onRefresh()
    } finally {
      setRefreshing(false)
    }
  }, [loading, onRefresh, refreshing])

  const resolveStaffPersona = React.useCallback(
    (
      ticket: ServerTicketRecord,
      selectedMap: Record<number, string>
    ): DevPersona | undefined => {
      const explicitSub = selectedMap[ticket.id]
      if (explicitSub) {
        const chosen = adminPersonas.find((p) => p.claims.sub === explicitSub)
        if (chosen) return chosen
      }
      if (ticket.owner_ref) {
        const matchingTeam = adminPersonas.find((p) => p.claims.team === ticket.owner_ref)
        if (matchingTeam) return matchingTeam
      }
      return adminPersonas[0]
    },
    [adminPersonas]
  )

  const loadTicketDetailById = React.useCallback(
    async (ticketId: number, actorOverride?: DevActorClaims) => {
      if (ticketDetailInFlightRef.current.has(ticketId)) {
        return
      }
      const actorClaims = actorOverride ?? adminPersonas[0]?.claims

      if (!actorClaims) {
        setTicketDetailErrorById((prev) => ({
          ...prev,
          [ticketId]: "No authenticated staff actor is available to load ticket details.",
        }))
        return
      }

      ticketDetailInFlightRef.current.add(ticketId)
      setTicketDetailLoadingById((prev) => ({ ...prev, [ticketId]: true }))
      setTicketDetailErrorById((prev) => ({ ...prev, [ticketId]: null }))

      try {
        const detail = await fetchServerTicketDetail(ticketId, actorClaims)
        setTicketDetailsById((prev) => ({
          ...prev,
          [ticketId]: detail,
        }))
        setTicketDetailErrorById((prev) => ({ ...prev, [ticketId]: null }))
      } catch (err) {
        setTicketDetailErrorById((prev) => ({
          ...prev,
          [ticketId]:
            err instanceof Error
              ? err.message
              : `Could not load details for ticket #${ticketId}.`,
        }))
      } finally {
        ticketDetailInFlightRef.current.delete(ticketId)
        setTicketDetailLoadingById((prev) => ({ ...prev, [ticketId]: false }))
      }
    },
    [adminPersonas]
  )

  const loadTicketDetail = React.useCallback(
    async (ticket: ServerTicketRecord, actorOverride?: DevActorClaims) => {
      const actorClaims =
        actorOverride ??
        resolveStaffPersona(ticket, handoverStaffSubByTicket)?.claims ??
        adminPersonas[0]?.claims
      await loadTicketDetailById(ticket.id, actorClaims)
    },
    [adminPersonas, handoverStaffSubByTicket, loadTicketDetailById, resolveStaffPersona]
  )

  const handleToggleTicketDetails = React.useCallback(
    (ticket: ServerTicketRecord, actorOverride?: DevActorClaims) => {
      const willExpand = !expandedTicketIds[ticket.id]
      setExpandedTicketIds((prev) => ({
        ...prev,
        [ticket.id]: willExpand,
      }))
      if (willExpand && !ticketDetailsById[ticket.id]) {
        void loadTicketDetail(ticket, actorOverride)
      }
    },
    [expandedTicketIds, loadTicketDetail, ticketDetailsById]
  )

  const handleSubmitDecision = React.useCallback(
    async (
      ticket: ServerTicketRecord,
      choice: { key: string; label: string; optionId?: string; answer?: string }
    ) => {
      if (decisionInFlightRef.current.has(ticket.id) || decisionSubmitting !== null) {
        return
      }
      const actorPersona = resolveStaffPersona(ticket, decisionStaffSubByTicket)
      if (!actorPersona) {
        setDecisionErrorByTicket((prev) => ({
          ...prev,
          [ticket.id]: "No authenticated staff actor is available to submit this decision.",
        }))
        return
      }
      const requiredTeam = getRequiredTeamRef(ticket)
      const teamLabel = formatOwnerTeamLabel(ticket.owner_ref, ticket.owner_name)
      if (requiredTeam && actorPersona.claims.team !== requiredTeam) {
        setDecisionErrorByTicket((prev) => ({
          ...prev,
          [ticket.id]: `Only a ${teamLabel} (${requiredTeam}) staff member can submit decision #${ticket.id}.`,
        }))
        return
      }

      const trimmedNote = (decisionNotes[ticket.id] ?? "").trim()
      const payload: { option_id?: string; answer?: string; note?: string } = {
        ...(choice.optionId ? { option_id: choice.optionId } : {}),
        ...(choice.answer ? { answer: choice.answer } : {}),
        ...(trimmedNote ? { note: trimmedNote } : {}),
      }

      decisionInFlightRef.current.add(ticket.id)
      setDecisionSubmitting({ ticketId: ticket.id, choiceKey: choice.key })
      setDecisionErrorByTicket((prev) => ({ ...prev, [ticket.id]: null }))

      try {
        const res = await onDecideTicket(ticket.id, payload, actorPersona.claims)
        if (res.ok) {
          setDecisionResultByTicket((prev) => ({
            ...prev,
            [ticket.id]: {
              status: res.status ?? "closed",
              actorName: actorPersona.claims.name ?? actorPersona.label,
              choiceLabel: choice.label,
              ticket,
              ...(trimmedNote ? { note: trimmedNote } : {}),
            },
          }))
          setDecisionNotes((prev) => ({ ...prev, [ticket.id]: "" }))
          setDecisionErrorByTicket((prev) => ({ ...prev, [ticket.id]: null }))
        } else {
          setDecisionErrorByTicket((prev) => ({
            ...prev,
            [ticket.id]: res.error ?? `Decision #${ticket.id} could not be submitted.`,
          }))
        }
      } catch (err) {
        setDecisionErrorByTicket((prev) => ({
          ...prev,
          [ticket.id]:
            err instanceof Error
              ? err.message
              : `Decision #${ticket.id} could not be submitted.`,
        }))
      } finally {
        decisionInFlightRef.current.delete(ticket.id)
        setDecisionSubmitting(null)
      }
    },
    [
      decisionNotes,
      decisionStaffSubByTicket,
      decisionSubmitting,
      onDecideTicket,
      resolveStaffPersona,
    ]
  )

  const handleCompleteHandover = React.useCallback(
    async (ticket: ServerTicketRecord) => {
      if (handoverInFlightRef.current.has(ticket.id) || handoverSubmittingId !== null) {
        return
      }
      const note = (handoverNotes[ticket.id] ?? "").trim()
      if (!note) {
        setHandoverErrorByTicket((prev) => ({
          ...prev,
          [ticket.id]: "Add a short completion note before marking the handover done.",
        }))
        return
      }
      const actorPersona = resolveStaffPersona(ticket, handoverStaffSubByTicket)
      if (!actorPersona) {
        setHandoverErrorByTicket((prev) => ({
          ...prev,
          [ticket.id]: "No authenticated staff actor is available for this team.",
        }))
        return
      }
      const expectedOwnerRef = getRequiredTeamRef(ticket)
      const teamLabel = formatOwnerTeamLabel(ticket.owner_ref, ticket.owner_name)
      if (expectedOwnerRef && actorPersona.claims.team !== expectedOwnerRef) {
        setHandoverErrorByTicket((prev) => ({
          ...prev,
          [ticket.id]: `Only a ${teamLabel} (${expectedOwnerRef}) staff member can complete handover #${ticket.id}.`,
        }))
        return
      }

      handoverInFlightRef.current.add(ticket.id)
      setHandoverSubmittingId(ticket.id)
      setHandoverErrorByTicket((prev) => ({ ...prev, [ticket.id]: null }))

      try {
        const res = await onCompleteHandover(
          ticket.id,
          note,
          actorPersona.claims,
          expectedOwnerRef
        )
        const returnedStatus = (res.status ?? "").trim()
        const isDoneClaimed = returnedStatus.toLowerCase() === "done_claimed"
        const isProvenOrClosed =
          res.ok && isHandoverCompletedStatus(returnedStatus || "proven")

        if (isProvenOrClosed) {
          setHandoverResultByTicket((prev) => ({
            ...prev,
            [ticket.id]: {
              status: returnedStatus || "proven",
              actorName: actorPersona.claims.name ?? actorPersona.label,
              note,
              ticket,
            },
          }))
          setHandoverNotes((prev) => ({ ...prev, [ticket.id]: "" }))
          setHandoverErrorByTicket((prev) => ({ ...prev, [ticket.id]: null }))
          if (expandedTicketIds[ticket.id]) {
            void loadTicketDetailById(ticket.id, actorPersona.claims)
          } else {
            setTicketDetailsById((prev) => {
              if (!(ticket.id in prev)) return prev
              const next = { ...prev }
              delete next[ticket.id]
              return next
            })
          }
        } else {
          if (returnedStatus) {
            setHandoverResultByTicket((prev) => ({
              ...prev,
              [ticket.id]: {
                status: returnedStatus,
                actorName: actorPersona.claims.name ?? actorPersona.label,
                note,
              },
            }))
          }
          setHandoverErrorByTicket((prev) => ({
            ...prev,
            [ticket.id]:
              res.error ??
              (isDoneClaimed
                ? `Server marked handover #${ticket.id} as done_claimed (awaiting proof or verification before proven/closed).`
                : `Handover #${ticket.id} could not be marked done.`),
          }))
        }
      } catch (err) {
        setHandoverErrorByTicket((prev) => ({
          ...prev,
          [ticket.id]:
            err instanceof Error
              ? err.message
              : `Handover #${ticket.id} could not be marked done.`,
        }))
      } finally {
        handoverInFlightRef.current.delete(ticket.id)
        setHandoverSubmittingId(null)
      }
    },
    [
      expandedTicketIds,
      handoverNotes,
      handoverStaffSubByTicket,
      handoverSubmittingId,
      loadTicketDetailById,
      onCompleteHandover,
      resolveStaffPersona,
    ]
  )

  const otherOpenTickets = React.useMemo(() => {
    const listedIds = new Set<number>()
    for (const ticket of teamDecisions) listedIds.add(ticket.id)
    for (const ticket of standaloneHandovers) listedIds.add(ticket.id)
    return openServerTickets.filter((ticket) => !listedIds.has(ticket.id))
  }, [openServerTickets, standaloneHandovers, teamDecisions])

  const totalCount =
    teamDecisions.length + standaloneHandovers.length + otherOpenTickets.length

  const displayedDecisions = React.useMemo(() => {
    const liveIds = new Set(teamDecisions.map((t) => t.id))
    const completed = Object.values(decisionResultByTicket)
      .filter((entry) => entry.ticket && !liveIds.has(entry.ticket.id))
      .map((entry) => entry.ticket!)
    return [...teamDecisions, ...completed]
  }, [teamDecisions, decisionResultByTicket])

  const displayedHandovers = React.useMemo(() => {
    const liveIds = new Set(standaloneHandovers.map((t) => t.id))
    const completed = Object.values(handoverResultByTicket)
      .filter(
        (entry) =>
          entry.ticket &&
          isHandoverCompletedStatus(entry.status) &&
          !liveIds.has(entry.ticket.id)
      )
      .map((entry) => entry.ticket!)
    return [...standaloneHandovers, ...completed]
  }, [standaloneHandovers, handoverResultByTicket])

  return (
    <div className="min-w-0 max-w-full space-y-6" data-server-work-inbox="true">
      {/* Header bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-title">Server Work Inbox</h2>
            <Badge variant="secondary" className="rounded-md font-mono text-[10px]">
              {teamDecisions.length} decisions
            </Badge>
            <Badge variant="warning" className="rounded-md font-mono text-[10px]">
              {standaloneHandovers.length} handovers
            </Badge>
            <Badge variant="outline" className="rounded-md font-mono text-[10px]">
              {otherOpenTickets.length} other open
            </Badge>
          </div>
          <p className="text-xs text-muted-foreground">
            Authoritative server tickets requiring team decisions, standalone handover closure, or follow-up.
          </p>
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={loading || refreshing}
          onClick={() => void handleRefreshClick()}
        >
          <RefreshIcon
            className={cn("size-3.5 shrink-0", (loading || refreshing) && "animate-spin")}
          />
          <span>{loading || refreshing ? "Refreshing…" : "Refresh"}</span>
        </Button>
      </div>

      {/* Top-level load error */}
      {loadError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-destructive-muted px-4 py-3 text-xs text-destructive"
        >
          <div className="flex items-start gap-2">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
            <span>{loadError}</span>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            disabled={loading || refreshing}
            onClick={() => void handleRefreshClick()}
          >
            Retry
          </Button>
        </div>
      )}

      {/* Initial loading indicator */}
      {loading && totalCount === 0 && !loadError && (
        <div className="rounded-xl border border-border/70 bg-panel px-4 py-6 text-center text-xs text-muted-foreground">
          Loading authoritative server work…
        </div>
      )}

      {/* 1. Team Decisions */}
      <section className="space-y-3" aria-label="Team decisions">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-mono text-xs font-semibold uppercase tracking-wide text-faint">
            Team Decisions
          </h3>
          <Badge
            variant={teamDecisions.length > 0 ? "warning" : "secondary"}
            className="rounded-md font-mono text-[10px]"
          >
            {teamDecisions.length}
          </Badge>
        </div>

        {displayedDecisions.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border/70 bg-panel/50 px-4 py-4 text-xs text-muted-foreground">
            No pending team decisions on the server.
          </div>
        ) : (
          <div className="space-y-3">
            {displayedDecisions.map((ticket) => {
              const serverOutcome = decisionResultByTicket[ticket.id]
              const effectiveStatus = isDecisionCompletedStatus(ticket.status)
                ? ticket.status
                : serverOutcome?.status || ticket.status
              const isCompleted = isDecisionCompletedStatus(effectiveStatus)
              const isSubmittingThis = decisionSubmitting?.ticketId === ticket.id
              const actingPersona = resolveStaffPersona(ticket, decisionStaffSubByTicket)
              const requiredTeam = getRequiredTeamRef(ticket)
              const teamLabel = formatOwnerTeamLabel(ticket.owner_ref, ticket.owner_name)
              const matchingTeamPersonas = requiredTeam
                ? adminPersonas.filter((p) => p.claims.team === requiredTeam)
                : adminPersonas
              const firstMatchingPersona = matchingTeamPersonas[0]
              const isWrongTeam = Boolean(
                requiredTeam && actingPersona && actingPersona.claims.team !== requiredTeam
              )
              const noMatchingStaff = Boolean(requiredTeam && matchingTeamPersonas.length === 0)
              const noteDraft = decisionNotes[ticket.id] ?? ""
              const inlineError = decisionErrorByTicket[ticket.id]
              const unitLabel = ticket.unit_name ?? ticket.unit_id
              const dueLabel = formatTimestamp(ticket.answer_by ?? ticket.due_at, unitLabel)
              const decisionPayload = ticket.decision
              const definedOptions = Array.isArray(decisionPayload?.options)
                ? decisionPayload.options
                : []
              const hasDefinedOptions = definedOptions.length > 0

              if (isCompleted) {
                return (
                  <div
                    key={ticket.id}
                    data-team-decision={ticket.id}
                    data-decision-status={effectiveStatus}
                    className="min-w-0 max-w-full space-y-2 rounded-xl border border-success/30 bg-success/5 p-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-0.5">
                        <p className="break-words text-sm font-semibold text-title">
                          Decision #{ticket.id} · {ticket.title}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {teamLabel}
                          {ticket.owner_ref ? ` (${ticket.owner_ref})` : ""}
                          {serverOutcome?.actorName
                            ? ` · Submitted by ${serverOutcome.actorName}`
                            : ""}
                        </p>
                      </div>
                      <Badge
                        variant="success"
                        className="shrink-0 rounded-md font-mono text-[10px]"
                      >
                        {effectiveStatus}
                      </Badge>
                    </div>
                    <div className="flex items-start gap-1.5 text-xs text-success">
                      <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0" />
                      <span>
                        {serverOutcome
                          ? `Decision recorded (${effectiveStatus}): ${serverOutcome.choiceLabel}${
                              serverOutcome.note ? ` — "${serverOutcome.note}"` : ""
                            }`
                          : `Decision recorded on server (${effectiveStatus}).`}
                      </span>
                    </div>
                  </div>
                )
              }

              return (
                <div
                  key={ticket.id}
                  data-team-decision={ticket.id}
                  data-decision-status={effectiveStatus}
                  className="min-w-0 max-w-full space-y-3 rounded-xl border border-border/70 bg-panel p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1">
                      <p className="break-words text-sm font-semibold text-title">
                        Decision #{ticket.id} · {ticket.title}
                      </p>
                      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
                        <span>
                          Team: <span className="font-medium text-foreground">{teamLabel}</span>
                          {ticket.owner_ref ? (
                            <span className="font-mono text-[11px] text-faint">
                              {" "}
                              ({ticket.owner_ref})
                            </span>
                          ) : null}
                        </span>
                        {unitLabel ? <span>· {unitLabel}</span> : null}
                        {dueLabel ? (
                          <span className="inline-flex items-center gap-1 font-mono text-[11px]">
                            <ClockIcon className="size-3 shrink-0" />
                            <span>
                              {ticket.answer_by ? "Answer by" : "Due"} {dueLabel}
                            </span>
                          </span>
                        ) : null}
                      </div>
                    </div>
                    <Badge
                      variant={getTicketStatusBadgeVariant(effectiveStatus)}
                      className="shrink-0 rounded-md font-mono text-[10px]"
                    >
                      {effectiveStatus}
                    </Badge>
                  </div>

                  {/* Decision question / summary / recommendation */}
                  {(decisionPayload?.question ||
                    decisionPayload?.summary ||
                    decisionPayload?.recommendation) && (
                    <div className="space-y-2 rounded-lg border border-border/60 bg-background px-3 py-2.5 text-xs">
                      {decisionPayload.question && (
                        <p className="font-medium text-title">{decisionPayload.question}</p>
                      )}
                      {decisionPayload.summary && (
                        <p className="text-pretty text-muted-foreground">
                          {decisionPayload.summary}
                        </p>
                      )}
                      {decisionPayload.recommendation && (
                        <div className="flex items-start gap-1.5 rounded-md bg-panel px-2.5 py-1.5 text-foreground">
                          <SparklesIcon className="mt-0.5 size-3.5 shrink-0 text-primary" />
                          <span>
                            <span className="font-medium">Recommendation:</span>{" "}
                            {decisionPayload.recommendation}
                          </span>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Per-card Acting staff selector */}
                  <div className="space-y-1.5">
                    <label
                      htmlFor={`decision-staff-${ticket.id}`}
                      className="block text-xs font-medium text-muted-foreground"
                    >
                      Acting staff
                    </label>
                    <div className="flex flex-wrap items-center gap-2">
                      <NativeSelect
                        id={`decision-staff-${ticket.id}`}
                        size="sm"
                        aria-label={`Acting staff for decision #${ticket.id}`}
                        value={actingPersona?.claims.sub ?? ""}
                        disabled={isSubmittingThis || adminPersonas.length === 0}
                        onChange={(e) => {
                          const nextSub = e.target.value
                          setDecisionStaffSubByTicket((prev) => ({
                            ...prev,
                            [ticket.id]: nextSub,
                          }))
                          setDecisionErrorByTicket((prev) => ({
                            ...prev,
                            [ticket.id]: null,
                          }))
                        }}
                        className="min-w-0 flex-1 rounded-lg bg-background [&_select]:max-sm:text-base"
                      >
                        {adminPersonas.length === 0 ? (
                          <NativeSelectOption value="">
                            No staff personas loaded
                          </NativeSelectOption>
                        ) : (
                          adminPersonas.map((persona) => {
                            const matches =
                              !requiredTeam || persona.claims.team === requiredTeam
                            return (
                              <NativeSelectOption
                                key={persona.claims.sub}
                                value={persona.claims.sub}
                              >
                                {persona.label}
                                {!matches ? " (other team)" : ""}
                              </NativeSelectOption>
                            )
                          })
                        )}
                      </NativeSelect>
                      {isWrongTeam && firstMatchingPersona && (
                        <Button
                          type="button"
                          variant="tactile-soft"
                          size="sm"
                          disabled={isSubmittingThis}
                          onClick={() => {
                            setDecisionStaffSubByTicket((prev) => ({
                              ...prev,
                              [ticket.id]: firstMatchingPersona.claims.sub,
                            }))
                            setDecisionErrorByTicket((prev) => ({
                              ...prev,
                              [ticket.id]: null,
                            }))
                          }}
                        >
                          Switch to{" "}
                          {firstMatchingPersona.claims.name ?? firstMatchingPersona.label}
                        </Button>
                      )}
                    </div>
                    {(isWrongTeam || noMatchingStaff) && requiredTeam && (
                      <p className="text-xs text-warning">
                        {noMatchingStaff
                          ? `No loaded staff persona belongs to team "${requiredTeam}".`
                          : `This decision is owned by "${requiredTeam}". Select a matching ${teamLabel} staff member to submit it.`}
                      </p>
                    )}
                  </div>

                  {/* Optional decision note */}
                  <div className="space-y-1.5">
                    <label
                      htmlFor={`decision-note-${ticket.id}`}
                      className="block text-xs font-medium text-muted-foreground"
                    >
                      Decision note (optional)
                    </label>
                    <input
                      id={`decision-note-${ticket.id}`}
                      name={`decisionNote-${ticket.id}`}
                      type="text"
                      aria-label={`Decision note for decision #${ticket.id}`}
                      disabled={isSubmittingThis}
                      value={noteDraft}
                      onChange={(e) => {
                        const nextVal = e.target.value
                        setDecisionNotes((prev) => ({
                          ...prev,
                          [ticket.id]: nextVal,
                        }))
                        if (inlineError) {
                          setDecisionErrorByTicket((prev) => ({
                            ...prev,
                            [ticket.id]: null,
                          }))
                        }
                      }}
                      placeholder="Add rationale or operational context…"
                      className="h-9 w-full rounded-lg border border-border/70 bg-background px-3 text-base text-foreground outline-none placeholder:text-faint focus:border-foreground/30 disabled:opacity-60 sm:text-sm"
                    />
                  </div>

                  {inlineError && (
                    <div
                      role="alert"
                      className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2 text-xs text-destructive"
                    >
                      <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                      <span>{inlineError}</span>
                    </div>
                  )}

                  {/* Clickable option buttons (or Approve / Decline fallback) */}
                  <div className="space-y-2 pt-0.5">
                    {hasDefinedOptions ? (
                      <div className="flex flex-wrap gap-2">
                        {definedOptions.map((option, idx) => {
                          const optionLabel = getDecisionOptionLabel(option)
                          const optionDescription = getDecisionOptionDescription(option)
                          const choiceKey = `opt:${option.id}`
                          const isThisSubmitting =
                            isSubmittingThis &&
                            decisionSubmitting?.choiceKey === choiceKey
                          return (
                            <div key={option.id} className="flex flex-col gap-1">
                              <Button
                                type="button"
                                variant={idx === 0 ? "brand" : "outline"}
                                size="sm"
                                disabled={
                                  decisionSubmitting !== null ||
                                  !actingPersona ||
                                  isWrongTeam ||
                                  noMatchingStaff
                                }
                                onClick={() =>
                                  void handleSubmitDecision(ticket, {
                                    key: choiceKey,
                                    label: optionLabel,
                                    optionId: option.id,
                                  })
                                }
                              >
                                <span>{isThisSubmitting ? "Submitting…" : optionLabel}</span>
                              </Button>
                              {optionDescription ? (
                                <span className="max-w-xs text-[11px] text-muted-foreground">
                                  {optionDescription}
                                </span>
                              ) : null}
                            </div>
                          )
                        })}
                      </div>
                    ) : (
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          variant="brand"
                          size="sm"
                          disabled={
                            decisionSubmitting !== null ||
                            !actingPersona ||
                            isWrongTeam ||
                            noMatchingStaff
                          }
                          onClick={() =>
                            void handleSubmitDecision(ticket, {
                              key: "fallback:approve",
                              label: "Approve",
                              answer: "approve",
                            })
                          }
                        >
                          <CheckIcon className="size-3.5 shrink-0" />
                          <span>
                            {isSubmittingThis &&
                            decisionSubmitting?.choiceKey === "fallback:approve"
                              ? "Submitting…"
                              : "Approve"}
                          </span>
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={
                            decisionSubmitting !== null ||
                            !actingPersona ||
                            isWrongTeam ||
                            noMatchingStaff
                          }
                          onClick={() =>
                            void handleSubmitDecision(ticket, {
                              key: "fallback:decline",
                              label: "Decline",
                              answer: "decline",
                            })
                          }
                        >
                          <span>
                            {isSubmittingThis &&
                            decisionSubmitting?.choiceKey === "fallback:decline"
                              ? "Submitting…"
                              : "Decline"}
                          </span>
                        </Button>
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      {/* 2. Standalone Handovers */}
      <section className="space-y-3" aria-label="Standalone handovers">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-mono text-xs font-semibold uppercase tracking-wide text-faint">
            Standalone Handovers
          </h3>
          <Badge
            variant={standaloneHandovers.length > 0 ? "warning" : "secondary"}
            className="rounded-md font-mono text-[10px]"
          >
            {standaloneHandovers.length}
          </Badge>
        </div>

        {displayedHandovers.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border/70 bg-panel/50 px-4 py-4 text-xs text-muted-foreground">
            No standalone handovers without a linked case.
          </div>
        ) : (
          <div className="space-y-3">
            {displayedHandovers.map((ticket) => {
              const serverOutcome = handoverResultByTicket[ticket.id]
              const effectiveStatus = isHandoverCompletedStatus(ticket.status)
                ? ticket.status
                : serverOutcome?.status || ticket.status
              const isCompleted = isHandoverCompletedStatus(effectiveStatus)
              const isSubmitting = handoverSubmittingId === ticket.id
              const actingPersona = resolveStaffPersona(ticket, handoverStaffSubByTicket)
              const requiredTeam = getRequiredTeamRef(ticket)
              const teamLabel = formatOwnerTeamLabel(ticket.owner_ref, ticket.owner_name)
              const matchingTeamPersonas = requiredTeam
                ? adminPersonas.filter((p) => p.claims.team === requiredTeam)
                : adminPersonas
              const firstMatchingPersona = matchingTeamPersonas[0]
              const isWrongTeam = Boolean(
                requiredTeam && actingPersona && actingPersona.claims.team !== requiredTeam
              )
              const noMatchingStaff = Boolean(requiredTeam && matchingTeamPersonas.length === 0)
              const noteDraft = handoverNotes[ticket.id] ?? ""
              const inlineError = handoverErrorByTicket[ticket.id]
              const unitLabel = ticket.unit_name ?? ticket.unit_id
              const dueLabel = formatTimestamp(ticket.due_at ?? ticket.planned_at, unitLabel)
              const blockedBy = ticket.blocked_by ?? []
              const isPlanningCapacity = ticket.kind === "planning_capacity"
              const needsAssignmentReview = isAssignmentReview(ticket.kind)
              const isDetailsExpanded = Boolean(expandedTicketIds[ticket.id])
              const detailsPanelId = `ticket-details-panel-${ticket.id}`
              const detailActorClaims = actingPersona?.claims ?? adminPersonas[0]?.claims

              if (isCompleted) {
                return (
                  <div
                    key={ticket.id}
                    data-standalone-handover={ticket.id}
                    data-handover-status={effectiveStatus}
                    className="min-w-0 max-w-full space-y-2 rounded-xl border border-success/30 bg-success/5 p-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-0.5">
                        <p className="break-words text-sm font-semibold text-title">
                          Handover #{ticket.id} · {ticket.title}
                        </p>
                        <p className="break-words text-xs text-muted-foreground">
                          {teamLabel}
                          {ticket.owner_ref ? ` (${ticket.owner_ref})` : ""}
                          {serverOutcome?.actorName
                            ? ` · Completed by ${serverOutcome.actorName}`
                            : ""}
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                        {needsAssignmentReview && (
                          <Badge
                            variant="outline"
                            className="rounded-md font-mono text-[10px]"
                          >
                            Assignment review
                          </Badge>
                        )}
                        {isPlanningCapacity && (
                          <Badge
                            variant="warning"
                            className="rounded-md font-mono text-[10px]"
                          >
                            Capacity coverage
                          </Badge>
                        )}
                        <Badge
                          variant="success"
                          className="shrink-0 rounded-md font-mono text-[10px]"
                        >
                          {effectiveStatus}
                        </Badge>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          aria-expanded={isDetailsExpanded}
                          aria-controls={detailsPanelId}
                          data-ticket-details-toggle={ticket.id}
                          onClick={() => handleToggleTicketDetails(ticket, detailActorClaims)}
                        >
                          <span>{isDetailsExpanded ? "Hide details" : "Details"}</span>
                          {isDetailsExpanded ? (
                            <ChevronUpIcon className="size-3 shrink-0" aria-hidden="true" />
                          ) : (
                            <ChevronDownIcon className="size-3 shrink-0" aria-hidden="true" />
                          )}
                        </Button>
                      </div>
                    </div>
                    <div className="flex items-start gap-1.5 text-xs text-success">
                      <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      <span className="break-words">
                        {serverOutcome?.note
                          ? `Marked ${effectiveStatus} on server: "${serverOutcome.note}"`
                          : `Marked ${effectiveStatus} on server.`}
                      </span>
                    </div>
                    {isDetailsExpanded && (
                      <TicketDetailsPanel
                        panelId={detailsPanelId}
                        ticket={ticket}
                        detail={ticketDetailsById[ticket.id]}
                        loading={Boolean(ticketDetailLoadingById[ticket.id])}
                        error={ticketDetailErrorById[ticket.id]}
                        onRetry={() => void loadTicketDetail(ticket, detailActorClaims)}
                        ticketDetailsById={ticketDetailsById}
                        ticketDetailLoadingById={ticketDetailLoadingById}
                        ticketDetailErrorById={ticketDetailErrorById}
                        onLoadSourceTicket={(sourceId) =>
                          void loadTicketDetailById(sourceId, detailActorClaims)
                        }
                      />
                    )}
                  </div>
                )
              }

              return (
                <div
                  key={ticket.id}
                  data-standalone-handover={ticket.id}
                  data-handover-status={effectiveStatus}
                  className="min-w-0 max-w-full space-y-3 rounded-xl border border-border/70 bg-panel p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1">
                      <p className="break-words text-sm font-semibold text-title">
                        Handover #{ticket.id} · {ticket.title}
                      </p>
                      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
                        <span>
                          Assigned team:{" "}
                          <span className="font-medium text-foreground">{teamLabel}</span>
                          {ticket.owner_ref ? (
                            <span className="font-mono text-[11px] text-faint">
                              {" "}
                              ({ticket.owner_ref})
                            </span>
                          ) : null}
                        </span>
                        {unitLabel ? <span className="break-words">· {unitLabel}</span> : null}
                        {dueLabel ? (
                          <span className="inline-flex items-center gap-1 font-mono text-[11px]">
                            <ClockIcon className="size-3 shrink-0" aria-hidden="true" />
                            <span>Due {dueLabel}</span>
                          </span>
                        ) : null}
                      </div>
                    </div>
                    <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                      {needsAssignmentReview && (
                        <Badge
                          variant="outline"
                          className="rounded-md font-mono text-[10px]"
                        >
                          Assignment review
                        </Badge>
                      )}
                      {isPlanningCapacity && (
                        <Badge
                          variant="warning"
                          className="rounded-md font-mono text-[10px]"
                        >
                          Capacity coverage
                        </Badge>
                      )}
                      {blockedBy.length > 0 && (
                        <Badge
                          variant="destructive"
                          className="rounded-md font-mono text-[10px]"
                        >
                          Blocked by {blockedBy.map((id) => `#${id}`).join(", ")}
                        </Badge>
                      )}
                      <Badge
                        variant={getTicketStatusBadgeVariant(effectiveStatus)}
                        className="rounded-md font-mono text-[10px]"
                      >
                        {effectiveStatus}
                      </Badge>
                      <Button
                        type="button"
                        variant="ghost"
                        size="xs"
                        aria-expanded={isDetailsExpanded}
                        aria-controls={detailsPanelId}
                        data-ticket-details-toggle={ticket.id}
                        onClick={() => handleToggleTicketDetails(ticket, detailActorClaims)}
                      >
                        <span>{isDetailsExpanded ? "Hide details" : "Details"}</span>
                        {isDetailsExpanded ? (
                          <ChevronUpIcon className="size-3 shrink-0" aria-hidden="true" />
                        ) : (
                          <ChevronDownIcon className="size-3 shrink-0" aria-hidden="true" />
                        )}
                      </Button>
                    </div>
                  </div>

                  {isDetailsExpanded && (
                    <TicketDetailsPanel
                      panelId={detailsPanelId}
                      ticket={ticket}
                      detail={ticketDetailsById[ticket.id]}
                      loading={Boolean(ticketDetailLoadingById[ticket.id])}
                      error={ticketDetailErrorById[ticket.id]}
                      onRetry={() => void loadTicketDetail(ticket, detailActorClaims)}
                      ticketDetailsById={ticketDetailsById}
                      ticketDetailLoadingById={ticketDetailLoadingById}
                      ticketDetailErrorById={ticketDetailErrorById}
                      onLoadSourceTicket={(sourceId) =>
                        void loadTicketDetailById(sourceId, detailActorClaims)
                      }
                    />
                  )}

                  {/* Acting staff selector */}
                  <div className="space-y-1.5">
                    <label
                      htmlFor={`standalone-handover-staff-${ticket.id}`}
                      className="block text-xs font-medium text-muted-foreground"
                    >
                      Acting staff
                    </label>
                    <div className="flex flex-wrap items-center gap-2">
                      <NativeSelect
                        id={`standalone-handover-staff-${ticket.id}`}
                        size="sm"
                        aria-label={`Acting staff for handover #${ticket.id}`}
                        value={actingPersona?.claims.sub ?? ""}
                        disabled={isSubmitting || adminPersonas.length === 0}
                        onChange={(e) => {
                          const nextSub = e.target.value
                          setHandoverStaffSubByTicket((prev) => ({
                            ...prev,
                            [ticket.id]: nextSub,
                          }))
                          setHandoverErrorByTicket((prev) => ({
                            ...prev,
                            [ticket.id]: null,
                          }))
                        }}
                        className="min-w-0 flex-1 rounded-lg bg-background [&_select]:max-sm:text-base"
                      >
                        {adminPersonas.length === 0 ? (
                          <NativeSelectOption value="">
                            No staff personas loaded
                          </NativeSelectOption>
                        ) : (
                          adminPersonas.map((persona) => {
                            const matches =
                              !requiredTeam || persona.claims.team === requiredTeam
                            return (
                              <NativeSelectOption
                                key={persona.claims.sub}
                                value={persona.claims.sub}
                              >
                                {persona.label}
                                {!matches ? " (other team)" : ""}
                              </NativeSelectOption>
                            )
                          })
                        )}
                      </NativeSelect>
                      {isWrongTeam && firstMatchingPersona && (
                        <Button
                          type="button"
                          variant="tactile-soft"
                          size="sm"
                          disabled={isSubmitting}
                          onClick={() => {
                            setHandoverStaffSubByTicket((prev) => ({
                              ...prev,
                              [ticket.id]: firstMatchingPersona.claims.sub,
                            }))
                            setHandoverErrorByTicket((prev) => ({
                              ...prev,
                              [ticket.id]: null,
                            }))
                          }}
                        >
                          Switch to{" "}
                          {firstMatchingPersona.claims.name ?? firstMatchingPersona.label}
                        </Button>
                      )}
                    </div>
                    {(isWrongTeam || noMatchingStaff) && requiredTeam && (
                      <p className="text-xs text-warning">
                        {noMatchingStaff
                          ? `No loaded staff persona belongs to team "${requiredTeam}".`
                          : `This handover is owned by "${requiredTeam}". Select a matching ${teamLabel} staff member to mark it done.`}
                      </p>
                    )}
                  </div>

                  {/* Required completion note */}
                  <div className="space-y-1.5">
                    <label
                      htmlFor={`standalone-handover-note-${ticket.id}`}
                      className="block text-xs font-medium text-muted-foreground"
                    >
                      Completion note
                    </label>
                    <textarea
                      id={`standalone-handover-note-${ticket.id}`}
                      name={`standaloneHandoverNote-${ticket.id}`}
                      aria-label={`Completion note for handover #${ticket.id}`}
                      rows={2}
                      disabled={isSubmitting}
                      value={noteDraft}
                      onChange={(e) => {
                        const nextVal = e.target.value
                        setHandoverNotes((prev) => ({
                          ...prev,
                          [ticket.id]: nextVal,
                        }))
                        if (inlineError) {
                          setHandoverErrorByTicket((prev) => ({
                            ...prev,
                            [ticket.id]: null,
                          }))
                        }
                      }}
                      placeholder="Summarize verification and handover completion…"
                      className="field-sizing-content min-h-16 w-full resize-none rounded-lg border border-border/70 bg-background px-3 py-2 text-base leading-relaxed text-foreground outline-none placeholder:text-faint focus:border-foreground/30 disabled:opacity-60 sm:text-sm"
                    />
                  </div>

                  {inlineError && (
                    <div
                      role="alert"
                      className="flex items-start gap-2 rounded-lg bg-destructive-muted px-3 py-2 text-xs text-destructive"
                    >
                      <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                      <span>{inlineError}</span>
                    </div>
                  )}

                  {needsAssignmentReview && ticket.status !== "accepted" && (
                    <div
                      role="status"
                      className="rounded-lg border border-warning/35 bg-warning-muted/45 px-3 py-2 text-xs text-foreground"
                    >
                      These handovers must be assigned and accepted in{" "}
                      <span className="font-semibold">Assignment review</span> before recording
                      completion proof.
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-end gap-2">
                    <Button
                      type="button"
                      variant="brand"
                      size="sm"
                      disabled={
                        isSubmitting ||
                        handoverSubmittingId !== null ||
                        !noteDraft.trim() ||
                        !actingPersona ||
                        isWrongTeam ||
                        noMatchingStaff ||
                        (needsAssignmentReview && ticket.status !== "accepted")
                      }
                      onClick={() => void handleCompleteHandover(ticket)}
                    >
                      <CheckIcon className="size-3.5 shrink-0" />
                      <span>{isSubmitting ? "Completing…" : "Mark Handover Done"}</span>
                    </Button>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      {/* 3. Other Open Server Work */}
      <section className="space-y-3" aria-label="Other open server work">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-mono text-xs font-semibold uppercase tracking-wide text-faint">
            Other Open Server Work
          </h3>
          <Badge variant="outline" className="rounded-md font-mono text-[10px]">
            {otherOpenTickets.length}
          </Badge>
        </div>

        {otherOpenTickets.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border/70 bg-panel/50 px-4 py-4 text-xs text-muted-foreground">
            No other open server tickets.
          </div>
        ) : (
          <div className="divide-y divide-border/60 rounded-xl border border-border/70 bg-panel">
            {otherOpenTickets.map((ticket) => {
              const ownerDisplay =
                ticket.owner_name?.trim() ||
                formatOwnerTeamLabel(ticket.owner_ref, undefined)
              const unitLabel = ticket.unit_name ?? ticket.unit_id
              const dueLabel = formatTimestamp(ticket.due_at, unitLabel)
              const blockedBy = ticket.blocked_by ?? []
              const isPlanningCapacity = ticket.kind === "planning_capacity"
              const needsAssignmentReview = isAssignmentReview(ticket.kind)
              const isDetailsExpanded = Boolean(expandedTicketIds[ticket.id])
              const detailsPanelId = `ticket-details-panel-${ticket.id}`
              const rowActorClaims =
                resolveStaffPersona(ticket, handoverStaffSubByTicket)?.claims ??
                adminPersonas[0]?.claims

              return (
                <div
                  key={ticket.id}
                  data-server-ticket={ticket.id}
                  className="min-w-0 max-w-full space-y-2 px-4 py-2.5 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                        <span className="font-mono text-[11px] font-semibold text-faint">
                          #{ticket.id}
                        </span>
                        <Badge
                          variant="secondary"
                          className="rounded-md font-mono text-[10px]"
                        >
                          {ticket.type}
                        </Badge>
                        {needsAssignmentReview && (
                          <Badge
                            variant="outline"
                            className="rounded-md font-mono text-[10px]"
                          >
                            Assignment review
                          </Badge>
                        )}
                        {isPlanningCapacity && (
                          <Badge
                            variant="warning"
                            className="rounded-md font-mono text-[10px]"
                          >
                            Capacity coverage
                          </Badge>
                        )}
                        <span className="min-w-0 max-w-full truncate font-medium text-title">
                          {ticket.title}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
                        <span>
                          {ownerDisplay}
                          {ticket.owner_ref && ticket.owner_ref !== ownerDisplay ? (
                            <span className="font-mono text-faint">
                              {" "}
                              ({ticket.owner_ref})
                            </span>
                          ) : null}
                        </span>
                        {unitLabel ? <span className="break-words">· {unitLabel}</span> : null}
                        {dueLabel ? (
                          <span className="font-mono">· Due {dueLabel}</span>
                        ) : null}
                      </div>
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                      {blockedBy.length > 0 && (
                        <Badge
                          variant="destructive"
                          className="rounded-md font-mono text-[10px]"
                        >
                          Blocked by {blockedBy.map((id) => `#${id}`).join(", ")}
                        </Badge>
                      )}
                      <Badge
                        variant={getTicketStatusBadgeVariant(ticket.status)}
                        className="rounded-md font-mono text-[10px]"
                      >
                        {ticket.status}
                      </Badge>
                      <Button
                        type="button"
                        variant="ghost"
                        size="xs"
                        aria-expanded={isDetailsExpanded}
                        aria-controls={detailsPanelId}
                        data-ticket-details-toggle={ticket.id}
                        onClick={() => handleToggleTicketDetails(ticket, rowActorClaims)}
                      >
                        <span>{isDetailsExpanded ? "Hide details" : "Details"}</span>
                        {isDetailsExpanded ? (
                          <ChevronUpIcon className="size-3 shrink-0" aria-hidden="true" />
                        ) : (
                          <ChevronDownIcon className="size-3 shrink-0" aria-hidden="true" />
                        )}
                      </Button>
                    </div>
                  </div>

                  {isDetailsExpanded && (
                    <TicketDetailsPanel
                      panelId={detailsPanelId}
                      ticket={ticket}
                      detail={ticketDetailsById[ticket.id]}
                      loading={Boolean(ticketDetailLoadingById[ticket.id])}
                      error={ticketDetailErrorById[ticket.id]}
                      onRetry={() => void loadTicketDetail(ticket, rowActorClaims)}
                      ticketDetailsById={ticketDetailsById}
                      ticketDetailLoadingById={ticketDetailLoadingById}
                      ticketDetailErrorById={ticketDetailErrorById}
                      onLoadSourceTicket={(sourceId) =>
                        void loadTicketDetailById(sourceId, rowActorClaims)
                      }
                    />
                  )}
                </div>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
