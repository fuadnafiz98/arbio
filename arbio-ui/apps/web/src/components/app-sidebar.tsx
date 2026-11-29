import * as React from "react"

import { NavUser } from "@/components/nav-user"
import { SearchCommand } from "@/components/search-command"
import {
  BadgeCheckIcon,
  BellIcon,
  BookOpenIcon,
  BotIcon,
  CalendarIcon,
  ClipboardIcon,
  FrameIcon,
  HouseIcon,
  LayersIcon,
  MailIcon,
  PieChartIcon,
  Settings2Icon,
  UserIcon,
} from "@workspace/ui/components/icons"
import { ArbioWordmark, Logo } from "@workspace/ui/components/logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@workspace/ui/components/sidebar"

import { buildTeamNotifications } from "@/components/teams/team-helpers"
import { useArbioStore } from "@/data/store"
import { arbioViews, navGroups } from "@/lib/nav"
import { Link, useIsActiveSection, useLocation } from "@/lib/router"

const VIEW_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  home: FrameIcon,
  "admin-dashboard": PieChartIcon,
  "admin-tasks": LayersIcon,
  "admin-approvals": BadgeCheckIcon,
  "admin-operations": HouseIcon,
  "vendor-technician": Settings2Icon,
  "vendor-technician-pager": BellIcon,
  "vendor-cleaner": ClipboardIcon,
  "vendor-cleaner-pager": BellIcon,
  "teams-dashboard": FrameIcon,
  "teams-board": LayersIcon,
  "teams-calendar": CalendarIcon,
  "teams-technician": Settings2Icon,
  "teams-cleaner": ClipboardIcon,
  "teams-approvals": BadgeCheckIcon,
  guest: BotIcon,
  inbox: MailIcon,
  cases: LayersIcon,
  field: ClipboardIcon,
  owner: UserIcon,
  portfolio: HouseIcon,
  demo: FrameIcon,
  docs: BookOpenIcon,
}

const operatorUser = {
  name: "Lena Richter",
  email: "Guest Comm · Berlin Shift",
  avatar: "",
}

