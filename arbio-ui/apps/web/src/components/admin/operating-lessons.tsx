import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  CheckIcon,
  ChevronDownIcon,
  CircleAlertIcon,
  ClockIcon,
  HistoryIcon,
  InfoIcon,
  Loader2Icon,
  PenIcon,
  SparklesIcon,
  TriangleAlertIcon,
  UsersIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

import { ClassifyReportedWork } from "@/components/admin/classify-reported-work"
import type { DevActorClaims } from "@/data/types"
import { isAssignmentReview } from "@/lib/assignment-review"
import { operatorRequest } from "@/lib/operator-api"
import { fetchServerTicketDetail } from "@/lib/peak-season-api"
import type { ServerTicketDetail } from "@/lib/peak-season-types"

type OnShiftPerson = {
  sub?: string
  name?: string
  until?: string | null
}

type CoverageInfo = {
  team: string
  eligible?: boolean
  on_shift?: unknown
  next_available_at?: string | null
}

type Confidence = { supporting_stays: number; required_stays: number; demo: boolean }

type Decision = {
  confidence?: Confidence
  status: string
  team: string | null
  reason: string
  lesson_id?: number | null
  source_ticket_id?: number | null
  coverage?: CoverageInfo | null
}

type CorrectionRecord = {
  id: number
  scope?: "once" | "property" | string
  owner_ref?: string
  reason?: string
  actor_name?: string | null
  actor_sub?: string | null
  assigned_at?: string | null
}

type CorrectionView = {
  ticket_id?: number
  can_teach_property?: boolean
  status: string
  work_type: string
  work_label?: string | null
  source_excerpt?: string | null
  property_id: string
  owner_ref: string
  decision?: Decision | null
  correction?: CorrectionRecord | null
  eligible_teams: CoverageInfo[]
}

type ReplayResult = {
  lesson_id?: number
  ticket_id?: number
  as_of?: string | null
  before: Decision
  after: Decision
  matched?: boolean
}

type LessonEvidence = {
  accepted_by?: string
  accepted_at?: string
  proved_at?: string
  proof_kind?: string
  note?: string
}

type Lesson = {
  id: number
  property_id: string
  work_type: string
  owner_ref?: string
  team?: string
  status: string
  source_ticket_id: number
  source_case_id?: number | null
  reason?: string
  evidence?: LessonEvidence | null
  replay?: ReplayResult | null
  created_at?: string | null
  approved_at?: string | null
  approved_by?: string | null
  rejected_at?: string | null
  rejected_by?: string | null
  rejection_reason?: string | null
  confidence?: Confidence
  can_renew_approval?: boolean
  blocked_reason?: string | null
}

type LessonRun = {
  id: number
  trigger: string
  actor_sub: string
  created_at: string
  candidates: number
}

type Ticket = {
  id: number
  title: string
  kind?: string | null
  status?: string | null
  unit_name?: string | null
  owner_ref?: string | null
}

const fieldClass =
  "w-full min-w-0 rounded-lg border border-border/80 bg-background px-2.5 py-1.5 text-sm text-foreground outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/25 disabled:cursor-not-allowed disabled:opacity-60"

const TEAM_LABELS: Record<string, string> = {
  central_ops: "Central Ops",
  property_management: "Property Management",
  property_management_de: "Property Management (DE)",
  property_management_at: "Property Management (AT)",
  guest_comm_de_at: "Guest Comm (DE/AT)",
  guest_communication: "Guest Communication",
  guest_experience: "Guest Experience",
  finops: "FinOps",
  maintenance: "Maintenance",
  cleaning: "Cleaning Partner",
}

const WORK_TYPE_LABELS: Record<string, string> = {
  interior_lock: "Interior lock",
  exterior_lock: "Exterior lock",
  unknown_lock: "Unknown lock",
}

const TICKET_STATUS_LABELS: Record<string, string> = {
  on_hold: "On hold",
  open: "Open",
  offered: "Offered",
  accepted: "Accepted",
  proven: "Proven",
  closed: "Closed",
  blocked: "Blocked",
}

const REASSIGNABLE_STATUSES = new Set(["on_hold", "open", "offered", "accepted"])

// Persist the selected review ticket across acting-staff remounts in the same session.
let rememberedTicketId = ""

function formatTeamLabel(team: string | null | undefined): string {
  if (!team) return "Unassigned"
  const key = team.trim().toLowerCase()
  if (TEAM_LABELS[key]) return TEAM_LABELS[key]
  return key
    .split("_")
    .filter(Boolean)
    .map((part) =>
      part.length <= 2 ? part.toUpperCase() : part[0].toUpperCase() + part.slice(1)
    )
    .join(" ")
}

function formatWorkType(workType: string | null | undefined): string {
  if (!workType) return "Unknown work type"
  const key = workType.trim().toLowerCase()
  if (WORK_TYPE_LABELS[key]) return WORK_TYPE_LABELS[key]
  const parts = key.split(":")
  if (parts.length === 3 && parts[0] === "work") {
    return `${parts[2].replaceAll("-", " ")} · ${parts[1]}`
  }
  return key
    .split("_")
    .filter(Boolean)
    .map((part, idx) => (idx === 0 ? part[0].toUpperCase() + part.slice(1) : part))
    .join(" ")
}

function formatTicketStatus(status: string | null | undefined): string {
  if (!status) return "Unknown"
  const key = status.trim().toLowerCase()
  if (TICKET_STATUS_LABELS[key]) return TICKET_STATUS_LABELS[key]
  return key.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase())
}

function getStatusBadgeVariant(
  status: string | null | undefined
): "success" | "warning" | "destructive" | "secondary" {
  const key = (status ?? "").trim().toLowerCase()
  if (key === "proven" || key === "closed" || key === "approved") return "success"
  if (key === "on_hold" || key === "pending" || key === "open" || key === "offered") {
    return "warning"
  }
  if (key === "rejected" || key === "blocked" || key === "escalated") return "destructive"
  return "secondary"
}

function formatProofKind(kind: string | null | undefined): string {
  if (!kind) return "Recorded proof"
  if (kind === "staff_note") return "Staff observation note"
  return kind.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase())
}

function resolveTimeZone(hint?: string | null): string {
  if (hint && /(?:_at$|vienna|wien)/i.test(hint)) return "Europe/Vienna"
  return "Europe/Berlin"
}

function formatLocalDateTime(iso: string | null | undefined, hint?: string | null): string {
  if (!iso) return ""
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return iso
  try {
    return new Intl.DateTimeFormat("en-GB", {
      timeZone: resolveTimeZone(hint),
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      timeZoneName: "short",
    }).format(parsed)
  } catch {
    return iso
  }
}

function extractOnShiftPeople(raw: unknown): OnShiftPerson[] {
  if (!Array.isArray(raw)) return []
  return raw
    .filter((entry): entry is Record<string, unknown> => Boolean(entry && typeof entry === "object"))
    .map((entry) => ({
      sub: typeof entry.sub === "string" ? entry.sub : undefined,
      name: typeof entry.name === "string" ? entry.name : undefined,
      until: typeof entry.until === "string" ? entry.until : null,
    }))
}

function formatTeamOptionAvailability(entry: CoverageInfo): string {
  const people = extractOnShiftPeople(entry.on_shift)
  if (people.length > 0) {
    const names = people
      .map((p) => p.name || p.sub)
      .filter((n): n is string => Boolean(n))
    return names.length > 0
      ? `${people.length} on shift (${names.join(", ")})`
      : `${people.length} on shift`
  }
  if (entry.next_available_at) {
    return `Off shift · next ${formatLocalDateTime(entry.next_available_at, entry.team)}`
  }
  return "Off shift"
}

function formatTicketOptionLabel(t: Ticket): string {
  const parts = [`#${t.id}`, t.title]
  if (t.status) parts.push(formatTicketStatus(t.status))
  if (t.unit_name) parts.push(t.unit_name)
  return parts.join(" · ")
}

