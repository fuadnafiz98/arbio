import * as React from "react"
import { cn } from "@workspace/ui/lib/utils"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { ArrowLeftIcon, RefreshIcon, ShareIcon } from "@workspace/ui/components/icons"
import { Iphone } from "@workspace/ui/components/iphone"
import { Logo } from "@workspace/ui/components/logo"
import { Safari, type SafariTabItem } from "@workspace/ui/components/safari"

import { ThemeToggle } from "@/components/theme-toggle"
import { Link } from "@/lib/router"

const DEFAULT_SAFARI_TABS: SafariTabItem[] = [
  { id: "cases", label: "Case Board", url: "/cases" },
  { id: "owner", label: "Owner Portal", url: "/owner" },
  { id: "approvals", label: "Approvals", url: "/admin/approvals" },
  { id: "admin", label: "Admin", url: "/admin" },
  { id: "inbox", label: "Inbox", url: "/inbox" },
]

export interface DeviceViewOption {
  id: string
  label: string
  url: string
}

export type DemoStageMode = "repair" | "peak-season" | "six-milestones"

const DEMO_STAGE_MODES: readonly {
  id: DemoStageMode
  label: string
  href: string
}[] = [
  { id: "repair", label: "Repair", href: "/demo" },
  { id: "peak-season", label: "Peak-Season", href: "/demo?mode=peak-season" },
  { id: "six-milestones", label: "Six Milestones", href: "/demo?mode=six-milestones" },
]

const TECHNICIAN_VIEWS: readonly DeviceViewOption[] = [
  { id: "pager", label: "Pager", url: "/vendor/technician/pager" },
  { id: "queue", label: "Queue", url: "/vendor/technician" },
]

export interface DeviceStageProps {
  title?: string
  subtitle?: string
  leftLabel?: string
  leftSrc?: string
  leftViews?: readonly DeviceViewOption[]
  centerLabel?: string
  centerSrc?: string
  rightLabel?: string
  rightSrc?: string
  rightViews?: readonly DeviceViewOption[]
  safariTabs?: SafariTabItem[]
  activeMode?: DemoStageMode
  className?: string
}

interface ViewportFrameProps {
  src: string
  title: string
  logicalWidth: number
  iframeRef?: React.RefObject<HTMLIFrameElement | null>
  onNavigate?: (pathname: string) => void
}

/**
 * Renders a live same-origin iframe at a consistent logical viewport width
 * (390px for mobile iPhone, 1140px for desktop Safari) and smoothly scales it
 * down only when the host container is narrower than the target width.
 */
