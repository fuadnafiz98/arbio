import * as React from "react"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  PenIcon,
  SearchIcon,
  TriangleAlertIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

import type { DevActorClaims } from "@/data/types"
import { operatorRequest } from "@/lib/operator-api"

type CaseOption = { id: number; guest_name: string; unit_name: string; open_needs: number }
type PendingReport = { case_id: number; need_id: number; summary: string; guest_name?: string }
type Need = { id: number; status: string; summary: string; assignment_source_text?: string | null }

const WORK_INTENTS = [
  { value: "inspect", label: "Inspect" },
  { value: "repair", label: "Repair" },
  { value: "clean", label: "Clean" },
  { value: "coordinate", label: "Coordinate" },
] as const

const selectClass =
  "w-full min-w-0 rounded-lg border border-border/80 bg-panel/40 px-2.5 py-1.5 text-xs text-foreground outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/25 disabled:cursor-not-allowed disabled:opacity-60"

function useRecords<T>(
  actor: DevActorClaims,
  path: string | null,
  fieldName: string,
  version = ""
) {
  const [state, setState] = React.useState<{ path: string; items: T[]; error?: string } | null>(
    null
  )
  React.useEffect(() => {
    if (!path) return
    const ac = new AbortController()
    operatorRequest(actor, path, undefined, ac.signal)
      .then((res) => res.json())
      .then((data) => {
        if (!ac.signal.aborted) setState({ path, items: data[fieldName] || [] })
      })
      .catch((error: Error) => {
        if (!ac.signal.aborted) setState({ path, items: [], error: error.message })
      })
    return () => ac.abort()
  }, [actor, path, fieldName, version])
  return state?.path === path ? state : null
}

