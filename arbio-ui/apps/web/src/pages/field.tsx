import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  CheckIcon,
  CircleCheckIcon,
  ClipboardIcon,
  InfoIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { cn } from "@workspace/ui/lib/utils"

import { SegmentedFilter } from "@/components/segmented-filter"
import { SiteHeader } from "@/components/site-header"
import { useArbioStore } from "@/data/store"

type DeptFilter = "all" | "housekeeping" | "maintenance"
type StatusFilter = "open" | "all" | "finished"

const STATUS_OPTIONS = [
  { value: "open", label: "Open" },
  { value: "all", label: "All" },
  { value: "finished", label: "Finished" },
] as const

const DEPT_OPTIONS = [
  { value: "all", label: "All Teams" },
  { value: "housekeeping", label: "Housekeeping" },
  { value: "maintenance", label: "Maintenance" },
] as const

export function FieldPage() {
  const { jobs, units, toggleJobChecklist, completeJob, flagJobBlocker } = useArbioStore()
  const [dept, setDept] = React.useState<DeptFilter>("all")
  const [statusFilter, setStatusFilter] = React.useState<StatusFilter>("open")
  const [blockerJobId, setBlockerJobId] = React.useState<number | null>(null)
  const [blockerText, setBlockerText] = React.useState("")
  const [completionNotes, setCompletionNotes] = React.useState<Record<number, string>>({})

  const visibleJobs = React.useMemo(() => {
    return jobs.filter((j) => {
      if (dept !== "all" && j.department !== dept) return false
      if (statusFilter === "open" && j.status === "finished") return false
      if (statusFilter === "finished" && j.status !== "finished") return false
      return true
    })
  }, [jobs, dept, statusFilter])

  const handleSubmitBlocker = (jobId: number) => {
    if (!blockerText.trim()) return
    flagJobBlocker(jobId, blockerText)
    setBlockerText("")
    setBlockerJobId(null)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page="Field & Cleaning" />

      <div className="flex-1 overflow-y-auto px-5 py-6 md:px-8">
        <div className="mx-auto max-w-6xl space-y-6">
          {/* Header & Consistent Segmented Filters */}
          <div className="space-y-4">
            <div className="space-y-1">
              <h1 className="text-2xl font-semibold tracking-tight text-balance text-title">
                Field &amp; Cleaning Partner Schedule
              </h1>
              <p className="text-base text-pretty text-muted-foreground sm:text-sm">
                Compact mobile-ready job cards for CleanCrew, Sauber &amp; Co, and technicians
                showing what Guest Communication already checked so nobody repeats work.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <SegmentedFilter
                ariaLabel="Filter jobs by status"
                value={statusFilter}
                onChange={setStatusFilter}
                options={STATUS_OPTIONS}
              />
              <SegmentedFilter
                ariaLabel="Filter jobs by department"
                value={dept}
                onChange={setDept}
                options={DEPT_OPTIONS}
              />
            </div>
          </div>

          {/* Job Cards Grid */}
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {visibleJobs.map((job) => {
              const unit = units.find((u) => u.resourceId === job.unitResourceId)
              const isDone = job.status === "finished"
              const isBlocked = job.status === "blocked"
              const allChecked = Boolean(job.checklist?.every((item) => item.done))
              return (
                <article
                  key={job.jobId}
                  className="flex flex-col justify-between gap-4 rounded-2xl bg-panel p-5 dark:ring-1 dark:ring-white/5"
                >
                  <div className="space-y-3">
                    {/* Top Meta */}
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-xs text-faint">#{job.jobId}</span>
                        <Badge
                          variant={job.department === "maintenance" ? "brand" : "secondary"}
                          className="rounded-md text-[10px] capitalize"
                        >
                          {job.department}
                        </Badge>
                      </div>
                      <Badge
                        variant={isDone ? "success" : isBlocked ? "destructive" : "warning"}
                        className="rounded-md text-[10px] uppercase"
                      >
                        {job.statusName}
                      </Badge>
                    </div>

                    {/* Title & Unit */}
                    <div>
                      <h2 className="text-base font-semibold text-title">{job.name}</h2>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        {unit?.name ?? job.listingExternalId} · {unit?.city ?? ""}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-faint tabular-nums">
                        <span>{job.scheduledDate ?? "Unscheduled"}</span>
                        {job.scheduledTime && <span>· {job.scheduledTime}</span>}
                        {job.assignees.length > 0 && (
                          <span className="font-sans text-muted-foreground">
                            · {job.assignees.join(", ")}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Already Checked Context */}
                    {job.alreadyChecked && job.alreadyChecked.length > 0 && (
                      <div className="space-y-1.5 rounded-xl bg-brand-muted p-3">
                        <div className="flex items-center gap-1.5 text-[11px] font-semibold text-title">
                          <InfoIcon className="size-3.5 shrink-0" />
                          Already Checked Before Arrival
                        </div>
                        <ul className="space-y-1 text-xs text-foreground">
                          {job.alreadyChecked.map((note, idx) => (
                            <li key={idx}>• {note}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Existing Notes */}
                    {job.notes && (
                      <p className="rounded-xl bg-background px-3 py-2 text-xs text-muted-foreground">
                        {job.notes}
                      </p>
                    )}

                    {/* Blocker Banner */}
                    {job.blocker && (
                      <div className="flex items-start gap-2 rounded-xl bg-destructive-muted p-3 text-xs text-destructive">
                        <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
                        <span>Blocker: {job.blocker}</span>
                      </div>
                    )}

                    {/* Interactive Checklist */}
                    {job.checklist && (
                      <div className="space-y-1.5 pt-1">
                        {job.checklist.map((item, idx) => (
                          <label
                            key={idx}
                            className="flex cursor-pointer items-start gap-2.5 rounded-lg bg-background px-3 py-2 text-xs"
                          >
                            <Checkbox
                              checked={item.done}
                              disabled={isDone}
                              onCheckedChange={() => toggleJobChecklist(job.jobId, idx)}
                              className="mt-0.5"
                            />
                            <span
                              className={cn(
                                "flex-1 leading-snug text-foreground",
                                item.done && "text-faint line-through"
                              )}
                            >
                              {item.label}
                            </span>
                          </label>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Footer Actions — calm tactile-soft by default, elevates to brand only when checklist complete */}
                  {!isDone ? (
                    <div className="space-y-2 border-t border-border/60 pt-3">
                      {blockerJobId === job.jobId ? (
                        <div className="space-y-2">
                          <Input
                            value={blockerText}
                            onChange={(e) => setBlockerText(e.target.value)}
                            placeholder="e.g., Guest still inside / Missing spare part"
                            className="h-8 bg-background text-xs"
                          />
                          <div className="flex gap-2">
                            <Button
                              variant="destructive"
                              size="sm"
                              className="flex-1"
                              onClick={() => handleSubmitBlocker(job.jobId)}
                            >
                              Send Blocker Alert
                            </Button>
                            <Button
                              variant="tactile-soft"
                              size="sm"
                              onClick={() => setBlockerJobId(null)}
                            >
                              Cancel
                            </Button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <Input
                            value={completionNotes[job.jobId] ?? ""}
                            onChange={(e) =>
                              setCompletionNotes((prev) => ({
                                ...prev,
                                [job.jobId]: e.target.value,
                              }))
                            }
                            placeholder="Optional handover note…"
                            className="h-8 bg-background text-xs"
                          />
                          <div className="flex items-center gap-2">
                            <Button
                              variant={allChecked ? "brand" : "tactile-soft"}
                              size="sm"
                              className="flex-1"
                              onClick={() => completeJob(job.jobId, completionNotes[job.jobId])}
                            >
                              <CheckIcon className="size-3.5 shrink-0" />
                              Mark Finished
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => {
                                setBlockerJobId(job.jobId)
                                setBlockerText("")
                              }}
                            >
                              Blocker
                            </Button>
                          </div>
                        </>
                      )}
                    </div>
                  ) : (
                    <div className="flex items-center justify-between border-t border-border/60 pt-3 text-xs text-success">
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <CircleCheckIcon className="size-4 shrink-0" />
                        Completed &amp; synced
                      </span>
                      <span className="font-mono text-[11px] text-faint">
                        {job.finishedAt?.slice(11, 16) ?? "Done"}
                      </span>
                    </div>
                  )}
                </article>
              )
            })}
          </div>

          {visibleJobs.length === 0 && (
            <div className="flex flex-col items-center gap-2 rounded-2xl bg-panel p-10 text-center">
              <ClipboardIcon className="size-5 text-faint" />
              <div className="text-sm font-medium text-title">No jobs in this filter</div>
              <p className="text-xs text-muted-foreground">
                Switch status or department filters to inspect other scheduled cleanings and repairs.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
