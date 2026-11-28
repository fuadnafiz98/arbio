import * as React from "react"
import { ClipboardIcon, Settings2Icon } from "@workspace/ui/components/icons"
import { ArbioWordmark } from "@workspace/ui/components/logo"
import { SidebarTrigger, useSidebar } from "@workspace/ui/components/sidebar"
import { cn } from "@workspace/ui/lib/utils"

import { ThemeToggle } from "@/components/theme-toggle"
import { useArbioStore } from "@/data/store"
import { Link } from "@/lib/router"

export type VendorRole = "technician" | "cleaner"

interface VendorHeaderProps {
  activeRole: VendorRole
  rightSlot?: React.ReactNode
}

export function VendorHeader({ activeRole, rightSlot }: VendorHeaderProps) {
  const { open: sidebarOpen, isMobile } = useSidebar()
  const showWordmark = !sidebarOpen || isMobile
  const { jobs, smartLocks, cases } = useArbioStore()

  const techUrgentCount = React.useMemo(() => {
    const critLocks = smartLocks.filter((l) => l.batteryLevel !== null && l.batteryLevel <= 15).length
    const urgentTechCases = cases.filter(
      (c) =>
        c.status !== "resolved" &&
        c.priority === "urgent" &&
        (c.ownerTeam === "Maintenance" || c.title.toLowerCase().includes("heating") || c.title.toLowerCase().includes("boiler") || c.title.toLowerCase().includes("lock"))
    ).length
    return Math.max(critLocks, urgentTechCases)
  }, [smartLocks, cases])

  const cleanerTodayCount = React.useMemo(
    () =>
      jobs.filter(
        (j) =>
          j.department === "housekeeping" &&
          j.status !== "finished" &&
          j.scheduledDate === "2026-11-28"
      ).length,
    [jobs]
  )

  return (
    <header className="relative z-10 shrink-0 border-b border-border/70 bg-background pt-[env(safe-area-inset-top,0px)]">
      <div className="flex h-13 items-center justify-between gap-2 px-3.5 sm:px-6">
        {/* Left: Sidebar trigger + wordmark */}
        <div className="flex min-w-0 items-center gap-2">
          <SidebarTrigger className="-ml-1 shrink-0" />
          {showWordmark && (
            <Link
              href={activeRole === "technician" ? "/vendor/technician" : "/vendor/cleaner"}
              aria-label="Arbio Vendor Home"
              className="inline-flex shrink-0 items-center rounded-lg py-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              <ArbioWordmark className="h-[16px] w-auto text-title" />
            </Link>
          )}
          <span className="hidden text-border md:inline" aria-hidden="true">
            /
          </span>
          <span className="hidden truncate text-sm font-semibold text-title md:inline">
            {activeRole === "technician" ? "Technician" : "Cleaner"}
          </span>
        </div>

        {/* Center: 1-tap Demo Switcher between Technician & Cleaner */}
        <nav
          aria-label="Switch vendor role"
          className="inline-flex shrink-0 items-center gap-0.5 rounded-lg bg-panel p-1 text-xs sm:text-sm"
        >
          <Link
            href="/vendor/technician"
            aria-current={activeRole === "technician" ? "page" : undefined}
            className={cn(
              "inline-flex min-h-8 items-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1 font-medium whitespace-nowrap transition-transform duration-150 ease-out motion-safe:active:scale-[0.97] sm:px-3",
              activeRole === "technician"
                ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                : "text-muted-foreground hover:text-title"
            )}
          >
            <Settings2Icon className="hidden size-3.5 shrink-0 sm:block" />
            <span>Technician</span>
            {techUrgentCount > 0 && (
              <span className="inline-flex min-w-4.5 items-center justify-center rounded-md bg-destructive-muted px-1 font-mono text-[10px] font-semibold text-destructive tabular-nums">
                {techUrgentCount}
              </span>
            )}
          </Link>

          <Link
            href="/vendor/cleaner"
            aria-current={activeRole === "cleaner" ? "page" : undefined}
            className={cn(
              "inline-flex min-h-8 items-center gap-1.5 rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1 font-medium whitespace-nowrap transition-transform duration-150 ease-out motion-safe:active:scale-[0.97] sm:px-3",
              activeRole === "cleaner"
                ? "bg-background text-title ring-1 ring-border/70 dark:bg-chip"
                : "text-muted-foreground hover:text-title"
            )}
          >
            <ClipboardIcon className="hidden size-3.5 shrink-0 sm:block" />
            <span>Cleaner</span>
            {cleanerTodayCount > 0 && (
              <span className="inline-flex min-w-4.5 items-center justify-center rounded-md bg-brand px-1 font-mono text-[10px] font-semibold text-brand-foreground tabular-nums">
                {cleanerTodayCount}
              </span>
            )}
          </Link>
        </nav>

        {/* Right: Optional status + Theme toggle */}
        <div className="flex shrink-0 items-center gap-1.5">
          {rightSlot}
          <ThemeToggle />
        </div>
      </div>
    </header>
  )
}