function IssueComposerModal({
  actor,
  onCreated,
  onDismissed,
  onClose,
  selectedReport,
}: {
  actor: DevActorClaims
  onCreated: (ticketId: string) => void
  onDismissed: () => void
  onClose: () => void
  selectedReport: PendingReport | null
}) {
  const [query, setQuery] = React.useState("")
  const [searchInput, setSearchInput] = React.useState("")
  const cases = useRecords<CaseOption>(
    actor,
    `/cases?limit=100&q=${encodeURIComponent(query)}`,
    "items"
  )
  const [caseId, setCaseId] = React.useState(selectedReport ? String(selectedReport.case_id) : "")
  const [needId, setNeedId] = React.useState(selectedReport ? String(selectedReport.need_id) : "")
  const needs = useRecords<Need>(actor, caseId ? `/cases/${caseId}` : null, "needs")
  const available = needs?.items.filter((need) => need.assignment_source_text) ?? []
  const selected = available.find((n) => String(n.id) === needId)
  const [intent, setIntent] = React.useState("")
  const [showDismiss, setShowDismiss] = React.useState(false)
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState("")

  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [onClose])

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/35 px-4 pt-[10vh] backdrop-blur-[2px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="New issue"
        className="w-full max-w-xl overflow-hidden rounded-2xl border border-border/80 bg-background shadow-2xl dark:border-white/10 dark:shadow-none"
      >
        {/* Linear modal top bar */}
        <div className="flex items-center justify-between gap-2 border-b border-border/60 px-4 py-3">
          <div className="flex min-w-0 items-center gap-2 text-xs">
            <span className="rounded bg-panel px-1.5 py-0.5 font-mono text-[11px] font-medium text-muted-foreground ring-1 ring-border/60">
              ARB
            </span>
            <span className="text-faint" aria-hidden="true">
              ›
            </span>
            <span className="truncate font-medium text-title">
              {selectedReport ? `Case #${selectedReport.case_id}` : "New issue"}
            </span>
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground motion-safe:active:scale-[0.97]"
          >
            <XIcon className="size-4" aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-[75vh] space-y-4 overflow-y-auto p-4">
          {/* Context pickers: Case & Guest Report */}
          <div className="space-y-2">
            <form
              className="flex items-center gap-2"
              onSubmit={(event) => {
                event.preventDefault()
                setQuery(searchInput.trim())
                setCaseId("")
                setNeedId("")
                setError("")
              }}
            >
              <div className="relative flex-1">
                <SearchIcon
                  className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-faint"
                  aria-hidden="true"
                />
                <input
                  name="query"
                  type="search"
                  aria-label="Find a guest or flat"
                  placeholder="Search guest or apartment…"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  disabled={saving}
                  className={cn(selectClass, "pl-8")}
                />
              </div>
              <Button type="submit" size="sm" variant="ghost" disabled={saving}>
                Filter
              </Button>
            </form>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <select
                aria-label="Guest case"
                className={selectClass}
                value={caseId}
                disabled={saving}
                onChange={(e) => {
                  setCaseId(e.target.value)
                  setNeedId("")
                  setIntent("")
                  setShowDismiss(false)
                  setError("")
                }}
              >
                <option value="">{cases ? "Select guest case…" : "Loading cases…"}</option>
                {selectedReport && !cases?.items.some((c) => c.id === selectedReport.case_id) && (
                  <option value={selectedReport.case_id}>
                    #{selectedReport.case_id} · {selectedReport.guest_name}
                  </option>
                )}
                {cases?.items.map((item) => (
                  <option key={item.id} value={item.id}>
                    #{item.id} · {item.guest_name} · {item.unit_name}
                  </option>
                ))}
              </select>

              <select
                aria-label="Reported issue"
                className={selectClass}
                value={needId}
                disabled={saving || !caseId}
                onChange={(e) => {
                  setNeedId(e.target.value)
                  setIntent("")
                  setShowDismiss(false)
                  setError("")
                }}
              >
                <option value="">
                  {!caseId
                    ? "Select a case first…"
                    : !needs
                      ? "Loading reports…"
                      : available.length
                        ? "Select guest report…"
                        : "No eligible guest reports"}
                </option>
                {available.map((n) => (
                  <option key={n.id} value={n.id}>
                    #{n.id} · {n.summary}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {selected && (
            <form
              key={selected.id}
              className="space-y-4"
              onSubmit={async (e) => {
                e.preventDefault()
                if (saving) return
                const form = new FormData(e.currentTarget)
                const subject = String(form.get("subject") ?? "").trim()
                setSaving(true)
                setError("")
                try {
                  const res = await operatorRequest(
                    actor,
                    `/cases/${caseId}/assignment-classification`,
                    {
                      need_id: selected.id,
                      subject,
                      subject_excerpt: subject,
                      intent: form.get("intent"),
                      source_excerpt: String(form.get("excerpt") ?? "").trim(),
                      issue_excerpt: String(form.get("issue") ?? "").trim(),
                    }
                  )
                  const receipt = await res.json()
                  onCreated(String(receipt.ticket_id))
                } catch (err) {
                  setError(
                    err instanceof Error ? err.message : "Could not save the classification."
                  )
                } finally {
                  setSaving(false)
                }
              }}
            >
              {/* Guest quote */}
              <blockquote className="rounded-lg border-l-2 border-border bg-panel/45 px-3 py-2 text-xs leading-relaxed text-muted-foreground">
                “{selected.assignment_source_text}”
              </blockquote>

              {/* Linear-style borderless title + description stack */}
              <div className="space-y-2.5">
                <input
                  name="subject"
                  aria-label="What needs attention? Use the guest’s words."
                  required
                  maxLength={60}
                  disabled={saving}
                  autoFocus
                  placeholder="Issue title (e.g. bedroom window)"
                  className="w-full bg-transparent text-base font-medium text-title outline-none placeholder:font-normal placeholder:text-faint"
                />

                <input
                  name="issue"
                  aria-label="Which words describe the problem?"
                  required
                  maxLength={150}
                  disabled={saving}
                  placeholder="Problem description from guest (e.g. falls closed as soon as I release it)"
                  className="w-full bg-transparent text-sm text-foreground outline-none placeholder:text-faint"
                />

                <textarea
                  name="excerpt"
                  aria-label="Guest sentence that describes the work"
                  rows={2}
                  required
                  maxLength={350}
                  disabled={saving}
                  defaultValue={selected.assignment_source_text?.split(/(?<=[.!?])\s+/)[0]}
                  placeholder="Supporting sentence from guest message…"
                  className="w-full resize-none rounded-lg border border-border/60 bg-panel/30 px-2.5 py-2 text-xs leading-relaxed text-muted-foreground outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/20"
                />
              </div>

              {/* Linear property pill bar */}
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="mr-1 text-[11px] font-medium text-faint">Work type</span>
                {WORK_INTENTS.map((option) => {
                  const active = intent === option.value
                  return (
                    <button
                      key={option.value}
                      type="button"
                      disabled={saving}
                      aria-pressed={active}
                      onClick={() => setIntent(option.value)}
                      className={cn(
                        "rounded-md border px-2.5 py-1 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring/25 motion-safe:active:scale-[0.97]",
                        active
                          ? "border-primary bg-primary text-primary-foreground"
                          : "border-border/70 bg-panel/40 text-muted-foreground hover:bg-muted hover:text-foreground"
                      )}
                    >
                      {option.label}
                    </button>
                  )
                })}
                <select
                  aria-label="Work requested"
                  name="intent"
                  required
                  value={intent}
                  onChange={(e) => setIntent(e.target.value)}
                  className="sr-only"
                >
                  <option value="">Choose the work</option>
                  {WORK_INTENTS.map((option) => (
                    <option value={option.value} key={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>

              {/* Modal footer */}
              <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-3">
                <div>
                  {selected.status === "awaiting_classification" && (
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => setShowDismiss((prev) => !prev)}
                      className="text-xs text-muted-foreground hover:text-foreground"
                    >
                      {showDismiss ? "Hide dismiss" : "Dismiss instead…"}
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button type="button" size="sm" variant="ghost" onClick={onClose}>
                    Cancel
                  </Button>
                  <Button size="sm" variant="tactile" type="submit" disabled={saving}>
                    {saving ? "Creating…" : "Create issue"}
                  </Button>
                </div>
              </div>
            </form>
          )}

          {selected?.status === "awaiting_classification" && showDismiss && (
            <form
              key={`dismiss-${selected.id}`}
              className="flex items-center gap-2 border-t border-border/60 pt-3"
              onSubmit={async (event) => {
                event.preventDefault()
                if (saving) return
                const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim()
                if (!reason) return
                setSaving(true)
                setError("")
                try {
                  await operatorRequest(
                    actor,
                    `/cases/${caseId}/assignment-classification/dismiss`,
                    { need_id: selected.id, reason }
                  )
                  onDismissed()
                } catch (err) {
                  setError(err instanceof Error ? err.message : "Could not dismiss this report.")
                } finally {
                  setSaving(false)
                }
              }}
            >
              <input
                name="reason"
                aria-label="If this needs no work, record why"
                className={cn(selectClass, "flex-1")}
                required
                maxLength={1000}
                placeholder="Reason no ticket is needed…"
              />
              <Button size="sm" type="submit" variant="outline" disabled={saving}>
                Dismiss
              </Button>
            </form>
          )}

          {(error || cases?.error || needs?.error) && (
            <p
              role="alert"
              className="flex items-center gap-1.5 rounded-lg bg-destructive-muted/60 px-3 py-2 text-xs text-destructive"
            >
              <TriangleAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
              <span>{error || cases?.error || needs?.error}</span>
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

export function ClassifyReportedWork({
  actor,
  onCreated,
  onDismissed,
  refreshKey,
  open,
  onOpenChange,
}: {
  actor: DevActorClaims
  onCreated: (ticketId: string) => void
  onDismissed: () => void
  refreshKey: string
  open?: boolean
  onOpenChange?: (next: boolean) => void
}) {
  const [internalOpen, setInternalOpen] = React.useState(false)
  const [selected, setSelected] = React.useState<PendingReport | null>(null)
  const isOpen = open ?? internalOpen
  const setOpen = onOpenChange ?? setInternalOpen

  const reports = useRecords<PendingReport>(
    actor,
    "/operations/unclassified-reports",
    "items",
    refreshKey
  )
  const pendingItems = reports?.items ?? []

  return (
    <>
      {reports?.error && (
        <p role="alert" className="text-xs text-destructive">
          {reports.error}
        </p>
      )}

      {/* Only show triage list when guest reports are actually waiting */}
      {pendingItems.length > 0 && (
        <section
          aria-label="Guest reports waiting for classification"
          className="overflow-hidden rounded-xl border border-border/70 bg-background"
        >
          <div className="flex items-center justify-between gap-2 border-b border-border/60 bg-panel/35 px-3.5 py-2">
            <div className="flex items-center gap-2 text-xs">
              <span className="size-2 rounded-full bg-warning" aria-hidden="true" />
              <span className="font-medium text-title">Triage</span>
              <span className="font-mono text-[11px] tabular-nums text-faint">
                {pendingItems.length}
              </span>
            </div>
            <button
              type="button"
              onClick={() => {
                setSelected(null)
                setOpen(true)
              }}
              className="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground"
            >
              <PenIcon className="size-3" aria-hidden="true" />
              <span>New issue</span>
            </button>
          </div>
          <ul className="divide-y divide-border/50">
            {pendingItems.map((report) => (
              <li key={report.need_id}>
                <button
                  type="button"
                  onClick={() => {
                    setSelected(report)
                    setOpen(true)
                  }}
                  className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-xs outline-none hover:bg-panel/50 focus-visible:ring-2 focus-visible:ring-ring/25"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                      #{report.case_id}
                    </span>
                    <span className="truncate font-medium text-title">{report.summary}</span>
                    {report.guest_name && (
                      <span className="hidden shrink-0 text-faint sm:inline">
                        {report.guest_name}
                      </span>
                    )}
                  </div>
                  <ArrowRightIcon
                    className="size-3.5 shrink-0 text-muted-foreground"
                    aria-hidden="true"
                  />
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {isOpen && (
        <IssueComposerModal
          key={selected?.need_id || "search"}
          actor={actor}
          selectedReport={selected}
          onClose={() => {
            setOpen(false)
            setSelected(null)
          }}
          onDismissed={() => {
            setOpen(false)
            setSelected(null)
            onDismissed()
          }}
          onCreated={(id) => {
            setOpen(false)
            setSelected(null)
            onCreated(id)
          }}
        />
      )}
    </>
  )
}
