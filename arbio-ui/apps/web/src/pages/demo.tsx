import type { SafariTabItem } from "@workspace/ui/components/safari"

import {
  DeviceStage,
  type DemoStageMode,
  type DeviceViewOption,
} from "@/components/device-stage"
import { PRIMARY_GUEST_RESERVATION_ID } from "@/components/guest/guest-helpers"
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

const SIX_MILESTONES_SAFARI_TABS: SafariTabItem[] = [
  { id: "inbox", label: "Inbox", url: "/inbox" },
  { id: "planner", label: "Day Planner", url: "/admin/planner" },
  { id: "cases", label: "Case Board", url: "/admin/tasks" },
  { id: "approvals", label: "Approvals", url: "/admin/approvals" },
  { id: "owner", label: "Owner Portal", url: "/owner" },
]

const SIX_MILESTONES_FIELD_VIEWS: readonly DeviceViewOption[] = [
  { id: "technician", label: "Technician", url: "/vendor/technician" },
  { id: "cleaner", label: "Cleaner", url: "/vendor/cleaner" },
]

interface DemoModeConfig {
  title: string
  subtitle: string
  leftLabel: string
  leftSrc: string
  leftViews?: readonly DeviceViewOption[]
  centerLabel: string
  centerSrc: string
  safariTabs?: SafariTabItem[]
  rightLabel: string
  rightSrc: string
  rightViews?: readonly DeviceViewOption[]
}

const DEMO_MODE_CONFIG: Record<DemoStageMode, DemoModeConfig> = {
  repair: {
    title: "Arbio repair",
    subtitle: "Local demo · Live Gemini · Three browser sessions",
    leftLabel: "Guest chat",
    leftSrc: "/guest/messages",
    centerLabel: "Operations & owner dashboard",
    centerSrc: "/cases",
    rightLabel: "Technician dashboard",
    rightSrc: "/vendor/technician/pager",
  },
  "peak-season": {
    title: "Arbio peak-season operations",
    subtitle: "Live day planner · Cleaner, planner & technician sessions",
    leftLabel: "Cleaner",
    leftSrc: "/vendor/cleaner",
    leftViews: PEAK_SEASON_CLEANER_VIEWS,
    centerLabel: "Day Planner",
    centerSrc: "/admin/planner",
    safariTabs: PEAK_SEASON_SAFARI_TABS,
    rightLabel: "Technician",
    rightSrc: "/vendor/technician",
    rightViews: PEAK_SEASON_TECHNICIAN_VIEWS,
  },
  "six-milestones": {
    title: "Arbio six-milestone operations",
    subtitle: "Guest report · Private copilot, calendar & operating lessons · Field worker",
    leftLabel: "Guest",
    leftSrc: `/guest/messages?rsv=${PRIMARY_GUEST_RESERVATION_ID}`,
    centerLabel: "Operations",
    centerSrc: "/inbox",
    safariTabs: SIX_MILESTONES_SAFARI_TABS,
    rightLabel: "Field worker",
    rightSrc: "/vendor/technician",
    rightViews: SIX_MILESTONES_FIELD_VIEWS,
  },
}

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

  if (raw === "peak-season") return "peak-season"
  if (raw === "six-milestones" || raw === "six_milestones") return "six-milestones"
  return "repair"
}

export function DemoStagePage() {
  const [searchParams] = useSearchParams()
  const mode = resolveMode(searchParams)
  const config = DEMO_MODE_CONFIG[mode]

  const title = safeText(searchParams.get("title"), config.title)
  const subtitle = safeText(searchParams.get("subtitle"), config.subtitle)

  const leftLabel = safeText(searchParams.get("leftLabel"), config.leftLabel)
  const leftSrc = safeInternalPath(searchParams.get("left"), config.leftSrc)

  const centerLabel = safeText(searchParams.get("centerLabel"), config.centerLabel)
  const demoGuest = new URL(leftSrc, "https://demo.invalid")
  const stayId = mode === "six-milestones" && /^\/guest(?:\/|$)/.test(demoGuest.pathname)
    ? demoGuest.searchParams.get("rsv") || PRIMARY_GUEST_RESERVATION_ID
    : null
  const inboxSrc = stayId ? `/inbox?rsv=${encodeURIComponent(stayId)}` : "/inbox"
  const centerSrc = safeInternalPath(searchParams.get("center"), stayId ? inboxSrc : config.centerSrc)
  const safariTabs = stayId
    ? config.safariTabs?.map((tab) => tab.id === "inbox" ? { ...tab, url: inboxSrc } : tab)
    : config.safariTabs

  const rightLabel = safeText(searchParams.get("rightLabel"), config.rightLabel)
  const rightSrc = safeInternalPath(searchParams.get("right"), config.rightSrc)

  return (
    <DeviceStage
      activeMode={mode}
      title={title}
      subtitle={subtitle}
      leftLabel={leftLabel}
      leftSrc={leftSrc}
      leftViews={config.leftViews}
      centerLabel={centerLabel}
      centerSrc={centerSrc}
      safariTabs={safariTabs}
      rightLabel={rightLabel}
      rightSrc={rightSrc}
      rightViews={config.rightViews}
    />
  )
}
