import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@workspace/ui/components/dialog"
import {
  BadgeCheckIcon,
  BoltIcon,
  CheckIcon,
  CircleCheckIcon,
  FilterIcon,
  LayersIcon,
  PlusIcon,
  SearchIcon,
  TriangleAlertIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Textarea } from "@workspace/ui/components/textarea"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter } from "@/components/segmented-filter"
import { TaskDetailSheet } from "@/components/teams/task-detail-sheet"
import { TeamsShell } from "@/components/teams/teams-shell"
import { useArbioStore } from "@/data/store"
import type { ArbioUnit, CasePriority, CaseRecord, TeamName } from "@/data/types"
import { navigate, useLocation } from "@/lib/router"

type BoardColumnId = "triage" | "in_progress" | "approval" | "done"
type CityFilter = "all" | "Berlin" | "Vienna"
type ViewMode = "board" | "list"
type TeamFilter =
  | "all"
  | "Maintenance"
  | "Property Management"
  | "Cleaning Partner"
  | "Guest Communication"
  | "Guest Experience"
  | "Central Ops"

const COLUMNS: readonly {
  id: BoardColumnId
  label: string
  mobileLabel: string
  dotClass: string
  emptyText: string
}[] = [
  {
    id: "triage",
    label: "Triage / Open",
    mobileLabel: "Triage",
    dotClass: "bg-title",
    emptyText: "No open tasks waiting for triage.",
  },
  {
    id: "in_progress",
    label: "In Progress",
    mobileLabel: "Active",
    dotClass: "bg-brand",
    emptyText: "No active team or guest handoffs.",
  },
  {
    id: "approval",
    label: "Needs Approval",
    mobileLabel: "Approve",
    dotClass: "bg-warning",
    emptyText: "All owner & budget approvals are clear.",
  },
  {
    id: "done",
    label: "Done",
    mobileLabel: "Done",
    dotClass: "bg-success",
    emptyText: "Resolved tasks will collect here.",
  },
]

const TEAM_FILTER_OPTIONS: readonly { value: TeamFilter; label: string }[] = [
  { value: "all", label: "All Teams" },
  { value: "Maintenance", label: "Maintenance" },
  { value: "Property Management", label: "Property Management" },
  { value: "Cleaning Partner", label: "Cleaning Partner" },
  { value: "Guest Communication", label: "Guest Communication" },
  { value: "Guest Experience", label: "Guest Experience" },
  { value: "Central Ops", label: "Central Ops" },
]

const CREATE_TEAMS: readonly TeamName[] = [
  "Maintenance",
  "Property Management",
  "Cleaning Partner",
  "Guest Communication",
  "Guest Experience",
  "Central Ops",
]

