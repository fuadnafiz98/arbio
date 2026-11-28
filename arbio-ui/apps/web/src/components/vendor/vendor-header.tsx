import * as React from "react"
import { BellIcon } from "@workspace/ui/components/icons"
import { ArbioWordmark } from "@workspace/ui/components/logo"
import { SidebarTrigger, useSidebar } from "@workspace/ui/components/sidebar"

import { ThemeToggle } from "@/components/theme-toggle"
import { Link } from "@/lib/router"

export type VendorRole = "technician" | "cleaner"

interface VendorHeaderProps {
  activeRole: VendorRole
  pageTitle?: string
  rightSlot?: React.ReactNode
}

export function VendorHeader({ activeRole, pageTitle, rightSlot }: VendorHeaderProps) {
  const { open: sidebarOpen, isMobile } = useSidebar()
  const showWordmark = !sidebarOpen || isMobile
  const roleLabel = pageTitle ?? (activeRole === "technician" ? "Technician" : "Cleaner")
  const roleHref = activeRole === "technician" ? "/vendor/technician" : "/vendor/cleaner"
  const pagerHref =
    activeRole === "technician" ? "/vendor/technician/pager" : "/vendor/cleaner/pager"
  const isPagerPage = Boolean(pageTitle?.toLowerCase().includes("pager"))

  return (
    <header className="relative z-10 shrink-0 border-b border-border/70 bg-background pt-[env(safe-area-inset-top,0px)]">
      <div className="flex h-13 items-center justify-between gap-2 px-4 sm:px-6">
        {/* Left: Sidebar trigger + standalone role branding (optical icon edge aligned to 16px/24px grid) */}
        <div className="flex min-w-0 items-center gap-2">
          <SidebarTrigger className="-ml-1.5 shrink-0" />
          {showWordmark && (
            <Link
              href={roleHref}
              aria-label={`Arbio ${roleLabel} Home`}
              className="inline-flex shrink-0 items-center rounded-lg py-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              <ArbioWordmark className="h-[16px] w-auto text-title" />
            </Link>
          )}
          {showWordmark && (
            <span className="text-border" aria-hidden="true">
              /
            </span>
          )}
          <span className="truncate text-sm font-semibold text-title">
            {roleLabel}
          </span>
        </div>

        {/* Right: Role Pager shortcut + Optional status + Theme toggle (optical icon edge aligned to 16px/24px grid) */}
        <div className="flex shrink-0 items-center gap-1.5">
          {!isPagerPage && (
            <Link
              href={pagerHref}
              aria-label={`Open ${activeRole} urgent pager`}
              className="relative inline-flex h-8 items-center gap-1.5 rounded-lg bg-panel px-2.5 text-xs font-medium text-title transition-transform duration-150 ease-out hover:bg-chip motion-safe:active:scale-[0.97]"
            >
              <span className="relative inline-flex items-center justify-center">
                <BellIcon className="size-3.5 shrink-0" />
                <span
                  aria-hidden="true"
                  className="absolute -top-0.5 -right-0.5 size-1.5 rounded-full bg-destructive ring-2 ring-panel"
                />
              </span>
              <span>Pager</span>
            </Link>
          )}
          {rightSlot}
          <ThemeToggle className="-mr-2" />
        </div>
      </div>
    </header>
  )
}
