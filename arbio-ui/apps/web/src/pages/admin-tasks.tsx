import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button, buttonVariants } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import {
  CalendarIcon,
  FrameIcon,
  ListOrderedIcon,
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

import { AdminHeader } from "@/components/admin/admin-header"
import {
  ADMIN_TEAMS,
  CASE_PRIORITY_META,
  CASE_SCOPE_META,
  CASE_STATUS_COLUMNS,
  getCaseUnits,
} from "@/components/admin/admin-helpers"
import { TaskDetailSheet } from "@/components/admin/task-detail-sheet"
import { SegmentedFilter } from "@/components/segmented-filter"
import { useArbioStore } from "@/data/store"
import type { CasePriority, CaseRecord, CaseScope, CaseStatus, TeamName } from "@/data/types"
import { Link, navigate, useLocation } from "@/lib/router"

type CityFilter = "All" | "Berlin" | "Vienna"
type ScopeFilter = "all" | CaseScope
type ViewMode = "board" | "list"

const CITY_OPTIONS = [
  { value: "All", label: "All Cities" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
] as const

const SCOPE_OPTIONS = [
  { value: "all", label: "All Scopes" },
  { value: "building", label: "Building" },
  { value: "unit", label: "Unit" },
  { value: "reservation", label: "Stay" },
] as const

const PRIORITY_OPTIONS: CasePriority[] = ["urgent", "high", "medium", "low"]

export function AdminTasksPage() {
  const {
    backendConnected,
    cases,
    units,
    reservations,
    ownerApprovals,
    createCase,
    updateCaseStatus,
  } = useArbioStore()
  const { hash } = useLocation()

  const isServerCaseId = (caseId: string) => backendConnected && /^\d+$/.test(caseId)

  const [search, setSearch] = React.useState("")
  const [cityFilter, setCityFilter] = React.useState<CityFilter>("All")
  const [scopeFilter, setScopeFilter] = React.useState<ScopeFilter>("all")
  const [viewMode, setViewMode] = React.useState<ViewMode>("board")
  const [selection, setSelection] = React.useState<{ hash: string; id: string | null } | null>(null)

  // Real HTML5 Drag & Drop state
  const [draggedCaseId, setDraggedCaseId] = React.useState<string | null>(null)
  const [dragOverColumn, setDragOverColumn] = React.useState<CaseStatus | null>(null)

  // Create Task dialog state
  const [createOpen, setCreateOpen] = React.useState(false)
  const [formTitle, setFormTitle] = React.useState("")
  const [formScope, setFormScope] = React.useState<CaseScope>("unit")
  const [formPriority, setFormPriority] = React.useState<CasePriority>("high")
  const [formUnitId, setFormUnitId] = React.useState<string>(() => units[0]?.resourceId ?? "")
  const [formTeam, setFormTeam] = React.useState<TeamName>("Guest Communication")
  const [formSummary, setFormSummary] = React.useState("")

  // Deep-linking via URL hash (e.g. /admin/tasks#CAS-01)
  const hashMatchedCaseId = React.useMemo(() => {
    if (!hash) return null
    return cases.find((c) => c.id.toLowerCase() === hash.toLowerCase())?.id ?? null
  }, [hash, cases])

  const selectedCaseId =
    selection && selection.hash === hash ? selection.id : hashMatchedCaseId

  const setSelectedCaseId = React.useCallback(
    (id: string | null) => setSelection({ hash, id }),
    [hash]
  )

  const activeCase = React.useMemo(
    () => (selectedCaseId ? cases.find((c) => c.id === selectedCaseId) ?? null : null),
    [cases, selectedCaseId]
  )

  const pendingApprovalsByCase = React.useMemo(() => {
    const map = new Map<string, { count: number; totalEur: number }>()
    for (const app of ownerApprovals) {
      if (app.status === "pending") {
        const cur = map.get(app.caseId) ?? { count: 0, totalEur: 0 }
        map.set(app.caseId, { count: cur.count + 1, totalEur: cur.totalEur + app.amountEur })
      }
    }
    return map
  }, [ownerApprovals])

  const filteredCases = React.useMemo(() => {
    const query = search.trim().toLowerCase()
    return cases
      .filter((cs) => {
        if (cityFilter !== "All" && cs.city !== cityFilter) return false
        if (scopeFilter !== "all" && cs.scope !== scopeFilter) return false
        if (!query) return true

        const linkedUnits = getCaseUnits(cs, units)
        const linkedGuestNames = cs.reservationResourceIds
          .map((id) => reservations.find((r) => r.resourceId === id)?.guest.fullName ?? "")
          .join(" ")

        const haystack = [
          cs.id,
          cs.title,
          cs.summary,
          cs.city,
          cs.ownerTeam,
          cs.accountableLead,
          linkedUnits.map((u) => `${u.name} ${u.propertyName}`).join(" "),
          linkedGuestNames,
        ]
          .join(" ")
          .toLowerCase()

        return haystack.includes(query)
      })
      .sort((a, b) => {
        const orderDiff = CASE_PRIORITY_META[a.priority].order - CASE_PRIORITY_META[b.priority].order
        if (orderDiff !== 0) return orderDiff
        return a.id.localeCompare(b.id)
      })
  }, [cases, cityFilter, scopeFilter, search, units, reservations])

  const casesByStatus = React.useMemo(() => {
    const grouped: Record<CaseStatus, CaseRecord[]> = {
      open: [],
      waiting_team: [],
      waiting_owner: [],
      waiting_guest: [],
      resolved: [],
    }
    for (const cs of filteredCases) {
      grouped[cs.status].push(cs)
    }
    return grouped
  }, [filteredCases])

  const hasActiveFilters = search.trim() !== "" || cityFilter !== "All" || scopeFilter !== "all"

  const resetFilters = () => {
    setSearch("")
    setCityFilter("All")
    setScopeFilter("all")
  }

  const handleDrawerOpenChange = (open: boolean) => {
    if (!open) {
      setSelectedCaseId(null)
      if (hash) {
        navigate("/admin/tasks")
      }
    }
  }

  const handleCreateSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    if (!formTitle.trim()) return
    const created = createCase({
      title: formTitle.trim(),
      summary:
        formSummary.trim() ||
        `Operational task logged for ${units.find((u) => u.resourceId === formUnitId)?.name ?? "Arbio unit"}.`,
      scope: formScope,
      priority: formPriority,
      unitResourceId: formUnitId,
      ownerTeam: formTeam,
    })
    setCreateOpen(false)
    setFormTitle("")
    setFormSummary("")
    setSelectedCaseId(created.id)
  }

  // Drag & Drop handlers
  const handleCardDragStart = (event: React.DragEvent, caseId: string) => {
    if (isServerCaseId(caseId)) {
      event.preventDefault()
      return
    }
    setDraggedCaseId(caseId)
    event.dataTransfer.setData("text/plain", caseId)
    event.dataTransfer.effectAllowed = "move"
  }

  const handleCardDragEnd = () => {
    setDraggedCaseId(null)
    setDragOverColumn(null)
  }

  const handleColumnDragOver = (event: React.DragEvent, status: CaseStatus) => {
    event.preventDefault()
    event.dataTransfer.dropEffect = "move"
    if (dragOverColumn !== status) {
      setDragOverColumn(status)
    }
  }

  const handleColumnDragLeave = (event: React.DragEvent, status: CaseStatus) => {
    const related = event.relatedTarget as Node | null
    if (!event.currentTarget.contains(related) && dragOverColumn === status) {
      setDragOverColumn(null)
    }
  }

  const handleColumnDrop = (event: React.DragEvent, targetStatus: CaseStatus) => {
    event.preventDefault()
    const caseId = event.dataTransfer.getData("text/plain") || draggedCaseId
    setDraggedCaseId(null)
    setDragOverColumn(null)
    if (!caseId || isServerCaseId(caseId)) return
    const current = cases.find((c) => c.id === caseId)
    if (current && current.status !== targetStatus) {
      updateCaseStatus(caseId, targetStatus)
    }
  }

  const hasDraggableCases = filteredCases.some((cs) => !isServerCaseId(cs.id))

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      <AdminHeader
        activeTab="tasks"
        title="Task Board"
        actions={
          <div className="flex items-center gap-1.5">
            {backendConnected && (
              <Link
                href="/admin/planner?tab=work"
                className={buttonVariants({ variant: "outline", size: "sm", className: "rounded-lg" })}
              >
                Team assignments
              </Link>
            )}
            <Link
              href="/admin/planner"
              className={buttonVariants({
                variant: "outline",
                size: "sm",
                className: "rounded-lg",
              })}
            >
              <CalendarIcon className="size-3.5" />
              <span>Day Planner &amp; Inbox</span>
            </Link>
            <Button
              type="button"
              variant="brand"
              size="sm"
              onClick={() => setCreateOpen(true)}
              className="rounded-lg"
            >
              <PlusIcon className="size-3.5" />
              <span>New Task</span>
            </Button>
          </div>
        }
      />

      {/* Compact Mono Filter & View Toolbar */}
      <div className="shrink-0 border-b border-border/70 bg-background px-4 py-2.5 md:px-6">
        <div className="flex flex-wrap items-center gap-2">
          {/* Search Input */}
          <div className="relative min-w-0 flex-1 sm:max-w-xs">
            <SearchIcon
              className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-faint"
              aria-hidden="true"
            />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search tasks…"
              aria-label="Search tasks"
              enterKeyHint="search"
              className="h-9 rounded-lg bg-panel pl-8 pr-7 text-base focus-visible:bg-background sm:h-8 sm:text-sm"
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch("")}
                aria-label="Clear search"
                className="absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-0.5 text-muted-foreground hover:text-title"
              >
                <XIcon className="size-3.5" />
              </button>
            )}
          </div>

          {/* Right side on mobile row 1 & desktop far-right: Count + View Switcher */}
          <div className="flex shrink-0 items-center gap-2 lg:order-last lg:ml-auto">
            {hasActiveFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="text-xs font-medium text-muted-foreground underline-offset-4 hover:text-title hover:underline"
              >
                Reset
              </button>
            )}

            <span className="hidden font-mono text-xs text-faint tabular-nums xl:inline">
              {filteredCases.length} {filteredCases.length === 1 ? "task" : "tasks"}
              {viewMode === "board" && hasDraggableCases ? " · Drag to move" : ""}
            </span>

            <div
              role="group"
              aria-label="Switch layout view"
              className="inline-flex items-center gap-0.5 rounded-lg bg-panel p-1"
            >
              <button
                type="button"
                onClick={() => setViewMode("board")}
                aria-pressed={viewMode === "board"}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1 text-xs font-medium outline-none transition-transform duration-150 ease-out focus-visible:ring-2 focus-visible:ring-ring/25 motion-safe:active:scale-[0.97]",
                  viewMode === "board"
                    ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                    : "text-muted-foreground hover:text-title"
                )}
              >
                <FrameIcon className="size-3.5" />
                <span>Board</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode("list")}
                aria-pressed={viewMode === "list"}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1 text-xs font-medium outline-none transition-transform duration-150 ease-out focus-visible:ring-2 focus-visible:ring-ring/25 motion-safe:active:scale-[0.97]",
                  viewMode === "list"
                    ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                    : "text-muted-foreground hover:text-title"
                )}
              >
                <ListOrderedIcon className="size-3.5" />
                <span>List</span>
              </button>
            </div>
          </div>

          {/* City + Scope filters — wrap cleanly on narrow mobile, inline on lg+ */}
          <div className="flex w-full flex-wrap items-center gap-2 lg:w-auto">
            <div className="max-w-full shrink-0">
              <SegmentedFilter
                ariaLabel="Filter by city"
                value={cityFilter}
                onChange={setCityFilter}
                options={CITY_OPTIONS}
                compact
              />
            </div>

            <div className="max-w-full shrink-0">
              <SegmentedFilter
                ariaLabel="Filter by scope"
                value={scopeFilter}
                onChange={setScopeFilter}
                options={SCOPE_OPTIONS}
                compact
              />
            </div>
          </div>
        </div>
      </div>

      {/* Main Content Area — solid bg-background canvas */}
      <main className="min-h-0 flex-1 overflow-y-auto bg-background px-4 py-4 md:overflow-hidden md:px-6 md:py-5">
        {viewMode === "board" ? (
          /* BOARD VIEW — Vertical stack on phone (zero sideways scroll), 5-column DnD on md+ */
          <div className="flex flex-col gap-3 pb-2 md:h-full md:flex-row md:snap-x md:snap-mandatory md:overflow-x-auto md:overscroll-x-contain">
            {CASE_STATUS_COLUMNS.map((column) => {
              const colCases = casesByStatus[column.value]
              const isDropTarget = dragOverColumn === column.value && draggedCaseId !== null
              return (
                <section
                  key={column.value}
                  aria-label={column.label}
                  onDragOver={(e) => handleColumnDragOver(e, column.value)}
                  onDragLeave={(e) => handleColumnDragLeave(e, column.value)}
                  onDrop={(e) => handleColumnDrop(e, column.value)}
                  className={cn(
                    "flex w-full shrink-0 flex-col rounded-xl bg-panel p-2.5 md:h-full md:w-[280px] md:snap-center xl:min-w-[205px] xl:max-w-none xl:flex-1",
                    isDropTarget && "bg-brand-muted ring-2 ring-brand"
                  )}
                >
                  {/* Column Header */}
                  <div className="mb-2.5 flex shrink-0 items-center justify-between gap-2 px-1.5 pt-0.5">
                    <div className="flex min-w-0 items-center gap-2">
                      <span
                        className={cn("size-2 shrink-0 rounded-full", column.dotClass)}
                        aria-hidden="true"
                      />
                      <h2 className="truncate text-xs font-semibold text-title">{column.label}</h2>
                    </div>
                    <span className="shrink-0 rounded-md bg-background px-2 py-0.5 font-mono text-[11px] font-medium text-muted-foreground tabular-nums dark:bg-chip">
                      {colCases.length}
                    </span>
                  </div>

                  {/* Scrollable Cards Stack — EVERY card has shrink-0 so nothing ever squishes! */}
                  <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-y-auto overscroll-y-contain p-0.5">
                    {isDropTarget && (
                      <div className="shrink-0 rounded-xl border border-dashed border-foreground/25 bg-background px-3 py-2 text-center text-xs font-medium text-title">
                        Drop to move to {column.label}
                      </div>
                    )}

                    {colCases.length === 0 && !isDropTarget ? (
                      <div className="flex flex-1 items-center justify-center rounded-xl border border-dashed border-border px-3 py-8 text-center text-xs text-faint">
                        Drag a task here
                      </div>
                    ) : (
                      colCases.map((cs) => {
                        const priorityMeta = CASE_PRIORITY_META[cs.priority]
                        const linkedUnit = getCaseUnits(cs, units)[0]
                        const doneCount = cs.tasks.filter((t) => t.done).length
                        const totalCount = cs.tasks.length
                        const allDone = totalCount > 0 && doneCount === totalCount
                        const approvalInfo = pendingApprovalsByCase.get(cs.id)
                        const isSelected = selectedCaseId === cs.id
                        const isServerCase = isServerCaseId(cs.id)
                        const isDragging = draggedCaseId === cs.id

                        return (
                          <div
                            key={cs.id}
                            role="button"
                            tabIndex={0}
                            draggable={!isServerCase}
                            onDragStart={
                              isServerCase ? undefined : (e) => handleCardDragStart(e, cs.id)
                            }
                            onDragEnd={isServerCase ? undefined : handleCardDragEnd}
                            onClick={() => setSelectedCaseId(cs.id)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault()
                                setSelectedCaseId(cs.id)
                              }
                            }}
                            className={cn(
                              "shrink-0 rounded-xl border bg-background p-3.5 text-left outline-none transition-transform duration-150 ease-out focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/25 motion-safe:active:scale-[0.985] dark:bg-chip",
                              isServerCase
                                ? "cursor-pointer"
                                : "cursor-grab active:cursor-grabbing",
                              isDragging && "opacity-45",
                              isSelected
                                ? "border-foreground/40"
                                : "border-border/70 hover:bg-panel/45 dark:hover:bg-chip-hover"
                            )}
                          >
                            {/* Tier 1: Quiet ID + Priority */}
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono text-[11px] text-faint">{cs.id}</span>
                              <div className="flex items-center gap-1.5">
                                {approvalInfo && (
                                  <Badge
                                    variant="brand"
                                    className="h-4.5 rounded-md px-1.5 font-mono text-[10px]"
                                  >
                                    €{approvalInfo.totalEur.toLocaleString("de-DE")}
                                  </Badge>
                                )}
                                <Badge
                                  variant={priorityMeta.badgeVariant}
                                  className="h-4.5 rounded-md px-1.5 text-[10px]"
                                >
                                  {priorityMeta.label}
                                </Badge>
                              </div>
                            </div>

                            {/* Tier 2: Crisp Headline (Primary focal anchor) */}
                            <p className="mt-2 line-clamp-2 text-sm font-semibold leading-snug text-title">
                              {cs.title}
                            </p>

                            {/* Tier 3: Quiet Single-Line Meta Footer */}
                            <div className="mt-3 flex items-center justify-between gap-2 text-xs text-muted-foreground">
                              <span className="truncate">{linkedUnit?.name ?? cs.city}</span>
                              <div className="flex shrink-0 items-center gap-2">
                                {cs.contradiction && (
                                  <TriangleAlertIcon
                                    className="size-3.5 text-destructive"
                                    aria-label="Contradiction flagged"
                                  />
                                )}
                                <span
                                  className={cn(
                                    "font-mono text-[11px] tabular-nums",
                                    allDone ? "text-success" : "text-faint"
                                  )}
                                >
                                  {doneCount}/{totalCount}
                                </span>
                              </div>
                            </div>
                          </div>
                        )
                      })
                    )}
                  </div>
                </section>
              )
            })}
          </div>
        ) : (
          /* LIST VIEW — Linear-style grouped rows using solid Mono surfaces */
          <div className="h-full overflow-y-auto">
            <div className="mx-auto max-w-6xl space-y-5 pb-6">
              {CASE_STATUS_COLUMNS.map((column) => {
                const colCases = casesByStatus[column.value]
                if (colCases.length === 0 && hasActiveFilters) return null
                return (
                  <section
                    key={column.value}
                    aria-label={column.label}
                    className="overflow-hidden rounded-xl bg-panel p-1.5"
                  >
                    <div className="flex items-center justify-between gap-2 px-3 py-2">
                      <div className="flex items-center gap-2">
                        <span
                          className={cn("size-2 shrink-0 rounded-full", column.dotClass)}
                          aria-hidden="true"
                        />
                        <h2 className="text-xs font-semibold text-title">{column.label}</h2>
                      </div>
                      <span className="rounded-md bg-background px-2 py-0.5 font-mono text-[11px] font-medium text-muted-foreground tabular-nums dark:bg-chip">
                        {colCases.length}
                      </span>
                    </div>

                    {colCases.length === 0 ? (
                      <div className="rounded-lg bg-background px-4 py-5 text-center text-xs text-faint">
                        No tasks in {column.label.toLowerCase()}.
                      </div>
                    ) : (
                      <div className="divide-y divide-border/70 overflow-hidden rounded-lg bg-background ring-1 ring-border/60">
                        {colCases.map((cs) => {
                          const priorityMeta = CASE_PRIORITY_META[cs.priority]
                          const scopeMeta = CASE_SCOPE_META[cs.scope]
                          const linkedUnit = getCaseUnits(cs, units)[0]
                          const doneCount = cs.tasks.filter((t) => t.done).length
                          const totalCount = cs.tasks.length
                          const progressPct =
                            totalCount > 0 ? Math.round((doneCount / totalCount) * 100) : 0
                          const allDone = totalCount > 0 && doneCount === totalCount
                          const approvalInfo = pendingApprovalsByCase.get(cs.id)
                          const isSelected = selectedCaseId === cs.id
                          const isServerCase = isServerCaseId(cs.id)

                          return (
                            <div
                              key={cs.id}
                              role="button"
                              tabIndex={0}
                              onClick={() => setSelectedCaseId(cs.id)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter" || e.key === " ") {
                                  e.preventDefault()
                                  setSelectedCaseId(cs.id)
                                }
                              }}
                              className={cn(
                                "grid cursor-pointer grid-cols-1 items-center gap-2.5 px-4 py-3 outline-none hover:bg-panel/60 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/25 md:grid-cols-[120px_minmax(0,1fr)_180px_110px_150px] md:gap-4",
                                isSelected && "bg-panel/70"
                              )}
                            >
                              <div className="flex items-center gap-2">
                                <span className="font-mono text-xs font-medium text-faint">
                                  {cs.id}
                                </span>
                                <Badge
                                  variant={priorityMeta.badgeVariant}
                                  className="h-4.5 rounded-md px-1.5 text-[10px]"
                                >
                                  {priorityMeta.label}
                                </Badge>
                              </div>

                              <div className="min-w-0 space-y-1">
                                <p className="truncate text-sm font-semibold text-title">
                                  {cs.title}
                                </p>
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <Badge
                                    variant={scopeMeta.badgeVariant}
                                    className="h-4 rounded-md px-1.5 text-[10px]"
                                  >
                                    {scopeMeta.label}
                                  </Badge>
                                  {approvalInfo && (
                                    <Badge
                                      variant="brand"
                                      className="h-4 rounded-md px-1.5 font-mono text-[10px]"
                                    >
                                      €{approvalInfo.totalEur.toLocaleString("de-DE")}
                                    </Badge>
                                  )}
                                  {cs.contradiction && (
                                    <Badge
                                      variant="destructive"
                                      className="h-4 rounded-md px-1.5 text-[10px]"
                                    >
                                      Flagged
                                    </Badge>
                                  )}
                                </div>
                              </div>

                              <div className="min-w-0">
                                <p className="truncate text-xs font-medium text-foreground">
                                  {linkedUnit?.name ?? cs.city}
                                </p>
                                <p className="truncate text-[11px] text-faint">
                                  {cs.ownerTeam} · {cs.city}
                                </p>
                              </div>

                              <div className="flex items-center gap-2">
                                <div className="h-1.5 w-12 overflow-hidden rounded-md bg-panel">
                                  <div
                                    className={cn(
                                      "h-full rounded-md",
                                      allDone ? "bg-success" : "bg-title"
                                    )}
                                    style={{ width: `${progressPct}%` }}
                                  />
                                </div>
                                <span className="font-mono text-xs text-muted-foreground tabular-nums">
                                  {doneCount}/{totalCount}
                                </span>
                              </div>

                              <div
                                onClick={(e) => e.stopPropagation()}
                                onKeyDown={(e) => e.stopPropagation()}
                              >
                                <NativeSelect
                                  size="sm"
                                  aria-label={`Change status for ${cs.id}`}
                                  value={cs.status}
                                  disabled={isServerCase}
                                  title={
                                    isServerCase
                                      ? "Server case status is updated from authoritative case actions"
                                      : undefined
                                  }
                                  onChange={(e) => {
                                    if (!isServerCase) {
                                      updateCaseStatus(cs.id, e.target.value as CaseStatus)
                                    }
                                  }}
                                  className="w-full"
                                >
                                  {CASE_STATUS_COLUMNS.map((opt) => (
                                    <NativeSelectOption key={opt.value} value={opt.value}>
                                      {opt.label}
                                    </NativeSelectOption>
                                  ))}
                                </NativeSelect>
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    )}
                  </section>
                )
              })}

              {filteredCases.length === 0 && (
                <div className="flex flex-col items-center justify-center gap-2 rounded-xl bg-panel px-6 py-12 text-center">
                  <p className="text-sm font-semibold text-title">No tasks match your filters</p>
                  <p className="max-w-sm text-xs text-muted-foreground">
                    Try clearing the search query or switching city and scope filters.
                  </p>
                  {hasActiveFilters && (
                    <Button
                      type="button"
                      variant="tactile-soft"
                      size="sm"
                      onClick={resetFilters}
                      className="mt-1"
                    >
                      Reset filters
                    </Button>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </main>

      {/* Full-Page Jira Task Workspace Dialog */}
      <TaskDetailSheet activeCase={activeCase} onOpenChange={handleDrawerOpenChange} />

      {/* Create New Task Dialog */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto bg-background shadow-float sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Create Operations Task</DialogTitle>
            <DialogDescription>
              Log a guest, unit, or building task and assign active team ownership.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="new-task-title">Task title</Label>
              <Input
                id="new-task-title"
                required
                value={formTitle}
                onChange={(e) => setFormTitle(e.target.value)}
                placeholder="e.g. Replace dead keypad batteries before 23:00 check-in"
                className="max-sm:text-base"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="new-task-scope">Scope</Label>
                <NativeSelect
                  id="new-task-scope"
                  value={formScope}
                  onChange={(e) => setFormScope(e.target.value as CaseScope)}
                  className="w-full max-sm:text-base"
                >
                  <NativeSelectOption value="reservation">Stay (Reservation)</NativeSelectOption>
                  <NativeSelectOption value="unit">Unit (Apartment)</NativeSelectOption>
                  <NativeSelectOption value="building">Building (Multi-unit)</NativeSelectOption>
                </NativeSelect>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="new-task-priority">Priority</Label>
                <NativeSelect
                  id="new-task-priority"
                  value={formPriority}
                  onChange={(e) => setFormPriority(e.target.value as CasePriority)}
                  className="w-full max-sm:text-base"
                >
                  {PRIORITY_OPTIONS.map((priority) => (
                    <NativeSelectOption key={priority} value={priority}>
                      {CASE_PRIORITY_META[priority].label} · {CASE_PRIORITY_META[priority].sla}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="new-task-unit">Apartment</Label>
                <NativeSelect
                  id="new-task-unit"
                  value={formUnitId}
                  onChange={(e) => setFormUnitId(e.target.value)}
                  className="w-full max-sm:text-base"
                >
                  {units.map((u) => (
                    <NativeSelectOption key={u.resourceId} value={u.resourceId}>
                      {u.name} ({u.city})
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="new-task-team">Active team</Label>
                <NativeSelect
                  id="new-task-team"
                  value={formTeam}
                  onChange={(e) => setFormTeam(e.target.value as TeamName)}
                  className="w-full max-sm:text-base"
                >
                  {ADMIN_TEAMS.map((team) => (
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
                rows={3}
                value={formSummary}
                onChange={(e) => setFormSummary(e.target.value)}
                placeholder="Context, symptoms, guest constraints, or handoff notes…"
                className="max-sm:text-base"
              />
            </div>

            <DialogFooter>
              <Button type="button" variant="tactile-soft" onClick={() => setCreateOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" variant="brand" disabled={!formTitle.trim()}>
                Create Task
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
