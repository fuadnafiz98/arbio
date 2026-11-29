import * as React from "react"
import { Avatar, AvatarFallback, AvatarImage } from "@workspace/ui/components/avatar"
import { Button } from "@workspace/ui/components/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import { CheckIcon, Settings2Icon } from "@workspace/ui/components/icons"
import { ArbioWordmark } from "@workspace/ui/components/logo"
import { SidebarTrigger, useSidebar } from "@workspace/ui/components/sidebar"

import { ThemeToggle } from "@/components/theme-toggle"
import { Link } from "@/lib/router"
import type { CuratedWorker, VendorRole } from "./vendor-workers"

export type { VendorRole }

interface VendorHeaderProps {
  activeRole: VendorRole
  pageTitle?: string
  worker?: CuratedWorker
  workerOptions?: readonly CuratedWorker[]
  onOpenTimeOff?: () => void
  rightSlot?: React.ReactNode
}

export function VendorHeader({
  activeRole,
  pageTitle,
  worker,
  workerOptions,
  onOpenTimeOff,
  rightSlot,
}: VendorHeaderProps) {
  const { open: sidebarOpen, isMobile } = useSidebar()
  const showWordmark = !sidebarOpen || isMobile
  const roleLabel = pageTitle ?? (activeRole === "technician" ? "Technician" : "Cleaner")
  const roleHref = worker?.href ?? (activeRole === "technician" ? "/technician" : "/cleaner")

  return (
    <header className="relative z-10 shrink-0 border-b border-border/70 bg-background pt-[env(safe-area-inset-top,0px)]">
      <div className="flex h-13 items-center justify-between gap-2 px-4 sm:px-6">
        {/* Left: Sidebar trigger + Arbio wordmark + role */}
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
          <span className="truncate text-sm font-medium text-title">{roleLabel}</span>
        </div>

        {/* Right: Optional desktop view switcher + Worker avatar menu + Theme toggle */}
        <div className="flex shrink-0 items-center gap-1.5">
          {rightSlot}

          {worker && (
            <DropdownMenu>
              <DropdownMenuTrigger
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Profile menu for ${worker.name}`}
                    className="relative rounded-full p-0 transition-transform duration-100 ease-out active:scale-95"
                  />
                }
              >
                <span
                  className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                  aria-hidden="true"
                />
                <Avatar className="size-7 shrink-0 rounded-full outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
                  {worker.avatarUrl ? <AvatarImage src={worker.avatarUrl} alt="" /> : null}
                  <AvatarFallback className="bg-panel text-[0.6875rem] font-semibold text-title">
                    {worker.initials}
                  </AvatarFallback>
                </Avatar>
              </DropdownMenuTrigger>

              <DropdownMenuContent
                align="end"
                sideOffset={8}
                className="w-64 max-w-[calc(100vw-2rem)]"
              >
                <DropdownMenuGroup>
                  <DropdownMenuLabel className="flex items-center gap-2.5 py-2">
                    <Avatar className="size-8 shrink-0 rounded-full outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
                      {worker.avatarUrl ? <AvatarImage src={worker.avatarUrl} alt="" /> : null}
                      <AvatarFallback className="bg-panel text-xs font-semibold text-title">
                        {worker.initials}
                      </AvatarFallback>
                    </Avatar>
                    <div className="min-w-0 flex-1">
                      <p title={worker.name} className="truncate text-sm font-medium text-title">
                        {worker.name}
                      </p>
                      <p
                        title={worker.subtitle}
                        className="truncate text-xs font-normal text-muted-foreground"
                      >
                        {worker.subtitle}
                      </p>
                    </div>
                  </DropdownMenuLabel>
                </DropdownMenuGroup>

                {onOpenTimeOff && (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem
                      onClick={onOpenTimeOff}
                      className="flex items-center gap-2 text-xs font-medium text-title"
                    >
                      <Settings2Icon className="size-3.5 shrink-0 text-muted-foreground" />
                      <span>Profile &amp; availability</span>
                    </DropdownMenuItem>
                  </>
                )}

                {workerOptions && workerOptions.length > 1 && (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuGroup>
                      <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">
                        Switch {activeRole}
                      </DropdownMenuLabel>
                      {workerOptions.map((option) => {
                        const isCurrent = option.id === worker.id
                        return (
                          <DropdownMenuItem
                            key={option.id}
                            render={<Link href={option.href} />}
                            className="flex items-center justify-between gap-2"
                          >
                            <span className="flex min-w-0 flex-1 items-center gap-2">
                              <Avatar className="size-5 shrink-0 rounded-full outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
                                {option.avatarUrl ? (
                                  <AvatarImage src={option.avatarUrl} alt="" />
                                ) : null}
                                <AvatarFallback className="bg-panel text-[9px] font-semibold text-title">
                                  {option.initials}
                                </AvatarFallback>
                              </Avatar>
                              <span className="min-w-0 flex-1">
                                <span className="block truncate text-xs font-medium text-title">
                                  {option.name}
                                </span>
                                <span className="block truncate text-[11px] text-muted-foreground">
                                  {option.subtitle}
                                </span>
                              </span>
                            </span>
                            {isCurrent && (
                              <CheckIcon
                                className="size-3.5 shrink-0 text-title"
                                aria-hidden="true"
                              />
                            )}
                          </DropdownMenuItem>
                        )
                      })}
                    </DropdownMenuGroup>
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          )}

          <ThemeToggle className="-mr-2" />
        </div>
      </div>
    </header>
  )
}
