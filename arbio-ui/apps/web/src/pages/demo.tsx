import type { SafariTabItem } from "@workspace/ui/components/safari"

import {
  DeviceStage,
  type DemoStageMode,
  type DeviceViewOption,
} from "@/components/device-stage"
import { useSearchParams } from "@/lib/router"

const PEAK_SEASON_SAFARI_TABS: SafariTabItem[] = [
  { id: "planner", label: "Day Planner", url: "/admin/planner" },
  { id: "cases", label: "Case Board", url: "/admin/tasks" },
  { id: "approvals", label: "Approvals", url: "/admin/approvals" },
  { id: "operations", label: "Operations", url: "/admin/operations" },
  { id: "inbox", label: "Inbox", url: "/inbox" },
]

const PEAK_SEASON_CLEANER_VIEWS: readonly DeviceViewOption[] = [
  { id: "queue", label: "Queue", url: "/vendor/cleaner" },
  { id: "pager", label: "Pager", url: "/vendor/cleaner/pager" },
]

const PEAK_SEASON_TECHNICIAN_VIEWS: readonly DeviceViewOption[] = [
  { id: "queue", label: "Queue", url: "/vendor/technician" },
  { id: "pager", label: "Pager", url: "/vendor/technician/pager" },
]

function safeInternalPath(raw: string | null, fallback: string) {
  if (!raw) return fallback
  const trimmed = raw.trim()
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) return trimmed
  return fallback
}

function safeText(raw: string | null, fallback: string) {
  if (!raw) return fallback
  const trimmed = raw.trim()
  return trimmed.length > 0 ? trimmed : fallback
}

function resolveMode(searchParams: URLSearchParams): DemoStageMode {
  const raw = (
    searchParams.get("mode") ??
    searchParams.get("variant") ??
    searchParams.get("scenario") ??
    ""
  )
    .trim()
    .toLowerCase()

  return raw === "peak-season" ? "peak-season" : "repair"
}

export function DemoStagePage() {
  const [searchParams] = useSearchParams()
  const mode = resolveMode(searchParams)
  const isPeakSeason = mode === "peak-season"

  const title = safeText(
    searchParams.get("title"),
    isPeakSeason ? "Arbio peak-season operations" : "Arbio repair"
  )
  const subtitle = safeText(
    searchParams.get("subtitle"),
    isPeakSeason
      ? "Live day planner · Cleaner, planner & technician sessions"
      : "Local demo · Live Gemini · Three browser sessions"
  )

  const leftLabel = safeText(
    searchParams.get("leftLabel"),
    isPeakSeason ? "Cleaner" : "Guest chat"
  )
  const leftSrc = safeInternalPath(
    searchParams.get("left"),
    isPeakSeason ? "/vendor/cleaner" : "/guest/messages"
  )

  const centerLabel = safeText(
    searchParams.get("centerLabel"),
    isPeakSeason ? "Day Planner" : "Operations & owner dashboard"
  )
  const centerSrc = safeInternalPath(
    searchParams.get("center"),
    isPeakSeason ? "/admin/planner" : "/cases"
  )

  const rightLabel = safeText(
    searchParams.get("rightLabel"),
    isPeakSeason ? "Technician" : "Technician dashboard"
  )
  const rightSrc = safeInternalPath(
    searchParams.get("right"),
    isPeakSeason ? "/vendor/technician" : "/vendor/technician/pager"
  )

  return (
    <DeviceStage
      activeMode={mode}
      title={title}
      subtitle={subtitle}
      leftLabel={leftLabel}
      leftSrc={leftSrc}
      leftViews={isPeakSeason ? PEAK_SEASON_CLEANER_VIEWS : undefined}
      centerLabel={centerLabel}
      centerSrc={centerSrc}
      safariTabs={isPeakSeason ? PEAK_SEASON_SAFARI_TABS : undefined}
      rightLabel={rightLabel}
      rightSrc={rightSrc}
      rightViews={isPeakSeason ? PEAK_SEASON_TECHNICIAN_VIEWS : undefined}
    />
  )
}