function extractProofNotes(
  rawProof: unknown
): { note: string; kind?: string; at?: string }[] {
  if (!Array.isArray(rawProof)) return []
  const out: { note: string; kind?: string; at?: string }[] = []
  for (const item of rawProof) {
    if (!item || typeof item !== "object") continue
    const rec = item as Record<string, unknown>
    const note =
      typeof rec.note === "string" && rec.note.trim()
        ? rec.note.trim()
        : typeof rec.text === "string" && rec.text.trim()
          ? rec.text.trim()
          : null
    if (note) {
      out.push({
        note,
        kind: typeof rec.kind === "string" ? rec.kind : undefined,
        at: typeof rec.at === "string" ? rec.at : undefined,
      })
    }
  }
  return out
}

function extractPropertyFromDetail(detail: ServerTicketDetail): string | null {
  const route = detail.brief?.assignment_route
  if (route && typeof route === "object") {
    const prop = (route as Record<string, unknown>).property_id
    if (typeof prop === "string" && prop.trim()) return prop.trim()
  }
  return null
}

function isSuspendedApprovedLesson(item: Lesson): boolean {
  return item.status === "approved" && Boolean(item.blocked_reason)
}

function SourceTicket({
  id,
  actor,
  label,
  refreshKey,
}: {
  id: number
  actor: DevActorClaims
  label?: string
  refreshKey?: string | number
}) {
  const [isOpen, setIsOpen] = React.useState(false)
  const [openNonce, setOpenNonce] = React.useState(0)
  const fetchKey = `${actor.sub}:${id}:${refreshKey ?? ""}:${openNonce}`
  const [state, setState] = React.useState<{
    key: string
    source: ServerTicketDetail | null
    error: string
  }>({ key: "", source: null, error: "" })

  React.useEffect(() => {
    if (!isOpen) return
    const ac = new AbortController()
    void fetchServerTicketDetail(id, actor, ac.signal)
      .then((ticket) => {
        if (!ac.signal.aborted) {
          setState({ key: fetchKey, source: ticket, error: "" })
        }
      })
      .catch((e: unknown) => {
        if (!ac.signal.aborted) {
          setState({
            key: fetchKey,
            source: null,
            error:
              e instanceof Error ? e.message : `Could not load source ticket #${id}.`,
          })
        }
      })
    return () => ac.abort()
  }, [actor, fetchKey, id, isOpen])

  const source = state.key === fetchKey ? state.source : null
  const error = state.key === fetchKey ? state.error : ""
  const loading = isOpen && state.key !== fetchKey

  const proofNotes = source ? extractProofNotes(source.proof) : []
  const propertyId = source ? extractPropertyFromDetail(source) : null

  return (
    <details
      className="rounded-lg border border-border/80 bg-background/70 text-xs"
      onToggle={(event) => {
        const nextOpen = event.currentTarget.open
        setIsOpen(nextOpen)
        if (nextOpen) {
          setOpenNonce((n) => n + 1)
        }
      }}
    >
      <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 px-3 py-2 font-medium text-foreground select-none hover:bg-muted/40">
        <span>{label ?? `Source ticket #${id}`}</span>
        <span className="text-[11px] font-normal text-muted-foreground">
          Inspect receipt &amp; proof
        </span>
      </summary>
      <div className="space-y-2 border-t border-border/70 px-3 py-2.5">
        {loading && (
          <div className="flex items-center gap-1.5 text-muted-foreground">
            <Loader2Icon className="size-3.5 animate-spin" aria-hidden="true" />
            <span>Loading source ticket #{id}…</span>
          </div>
        )}
        {error && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-2.5 py-2 text-destructive"
          >
            <span className="min-w-0 break-words">{error}</span>
            <Button
              size="xs"
              type="button"
              variant="outline"
              onClick={() => setOpenNonce((n) => n + 1)}
            >
              Retry
            </Button>
          </div>
        )}
        {source && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="min-w-0 font-medium text-foreground break-words">
                #{source.id} · {source.title}
              </p>
              <Badge variant={getStatusBadgeVariant(source.status)}>
                {formatTicketStatus(source.status)}
              </Badge>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground">
              {(source.unit_name || source.unit_id) && (
                <span>
                  Unit: <strong className="font-medium text-foreground">{source.unit_name || source.unit_id}</strong>
                </span>
              )}
              {propertyId && (
                <span>
                  Property: <strong className="font-medium text-foreground">{propertyId}</strong>
                </span>
              )}
              <span>
                Owner:{" "}
                <strong className="font-medium text-foreground">
                  {source.owner_name || formatTeamLabel(source.owner_ref)}
                </strong>
              </span>
            </div>
            <div className="space-y-1 rounded-md bg-muted/60 p-2">
              <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                Persisted proof notes
              </p>
              {proofNotes.length > 0 ? (
                <ul className="space-y-1.5">
                  {proofNotes.map((entry, idx) => (
                    <li key={idx} className="space-y-0.5 text-foreground break-words">
                      <p>{entry.note}</p>
                      {(entry.kind || entry.at) && (
                        <p className="text-[11px] text-muted-foreground">
                          {entry.kind ? formatProofKind(entry.kind) : null}
                          {entry.kind && entry.at ? " · " : null}
                          {entry.at ? formatLocalDateTime(entry.at) : null}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-muted-foreground">No persisted proof notes recorded yet.</p>
              )}
            </div>
          </div>
        )}
      </div>
    </details>
  )
}

function ReplayComparisonCard({
  title,
  subtitle,
  asOfLabel = "Evaluated at",
  coverageLabel = "Coverage",
  replay,
}: {
  title: string
  subtitle?: string
  asOfLabel?: string
  coverageLabel?: string
  replay: ReplayResult
}) {
  const matched = replay.matched
  const afterCoverage = replay.after.coverage
  const afterOnShift = afterCoverage ? extractOnShiftPeople(afterCoverage.on_shift) : []

  return (
    <div className="space-y-2 rounded-lg border border-border/80 bg-muted/30 p-3 text-xs">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="font-semibold text-foreground">{title}</span>
            {replay.ticket_id != null && (
              <span className="text-muted-foreground">Ticket #{replay.ticket_id}</span>
            )}
            {replay.as_of && (
              <span className="text-muted-foreground">
                · {asOfLabel}: {formatLocalDateTime(replay.as_of)}
              </span>
            )}
          </div>
          {typeof matched === "boolean" && (
            <Badge variant={matched ? "success" : "warning"}>
              {matched ? "Scope matched" : "Outside scope (held)"}
            </Badge>
          )}
        </div>
        {subtitle && <p className="text-[11px] text-muted-foreground">{subtitle}</p>}
      </div>

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <div className="min-w-0 space-y-1 rounded-md border border-border/70 bg-background p-2.5">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              Before (baseline)
            </span>
            <Badge variant={getStatusBadgeVariant(replay.before.status)}>
              {formatTicketStatus(replay.before.status)}
            </Badge>
          </div>
          <p className="font-medium text-foreground">
            {formatTeamLabel(replay.before.team)}
          </p>
          <p className="text-muted-foreground break-words">{replay.before.reason}</p>
        </div>

        <div
          className={cn(
            "min-w-0 space-y-1 rounded-md border p-2.5",
            matched === true && replay.after.status === "open"
              ? "border-success/30 bg-success-muted/30"
              : "border-border/70 bg-background"
          )}
        >
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <span className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              <ArrowRightIcon className="size-3" aria-hidden="true" />
              After (with lesson)
            </span>
            <Badge variant={getStatusBadgeVariant(replay.after.status)}>
              {formatTicketStatus(replay.after.status)}
            </Badge>
          </div>
          <p className="font-medium text-foreground">
            {formatTeamLabel(replay.after.team)}
          </p>
          <p className="text-muted-foreground break-words">{replay.after.reason}</p>
          {afterCoverage && (
            <p className="pt-0.5 text-[11px] text-muted-foreground">
              {coverageLabel}:{" "}
              {afterOnShift.length > 0
                ? `${afterOnShift.length} on shift (${afterOnShift
                    .map((p) => p.name || p.sub)
                    .filter(Boolean)
                    .join(", ")})`
                : afterCoverage.next_available_at
                  ? `Off shift · next ${formatLocalDateTime(afterCoverage.next_available_at, afterCoverage.team)}`
                  : "Off shift / unverified"}
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

function TeamAssignmentBoard({
  tickets,
  selectedId,
  assignment,
  busy,
  onSelect,
  onMove,
}: {
  tickets: Ticket[]
  selectedId: string
  assignment: CorrectionView | null
  busy: boolean
  onSelect: (id: string) => void
  onMove: (team: string) => void
}) {
  const visible = tickets.filter(
    (item) => REASSIGNABLE_STATUSES.has(item.status ?? "") || String(item.id) === selectedId
  )
  if (!visible.length) return null
  const owner = (item: Ticket) =>
    (String(item.id) === selectedId && assignment?.owner_ref) || item.owner_ref || ""
  const teams = new Set(visible.map(owner))
  for (const entry of assignment?.eligible_teams ?? []) teams.add(entry.team)

  return (
    <section aria-label="Team assignment board" className="min-w-0">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from(teams).map((team) => {
          const columnItems = visible.filter((item) => owner(item) === team)
          const canDrop =
            !busy &&
            assignment &&
            REASSIGNABLE_STATUSES.has(assignment.status) &&
            assignment.owner_ref !== team &&
            assignment.eligible_teams.some((entry) => entry.team === team)
          return (
            <div
              key={team}
              data-team-column={team}
              role="group"
              aria-label={formatTeamLabel(team)}
              className={cn(
                "flex min-h-32 flex-col gap-2 rounded-xl border p-2.5",
                canDrop
                  ? "border-dashed border-primary/55 bg-primary/[0.03]"
                  : "border-border/60 bg-panel/35"
              )}
              onDragOver={(event) => {
                if (canDrop && event.dataTransfer.types.includes("application/x-arbio-ticket")) {
                  event.preventDefault()
                  event.dataTransfer.dropEffect = "move"
                }
              }}
              onDrop={(event) => {
                if (
                  !canDrop ||
                  event.dataTransfer.getData("application/x-arbio-ticket") !== selectedId
                ) {
                  return
                }
                event.preventDefault()
                onMove(team)
              }}
            >
              <div className="flex items-center justify-between gap-2 px-1 py-0.5">
                <div className="flex min-w-0 items-center gap-1.5">
                  <span
                    className={cn(
                      "size-2 shrink-0 rounded-full",
                      team === "central_ops" ? "bg-warning" : "bg-primary/70"
                    )}
                    aria-hidden="true"
                  />
                  <h4 className="truncate text-xs font-medium text-title">
                    {formatTeamLabel(team)}
                  </h4>
                </div>
                <span className="shrink-0 font-mono text-[11px] tabular-nums text-faint">
                  {columnItems.length}
                </span>
              </div>

              <div className="space-y-2">
                {columnItems.map((item) => {
                  const id = String(item.id)
                  const selected = id === selectedId
                  return (
                    <button
                      key={item.id}
                      type="button"
                      data-assignment-card={id}
                      aria-pressed={selected}
                      disabled={busy}
                      draggable={!busy && REASSIGNABLE_STATUSES.has(item.status ?? "")}
                      onDragStart={(event) => {
                        event.dataTransfer.setData("application/x-arbio-ticket", id)
                        event.dataTransfer.effectAllowed = "move"
                        if (!selected) onSelect(id)
                      }}
                      onClick={() => onSelect(selected ? "" : id)}
                      className={cn(
                        "block w-full space-y-1.5 rounded-lg border bg-background p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30 motion-safe:active:scale-[0.99]",
                        selected
                          ? "border-primary ring-2 ring-primary/15"
                          : "border-border/70 hover:border-foreground/25"
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] text-muted-foreground">
                          ARB-{id}
                        </span>
                        {item.status && (
                          <Badge
                            variant={getStatusBadgeVariant(item.status)}
                            className="h-4 px-1.5 text-[10px]"
                          >
                            {formatTicketStatus(item.status)}
                          </Badge>
                        )}
                      </div>
                      <p className="line-clamp-2 text-xs font-medium leading-snug text-title">
                        {item.title}
                      </p>
                      {item.unit_name && (
                        <p className="truncate text-[11px] text-faint">{item.unit_name}</p>
                      )}
                    </button>
                  )
                })}
                {columnItems.length === 0 && (
                  <div className="rounded-lg border border-dashed border-border/50 px-2.5 py-4 text-center text-[11px] text-faint">
                    {canDrop ? "Drop to assign" : "Empty"}
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </section>
  )
}

export function OperatingLessons({
  refreshKey,
  actor,
  tickets,
  propertyNames,
  allWorkContent,
  allWorkCount,
  onRefresh,
}: {
  refreshKey: string
  actor: DevActorClaims
  tickets: Ticket[]
  propertyNames?: ReadonlyMap<string, string>
  allWorkContent?: React.ReactNode
  allWorkCount?: number
  onRefresh: () => void
}) {
  const [subView, setSubView] = React.useState<"board" | "lessons" | "all">("board")
  const [newIssueOpen, setNewIssueOpen] = React.useState(false)
  const [expandedLessonIds, setExpandedLessonIds] = React.useState<Record<number, boolean>>({})
  const formatPropertyName = React.useCallback(
    (propertyId?: string | null) => {
      if (!propertyId) return "Unknown property"
      return propertyNames?.get(propertyId) ?? propertyId
    },
    [propertyNames]
  )
  const reviewTickets = React.useMemo(
    () => tickets.filter((t) => isAssignmentReview(t.kind)),
    [tickets]
  )

  const [ticket, setTicket] = React.useState<string>(() => {
    if (
      rememberedTicketId &&
      tickets.some(
        (t) => isAssignmentReview(t.kind) && String(t.id) === rememberedTicketId
      )
    ) {
      return rememberedTicketId
    }
    return ""
  })
  const [viewReloadKey, setViewReloadKey] = React.useState(0)
  const [receiptRefreshCount, setReceiptRefreshCount] = React.useState(0)
  const selectedTicket = React.useMemo(
    () => tickets.find((t) => String(t.id) === ticket),
    [tickets, ticket]
  )
  const selectedTicketStatus = selectedTicket?.status ?? ""
  const selectedTicketOwner = selectedTicket?.owner_ref ?? ""
  const viewRequestKey = ticket
    ? `${actor.sub}:${ticket}:${viewReloadKey}:${selectedTicketStatus}:${selectedTicketOwner}`
    : ""
  const [viewState, setViewState] = React.useState<{
    key: string
    data: CorrectionView | null
    error: string
  }>({ key: "", data: null, error: "" })

  const view =
    viewRequestKey && viewState.key === viewRequestKey ? viewState.data : null
  const viewError =
    viewRequestKey && viewState.key === viewRequestKey ? viewState.error : ""
  const loadingView = Boolean(viewRequestKey) && viewState.key !== viewRequestKey

  const reasonInput = React.useRef<HTMLInputElement>(null)
  const [team, setTeam] = React.useState("")
  const [scope, setScope] = React.useState<"once" | "property">("once")
  const [proof, setProof] = React.useState("")
  const [reason, setReason] = React.useState("")

  const [items, setItems] = React.useState<Lesson[]>([])
  const [latestRun, setLatestRun] = React.useState<LessonRun | null>(null)
  const [loadingLessons, setLoadingLessons] = React.useState(true)
  const [lessonsError, setLessonsError] = React.useState("")

  const [replayTargets, setReplayTargets] = React.useState<Record<number, string>>({})
  const [replays, setReplays] = React.useState<Record<number, ReplayResult>>({})
  const [rejectReasons, setRejectReasons] = React.useState<Record<number, string>>({})

  const [busyAction, setBusyAction] = React.useState<string | null>(null)
  const [message, setMessage] = React.useState("")
  const [error, setError] = React.useState("")

  const busy = busyAction !== null
  const base = "/operations/lessons"
  const correctionPath = ticket ? `/tickets/${ticket}/reassign` : ""

  const fetchLessonsList = React.useCallback(async () => {
    setLoadingLessons(true)
    setLessonsError("")
    try {
      const res = await operatorRequest(actor, base)
      const data = (await res.json()) as {
        items?: Lesson[]
        latest_run?: LessonRun | null
      }
      setItems(Array.isArray(data.items) ? data.items : [])
      setLatestRun(data.latest_run ?? null)
    } catch (e: unknown) {
      setLessonsError(
        e instanceof Error ? e.message : "Could not load operating lessons."
      )
    } finally {
      setLoadingLessons(false)
    }
  }, [actor])

  React.useEffect(() => {
    const ac = new AbortController()
    operatorRequest(actor, base, undefined, ac.signal)
      .then((res) => res.json() as Promise<{ items?: Lesson[]; latest_run?: LessonRun | null }>)
      .then((data) => {
        if (!ac.signal.aborted) {
          setItems(Array.isArray(data.items) ? data.items : [])
          setLatestRun(data.latest_run ?? null)
          setLessonsError("")
          setLoadingLessons(false)
        }
      })
      .catch((e: unknown) => {
        if (!ac.signal.aborted) {
          setLessonsError(
            e instanceof Error ? e.message : "Could not load operating lessons."
          )
          setLoadingLessons(false)
        }
      })
    return () => ac.abort()
  }, [actor])

  React.useEffect(() => {
    if (!ticket) return
    const ac = new AbortController()
    const key = `${actor.sub}:${ticket}:${viewReloadKey}:${selectedTicketStatus}:${selectedTicketOwner}`
    operatorRequest(actor, `/tickets/${ticket}/assignment-correction`, undefined, ac.signal)
      .then((r) => r.json() as Promise<CorrectionView>)
      .then((v) => {
        if (!ac.signal.aborted) {
          setViewState({ key, data: v, error: "" })
          if (!(v.can_teach_property ?? (v.work_type === "interior_lock"))) {
            setScope("once")
          }
        }
      })
      .catch((e: unknown) => {
        if (!ac.signal.aborted) {
          setViewState({
            key,
            data: null,
            error:
              e instanceof Error
                ? e.message
                : `Could not load assignment details for ticket #${ticket}.`,
          })
        }
      })
    return () => ac.abort()
  }, [actor, ticket, viewReloadKey, selectedTicketStatus, selectedTicketOwner])

  async function runAction(actionKey: string, work: () => Promise<void>) {
    if (busy) return
    setBusyAction(actionKey)
    setError("")
    setMessage("")
    try {
      await work()
      setReceiptRefreshCount((c) => c + 1)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Could not save this change.")
    } finally {
      setBusyAction(null)
    }
  }

  function approve(id: number) {
    void runAction(`approve-${id}`, async () => {
      await operatorRequest(actor, `${base}/${id}/approve`, {})
      await fetchLessonsList()
      onRefresh()
      setMessage(`Lesson #${id} approved for future matching tickets.`)
    })
  }

  function handleSelectTicket(nextTicket: string) {
    rememberedTicketId = nextTicket
    setTicket(nextTicket)
    setTeam("")
    setScope("once")
    setReason("")
    setProof("")
    setError("")
    setMessage("")
  }

  const canTeachPropertyLesson = view?.can_teach_property ?? (view?.work_type === "interior_lock")
  const effectiveScope: "once" | "property" = canTeachPropertyLesson ? scope : "once"
  const canReassign = view ? REASSIGNABLE_STATUSES.has(view.status) : false
  const isHeldForLead =
    view?.decision?.status === "on_hold" || view?.status === "on_hold"
  const isAssignedToActorTeam = Boolean(
    view && actor.team && view.owner_ref === actor.team
  )
  const canActOnTicket = Boolean(
    view && (view.status === "open" || view.status === "accepted")
  )

  const lessonGroups = React.useMemo(() => {
    const suspended = items.filter(isSuspendedApprovedLesson)
    const pending = items.filter((item) => item.status === "pending")
    const approved = items.filter(
      (item) => item.status === "approved" && !item.blocked_reason
    )
    const other = items.filter(
      (item) => item.status !== "pending" && item.status !== "approved"
    )
    return [
      { key: "suspended", title: "Routing suspended — needs attention", items: suspended },
      { key: "pending", title: "Pending approval", items: pending },
      { key: "approved", title: "Active lessons", items: approved },
      { key: "other", title: "Rejected & superseded", items: other },
    ].filter((group) => group.items.length > 0)
  }, [items])

  const counts = React.useMemo(
    () => ({
      suspended: items.filter(isSuspendedApprovedLesson).length,
      pending: items.filter((i) => i.status === "pending").length,
      approved: items.filter((i) => i.status === "approved" && !i.blocked_reason)
        .length,
      rejected: items.filter((i) => i.status === "rejected").length,
      superseded: items.filter((i) => i.status === "superseded").length,
    }),
    [items]
  )

  const boardTicketCount = reviewTickets.filter(
    (item) => REASSIGNABLE_STATUSES.has(item.status ?? "") || String(item.id) === ticket
  ).length

  return (
    <section
      aria-label="Assignment review and operating lessons"
      className="space-y-4"
    >
      {/* Minimal Linear-style single sub-view bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Work workspace view"
          className="inline-flex items-center gap-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={subView === "board"}
            onClick={() => setSubView("board")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
              subView === "board"
                ? "bg-muted text-title"
                : "text-muted-foreground hover:bg-muted/50 hover:text-foreground"
            )}
          >
            <span>Board</span>
            <span className="font-mono text-[11px] tabular-nums text-faint">
              {boardTicketCount}
            </span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={subView === "lessons"}
            onClick={() => setSubView("lessons")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
              subView === "lessons"
                ? "bg-muted text-title"
                : "text-muted-foreground hover:bg-muted/50 hover:text-foreground"
            )}
          >
            <span>Lessons</span>
            {counts.pending > 0 ? (
              <span className="inline-flex items-center gap-1 font-mono text-[11px] tabular-nums text-warning">
                <span className="size-1.5 rounded-full bg-warning" aria-hidden="true" />
                {counts.pending}
              </span>
            ) : (
              <span className="font-mono text-[11px] tabular-nums text-faint">
                {items.length}
              </span>
            )}
          </button>

          {allWorkContent && (
            <button
              type="button"
              role="tab"
              aria-selected={subView === "all"}
              onClick={() => setSubView("all")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
                subView === "all"
                  ? "bg-muted text-title"
                  : "text-muted-foreground hover:bg-muted/50 hover:text-foreground"
              )}
            >
              <span>All Work</span>
              {typeof allWorkCount === "number" && (
                <span className="font-mono text-[11px] tabular-nums text-faint">
                  {allWorkCount}
                </span>
              )}
            </button>
          )}
        </div>

        <div className="flex items-center gap-2">
          {subView === "board" && actor.team === "central_ops" && (
            <Button
              type="button"
              size="sm"
              variant="tactile"
              onClick={() => setNewIssueOpen(true)}
            >
              <PenIcon className="size-3.5" aria-hidden="true" />
              <span>New issue</span>
            </Button>
          )}

          {subView === "lessons" && (
            <Button
              size="sm"
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() =>
                void runAction("review", async () => {
                  const result = (await (
                    await operatorRequest(actor, `${base}/review`, {})
                  ).json()) as { run?: LessonRun; items?: Lesson[] }
                  await fetchLessonsList()
                  const count = Array.isArray(result.items) ? result.items.length : 0
                  setMessage(
                    count === 1
                      ? "Nightly review complete. 1 new lesson candidate ready for approval."
                      : `Nightly review complete. ${count} new lesson candidates found.`
                  )
                })
              }
            >
              {busyAction === "review" ? (
                <>
                  <Loader2Icon className="size-3.5 animate-spin" aria-hidden="true" />
                  <span>Running…</span>
                </>
              ) : (
                <>
                  <SparklesIcon className="size-3.5" aria-hidden="true" />
                  <span>Run nightly review now</span>
                </>
              )}
            </Button>
          )}
        </div>
      </div>

      {/* Live status & alert banners */}
      {message && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-2 rounded-lg border border-success/30 bg-success-muted/40 px-3 py-2 text-xs text-foreground"
        >
          <div className="flex min-w-0 items-center gap-2">
            <CheckIcon className="size-3.5 shrink-0 text-success" aria-hidden="true" />
            <span className="min-w-0 break-words">{message}</span>
          </div>
          <button
            type="button"
            aria-label="Dismiss status"
            onClick={() => setMessage("")}
            className="text-muted-foreground hover:text-foreground"
          >
            <XIcon className="size-3.5" aria-hidden="true" />
          </button>
        </div>
      )}
      {error && (
        <div
          role="alert"
          aria-live="assertive"
          className="flex items-center justify-between gap-2 rounded-lg border border-destructive/30 bg-destructive-muted/40 px-3 py-2 text-xs text-destructive"
        >
          <div className="flex min-w-0 items-center gap-2">
            <CircleAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="min-w-0 break-words">{error}</span>
          </div>
          <button
            type="button"
            aria-label="Dismiss error"
            onClick={() => setError("")}
            className="hover:opacity-80"
          >
            <XIcon className="size-3.5" aria-hidden="true" />
          </button>
        </div>
      )}

      {/* VIEW 1: Linear Kanban Board + Right-Side Issue Inspector */}
      {subView === "board" && (
        <div className="space-y-4">
          {actor.team === "central_ops" && (
            <ClassifyReportedWork
              actor={actor}
              refreshKey={refreshKey}
              open={newIssueOpen}
              onOpenChange={setNewIssueOpen}
              onDismissed={() => {
                setMessage("Report dismissed. Your reason was recorded.")
                onRefresh()
              }}
              onCreated={(id) => {
                handleSelectTicket(id)
                setMessage(`Ticket #${id} is ready for team assignment.`)
                onRefresh()
              }}
            />
          )}

          {reviewTickets.length === 0 && !ticket ? (
            <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border/60 py-12 text-center">
              <p className="text-sm font-medium text-title">All clear</p>
              <p className="text-xs text-muted-foreground">
                No issues waiting for team assignment.
              </p>
              {actor.team === "central_ops" && (
                <Button
                  size="sm"
                  type="button"
                  variant="outline"
                  className="mt-1"
                  onClick={() => setNewIssueOpen(true)}
                >
                  <PenIcon className="size-3.5" aria-hidden="true" />
                  <span>New issue</span>
                </Button>
              )}
            </div>
          ) : (
            <div
              className={cn(
                "grid grid-cols-1 gap-4",
                ticket && "xl:grid-cols-[minmax(0,1fr)_420px] xl:items-start"
              )}
            >
              <TeamAssignmentBoard
                tickets={reviewTickets}
                selectedId={ticket}
                assignment={view}
                busy={busy}
                onSelect={handleSelectTicket}
                onMove={(destination) => {
                  setTeam(destination)
                  reasonInput.current?.focus()
                }}
              />

              {/* Right-Side Linear Issue Inspector (only mounted when a card is selected) */}
              {ticket && (
                <aside
                  aria-label={`Inspect ticket #${ticket}`}
                  className="min-w-0 space-y-4 rounded-xl border border-border/80 bg-background p-4"
                >
                  <div className="flex items-center justify-between gap-2 border-b border-border/60 pb-2.5">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="font-mono text-xs font-medium text-muted-foreground">
                        ARB-{ticket}
                      </span>
                      {selectedTicket?.title && (
                        <span className="truncate text-sm font-semibold text-title">
                          {selectedTicket.title}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      aria-label="Close issue inspector"
                      onClick={() => handleSelectTicket("")}
                      className="inline-flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <XIcon className="size-3.5" aria-hidden="true" />
                    </button>
                  </div>

                  {loadingView && (
                    <div className="flex items-center gap-2 py-4 text-xs text-muted-foreground">
                      <Loader2Icon className="size-3.5 animate-spin" aria-hidden="true" />
                      <span>Loading ticket details…</span>
                    </div>
                  )}

                  {viewError && !loadingView && (
                    <div
                      role="alert"
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive/30 bg-destructive-muted/30 px-3 py-2 text-xs text-destructive"
                    >
                      <span className="min-w-0 break-words">{viewError}</span>
                      <Button
                        size="xs"
                        type="button"
                        variant="outline"
                        onClick={() => setViewReloadKey((k) => k + 1)}
                      >
                        Retry
                      </Button>
                    </div>
                  )}

        {/* Routing summary + Why this team? + Correction Form + Acting-Team Proof */}
        {view && !loadingView && (
          <div className="space-y-4 pt-1">
            {/* Ticket Metadata Strip */}
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge variant={getStatusBadgeVariant(view.status)}>
                Status: {formatTicketStatus(view.status)}
              </Badge>
              <Badge variant="outline">
                Work type: {view.work_label || formatWorkType(view.work_type)}
              </Badge>
              <Badge variant="outline" title={view.property_id}>
                Property: {formatPropertyName(view.property_id)}
              </Badge>
              <Badge variant="secondary">
                Assigned team: {formatTeamLabel(view.owner_ref)}
              </Badge>
              {view.correction && (
                <Badge variant="outline">
                  Correction #{view.correction.id} ({view.correction.scope === "property" ? "Property scope" : "One-time"})
                </Badge>
              )}
            </div>

            {view.source_excerpt && (
              <blockquote className="border-l-2 pl-3 text-sm text-muted-foreground">
                Guest report · “{view.source_excerpt}”
              </blockquote>
            )}

            {/* Why this team? card */}
            {view.decision && (
              <div
                className={cn(
                  "space-y-2.5 rounded-lg border p-3 text-sm",
                  isHeldForLead
                    ? "border-warning/40 bg-warning-muted/30"
                    : "border-border bg-muted/30"
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5 font-medium text-foreground">
                    {isHeldForLead ? (
                      <TriangleAlertIcon
                        className="size-4 shrink-0 text-warning"
                        aria-hidden="true"
                      />
                    ) : (
                      <InfoIcon
                        className="size-4 shrink-0 text-muted-foreground"
                        aria-hidden="true"
                      />
                    )}
                    <span>Why this team?</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {isHeldForLead && (
                      <Badge variant="warning">Held for lead review</Badge>
                    )}
                    {view.decision.lesson_id != null ? (
                      <Badge variant={isHeldForLead ? "warning" : "success"}>
                        {isHeldForLead
                          ? `Lesson #${view.decision.lesson_id} (held)`
                          : `Approved lesson #${view.decision.lesson_id}`}
                      </Badge>
                    ) : view.correction ? (
                      <Badge variant="secondary">
                        Lead correction ·{" "}
                        {view.correction.scope === "property"
                          ? "Property scope"
                          : "One-time fix"}
                      </Badge>
                    ) : (
                      <Badge variant="outline">No approved lesson applied</Badge>
                    )}
                  </div>
                </div>

                <p className="text-sm text-foreground break-words">
                  {view.decision.reason}
                </p>

                {view.decision.confidence && (
                  <p className="text-xs text-muted-foreground">
                    {view.decision.confidence.supporting_stays} verified stays supported this decision
                    {view.decision.confidence.demo && " · Demo threshold"}
                  </p>
                )}

                {view.decision.coverage && (
                  <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                    <ClockIcon className="size-3.5 shrink-0" aria-hidden="true" />
                    <span>
                      Decision coverage ({formatTeamLabel(view.decision.coverage.team)}):{" "}
                      {formatTeamOptionAvailability(view.decision.coverage)}
                    </span>
                  </p>
                )}

                {view.decision.source_ticket_id != null && (
                  <SourceTicket
                    key={`decision-source-${view.decision.source_ticket_id}`}
                    actor={actor}
                    id={view.decision.source_ticket_id}
                    label={`Source ticket #${view.decision.source_ticket_id} (lesson proof receipt)`}
                    refreshKey={`${view.status}:${view.owner_ref}:${view.decision.reason}:${selectedTicketStatus}:${selectedTicketOwner}:${receiptRefreshCount}`}
                  />
                )}
              </div>
            )}

            {/* 2. Correction Form & Scope Controls */}
            {canReassign ? (
              <form
                className="space-y-3 rounded-lg border border-border/80 bg-panel p-3.5"
                onSubmit={(e) => {
                  e.preventDefault()
                  if (!team || !reason.trim() || !correctionPath) return
                  void runAction("assign", async () => {
                    const { assignment: updated } = (await (
                      await operatorRequest(actor, correctionPath, {
                        owner_type: "team",
                        owner_ref: team,
                        reason: reason.trim(),
                        scope: effectiveScope,
                      })
                    ).json()) as { assignment: CorrectionView }
                    setViewState({ key: viewRequestKey, data: updated, error: "" })
                    setMessage(
                      `Assigned to ${formatTeamLabel(updated.owner_ref)} (${
                        effectiveScope === "property"
                          ? "eligible for review after completion"
                          : "one-time fix"
                      }).`
                    )
                    onRefresh()
                  })
                }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-sm font-semibold text-foreground">
                    Reassign this ticket
                  </h4>
                  <span className="text-xs text-muted-foreground">
                    Verified eligible teams &amp; live shift coverage
                  </span>
                </div>

                <div className="space-y-2.5">
                  <div className="min-w-0 space-y-1">
                    <label
                      htmlFor="operating-lessons-team-select"
                      className="block text-xs font-medium text-foreground"
                    >
                      Team
                    </label>
                    <select
                      id="operating-lessons-team-select"
                      required
                      disabled={busy || view.eligible_teams.length === 0}
                      className={fieldClass}
                      value={team}
                      onChange={(e) => setTeam(e.target.value)}
                    >
                      <option value="">
                        {view.eligible_teams.length > 0
                          ? "Choose eligible team…"
                          : "No eligible local teams available"}
                      </option>
                      {view.eligible_teams.map((entry) => (
                        <option key={entry.team} value={entry.team}>
                          {formatTeamLabel(entry.team)} —{" "}
                          {formatTeamOptionAvailability(entry)}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="min-w-0 space-y-1">
                    <label
                      htmlFor="operating-lessons-reason-input"
                      className="block text-xs font-medium text-foreground"
                    >
                      Reason for assignment
                    </label>
                    <input
                      id="operating-lessons-reason-input"
                      ref={reasonInput}
                      required
                      disabled={busy}
                      className={fieldClass}
                      placeholder="Explain why this team should handle this ticket"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                  </div>
                </div>

                {/* Live team shift availability helper list */}
                {view.eligible_teams.length > 0 && (
                  <div className="space-y-1.5 rounded-lg bg-muted/40 p-2.5 text-xs">
                    <p className="flex items-center gap-1.5 font-medium text-muted-foreground">
                      <UsersIcon className="size-3.5 shrink-0" aria-hidden="true" />
                      <span>Eligible team shift availability</span>
                    </p>
                    <ul className="space-y-1.5">
                      {view.eligible_teams.map((entry) => {
                        const onShiftPeople = extractOnShiftPeople(entry.on_shift)
                        const hasCoverage = onShiftPeople.length > 0
                        const isCurrentOwner =
                          entry.team === view.owner_ref && view.status !== "on_hold"
                        return (
                          <li
                            key={entry.team}
                            className="flex min-w-0 flex-wrap items-center justify-between gap-1.5 rounded-md border border-border/70 bg-background px-2.5 py-1.5"
                          >
                            <span className="min-w-0 font-medium text-foreground">
                              {formatTeamLabel(entry.team)}
                              {isCurrentOwner && (
                                <span className="ml-1 text-[11px] font-normal text-muted-foreground">
                                  (current owner)
                                </span>
                              )}
                            </span>
                            <Badge
                              variant={hasCoverage ? "success" : "warning"}
                              className="h-auto max-w-full whitespace-normal py-0.5 text-[11px]"
                            >
                              {formatTeamOptionAvailability(entry)}
                            </Badge>
                          </li>
                        )
                      })}
                    </ul>
                  </div>
                )}

                {/* Applies to (Scope) Radio Group */}
                <fieldset className="space-y-2" disabled={busy}>
                  <legend className="text-xs font-medium text-foreground">
                    Applies to
                  </legend>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <label
                      htmlFor="operating-lessons-scope-once"
                      className={cn(
                        "flex cursor-pointer items-start gap-2.5 rounded-lg border p-2.5 text-xs",
                        effectiveScope === "once"
                          ? "border-primary bg-primary/5"
                          : "border-border/70 bg-background hover:bg-muted/40"
                      )}
                    >
                      <input
                        id="operating-lessons-scope-once"
                        type="radio"
                        name="assignment-scope"
                        value="once"
                        checked={effectiveScope === "once"}
                        onChange={() => setScope("once")}
                        className="mt-0.5 shrink-0 accent-primary"
                      />
                      <span className="min-w-0 space-y-0.5">
                        <span className="block font-medium text-foreground">
                          This ticket only
                        </span>
                        <span className="block text-muted-foreground">
                          One-time fix (does not create a property lesson)
                        </span>
                      </span>
                    </label>

                    <label
                      htmlFor="operating-lessons-scope-property"
                      className={cn(
                        "flex items-start gap-2.5 rounded-lg border p-2.5 text-xs",
                        !canTeachPropertyLesson
                          ? "cursor-not-allowed border-border/60 bg-muted/40 opacity-65"
                          : effectiveScope === "property"
                            ? "cursor-pointer border-primary bg-primary/5"
                            : "cursor-pointer border-border/70 bg-background hover:bg-muted/40"
                      )}
                    >
                      <input
                        id="operating-lessons-scope-property"
                        type="radio"
                        name="assignment-scope"
                        value="property"
                        disabled={!canTeachPropertyLesson}
                        checked={effectiveScope === "property"}
                        onChange={() => setScope("property")}
                        className="mt-0.5 shrink-0 accent-primary"
                      />
                      <span className="min-w-0 space-y-0.5">
                        <span className="block font-medium text-foreground">
                          This work at this property
                        </span>
                        <span className="block text-muted-foreground">
                          Eligible for nightly lesson review after proven completion
                        </span>
                      </span>
                    </label>
                  </div>

                  {!canTeachPropertyLesson && (
                    <p className="flex items-start gap-1.5 rounded-md border border-warning/30 bg-warning-muted/30 px-2.5 py-2 text-xs text-foreground">
                      <TriangleAlertIcon
                        className="mt-0.5 size-3.5 shrink-0 text-warning"
                        aria-hidden="true"
                      />
                      <span>
                        This work type allows a one-time assignment.
                      </span>
                    </p>
                  )}
                </fieldset>

                <div className="flex flex-wrap items-center justify-end gap-2">
                  <Button
                    size="sm"
                    disabled={busy || !team || !reason.trim()}
                    type="submit"
                  >
                    {busyAction === "assign" ? "Assigning…" : "Assign to team"}
                  </Button>
                </div>
              </form>
            ) : (
              <div className="flex items-center gap-2 rounded-lg border border-border/80 bg-muted/30 px-3 py-2.5 text-xs text-muted-foreground">
                <InfoIcon className="size-3.5 shrink-0" aria-hidden="true" />
                <span>
                  This handover is <strong>{formatTicketStatus(view.status)}</strong> and can no longer be reassigned.
                </span>
              </div>
            )}

            {/* 3. Acting-Team Accept & Observation Proof */}
            {canActOnTicket && isAssignedToActorTeam && (
              <div className="space-y-3 rounded-lg border border-success/30 bg-success-muted/20 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-sm font-semibold text-foreground">
                      Acting team completion workflow
                    </h4>
                    <Badge variant="success">
                      Assigned team match · {formatTeamLabel(actor.team)}
                    </Badge>
                  </div>
                  <span className="text-xs font-medium text-muted-foreground">
                    {view.status === "open"
                      ? "Step 1 of 2: Accept ticket"
                      : "Step 2 of 2: Record completion proof"}
                  </span>
                </div>

                {view.status === "accepted" && (
                  <div className="space-y-1">
                    <label
                      htmlFor="operating-lessons-proof-input"
                      className="block text-xs font-medium text-foreground"
                    >
                      Completion observation
                    </label>
                    <input
                      id="operating-lessons-proof-input"
                      required
                      disabled={busy}
                      className={fieldClass}
                      placeholder="Describe what you checked and fixed on site"
                      value={proof}
                      onChange={(e) => setProof(e.target.value)}
                    />
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    type="button"
                    disabled={
                      busy || (view.status === "accepted" && !proof.trim())
                    }
                    onClick={() =>
                      void runAction(
                        view.status === "accepted" ? "done" : "accept",
                        async () => {
                          const finish = view.status === "accepted"
                          const endpoint = `/tickets/${ticket}${finish ? "/done" : "/accept"}`
                          await operatorRequest(
                            actor,
                            endpoint,
                            finish ? { note: proof.trim() } : {}
                          )
                          const refreshed = (await (
                            await operatorRequest(actor, `/tickets/${ticket}/assignment-correction`)
                          ).json()) as CorrectionView
                          setViewState({ key: viewRequestKey, data: refreshed, error: "" })
                          if (finish) setProof("")
                          setMessage(
                            finish
                              ? "Completion observation recorded. Run nightly review to surface eligible lesson candidates."
                              : "Ticket accepted. Record your on-site completion observation next."
                          )
                          onRefresh()
                        }
                      )
                    }
                  >
                    {view.status === "accepted"
                      ? busyAction === "done"
                        ? "Recording proof…"
                        : "Finish with observation"
                      : busyAction === "accept"
                        ? "Accepting…"
                        : "Accept ticket"}
                  </Button>
                </div>
              </div>
            )}

            {canActOnTicket && !isAssignedToActorTeam && (
              <div className="flex items-start gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2.5 text-xs text-muted-foreground">
                <InfoIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                <span>
                  Switch the acting staff selector above to{" "}
                  <code className="rounded bg-background px-1 py-0.5 font-mono text-[11px] text-foreground">
                    {view.owner_ref}
                  </code>{" "}
                  ({formatTeamLabel(view.owner_ref)}) to accept and record completion proof.
                </span>
              </div>
            )}
                  </div>
                )}
              </aside>
              )}
            </div>
          )}
        </div>
      )}

      {/* VIEW 2: Clean Linear Operating Lessons List */}
      {subView === "lessons" && (
        <div className="space-y-4">
          {latestRun && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <HistoryIcon className="size-3.5 shrink-0 text-faint" aria-hidden="true" />
              <span>
                Last review:{" "}
                <strong className="font-medium text-foreground">
                  {latestRun.trigger === "nightly"
                    ? "Nightly"
                    : latestRun.trigger === "manual"
                      ? "Manual"
                      : latestRun.trigger}
                </strong>{" "}
                · {formatLocalDateTime(latestRun.created_at)} · {latestRun.candidates}{" "}
                {latestRun.candidates === 1 ? "candidate" : "candidates"}
              </span>
            </div>
          )}

          {loadingLessons && items.length === 0 && (
            <div className="flex items-center gap-2 py-8 text-xs text-muted-foreground">
              <Loader2Icon className="size-3.5 animate-spin" aria-hidden="true" />
              <span>Loading operating lessons…</span>
            </div>
          )}

          {lessonsError && (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive/30 bg-destructive-muted/30 px-3 py-2 text-xs text-destructive"
            >
              <span className="min-w-0 break-words">{lessonsError}</span>
              <Button
                size="xs"
                type="button"
                variant="outline"
                onClick={() => void fetchLessonsList()}
              >
                Retry
              </Button>
            </div>
          )}

          {!loadingLessons && !lessonsError && items.length === 0 && (
            <div className="rounded-xl border border-dashed border-border/60 px-4 py-10 text-center text-xs text-muted-foreground">
              No lessons yet. Assign an issue with property scope, record proof, then run review.
            </div>
          )}

          {/* Clean Linear grouped list rows */}
          <div className="space-y-5">
            {lessonGroups.map((group) => (
              <div key={group.key} className="space-y-2">
                <div className="flex items-center gap-2 px-1">
                  <h5 className="text-xs font-medium text-muted-foreground">{group.title}</h5>
                  <span className="font-mono text-[11px] tabular-nums text-faint">
                    {group.items.length}
                  </span>
                </div>
                <div className="divide-y divide-border/60 overflow-hidden rounded-xl border border-border/70 bg-background">
                  {group.items.map((item) => {
                    const targetTeam = item.owner_ref || item.team
                    const isSuspended = isSuspendedApprovedLesson(item)
                    const isExpanded = Boolean(expandedLessonIds[item.id])
                    const selectedReplayTicket = replayTargets[item.id] ?? ""
                    const liveReplay = replays[item.id]
                    const rejectReasonValue = rejectReasons[item.id] ?? ""
                    const sourceInLockList = reviewTickets.find(
                      (t) => t.id === item.source_ticket_id
                    )
                    const otherLockTickets = reviewTickets.filter(
                      (t) => t.id !== item.source_ticket_id
                    )

                    return (
                      <article key={item.id} className="text-sm">
                        {/* Scannable single-line Linear row */}
                        <div className="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 hover:bg-panel/40">
                          <button
                            type="button"
                            aria-expanded={isExpanded}
                            onClick={() =>
                              setExpandedLessonIds((prev) => ({
                                ...prev,
                                [item.id]: !prev[item.id],
                              }))
                            }
                            className="flex min-w-0 flex-1 items-center gap-2.5 text-left outline-none"
                          >
                            <span
                              className={cn(
                                "size-2 shrink-0 rounded-full",
                                isSuspended
                                  ? "bg-destructive"
                                  : item.status === "approved"
                                    ? "bg-success"
                                    : item.status === "pending"
                                      ? "bg-warning"
                                      : "bg-muted-foreground/40"
                              )}
                              aria-hidden="true"
                            />
                            <span className="shrink-0 font-mono text-[11px] text-faint">
                              L-{item.id}
                            </span>
                            <span className="truncate text-xs font-medium text-title">
                              {formatWorkType(item.work_type)}
                            </span>
                            <span className="hidden text-faint sm:inline" aria-hidden="true">
                              ·
                            </span>
                            <span
                              className="hidden truncate text-xs text-muted-foreground sm:inline"
                              title={item.property_id}
                            >
                              {formatPropertyName(item.property_id)} → {formatTeamLabel(targetTeam)}
                            </span>
                          </button>

                          <div className="flex shrink-0 items-center gap-2">
                            {item.confidence && (
                              <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                                {item.confidence.supporting_stays}/{item.confidence.required_stays} stays
                              </span>
                            )}

                            {item.blocked_reason && (
                              <Badge variant="warning" className="text-[10px]">
                                {isSuspended ? "Suspended" : "Blocked"}
                              </Badge>
                            )}

                            {item.status === "pending" && !item.blocked_reason && (
                              <Button
                                size="xs"
                                type="button"
                                variant="tactile"
                                disabled={busy}
                                onClick={() => approve(item.id)}
                              >
                                {busyAction === `approve-${item.id}` ? "Approving…" : "Approve"}
                              </Button>
                            )}

                            {item.can_renew_approval && (
                              <Button
                                size="xs"
                                type="button"
                                variant="tactile"
                                disabled={busy}
                                onClick={() => approve(item.id)}
                              >
                                Re-approve
                              </Button>
                            )}

                            <button
                              type="button"
                              aria-label={isExpanded ? "Collapse lesson details" : "Expand lesson details"}
                              onClick={() =>
                                setExpandedLessonIds((prev) => ({
                                  ...prev,
                                  [item.id]: !prev[item.id],
                                }))
                              }
                              className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                            >
                              <ChevronDownIcon
                                className={cn(
                                  "size-3.5 transition-transform duration-150 ease-out",
                                  isExpanded && "rotate-180"
                                )}
                                aria-hidden="true"
                              />
                            </button>
                          </div>
                        </div>

                        {/* Expandable full evidence, replay & reject drawer */}
                        {isExpanded && (
                          <div className="space-y-3 border-t border-border/50 bg-panel/25 px-4 py-3.5 text-xs">
                            <p className="text-muted-foreground sm:hidden">
                              <strong className="font-medium text-foreground">
                                {formatPropertyName(item.property_id)}
                              </strong>{" "}
                              →{" "}
                              <strong className="font-medium text-foreground">
                                {formatTeamLabel(targetTeam)}
                              </strong>
                            </p>

                            {item.reason && (
                              <p className="break-words text-foreground">{item.reason}</p>
                            )}

                            {item.evidence && (
                              <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground">
                                {item.evidence.accepted_by && (
                                  <span>
                                    Accepted by{" "}
                                    <strong className="font-medium text-foreground">
                                      {item.evidence.accepted_by}
                                    </strong>
                                  </span>
                                )}
                                {item.evidence.proved_at && (
                                  <span>
                                    Proved{" "}
                                    <strong className="font-medium text-foreground">
                                      {formatLocalDateTime(item.evidence.proved_at)}
                                    </strong>
                                  </span>
                                )}
                                {item.evidence.proof_kind && (
                                  <span>
                                    Proof:{" "}
                                    <strong className="font-medium text-foreground">
                                      {formatProofKind(item.evidence.proof_kind)}
                                    </strong>
                                  </span>
                                )}
                              </div>
                            )}

                            {item.blocked_reason && (
                              <div
                                role="alert"
                                className="flex items-start gap-2 rounded-lg border border-warning/35 bg-warning-muted/40 px-2.5 py-2 text-foreground"
                              >
                                <TriangleAlertIcon
                                  className="mt-0.5 size-3.5 shrink-0 text-warning"
                                  aria-hidden="true"
                                />
                                <span className="min-w-0 break-words">{item.blocked_reason}</span>
                              </div>
                            )}

                            <SourceTicket
                              actor={actor}
                              id={item.source_ticket_id}
                              label={`Source ticket #${item.source_ticket_id}`}
                              refreshKey={`${item.status}:${item.blocked_reason ?? ""}:${sourceInLockList?.status ?? ""}:${sourceInLockList?.owner_ref ?? ""}:${receiptRefreshCount}`}
                            />

                            {item.replay?.before && item.replay?.after && (
                              <ReplayComparisonCard
                                title="Source correction replay"
                                subtitle="Captured at the original correction time using recorded coverage."
                                asOfLabel="Original correction time"
                                coverageLabel="Recorded coverage"
                                replay={item.replay}
                              />
                            )}

                            {/* Live replay comparison */}
                            <div className="flex flex-wrap items-center gap-2">
                              <select
                                id={`lesson-replay-ticket-${item.id}`}
                                aria-label="Compare against ticket"
                                disabled={busy}
                                className={cn(fieldClass, "w-auto min-w-[200px] flex-1 py-1 text-xs")}
                                value={selectedReplayTicket}
                                onChange={(e) =>
                                  setReplayTargets((prev) => ({
                                    ...prev,
                                    [item.id]: e.target.value,
                                  }))
                                }
                              >
                                <option value="">
                                  {sourceInLockList
                                    ? `Source ticket ${formatTicketOptionLabel(sourceInLockList)}`
                                    : `Source ticket #${item.source_ticket_id}`}
                                </option>
                                {otherLockTickets.map((t) => (
                                  <option key={t.id} value={String(t.id)}>
                                    {formatTicketOptionLabel(t)}
                                  </option>
                                ))}
                              </select>
                              <Button
                                size="xs"
                                type="button"
                                variant="outline"
                                disabled={busy}
                                onClick={() =>
                                  void runAction(`replay-${item.id}`, async () => {
                                    const payload = selectedReplayTicket
                                      ? { ticket_id: Number(selectedReplayTicket) }
                                      : {}
                                    const result = (await (
                                      await operatorRequest(
                                        actor,
                                        `${base}/${item.id}/replay`,
                                        payload
                                      )
                                    ).json()) as ReplayResult
                                    setReplays((prev) => ({
                                      ...prev,
                                      [item.id]: result,
                                    }))
                                  })
                                }
                              >
                                {busyAction === `replay-${item.id}`
                                  ? "Replaying…"
                                  : "Compare decisions"}
                              </Button>
                            </div>

                            {liveReplay && (
                              <ReplayComparisonCard
                                title="Live replay comparison"
                                subtitle="Evaluated against current live shift coverage."
                                asOfLabel="Evaluated at"
                                coverageLabel="Current live coverage"
                                replay={liveReplay}
                              />
                            )}

                            {item.status === "pending" && (
                              <div className="flex flex-wrap items-center gap-2 border-t border-border/50 pt-3">
                                <input
                                  id={`lesson-reject-reason-${item.id}`}
                                  aria-label="Rejection reason (optional)"
                                  disabled={busy}
                                  className={cn(fieldClass, "min-w-[180px] flex-1 py-1 text-xs")}
                                  placeholder="Optional reason to reject…"
                                  value={rejectReasonValue}
                                  onChange={(e) =>
                                    setRejectReasons((prev) => ({
                                      ...prev,
                                      [item.id]: e.target.value,
                                    }))
                                  }
                                />
                                <Button
                                  size="xs"
                                  type="button"
                                  variant="outline"
                                  disabled={busy}
                                  onClick={() =>
                                    void runAction(`reject-${item.id}`, async () => {
                                      const trimmed = rejectReasonValue.trim()
                                      await operatorRequest(
                                        actor,
                                        `${base}/${item.id}/reject`,
                                        trimmed ? { reason: trimmed } : {}
                                      )
                                      setRejectReasons((prev) => ({
                                        ...prev,
                                        [item.id]: "",
                                      }))
                                      await fetchLessonsList()
                                      onRefresh()
                                      setMessage(`Lesson #${item.id} rejected.`)
                                    })
                                  }
                                >
                                  {busyAction === `reject-${item.id}` ? "Rejecting…" : "Reject"}
                                </Button>
                                <Button
                                  size="xs"
                                  type="button"
                                  variant="tactile"
                                  disabled={busy || Boolean(item.blocked_reason)}
                                  title={item.blocked_reason || undefined}
                                  onClick={() => approve(item.id)}
                                >
                                  {busyAction === `approve-${item.id}`
                                    ? "Approving…"
                                    : "Approve lesson"}
                                </Button>
                              </div>
                            )}
                          </div>
                        )}
                      </article>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* VIEW 3: All Work (ServerWorkInbox) */}
      {subView === "all" && allWorkContent}
    </section>
  )
}
