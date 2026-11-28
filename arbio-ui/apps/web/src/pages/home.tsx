import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  ArrowRightIcon,
  BoltIcon,
  BotIcon,
  ClipboardIcon,
  HouseIcon,
  LayersIcon,
  MailIcon,
  TriangleAlertIcon,
  UserIcon,
} from "@workspace/ui/components/icons"

import { SiteHeader } from "@/components/site-header"
import { useArbioStore } from "@/data/store"
import { Link } from "@/lib/router"

export function HomePage() {
  const { cases, conversations, jobs, ownerApprovals, smartLocks, units } = useArbioStore()

  const urgentCases = cases.filter((c) => c.priority === "urgent" && c.status !== "resolved")
  const unreadConvs = conversations.filter((c) => c.hasUnreadMessages)
  const openJobs = jobs.filter((j) => j.status !== "finished")
  const pendingApprovals = ownerApprovals.filter((a) => a.status === "pending")
  const lowBatteryLocks = smartLocks.filter((l) => l.batteryLevel !== null && l.batteryLevel <= 15)
  const contradictions = cases.filter((c) => Boolean(c.contradiction))

  const kpis = [
    {
      label: "Urgent open cases",
      value: urgentCases.length,
      sub: `of ${cases.length} active cases`,
      tone: "text-destructive",
    },
    {
      label: "Contradictions caught",
      value: contradictions.length,
      sub: "cross-system flags",
      tone: "text-title",
    },
    {
      label: "Open field jobs",
      value: openJobs.length,
      sub: "CleanCrew & Sauber & Co",
      tone: "text-title",
    },
    {
      label: "Owner quotes pending",
      value: pendingApprovals.length,
      sub: "above spend threshold",
      tone: "text-title",
    },
  ]

  const portals = [
    {
      layer: "Layer 1",
      title: "Guest Concierge",
      href: "/guest",
      icon: BotIcon,
      stat: `${units.length} apartments live`,
      description:
        "Self-service guest stay card with smart lock codes, remote unlock, calm live status, and AI chat that resolves requests end-to-end.",
    },
    {
      layer: "Layer 2",
      title: "Support Inbox & Copilot",
      href: "/inbox",
      icon: MailIcon,
      stat: `${unreadConvs.length} unread threads`,
      description:
        "Three-pane Guest Communication desk with live system facts, contradiction flags, pre-send safety checks, and one-click AI drafts.",
    },
    {
      layer: "Layer 3",
      title: "Case Control Board",
      href: "/cases",
      icon: LayersIcon,
      stat: `${urgentCases.length} urgent · ${cases.length} active`,
      description:
        "Multi-scope ticketing (Reservation, Unit, Building) with clear team ownership and live event replay that adapts tasks automatically.",
    },
    {
      layer: "On the ground",
      title: "Field & Cleaning Partner",
      href: "/field",
      icon: ClipboardIcon,
      stat: `${openJobs.length} open jobs`,
      description:
        "Compact job cards for CleanCrew, Sauber & Co, and technicians showing what was already checked so nobody repeats work.",
    },
    {
      layer: "Owners",
      title: "Property Owner Portal",
      href: "/owner",
      icon: UserIcon,
      stat: `${pendingApprovals.length} pending quotes`,
      description:
        "Transparent owner dashboard with one-tap budget approvals, unit health, and direct Property Manager messaging.",
    },
    {
      layer: "Inventory",
      title: "Units, Locks & Playbooks",
      href: "/portfolio",
      icon: HouseIcon,
      stat: `${lowBatteryLocks.length} battery alert`,
      description:
        "Live telemetry across Berlin and Vienna apartments, smart lock batteries, amenity status, ops mailbox, and knowledge entries.",
    },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page="Shift Overview" />
      <div className="flex-1 overflow-y-auto px-5 py-6 md:px-8">
        <div className="mx-auto max-w-6xl space-y-8">
          {/* Editorial Arbio Hero — single primary CTA + calm secondary */}
          <section
            id="shift-hero"
            className="flex flex-wrap items-end justify-between gap-6 rounded-2xl bg-panel p-6 md:p-8 dark:ring-1 dark:ring-white/5"
          >
            <div className="max-w-2xl space-y-3">
              <Badge
                variant="brand"
                className="rounded-md px-2.5 py-1 font-mono text-[11px] uppercase tracking-wide"
              >
                Operations · Berlin &amp; Vienna
              </Badge>
              <h1 className="text-2xl font-semibold tracking-tight text-balance text-title sm:text-3xl">
                From guest problem to fixed — without losing ownership.
              </h1>
              <p className="max-w-[65ch] text-base leading-relaxed text-pretty text-muted-foreground sm:text-sm">
                Saturday 28 November 2026 at 10:00 CET. Every interface shares one live operational
                state: send a guest message, replay an incoming event, finish a cleaning job, or
                approve an owner quote and watch every team view update immediately.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="brand" nativeButton={false} render={<Link href="/inbox" />}>
                Open Support Inbox
                <ArrowRightIcon className="size-4 shrink-0" />
              </Button>
              <Button variant="tactile-soft" nativeButton={false} render={<Link href="/guest" />}>
                Guest Concierge
              </Button>
            </div>
          </section>

          {/* KPI Strip — uniform divider-separated metrics (ui-design/surfaces.md) */}
          <section
            id="shift-metrics"
            className="grid grid-cols-1 rounded-2xl bg-panel sm:grid-cols-2 lg:grid-cols-4 dark:ring-1 dark:ring-white/5"
          >
            {kpis.map((kpi, idx) => (
              <div
                key={kpi.label}
                className={[
                  "p-5",
                  idx > 0 ? "border-t border-border/70 sm:border-t-0" : "",
                  idx === 2 || idx === 3 ? "sm:border-t sm:border-border/70 lg:border-t-0" : "",
                  idx % 2 === 1 ? "sm:border-l sm:border-border/70" : "",
                  idx > 0 ? "lg:border-l lg:border-border/70" : "",
                ].join(" ")}
              >
                <div className="text-xs font-medium text-muted-foreground">{kpi.label}</div>
                <div className="mt-2 flex items-baseline gap-2">
                  <span
                    className={`font-mono text-2xl font-semibold tabular-nums ${kpi.tone}`}
                  >
                    {kpi.value}
                  </span>
                  <span className="text-xs text-faint">{kpi.sub}</span>
                </div>
              </div>
            ))}
          </section>

          {/* Proactive Alerts & Contradictions */}
          <section id="immediate-attention" className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <BoltIcon className="size-4 shrink-0 text-title" />
                <h2 className="text-lg font-semibold text-title">
                  Shift 10:00 Sweep — Immediate Attention
                </h2>
              </div>
              <Link
                href="/cases"
                className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-muted-foreground hover:text-title"
              >
                View all cases
                <ArrowRightIcon className="size-3.5 shrink-0" />
              </Link>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              {contradictions.slice(0, 4).map((cs) => (
                <Link
                  key={cs.id}
                  href={`/cases#${cs.id}`}
                  className="group flex flex-col justify-between gap-3 rounded-xl bg-panel p-5 transition-transform duration-150 ease-out hover:bg-chip/60 active:scale-[0.99] dark:ring-1 dark:ring-white/5"
                >
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-faint">{cs.id}</span>
                      <Badge
                        variant={cs.priority === "urgent" ? "destructive" : "warning"}
                        className="rounded-md uppercase"
                      >
                        {cs.priority}
                      </Badge>
                      <Badge
                        variant={cs.scope === "building" ? "brand" : "secondary"}
                        className="rounded-md capitalize"
                      >
                        {cs.scope}
                      </Badge>
                      <span className="ml-auto text-xs text-faint">{cs.city}</span>
                    </div>
                    <h3 className="text-sm font-semibold text-title">{cs.title}</h3>
                    <p className="flex items-start gap-2 text-sm leading-relaxed text-pretty text-muted-foreground sm:text-xs">
                      <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" />
                      <span>{cs.contradiction}</span>
                    </p>
                  </div>
                  <div className="flex items-center justify-between border-t border-border/60 pt-3 text-xs">
                    <span className="text-faint">Owner: {cs.ownerTeam}</span>
                    <span className="inline-flex items-center gap-1 font-medium text-title">
                      Open case
                      <ArrowRightIcon className="size-3.5 shrink-0 transition-transform duration-150 ease-out group-hover:translate-x-0.5" />
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          </section>

          {/* All User Interfaces */}
          <section id="user-interfaces" className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-lg font-semibold text-title">User Interfaces</h2>
              <Link
                href="/docs"
                className="text-xs font-medium text-muted-foreground hover:text-title"
              >
                Inspect Arbio × Mono Design System →
              </Link>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {portals.map((portal) => {
                const Icon = portal.icon
                return (
                  <Link
                    key={portal.href}
                    href={portal.href}
                    className="group flex flex-col justify-between gap-4 rounded-xl bg-panel p-5 transition-transform duration-150 ease-out hover:bg-chip/60 active:scale-[0.99] dark:ring-1 dark:ring-white/5"
                  >
                    <div className="space-y-3">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 text-title">
                          <Icon className="size-4 shrink-0" />
                          <h3 className="text-base font-semibold text-title">{portal.title}</h3>
                        </div>
                        <Badge
                          variant="brand"
                          className="rounded-md font-mono text-[10px] uppercase tracking-wide"
                        >
                          {portal.layer}
                        </Badge>
                      </div>
                      <p className="text-sm leading-relaxed text-pretty text-muted-foreground sm:text-xs">
                        {portal.description}
                      </p>
                    </div>
                    <div className="flex items-center justify-between border-t border-border/60 pt-3 text-xs">
                      <span className="font-mono text-faint">{portal.stat}</span>
                      <span className="inline-flex items-center gap-1 font-medium text-title">
                        Launch
                        <ArrowRightIcon className="size-3.5 shrink-0 transition-transform duration-150 ease-out group-hover:translate-x-0.5" />
                      </span>
                    </div>
                  </Link>
                )
              })}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
