import * as React from "react"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@workspace/ui/components/breadcrumb"
import { Separator } from "@workspace/ui/components/separator"
import { SidebarTrigger } from "@workspace/ui/components/sidebar"

import { ThemeToggle } from "@/components/theme-toggle"
import { Link } from "@/lib/router"

export function SiteHeader({
  section,
  page,
  actions,
  alignConversationRail = false,
}: {
  section?: string
  page: string
  actions?: React.ReactNode
  alignConversationRail?: boolean
}) {
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border/70 px-4">
      <SidebarTrigger className={alignConversationRail ? "ml-0.5 shrink-0" : "-ml-1 shrink-0"} />
      <Separator
        orientation="vertical"
        className="mr-1 shrink-0 data-vertical:h-4 data-vertical:self-auto"
      />
      <Breadcrumb className="min-w-0">
        <BreadcrumbList className="flex-nowrap">
          <BreadcrumbItem className="max-md:hidden">
            <BreadcrumbLink render={<Link href="/" />}>Arbio</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator className="max-md:hidden" />
          {section ? (
            <>
              <BreadcrumbItem className="max-md:hidden">
                <BreadcrumbLink render={<Link href="/docs" />}>{page}</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator className="max-md:hidden" />
              <BreadcrumbItem className="min-w-0">
                <BreadcrumbPage className="truncate whitespace-nowrap">{section}</BreadcrumbPage>
              </BreadcrumbItem>
            </>
          ) : (
            <BreadcrumbItem className="min-w-0">
              <BreadcrumbPage className="truncate whitespace-nowrap">{page}</BreadcrumbPage>
            </BreadcrumbItem>
          )}
        </BreadcrumbList>
      </Breadcrumb>
      <div className="ml-auto flex shrink-0 items-center gap-2">
        {actions}
        <ThemeToggle />
      </div>
    </header>
  )
}