const CITY_OPTIONS = [
  { value: "all", label: "All" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
] as const

const VIEW_OPTIONS = [
  { value: "board", label: "Board" },
  { value: "list", label: "List" },
] as const

const PRIORITY_META: Record<
  CasePriority,
  {
    label: string
    order: number
    badgeVariant: "destructive" | "warning" | "secondary" | "outline"
    dotClass: string
  }
> = {
  urgent: {
    label: "Urgent",
    order: 0,
    badgeVariant: "destructive",
    dotClass: "bg-destructive",
  },
  high: {
    label: "High",
    order: 1,
    badgeVariant: "warning",
    dotClass: "bg-warning",
  },
  medium: {
    label: "Medium",
    order: 2,
    badgeVariant: "secondary",
    dotClass: "bg-muted-foreground",
  },
  low: {
    label: "Low",
    order: 3,
    badgeVariant: "outline",
    dotClass: "bg-border",
  },
}

function getColumnForCase(cs: CaseRecord, pendingApprovalCaseIds: Set<string>): BoardColumnId {
  if (cs.status === "resolved") return "done"
  if (cs.status === "waiting_owner" || pendingApprovalCaseIds.has(cs.id)) return "approval"
  if (cs.status === "waiting_team" || cs.status === "waiting_guest") return "in_progress"
  return "triage"
}

function getUnitSummary(cs: CaseRecord, unitsById: Map<string, ArbioUnit>): string {
  const firstUnit = cs.unitResourceIds
    .map((id) => unitsById.get(id))
    .find((u): u is ArbioUnit => Boolean(u))
  if (!firstUnit) return cs.city
  const extraCount = cs.unitResourceIds.length - 1
  return extraCount > 0
    ? `${firstUnit.name} +${extraCount} · ${cs.city}`
    : `${firstUnit.name} · ${cs.city}`
}

interface TaskCardProps {
  cs: CaseRecord
  unitSummary: string
  pendingApprovalsCount: number
  onSelect: (caseId: string) => void
}

function TaskCard({ cs, unitSummary, pendingApprovalsCount, onSelect }: TaskCardProps) {
  const priority = PRIORITY_META[cs.priority]
  const doneCount = cs.tasks.filter((t) => t.done).length
  const totalCount = cs.tasks.length
  const hasConflict = Boolean(cs.contradiction)

  return (
    <button
      type="button"
      onClick={() => onSelect(cs.id)}
      className="group w-full rounded-xl border border-border/70 bg-card p-3.5 text-left transition-[background-color,border-color,transform] duration-150 ease-out hover:border-border hover:bg-panel/45 active:scale-[0.99] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
    >
      {/* Top row: Case ID + Priority */}
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-xs font-medium text-muted-foreground">{cs.id}</span>
        <Badge variant={priority.badgeVariant} className="gap-1">
          {cs.priority === "urgent" ? (
            <BoltIcon className="size-3" />
          ) : (
            <span
              aria-hidden="true"
              className={cn("size-1.5 rounded-full", priority.dotClass)}
            />
          )}
          <span>{priority.label}</span>
        </Badge>
      </div>

      {/* Title */}
      <h3 className="mt-2 line-clamp-2 text-base sm:text-sm font-semibold leading-snug text-title">
        {cs.title}
      </h3>

      {/* Unit + City */}
      <p className="mt-1 truncate text-xs text-muted-foreground">{unitSummary}</p>

      {/* Signal Flags (Pending Approval / AI Conflict) */}
      {(pendingApprovalsCount > 0 || hasConflict) && (
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          {pendingApprovalsCount > 0 && (
            <Badge variant="warning" className="gap-1">
              <BadgeCheckIcon className="size-3" />
              <span>
                {pendingApprovalsCount === 1
                  ? "Pending Approval"
                  : `${pendingApprovalsCount} Approvals`}
              </span>
            </Badge>
          )}
          {hasConflict && (
            <Badge variant="destructive" className="gap-1">
              <TriangleAlertIcon className="size-3" />
              <span>AI Conflict</span>
            </Badge>
          )}
        </div>
      )}

      {/* Footer: Owner Team + Checklist Progress */}
      <div className="mt-3 flex items-center justify-between gap-2 border-t border-border/50 pt-2.5">
        <span className="truncate rounded-md bg-panel px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
          {cs.ownerTeam}
        </span>
        <span className="inline-flex shrink-0 items-center gap-1 font-mono text-[11px] text-muted-foreground tabular-nums">
          {doneCount === totalCount && totalCount > 0 ? (
            <CircleCheckIcon className="size-3.5 text-success" />
          ) : (
            <CheckIcon className="size-3 text-faint" />
          )}
          <span>
            {doneCount}/{totalCount}
          </span>
        </span>
      </div>
    </button>
  )
}

export function TeamBoardPage() {
  const { cases, units, ownerApprovals, createCase } = useArbioStore()
  const { hash } = useLocation()

  const [searchQuery, setSearchQuery] = React.useState("")
  const [teamFilter, setTeamFilter] = React.useState<TeamFilter>("all")
  const [cityFilter, setCityFilter] = React.useState<CityFilter>("all")
  const [viewMode, setViewMode] = React.useState<ViewMode>("board")
  const [mobileColumn, setMobileColumn] = React.useState<BoardColumnId>("triage")

  // Create Task Dialog state
  const [createOpen, setCreateOpen] = React.useState(false)
  const [formTitle, setFormTitle] = React.useState("")
  const [formUnitId, setFormUnitId] = React.useState(units[0]?.resourceId ?? "")
  const [formPriority, setFormPriority] = React.useState<CasePriority>("high")
  const [formTeam, setFormTeam] = React.useState<TeamName>("Maintenance")
  const [formSummary, setFormSummary] = React.useState("")

  // Derive active sheet selection directly from URL hash (`/teams/board#CAS-01`)
  const selectedCaseId = hash && cases.some((c) => c.id === hash) ? hash : null

  const openCase = React.useCallback((caseId: string) => {
    navigate(`/teams/board#${caseId}`)
  }, [])

  const handleSheetOpenChange = React.useCallback(
    (nextOpen: boolean) => {
      if (!nextOpen && hash) {
        navigate("/teams/board")
      }
    },
    [hash]
  )

  const unitsById = React.useMemo(() => {
    const map = new Map<string, ArbioUnit>()
    for (const unit of units) map.set(unit.resourceId, unit)
    return map
  }, [units])

  const pendingApprovalsByCase = React.useMemo(() => {
    const counts = new Map<string, number>()
    for (const app of ownerApprovals) {
      if (app.status !== "pending") continue
      counts.set(app.caseId, (counts.get(app.caseId) ?? 0) + 1)
    }
    return counts
  }, [ownerApprovals])

  const pendingApprovalCaseIds = React.useMemo(
    () => new Set(pendingApprovalsByCase.keys()),
    [pendingApprovalsByCase]
  )

  const normalizedQuery = searchQuery.trim().toLowerCase()

  const filteredCases = React.useMemo(() => {
    return cases.filter((cs) => {
      if (teamFilter !== "all" && cs.ownerTeam !== teamFilter) return false
      if (cityFilter !== "all" && cs.city !== cityFilter) return false
      if (!normalizedQuery) return true

      const unitNames = cs.unitResourceIds
        .map((id) => unitsById.get(id)?.name ?? "")
        .join(" ")
        .toLowerCase()
      return (
        cs.id.toLowerCase().includes(normalizedQuery) ||
        cs.title.toLowerCase().includes(normalizedQuery) ||
        cs.summary.toLowerCase().includes(normalizedQuery) ||
        cs.ownerTeam.toLowerCase().includes(normalizedQuery) ||
        cs.city.toLowerCase().includes(normalizedQuery) ||
        unitNames.includes(normalizedQuery)
      )
    })
  }, [cases, teamFilter, cityFilter, normalizedQuery, unitsById])

  const casesByColumn = React.useMemo(() => {
    const grouped: Record<BoardColumnId, CaseRecord[]> = {
      triage: [],
      in_progress: [],
      approval: [],
      done: [],
    }

    for (const cs of filteredCases) {
      const col = getColumnForCase(cs, pendingApprovalCaseIds)
      grouped[col].push(cs)
    }

    for (const colId of Object.keys(grouped) as BoardColumnId[]) {
      grouped[colId].sort(
        (a, b) => PRIORITY_META[a.priority].order - PRIORITY_META[b.priority].order
      )
    }

    return grouped
  }, [filteredCases, pendingApprovalCaseIds])

  const hasActiveFilters =
    searchQuery.trim().length > 0 || teamFilter !== "all" || cityFilter !== "all"

  const resetFilters = () => {
    setSearchQuery("")
    setTeamFilter("all")
    setCityFilter("all")
  }

  const handleCreateSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    if (!formTitle.trim()) return
    const created = createCase({
      title: formTitle.trim(),
      summary: formSummary.trim() || "Created from the Operations Task Board.",
      scope: "unit",
      priority: formPriority,
      unitResourceId: formUnitId,
      ownerTeam: formTeam,
    })
    setFormTitle("")
    setFormSummary("")
    setFormPriority("high")
    setCreateOpen(false)
    setMobileColumn("triage")
    openCase(created.id)
  }

  const activeMobileColumnMeta =
    COLUMNS.find((col) => col.id === mobileColumn) ?? COLUMNS[0]
  const activeMobileCases = casesByColumn[mobileColumn]

  return (
    <TeamsShell
      activeTab="board"
      title="Task Board"
      fullBleed
      actions={
        <Dialog open={createOpen} onOpenChange={setCreateOpen}>
          <DialogTrigger render={<Button type="button" variant="brand" size="sm" />}>
            <PlusIcon className="size-3.5 shrink-0" />
            <span>New Task</span>
          </DialogTrigger>

          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle className="font-semibold text-title">Create Task</DialogTitle>
              <DialogDescription>
                Open a new operational task and route it directly to the owning team.
              </DialogDescription>
            </DialogHeader>

            <form onSubmit={handleCreateSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="new-task-title">Title</Label>
                <Input
                  id="new-task-title"
                  name="title"
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder="e.g., Smart lock keypad low battery before arrival"
                  className="max-sm:text-base"
                  required
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="new-task-unit">Unit</Label>
                <NativeSelect
                  id="new-task-unit"
                  name="unit"
                  value={formUnitId}
                  onChange={(e) => setFormUnitId(e.target.value)}
                  className="w-full [&_select]:max-sm:text-base"
                >
                  {units.map((unit) => (
                    <NativeSelectOption key={unit.resourceId} value={unit.resourceId}>
                      {unit.name} ({unit.city})
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="new-task-priority">Priority</Label>
                  <NativeSelect
                    id="new-task-priority"
                    name="priority"
                    value={formPriority}
                    onChange={(e) => setFormPriority(e.target.value as CasePriority)}
                    className="w-full [&_select]:max-sm:text-base"
                  >
                    <NativeSelectOption value="urgent">Urgent · At once</NativeSelectOption>
                    <NativeSelectOption value="high">High · Within 2h</NativeSelectOption>
                    <NativeSelectOption value="medium">Medium · Same day</NativeSelectOption>
                    <NativeSelectOption value="low">Low · Within 24h</NativeSelectOption>
                  </NativeSelect>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="new-task-team">Team</Label>
                  <NativeSelect
                    id="new-task-team"
                    name="team"
                    value={formTeam}
                    onChange={(e) => setFormTeam(e.target.value as TeamName)}
                    className="w-full [&_select]:max-sm:text-base"
                  >
                    {CREATE_TEAMS.map((team) => (
                      <NativeSelectOption key={team} value={team}>
                        {team}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="new-task-summary">Summary</Label>
                <Textarea
                  id="new-task-summary"
                  name="summary"
                  rows={3}
                  value={formSummary}
                  onChange={(e) => setFormSummary(e.target.value)}
                  placeholder="Context, what was already checked, and guest constraints…"
                  className="max-sm:text-base"
                />
              </div>

              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setCreateOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" variant="brand" disabled={!formTitle.trim()}>
                  Create Task
                </Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>
      }
    >
      {/* Fast Filter Toolbar */}
      <div className="shrink-0 border-b border-border/70 bg-background px-4 py-2.5 md:px-6">
        <div className="flex flex-col gap-2.5 md:flex-row md:items-center md:justify-between">
          {/* Left group: Search + Team + City */}
          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
            <div className="relative w-full sm:w-64">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                name="task-search"
                aria-label="Search tasks"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search ID, title, unit…"
                className="h-9 sm:h-8 pl-8 pr-8 max-sm:text-base"
              />
              {searchQuery && (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => setSearchQuery("")}
                  className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:text-title"
                >
                  <XIcon className="size-3.5" />
                </button>
              )}
            </div>

            <div className="flex items-center gap-2 overflow-x-auto pb-0.5 sm:pb-0">
              <div className="flex shrink-0 items-center gap-1.5">
                <FilterIcon className="hidden size-3.5 text-muted-foreground sm:block" />
                <NativeSelect
                  name="team-filter"
                  aria-label="Filter by team"
                  value={teamFilter}
                  onChange={(e) => setTeamFilter(e.target.value as TeamFilter)}
                  className="w-44 [&_select]:max-sm:text-base [&_select]:h-9 sm:[&_select]:h-8"
                >
                  {TEAM_FILTER_OPTIONS.map((opt) => (
                    <NativeSelectOption key={opt.value} value={opt.value}>
                      {opt.label}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>

              <SegmentedFilter
                value={cityFilter}
                onChange={setCityFilter}
                options={CITY_OPTIONS}
                ariaLabel="Filter by city"
                className="shrink-0"
              />

              {hasActiveFilters && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={resetFilters}
                  className="shrink-0 text-xs text-muted-foreground"
                >
                  Reset
                </Button>
              )}
            </div>
          </div>

          {/* Right group: Count + Desktop View Switcher */}
          <div className="hidden items-center gap-3 md:flex">
            <span className="font-mono text-xs text-muted-foreground tabular-nums">
              {filteredCases.length} {filteredCases.length === 1 ? "task" : "tasks"}
            </span>
            <SegmentedFilter
              value={viewMode}
              onChange={setViewMode}
              options={VIEW_OPTIONS}
              ariaLabel="Switch board or list view"
            />
          </div>
        </div>
      </div>

      {/* MOBILE VIEW (< md): Single-column pill switcher — zero side-scrolling Kanban */}
      <div className="flex min-h-0 flex-1 flex-col md:hidden">
        <div
          role="tablist"
          aria-label="Task stages"
          className="grid shrink-0 grid-cols-4 gap-1 border-b border-border/60 bg-panel/35 px-3 py-2"
        >
          {COLUMNS.map((col) => {
            const count = casesByColumn[col.id].length
            const active = mobileColumn === col.id
            return (
              <button
                key={col.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setMobileColumn(col.id)}
                className={cn(
                  "inline-flex min-h-9 min-w-0 items-center justify-center gap-1 rounded-full px-1.5 py-1.5 text-xs font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                  active
                    ? "bg-title text-background"
                    : "border border-border/70 bg-background text-muted-foreground hover:text-title"
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "size-1.5 shrink-0 rounded-full",
                    active ? "bg-background/80" : col.dotClass
                  )}
                />
                <span className="truncate">{col.mobileLabel}</span>
                <span
                  className={cn(
                    "shrink-0 font-mono text-[10px] tabular-nums",
                    active ? "text-background/80" : "text-faint"
                  )}
                >
                  {count}
                </span>
              </button>
            )
          })}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-3.5">
          {activeMobileCases.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border/80 bg-panel/25 px-4 py-10 text-center">
              <LayersIcon className="size-5 text-faint" />
              <p className="mt-2 text-base font-medium text-title">
                {activeMobileColumnMeta.label}
              </p>
              <p className="mt-1 text-base text-muted-foreground">
                {activeMobileColumnMeta.emptyText}
              </p>
            </div>
          ) : (
            <div className="space-y-2.5">
              {activeMobileCases.map((cs) => (
                <TaskCard
                  key={cs.id}
                  cs={cs}
                  unitSummary={getUnitSummary(cs, unitsById)}
                  pendingApprovalsCount={pendingApprovalsByCase.get(cs.id) ?? 0}
                  onSelect={openCase}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      {/* DESKTOP VIEW (md+): 4-Column Kanban Board OR Grouped Linear List */}
      {viewMode === "board" ? (
        <div className="hidden min-h-0 flex-1 overflow-x-auto md:flex">
          <div className="grid min-h-0 w-full min-w-[960px] grid-cols-4 gap-3.5 px-4 py-4 md:px-6">
            {COLUMNS.map((col) => {
              const items = casesByColumn[col.id]
              return (
                <section
                  key={col.id}
                  aria-label={col.label}
                  className="flex min-h-0 flex-col rounded-2xl border border-border/60 bg-panel/40"
                >
                  {/* Column Header */}
                  <div className="flex shrink-0 items-center justify-between gap-2 px-3.5 py-3">
                    <div className="flex min-w-0 items-center gap-2">
                      <span
                        aria-hidden="true"
                        className={cn("size-2 shrink-0 rounded-full", col.dotClass)}
                      />
                      <h2 className="truncate text-sm font-semibold text-title">{col.label}</h2>
                    </div>
                    <span className="inline-flex min-w-6 items-center justify-center rounded-full bg-background px-1.5 py-0.5 font-mono text-xs text-muted-foreground ring-1 ring-border/60 tabular-nums">
                      {items.length}
                    </span>
                  </div>

                  {/* Column Cards */}
                  <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2.5 pb-3 space-y-2.5">
                    {items.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-border/70 bg-background/50 px-3 py-8 text-center text-xs text-muted-foreground">
                        {col.emptyText}
                      </div>
                    ) : (
                      items.map((cs) => (
                        <TaskCard
                          key={cs.id}
                          cs={cs}
                          unitSummary={getUnitSummary(cs, unitsById)}
                          pendingApprovalsCount={pendingApprovalsByCase.get(cs.id) ?? 0}
                          onSelect={openCase}
                        />
                      ))
                    )}
                  </div>
                </section>
              )
            })}
          </div>
        </div>
      ) : (
        /* Desktop Linear-Style Grouped List View */
        <div className="hidden min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 md:block md:px-6">
          <div className="mx-auto max-w-6xl space-y-5">
            {COLUMNS.map((col) => {
              const items = casesByColumn[col.id]
              return (
                <section key={col.id} aria-label={col.label} className="space-y-1.5">
                  <div className="flex items-center justify-between px-1">
                    <div className="flex items-center gap-2">
                      <span
                        aria-hidden="true"
                        className={cn("size-2 rounded-full", col.dotClass)}
                      />
                      <h2 className="text-sm font-semibold text-title">{col.label}</h2>
                      <span className="font-mono text-xs text-faint tabular-nums">
                        {items.length}
                      </span>
                    </div>
                  </div>

                  {items.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-border/70 bg-panel/25 px-4 py-3 text-xs text-muted-foreground">
                      {col.emptyText}
                    </div>
                  ) : (
                    <div className="divide-y divide-border/60 overflow-hidden rounded-xl border border-border/70 bg-card">
                      {items.map((cs) => {
                        const priority = PRIORITY_META[cs.priority]
                        const doneCount = cs.tasks.filter((t) => t.done).length
                        const pendingCount = pendingApprovalsByCase.get(cs.id) ?? 0
                        return (
                          <button
                            key={cs.id}
                            type="button"
                            onClick={() => openCase(cs.id)}
                            className="flex w-full items-center gap-3 px-3.5 py-2.5 text-left transition-colors hover:bg-panel/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30"
                          >
                            <span
                              aria-hidden="true"
                              className={cn("size-2 shrink-0 rounded-full", priority.dotClass)}
                              title={priority.label}
                            />
                            <span className="w-16 shrink-0 font-mono text-xs text-muted-foreground">
                              {cs.id}
                            </span>
                            <div className="min-w-0 flex-1">
                              <p className="truncate text-sm font-semibold text-title">
                                {cs.title}
                              </p>
                            </div>
                            <div className="hidden shrink-0 items-center gap-1.5 lg:flex">
                              {pendingCount > 0 && (
                                <Badge variant="warning" className="gap-1">
                                  <BadgeCheckIcon className="size-3" />
                                  <span>Approval</span>
                                </Badge>
                              )}
                              {cs.contradiction && (
                                <Badge variant="destructive" className="gap-1">
                                  <TriangleAlertIcon className="size-3" />
                                  <span>Conflict</span>
                                </Badge>
                              )}
                            </div>
                            <span className="hidden w-44 shrink-0 truncate text-xs text-muted-foreground xl:block">
                              {getUnitSummary(cs, unitsById)}
                            </span>
                            <span className="w-36 shrink-0 truncate rounded-md bg-panel px-2 py-0.5 text-center text-[11px] font-medium text-muted-foreground">
                              {cs.ownerTeam}
                            </span>
                            <span className="w-12 shrink-0 text-right font-mono text-xs text-muted-foreground tabular-nums">
                              {doneCount}/{cs.tasks.length}
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  )}
                </section>
              )
            })}
          </div>
        </div>
      )}

      {/* Interactive Task Detail Sheet */}
      <TaskDetailSheet
        caseId={selectedCaseId}
        open={Boolean(selectedCaseId)}
        onOpenChange={handleSheetOpenChange}
      />
    </TeamsShell>
  )
}