function ViewportFrame({
  src,
  title,
  logicalWidth,
  iframeRef,
  onNavigate,
}: ViewportFrameProps) {
  const containerRef = React.useRef<HTMLDivElement>(null)
  const [box, setBox] = React.useState<{ width: number; height: number }>({
    width: 0,
    height: 0,
  })

  React.useEffect(() => {
    const el = containerRef.current
    if (!el) return

    const update = () => {
      const rect = el.getBoundingClientRect()
      setBox((prev) =>
        Math.abs(prev.width - rect.width) < 0.5 && Math.abs(prev.height - rect.height) < 0.5
          ? prev
          : { width: rect.width, height: rect.height }
      )
    }

    update()
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const needsScale = box.width > 0 && box.width < logicalWidth
  const scale = needsScale ? box.width / logicalWidth : 1
  const scaledHeight = needsScale && box.height > 0 ? box.height / scale : undefined

  const handleLoad = (event: React.SyntheticEvent<HTMLIFrameElement>) => {
    if (!onNavigate) return
    try {
      const loc = event.currentTarget.contentWindow?.location
      if (loc) {
        onNavigate(`${loc.pathname}${loc.search}`)
      }
    } catch {
      // Cross-origin frame — keep controlled URL.
    }
  }

  return (
    <div ref={containerRef} className="relative size-full overflow-hidden bg-background">
      <iframe
        ref={iframeRef}
        src={src}
        title={title}
        onLoad={handleLoad}
        allow="microphone; camera; clipboard-write"
        className="block border-0 bg-background"
        style={
          needsScale
            ? {
                width: `${logicalWidth}px`,
                height: scaledHeight ? `${scaledHeight}px` : `${100 / scale}%`,
                transform: `scale(${scale})`,
                transformOrigin: "top left",
              }
            : {
                width: "100%",
                height: "100%",
              }
        }
      />
    </div>
  )
}

function formatDisplayUrl(path: string) {
  if (typeof window === "undefined") return `localhost:5173${path}`
  const host = window.location.host || "localhost:5173"
  return `${host}${path.startsWith("/") ? path : `/${path}`}`
}

function matchesViewUrl(currentSrc: string, viewUrl: string) {
  const clean = currentSrc.split("?")[0] ?? currentSrc
  return clean === viewUrl
}

export function DeviceStage({
  title = "Arbio repair",
  subtitle = "Local demo · Live Gemini · Three browser sessions",
  leftLabel = "Guest chat",
  leftSrc = "/guest/messages",
  leftViews,
  centerLabel = "Operations & owner dashboard",
  centerSrc = "/cases",
  rightLabel = "Technician dashboard",
  rightSrc = "/vendor/technician/pager",
  rightViews = TECHNICIAN_VIEWS,
  safariTabs = DEFAULT_SAFARI_TABS,
  activeMode = "repair",
  className,
}: DeviceStageProps) {
  const leftFrameRef = React.useRef<HTMLIFrameElement>(null)
  const centerFrameRef = React.useRef<HTMLIFrameElement>(null)
  const rightFrameRef = React.useRef<HTMLIFrameElement>(null)

  const [leftKey, setLeftKey] = React.useState(0)
  const [centerKey, setCenterKey] = React.useState(0)
  const [rightKey, setRightKey] = React.useState(0)

  const [leftSelection, setLeftSelection] = React.useState<{
    base: string
    src: string
  } | null>(null)
  const [centerSelection, setCenterSelection] = React.useState<{
    base: string
    src: string
  } | null>(null)
  const [navigatedCenter, setNavigatedCenter] = React.useState<{
    src: string
    path: string
  } | null>(null)
  const [rightSelection, setRightSelection] = React.useState<{
    base: string
    src: string
  } | null>(null)

  const leftBaseKey = `${activeMode}:${leftSrc}`
  const centerBaseKey = `${activeMode}:${centerSrc}`
  const rightBaseKey = `${activeMode}:${rightSrc}`

  const activeLeftSrc =
    leftSelection && leftSelection.base === leftBaseKey ? leftSelection.src : leftSrc
  const activeCenterSrc =
    centerSelection && centerSelection.base === centerBaseKey ? centerSelection.src : centerSrc
  const navigatedCenterKey = `${activeMode}:${activeCenterSrc}`
  const displayCenterPath =
    navigatedCenter && navigatedCenter.src === navigatedCenterKey
      ? navigatedCenter.path
      : activeCenterSrc
  const activeRightSrc =
    rightSelection && rightSelection.base === rightBaseKey ? rightSelection.src : rightSrc

  const activeTabId = React.useMemo(() => {
    const clean = displayCenterPath.split("?")[0] ?? displayCenterPath
    const exact = safariTabs.find((t) => clean === t.url)
    if (exact) return exact.id
    const prefixMatch = safariTabs
      .filter((t) => clean.startsWith(`${t.url}/`))
      .sort((a, b) => b.url.length - a.url.length)[0]
    return prefixMatch?.id ?? safariTabs[0]?.id
  }, [displayCenterPath, safariTabs])

  const handleSelectSafariTab = (tabId: string) => {
    const tab = safariTabs.find((item) => item.id === tabId)
    if (!tab) return
    setCenterSelection({ base: centerBaseKey, src: tab.url })
    setNavigatedCenter(null)
  }

  const handleReloadAll = () => {
    setLeftKey((k) => k + 1)
    setCenterKey((k) => k + 1)
    setRightKey((k) => k + 1)
  }

  const handleCenterBack = () => {
    try {
      centerFrameRef.current?.contentWindow?.history.back()
    } catch {
      // Ignore cross-origin restriction.
    }
  }

  const handleCenterForward = () => {
    try {
      centerFrameRef.current?.contentWindow?.history.forward()
    } catch {
      // Ignore cross-origin restriction.
    }
  }

  return (
    <div
      data-slot="device-stage"
      className={cn(
        "flex h-dvh w-full flex-col overflow-hidden bg-sidebar text-foreground",
        className
      )}
    >
      {/* Top studio bar */}
      <header className="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border/70 bg-sidebar px-4 py-2 lg:h-12 lg:flex-nowrap lg:px-5 lg:py-0">
        <div className="flex min-w-0 items-center gap-2.5">
          <Link
            href="/"
            aria-label="Back to Arbio workspace"
            className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-brand text-brand-foreground transition-opacity duration-150 ease-out hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
          >
            <Logo className="size-3.5" />
          </Link>
          <h1 className="truncate text-sm font-semibold text-title">{title}</h1>
          <span className="hidden shrink-0 text-faint xl:inline" aria-hidden="true">
            /
          </span>
          <p className="hidden truncate text-xs text-muted-foreground xl:block">{subtitle}</p>
        </div>

        <div className="flex max-w-full shrink-0 flex-wrap items-center gap-2 lg:flex-nowrap">
          <nav
            aria-label="Demo scenario"
            className="inline-flex max-w-full items-center overflow-x-auto rounded-md bg-panel p-0.5 ring-1 ring-border/70"
          >
            {DEMO_STAGE_MODES.map((mode) => {
              const active = activeMode === mode.id
              return (
                <Link
                  key={mode.id}
                  href={mode.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "rounded-[5px] px-2 py-0.5 text-[11px] font-medium whitespace-nowrap transition-colors duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
                    active
                      ? "bg-background text-title ring-1 ring-border/70"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {mode.label}
                </Link>
              )
            })}
          </nav>

          <Badge variant="success" className="hidden gap-1.5 2xl:inline-flex">
            <span className="size-1.5 rounded-full bg-success" aria-hidden="true" />
            <span>3 live sessions</span>
          </Badge>

          <Button type="button" variant="ghost" size="sm" onClick={handleReloadAll}>
            <RefreshIcon data-icon="inline-start" />
            <span className="sr-only md:not-sr-only">Reload all</span>
          </Button>

          <ThemeToggle />

          <Button
            variant="secondary"
            size="sm"
            nativeButton={false}
            render={<Link href="/" />}
          >
            <ArrowLeftIcon data-icon="inline-start" />
            <span className="sr-only md:not-sr-only">Workspace</span>
          </Button>
        </div>
      </header>

      {/* Main three-device canvas: iPhone 18 Pro Max | Safari | iPhone 18 Pro Max */}
      <main className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-3.5 lg:flex-row lg:items-stretch lg:gap-5 lg:overflow-hidden lg:p-5">
        {/* Left: iPhone 18 Pro Max — Guest chat */}
        <section
          aria-label={leftLabel}
          className="flex shrink-0 flex-col items-center gap-2.5 lg:w-[clamp(256px,22vw,372px)]"
        >
          <div className="flex w-full max-w-[372px] items-center justify-between gap-2 px-1">
            <div className="flex min-w-0 items-center gap-2">
              <span className="size-2 shrink-0 rounded-full bg-brand ring-1 ring-border/70" />
              <span className="truncate text-xs font-semibold text-title">{leftLabel}</span>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {leftViews && leftViews.length > 0 ? (
                <div
                  role="tablist"
                  aria-label={`${leftLabel} view`}
                  className="inline-flex items-center rounded-md bg-panel p-0.5 ring-1 ring-border/70"
                >
                  {leftViews.map((view) => {
                    const active = matchesViewUrl(activeLeftSrc, view.url)
                    return (
                      <button
                        key={view.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        onClick={() => setLeftSelection({ base: leftBaseKey, src: view.url })}
                        className={cn(
                          "rounded-[5px] px-1.5 py-0.5 text-[10px] font-medium whitespace-nowrap transition-colors duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
                          active
                            ? "bg-background text-title ring-1 ring-border/70"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        {view.label}
                      </button>
                    )
                  })}
                </div>
              ) : (
                <span className="font-mono text-[11px] text-faint">iPhone 18 Pro Max</span>
              )}
              <button
                type="button"
                onClick={() => setLeftKey((k) => k + 1)}
                aria-label={`Reload ${leftLabel}`}
                className="inline-flex size-5 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                <RefreshIcon className="size-3" />
              </button>
              <a
                href={activeLeftSrc}
                target="_blank"
                rel="noreferrer"
                aria-label={`Open ${leftLabel} in new tab`}
                className="inline-flex size-5 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                <ShareIcon className="size-3" />
              </a>
            </div>
          </div>

          <div className="flex h-[620px] w-full items-center justify-center [container-type:size] lg:h-auto lg:min-h-0 lg:flex-1">
            <div
              className="relative"
              style={{
                width: "min(100cqw, calc(100cqh * 433 / 882))",
                height: "min(100cqh, calc(100cqw * 882 / 433))",
              }}
            >
              <Iphone className="size-full" statusTime="10:00">
                <ViewportFrame
                  key={`left-${activeLeftSrc}-${leftKey}`}
                  iframeRef={leftFrameRef}
                  src={activeLeftSrc}
                  title={leftLabel}
                  logicalWidth={390}
                />
              </Iphone>
            </div>
          </div>
        </section>

        {/* Center: Safari tab — Operations & owner dashboard */}
        <section
          aria-label={centerLabel}
          className="flex min-h-[600px] min-w-0 flex-1 flex-col gap-2.5 lg:min-h-0"
        >
          <div className="flex items-center justify-between gap-2 px-1">
            <div className="flex min-w-0 items-center gap-2">
              <span className="size-2 shrink-0 rounded-full bg-brand ring-1 ring-border/70" />
              <span className="truncate text-xs font-semibold text-title">{centerLabel}</span>
            </div>
            <span className="shrink-0 font-mono text-[11px] text-faint">Safari · Desktop</span>
          </div>

          <div className="min-h-0 flex-1">
            <Safari
              url={formatDisplayUrl(displayCenterPath)}
              tabs={safariTabs}
              activeTabId={activeTabId}
              onTabChange={handleSelectSafariTab}
              onReload={() => setCenterKey((k) => k + 1)}
              onBack={handleCenterBack}
              onForward={handleCenterForward}
              openHref={displayCenterPath}
            >
              <ViewportFrame
                key={`center-${activeCenterSrc}-${centerKey}`}
                iframeRef={centerFrameRef}
                src={activeCenterSrc}
                title={centerLabel}
                logicalWidth={1140}
                onNavigate={(path) => setNavigatedCenter({ src: navigatedCenterKey, path })}
              />
            </Safari>
          </div>
        </section>

        {/* Right: iPhone 18 Pro Max — Technician dashboard */}
        <section
          aria-label={rightLabel}
          className="flex shrink-0 flex-col items-center gap-2.5 lg:w-[clamp(256px,22vw,372px)]"
        >
          <div className="flex w-full max-w-[372px] items-center justify-between gap-2 px-1">
            <div className="flex min-w-0 items-center gap-2">
              <span className="size-2 shrink-0 rounded-full bg-brand ring-1 ring-border/70" />
              <span className="truncate text-xs font-semibold text-title">{rightLabel}</span>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {rightViews && rightViews.length > 0 ? (
                <div
                  role="tablist"
                  aria-label={`${rightLabel} view`}
                  className="inline-flex items-center rounded-md bg-panel p-0.5 ring-1 ring-border/70"
                >
                  {rightViews.map((view) => {
                    const active = matchesViewUrl(activeRightSrc, view.url)
                    return (
                      <button
                        key={view.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        onClick={() => setRightSelection({ base: rightBaseKey, src: view.url })}
                        className={cn(
                          "rounded-[5px] px-1.5 py-0.5 text-[10px] font-medium whitespace-nowrap transition-colors duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
                          active
                            ? "bg-background text-title ring-1 ring-border/70"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        {view.label}
                      </button>
                    )
                  })}
                </div>
              ) : (
                <span className="font-mono text-[11px] text-faint">iPhone 18 Pro Max</span>
              )}
              <button
                type="button"
                onClick={() => setRightKey((k) => k + 1)}
                aria-label={`Reload ${rightLabel}`}
                className="inline-flex size-5 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                <RefreshIcon className="size-3" />
              </button>
              <a
                href={activeRightSrc}
                target="_blank"
                rel="noreferrer"
                aria-label={`Open ${rightLabel} in new tab`}
                className="inline-flex size-5 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                <ShareIcon className="size-3" />
              </a>
            </div>
          </div>

          <div className="flex h-[620px] w-full items-center justify-center [container-type:size] lg:h-auto lg:min-h-0 lg:flex-1">
            <div
              className="relative"
              style={{
                width: "min(100cqw, calc(100cqh * 433 / 882))",
                height: "min(100cqh, calc(100cqw * 882 / 433))",
              }}
            >
              <Iphone className="size-full" statusTime="10:00">
                <ViewportFrame
                  key={`right-${activeRightSrc}-${rightKey}`}
                  iframeRef={rightFrameRef}
                  src={activeRightSrc}
                  title={rightLabel}
                  logicalWidth={390}
                />
              </Iphone>
            </div>
          </div>
        </section>
      </main>
    </div>
  )
}
