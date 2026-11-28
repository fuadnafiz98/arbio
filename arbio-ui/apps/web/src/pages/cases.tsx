import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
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
  BoltIcon,
  CheckIcon,
  HistoryIcon,
  LayersIcon,
  PlusIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Textarea } from "@workspace/ui/components/textarea"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter } from "@/components/segmented-filter"
import { SiteHeader } from "@/components/site-header"
import { useArbioStore } from "@/data/store"
import type { CasePriority, CaseScope, CaseStatus, TeamName } from "@/data/types"
import { useLocation } from "@/lib/router"

const TEAMS: TeamName[] = [
  "Guest Communication",
  "Property Management",
  "Cleaning Partner",
  "Maintenance",
  "Guest Experience",
  "Central Ops",
  "FinOps",
]

const STATUSES: { value: CaseStatus; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "waiting_team", label: "Waiting on Team" },
  { value: "waiting_owner", label: "Waiting on Owner" },
  { value: "waiting_guest", label: "Waiting on Guest" },
  { value: "resolved", label: "Resolved" },
]

const CITY_OPTIONS = [
  { value: "all", label: "All Cities" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
] as const

export function CasesPage() {
  const {
    cases,
    units,
    situations,
    createCase,
    updateCaseStatus,
    reassignCaseTeam,
    toggleCaseTask,
    addCaseTask,
    simulateNextEvent,
  } = useArbioStore()
  const { hash } = useLocation()

  const [scopeFilter, setScopeFilter] = React.useState<"all" | CaseScope>("all")
  const [cityFilter, setCityFilter] = React.useState<"all" | "Berlin" | "Vienna">("all")
  const [selection, setSelection] = React.useState<{ hash: string; id: string } | null>(null)
  const [newTaskTitle, setNewTaskTitle] = React.useState("")
  const [newTaskTeam, setNewTaskTeam] = React.useState<TeamName>("Property Management")

  const [dialogOpen, setDialogOpen] = React.useState(false)
  const [formTitle, setFormTitle] = React.useState("")
  const [formSummary, setFormSummary] = React.useState("")
  const [formScope, setFormScope] = React.useState<CaseScope>("unit")
  const [formPriority, setFormPriority] = React.useState<CasePriority>("high")
  const [formUnitId, setFormUnitId] = React.useState(units[0]?.resourceId ?? "")
  const [formTeam, setFormTeam] = React.useState<TeamName>("Property Management")

  const selectedId =
    selection && selection.hash === hash
      ? selection.id
      : hash && cases.some((c) => c.id === hash)
        ? hash
        : (cases[0]?.id ?? "")

  const setSelectedId = (id: string) => setSelection({ hash, id })

  const scopeOptions = React.useMemo(
    () =>
      [
        { value: "all", label: `All Scopes (${cases.length})` },
        { value: "building", label: "Building" },
        { value: "unit", label: "Unit" },
        { value: "reservation", label: "Reservation" },
      ] as const,
    [cases.length]
  )

  const visibleCases = React.useMemo(() => {
    return cases.filter((c) => {
      if (scopeFilter !== "all" && c.scope !== scopeFilter) return false
      if (cityFilter !== "all" && c.city !== cityFilter) return false
      return true
    })
  }, [cases, scopeFilter, cityFilter])

  const selectedCase =
    visibleCases.find((c) => c.id === selectedId) ??
    cases.find((c) => c.id === selectedId) ??
    visibleCases[0]

  const linkedSituation = selectedCase?.situationId
    ? situations.find((s) => s.id === selectedCase.situationId)
    : undefined
  const remainingEvents = linkedSituation
    ? linkedSituation.whatCanStillHappen.slice(selectedCase.replayedCount)
    : []
  const nextEvent = remainingEvents[0]

  const handleCreateCase = (e: React.FormEvent) => {
    e.preventDefault()
    if (!formTitle.trim()) return
    const created = createCase({
      title: formTitle.trim(),
      summary: formSummary.trim() || "Opened manually by Operations.",
      scope: formScope,
      priority: formPriority,
      unitResourceId: formUnitId,
      ownerTeam: formTeam,
    })
    setSelectedId(created.id)
    setFormTitle("")
    setFormSummary("")
    setDialogOpen(false)
  }

  const handleAddTask = (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedCase || !newTaskTitle.trim()) return
    addCaseTask(selectedCase.id, newTaskTitle, newTaskTeam)
    setNewTaskTitle("")
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader
        page="Case Board"
        actions={
          <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
            <DialogTrigger render={<Button variant="tactile-soft" size="sm" />}>
              <PlusIcon className="size-3.5 shrink-0" />
              New Case
            </DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Open Operations Case</DialogTitle>
                <DialogDescription>
                  Create a Reservation-, Unit-, or Building-scoped case and hand off active work to
                  a team while keeping ownership visible.
                </DialogDescription>
              </DialogHeader>
              <form onSubmit={handleCreateCase} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="case-title">Title</Label>
                  <Input
                    id="case-title"
                    value={formTitle}
                    onChange={(e) => setFormTitle(e.target.value)}
                    placeholder="e.g., Smart lock keypad unresponsive on floor 2"
                    required
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="case-scope">Scope</Label>
                    <NativeSelect
                      id="case-scope"
                      value={formScope}
                      onChange={(e) => setFormScope(e.target.value as CaseScope)}
                      className="w-full"
                    >
                      <NativeSelectOption value="reservation">Reservation</NativeSelectOption>
                      <NativeSelectOption value="unit">Unit</NativeSelectOption>
                      <NativeSelectOption value="building">Building (Multi-unit)</NativeSelectOption>
                    </NativeSelect>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="case-priority">Priority</Label>
                    <NativeSelect
                      id="case-priority"
                      value={formPriority}
                      onChange={(e) => setFormPriority(e.target.value as CasePriority)}
                      className="w-full"
                    >
                      <NativeSelectOption value="urgent">Urgent · At once</NativeSelectOption>
                      <NativeSelectOption value="high">High · Within 2h</NativeSelectOption>
                      <NativeSelectOption value="medium">Medium · Same day</NativeSelectOption>
                      <NativeSelectOption value="low">Low · Within 24h</NativeSelectOption>
                    </NativeSelect>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="case-unit">Apartment</Label>
                    <NativeSelect
                      id="case-unit"
                      value={formUnitId}
                      onChange={(e) => setFormUnitId(e.target.value)}
                      className="w-full"
                    >
                      {units.map((u) => (
                        <NativeSelectOption key={u.resourceId} value={u.resourceId}>
                          {u.name} ({u.city})
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="case-team">Active Team</Label>
                    <NativeSelect
                      id="case-team"
                      value={formTeam}
                      onChange={(e) => setFormTeam(e.target.value as TeamName)}
                      className="w-full"
                    >
                      {TEAMS.map((t) => (
                        <NativeSelectOption key={t} value={t}>
                          {t}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </div>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="case-summary">What is happening</Label>
                  <Textarea
                    id="case-summary"
                    rows={3}
                    value={formSummary}
                    onChange={(e) => setFormSummary(e.target.value)}
                    placeholder="Symptoms, what was already checked, and guest constraints…"
                  />
                </div>
                <DialogFooter>
                  <Button type="button" variant="tactile-soft" onClick={() => setDialogOpen(false)}>
                    Cancel
                  </Button>
                  <Button type="submit" variant="tactile">
                    Create Case
                  </Button>
                </DialogFooter>
              </form>
            </DialogContent>
          </Dialog>
        }
      />

      {/* Consistent Filter Bar (both groups use the exact same SegmentedFilter) */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border/60 px-4 py-2.5">
        <SegmentedFilter
          ariaLabel="Filter cases by scope"
          value={scopeFilter}
          onChange={setScopeFilter}
          options={scopeOptions}
        />
        <SegmentedFilter
          ariaLabel="Filter cases by city"
          value={cityFilter}
          onChange={setCityFilter}
          options={CITY_OPTIONS}
        />
      </div>

      {/* Master-Detail Split */}
      <div className="grid min-h-0 flex-1 lg:grid-cols-12">
        {/* Left List */}
        <aside className="flex min-h-0 flex-col space-y-1.5 overflow-y-auto border-b border-border/70 p-3 lg:col-span-5 lg:border-r lg:border-b-0">
          {visibleCases.map((cs) => {
            const active = selectedCase?.id === cs.id
            const doneCount = cs.tasks.filter((t) => t.done).length
            return (
              <button
                key={cs.id}
                type="button"
                onClick={() => setSelectedId(cs.id)}
                className={cn(
                  "flex w-full flex-col gap-2 rounded-xl p-3.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
                  active
                    ? "bg-panel ring-1 ring-border/80 dark:ring-white/10"
                    : "hover:bg-panel/70"
                )}
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-xs font-medium text-faint">{cs.id}</span>
                  <Badge
                    variant={
                      cs.priority === "urgent"
                        ? "destructive"
                        : cs.priority === "high"
                          ? "warning"
                          : "secondary"
                    }
                    className="rounded-md text-[10px] uppercase"
                  >
                    {cs.priority}
                  </Badge>
                  <Badge
                    variant={cs.scope === "building" ? "brand" : "outline"}
                    className="rounded-md text-[10px] capitalize"
                  >
                    {cs.scope}
                  </Badge>
                  <span className="ml-auto font-mono text-[11px] text-faint">{cs.city}</span>
                </div>
                <div className="text-sm font-semibold text-title">{cs.title}</div>
                <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span className="truncate">Team: {cs.ownerTeam}</span>
                  <span className="shrink-0 font-mono text-[11px] tabular-nums">
                    {doneCount}/{cs.tasks.length} tasks
                  </span>
                </div>
              </button>
            )
          })}
        </aside>

        {/* Right Detail Workbench */}
        <section className="flex min-h-0 flex-1 flex-col overflow-y-auto p-5 md:p-6 lg:col-span-7">
          {selectedCase ? (
            <div className="mx-auto w-full max-w-3xl space-y-6">
              {/* Header */}
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="brand" className="rounded-md font-mono text-[11px]">
                    {selectedCase.id}
                  </Badge>
                  <Badge
                    variant={
                      selectedCase.priority === "urgent"
                        ? "destructive"
                        : selectedCase.priority === "high"
                          ? "warning"
                          : "secondary"
                    }
                    className="rounded-md uppercase"
                  >
                    {selectedCase.priority}
                  </Badge>
                  <Badge variant="outline" className="rounded-md capitalize">
                    {selectedCase.scope} scope
                  </Badge>
                  <span className="text-xs text-faint">· {selectedCase.slaLabel}</span>
                </div>
                <h1 className="text-2xl font-semibold tracking-tight text-balance text-title">
                  {selectedCase.title}
                </h1>
                <p className="text-base leading-relaxed text-pretty text-muted-foreground sm:text-sm">
                  {selectedCase.summary}
                </p>
              </div>

              {/* Uniform Ownership & Status Controls (exact h-8 matching controls) */}
              <div className="grid gap-3 rounded-xl bg-panel p-4 sm:grid-cols-3 dark:ring-1 dark:ring-white/5">
                <div className="space-y-1.5">
                  <Label className="text-[11px] text-faint">Active Team Handoff</Label>
                  <NativeSelect
                    value={selectedCase.ownerTeam}
                    onChange={(e) => reassignCaseTeam(selectedCase.id, e.target.value as TeamName)}
                    className="w-full rounded-lg bg-background"
                  >
                    {TEAMS.map((t) => (
                      <NativeSelectOption key={t} value={t}>
                        {t}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                </div>
                <div className="space-y-1.5">
                  <Label className="text-[11px] text-faint">Case Status</Label>
                  <NativeSelect
                    value={selectedCase.status}
                    onChange={(e) => updateCaseStatus(selectedCase.id, e.target.value as CaseStatus)}
                    className="w-full rounded-lg bg-background"
                  >
                    {STATUSES.map((s) => (
                      <NativeSelectOption key={s.value} value={s.value}>
                        {s.label}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                </div>
                <div className="space-y-1.5">
                  <Label className="text-[11px] text-faint">Accountable Guest Lead</Label>
                  <div className="flex h-8 items-center rounded-lg border border-input bg-background px-2.5 text-sm font-medium text-title">
                    {selectedCase.accountableLead}
                  </div>
                </div>
              </div>

              {/* Dynamic Event Replay Card — single primary brand CTA on workbench */}
              {linkedSituation && (
                <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl bg-brand-muted p-4 ring-1 ring-border/70">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center gap-2">
                      <BoltIcon className="size-4 shrink-0 text-title" />
                      <span className="text-xs font-semibold text-title">
                        Dynamic Ticket Replay ({linkedSituation.id})
                      </span>
                      <Badge variant="brand" className="rounded-md font-mono text-[10px]">
                        {remainingEvents.length} remaining
                      </Badge>
                    </div>
                    <p className="text-xs text-pretty text-muted-foreground">
                      {nextEvent
                        ? `Next @ ${nextEvent.at.slice(11, 16)} (${nextEvent.by}): ${nextEvent.text}`
                        : "All scripted post-10:00 events have been applied to this case."}
                    </p>
                  </div>
                  <Button
                    variant="brand"
                    size="sm"
                    disabled={!nextEvent}
                    onClick={() => simulateNextEvent(selectedCase.id)}
                  >
                    Simulate Next Event
                  </Button>
                </div>
              )}

              {/* Contradiction Alert */}
              {selectedCase.contradiction && (
                <div className="flex items-start gap-2.5 rounded-xl bg-warning-muted p-4 text-xs text-warning">
                  <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
                  <div>
                    <div className="font-semibold">Cross-System Contradiction</div>
                    <p className="mt-0.5 leading-relaxed text-pretty">
                      {selectedCase.contradiction}
                    </p>
                  </div>
                </div>
              )}

              {/* Scope Links */}
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-faint">Linked units:</span>
                {selectedCase.unitResourceIds.map((uid) => {
                  const unit = units.find((u) => u.resourceId === uid)
                  return (
                    <Badge key={uid} variant="secondary" className="rounded-md">
                      {unit?.name ?? uid}
                    </Badge>
                  )
                })}
                {selectedCase.reservationResourceIds.map((rid) => (
                  <Badge key={rid} variant="outline" className="rounded-md font-mono text-[11px]">
                    {rid}
                  </Badge>
                ))}
              </div>

              {/* Work Items / Tasks */}
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <LayersIcon className="size-4 shrink-0 text-title" />
                    <h2 className="text-sm font-semibold text-title">
                      Team Work Items (Who Still Has Something To Do)
                    </h2>
                  </div>
                  <span className="font-mono text-xs text-faint tabular-nums">
                    {selectedCase.tasks.filter((t) => t.done).length}/{selectedCase.tasks.length}{" "}
                    done
                  </span>
                </div>

                <div className="space-y-2">
                  {selectedCase.tasks.map((task) => (
                    <label
                      key={task.id}
                      className="flex cursor-pointer items-start gap-3 rounded-xl bg-panel p-3.5 text-sm dark:ring-1 dark:ring-white/5"
                    >
                      <Checkbox
                        checked={task.done}
                        onCheckedChange={() => toggleCaseTask(selectedCase.id, task.id)}
                        className="mt-0.5"
                      />
                      <div className="min-w-0 flex-1">
                        <div
                          className={cn(
                            "text-sm text-title",
                            task.done && "text-faint line-through"
                          )}
                        >
                          {task.title}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                          <Badge variant="secondary" className="rounded-md text-[10px]">
                            {task.team}
                          </Badge>
                          {task.assignee && <span>{task.assignee}</span>}
                          <span className="ml-auto font-mono text-[11px] text-faint">
                            {task.dueLabel}
                          </span>
                        </div>
                      </div>
                      {task.done && <CheckIcon className="size-4 shrink-0 text-success" />}
                    </label>
                  ))}
                </div>

                <form onSubmit={handleAddTask} className="flex flex-wrap items-center gap-2">
                  <Input
                    value={newTaskTitle}
                    onChange={(e) => setNewTaskTitle(e.target.value)}
                    placeholder="Add follow-up work item…"
                    className="min-w-52 flex-1"
                  />
                  <NativeSelect
                    value={newTaskTeam}
                    onChange={(e) => setNewTaskTeam(e.target.value as TeamName)}
                  >
                    {TEAMS.map((t) => (
                      <NativeSelectOption key={t} value={t}>
                        {t}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                  <Button type="submit" variant="tactile-soft" disabled={!newTaskTitle.trim()}>
                    <PlusIcon className="size-4 shrink-0" />
                    Add
                  </Button>
                </form>
              </div>

              {/* Timeline */}
              <div className="space-y-3">
                <div className="flex items-center gap-2">
                  <HistoryIcon className="size-4 shrink-0 text-title" />
                  <h2 className="text-sm font-semibold text-title">Case Timeline</h2>
                </div>
                <div className="space-y-2 border-l border-border pl-4">
                  {selectedCase.timeline.map((item) => (
                    <div
                      key={item.id}
                      className="relative rounded-xl bg-panel p-3 text-xs dark:ring-1 dark:ring-white/5"
                    >
                      <span className="absolute top-4 -left-[21px] size-2 rounded-full bg-brand ring-2 ring-background" />
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-title">{item.actor}</span>
                        <span className="font-mono text-[11px] text-faint">{item.at}</span>
                      </div>
                      <p className="mt-1 leading-relaxed text-pretty text-muted-foreground">
                        {item.text}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
              Select a case from the list.
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