export function AppSidebar({ ...props }: React.ComponentProps<typeof Sidebar>) {
  const { pathname } = useLocation()
  const onDocs = pathname.startsWith("/docs")
  const {
    bootstrapLoaded,
    conversations,
    cases,
    jobs,
    ownerApprovals,
    smartLocks,
    units,
    readNotificationIds,
  } = useArbioStore()

  const urgentCount = cases.filter((c) => c.priority === "urgent" && c.status !== "resolved").length
  const pendingApprovals = ownerApprovals.filter((a) => a.status === "pending").length
  const unreadAlertsCount = React.useMemo(() => {
    const readSet = new Set(readNotificationIds)
    return buildTeamNotifications({
      cases,
      jobs,
      ownerApprovals,
      smartLocks,
      units,
      conversations,
    }).filter((n) => n.unread && !readSet.has(n.id)).length
  }, [cases, jobs, ownerApprovals, smartLocks, units, conversations, readNotificationIds])

  const counts = {
    unread: conversations.filter((c) => c.hasUnreadMessages).length,
    urgent: urgentCount,
    jobs: jobs.filter((j) => j.status !== "finished").length,
    approvals: pendingApprovals,
    techJobs: jobs.filter((j) => j.department === "maintenance" && j.status !== "finished").length,
    cleanJobs: jobs.filter((j) => j.department === "housekeeping" && j.status !== "finished")
      .length,
    vendorTech: cases.filter(
      (c) =>
        c.status !== "resolved" &&
        c.priority === "urgent" &&
        (c.ownerTeam === "Maintenance" ||
          c.title.toLowerCase().includes("heating") ||
          c.title.toLowerCase().includes("boiler") ||
          c.title.toLowerCase().includes("lock"))
    ).length,
    vendorClean: jobs.filter(
      (j) =>
        j.department === "housekeeping" &&
        j.status !== "finished" &&
        j.scheduledDate === "2026-11-28"
    ).length,
    alerts: unreadAlertsCount,
  }

  const workspaceViews = arbioViews.filter((v) => v.group === "workspace")
  const adminViews = arbioViews.filter((v) => v.group === "admin")
  const vendorViews = arbioViews.filter((v) => v.group === "vendor")
  const teamsViews = arbioViews.filter((v) => v.group === "teams")
  const userViews = arbioViews.filter((v) => v.group === "users")
  const systemViews = arbioViews.filter((v) => v.group === "system")

  return (
    <Sidebar variant="inset" {...props}>
      <SidebarHeader className="gap-3">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" render={<Link href="/" />}>
              <div className="flex aspect-square size-8 shrink-0 items-center justify-center rounded-lg bg-brand text-brand-foreground">
                <Logo className="size-4" />
              </div>
              <div className="flex min-w-0 flex-1 items-center pl-0.5">
                <ArbioWordmark className="h-[18px]! w-auto! text-title" />
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
        <SearchCommand />
      </SidebarHeader>

      <SidebarContent>
        <SidebarGroup>
          <SidebarMenu>
            {workspaceViews.map((view) => {
              const Icon = VIEW_ICONS[view.id]
              const active = pathname === "/" || pathname === ""
              return (
                <SidebarMenuItem key={view.id}>
                  <SidebarMenuButton isActive={active} render={<Link href={view.href} />}>
                    {Icon && <Icon className="size-4 shrink-0" />}
                    <span>{view.title}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>ADMIN UI</SidebarGroupLabel>
          <SidebarMenu>
            {adminViews.map((view) => {
              const Icon = VIEW_ICONS[view.id]
              const active =
                view.href === "/admin"
                  ? pathname === "/admin" || pathname === "/admin/"
                  : pathname.startsWith(view.href)
              const count = bootstrapLoaded && view.badgeKey ? counts[view.badgeKey] : 0
              return (
                <SidebarMenuItem key={view.id}>
                  <SidebarMenuButton isActive={active} render={<Link href={view.href} />}>
                    {Icon && <Icon className="size-4 shrink-0" />}
                    <span>{view.title}</span>
                  </SidebarMenuButton>
                  {count > 0 && (
                    <SidebarMenuBadge
                      className={
                        view.badgeKey === "urgent"
                          ? "rounded-md bg-brand px-1.5 font-mono text-[11px] text-brand-foreground"
                          : "font-mono text-[11px] text-muted-foreground"
                      }
                    >
                      {count}
                    </SidebarMenuBadge>
                  )}
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>VENDOR UI</SidebarGroupLabel>
          <SidebarMenu>
            {vendorViews.map((view) => {
              const Icon = VIEW_ICONS[view.id]
              const active =
                view.id === "vendor-technician"
                  ? pathname.startsWith("/technician") ||
                    pathname.startsWith("/technicial") ||
                    pathname.startsWith("/vendor/technician")
                  : view.id === "vendor-cleaner"
                    ? pathname.startsWith("/cleaner") ||
                      pathname.startsWith("/vendor/cleaner")
                    : pathname === view.href
              const count = bootstrapLoaded && view.badgeKey ? counts[view.badgeKey] : 0
              return (
                <SidebarMenuItem key={view.id}>
                  <SidebarMenuButton isActive={active} render={<Link href={view.href} />}>
                    {Icon && <Icon className="size-4 shrink-0" />}
                    <span>{view.title}</span>
                  </SidebarMenuButton>
                  {count > 0 && (
                    <SidebarMenuBadge
                      className={
                        view.badgeKey === "vendorTech"
                          ? "rounded-md bg-destructive-muted px-1.5 font-mono text-[11px] font-semibold text-destructive"
                          : "rounded-md bg-brand px-1.5 font-mono text-[11px] text-brand-foreground"
                      }
                    >
                      {count}
                    </SidebarMenuBadge>
                  )}
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>Teams UI</SidebarGroupLabel>
          <SidebarMenu>
            {teamsViews.map((view) => {
              const Icon = VIEW_ICONS[view.id]
              const active =
                view.id === "teams-dashboard"
                  ? pathname === "/teams" || pathname.startsWith("/teams/dashboard")
                  : pathname.startsWith(view.href)
              const count = bootstrapLoaded && view.badgeKey ? counts[view.badgeKey] : 0
              const isHighSignal = view.badgeKey === "urgent" || view.badgeKey === "alerts"
              return (
                <SidebarMenuItem key={view.id}>
                  <SidebarMenuButton isActive={active} render={<Link href={view.href} />}>
                    {Icon && <Icon className="size-4 shrink-0" />}
                    <span>{view.title}</span>
                  </SidebarMenuButton>
                  {count > 0 && (
                    <SidebarMenuBadge
                      className={
                        isHighSignal
                          ? "rounded-md bg-brand px-1.5 font-mono text-[11px] text-brand-foreground"
                          : "font-mono text-[11px] text-muted-foreground"
                      }
                    >
                      {count}
                    </SidebarMenuBadge>
                  )}
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>User Interfaces</SidebarGroupLabel>
          <SidebarMenu>
            {userViews.map((view) => {
              const Icon = VIEW_ICONS[view.id]
              const active = pathname.startsWith(view.href)
              const count = bootstrapLoaded && view.badgeKey ? counts[view.badgeKey] : 0
              return (
                <SidebarMenuItem key={view.id}>
                  <SidebarMenuButton isActive={active} render={<Link href={view.href} />}>
                    {Icon && <Icon className="size-4 shrink-0" />}
                    <span>{view.title}</span>
                  </SidebarMenuButton>
                  {count > 0 && (
                    <SidebarMenuBadge
                      className={
                        view.badgeKey === "urgent"
                          ? "rounded-md bg-brand px-1.5 font-mono text-[11px] text-brand-foreground"
                          : "font-mono text-[11px] text-muted-foreground"
                      }
                    >
                      {count}
                    </SidebarMenuBadge>
                  )}
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>System &amp; Reference</SidebarGroupLabel>
          <SidebarMenu>
            {systemViews.map((view) => {
              const Icon = VIEW_ICONS[view.id]
              const active = pathname.startsWith(view.href)
              return (
                <SidebarMenuItem key={view.id}>
                  <SidebarMenuButton isActive={active} render={<Link href={view.href} />}>
                    {Icon && <Icon className="size-4 shrink-0" />}
                    <span>{view.title}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroup>

        {onDocs &&
          navGroups.map((group) => (
            <SidebarGroup key={group.title}>
              <SidebarGroupLabel>{group.title}</SidebarGroupLabel>
              <SidebarMenu>
                {group.items.map((item) => (
                  <DocNavItem
                    key={item.id}
                    id={item.id}
                    href={item.href}
                    title={item.title}
                    onDocs={onDocs}
                  />
                ))}
              </SidebarMenu>
            </SidebarGroup>
          ))}
      </SidebarContent>

      <SidebarFooter>
        <NavUser user={operatorUser} />
      </SidebarFooter>
    </Sidebar>
  )
}

function DocNavItem({
  id,
  href,
  title,
  onDocs,
}: {
  id: string
  href: string
  title: string
  onDocs: boolean
}) {
  const active = useIsActiveSection(id)
  return (
    <SidebarMenuItem>
      <SidebarMenuButton isActive={onDocs && active} render={<Link href={href} />}>
        <span>{title}</span>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}
