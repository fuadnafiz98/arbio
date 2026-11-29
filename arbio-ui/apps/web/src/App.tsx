import * as React from "react"
import {
  createBrowserRouter,
  isRouteErrorResponse,
  Outlet,
  RouterProvider,
  useRouteError,
} from "react-router"
import { Button } from "@workspace/ui/components/button"
import { SidebarInset, SidebarProvider } from "@workspace/ui/components/sidebar"

import { AppSidebar } from "@/components/app-sidebar"
import { PageSkeleton } from "@/components/page-skeleton"
import { SiteHeader } from "@/components/site-header"
import { useTheme } from "@/components/theme-provider"
import { ArbioStoreProvider, useArbioStore } from "@/data/store"
import {
  loadAdminApprovals,
  loadAdminDashboard,
  loadAdminOperations,
  loadAdminPlanner,
  loadAdminTasks,
  loadCases,
  loadDemo,
  loadDocs,
  loadField,
  loadGuest,
  loadHome,
  loadInbox,
  loadOwner,
  loadPortfolio,
  loadTeamsApprovals,
  loadTeamsBoard,
  loadTeamsCalendar,
  loadTeamsCleaner,
  loadTeamsDashboard,
  loadTeamsTechnician,
  loadVendorCleaner,
  loadVendorCleanerPager,
  loadVendorTechnician,
  loadVendorTechnicianPager,
  pageComponent,
} from "@/lib/pages"
import { registerAppRouter, useLocation } from "@/lib/router"

const HomePage = pageComponent(loadHome, (m) => m.HomePage)
const AdminDashboardPage = pageComponent(loadAdminDashboard, (m) => m.AdminDashboardPage)
const AdminDayPlannerPage = pageComponent(loadAdminPlanner, (m) => m.AdminDayPlannerPage)
const AdminTasksPage = pageComponent(loadAdminTasks, (m) => m.AdminTasksPage)
const AdminApprovalsPage = pageComponent(loadAdminApprovals, (m) => m.AdminApprovalsPage)
const AdminOperationsPage = pageComponent(loadAdminOperations, (m) => m.AdminOperationsPage)
const VendorTechnicianPage = pageComponent(loadVendorTechnician, (m) => m.VendorTechnicianPage)
const VendorTechnicianPagerPage = pageComponent(
  loadVendorTechnicianPager,
  (m) => m.VendorTechnicianPagerPage
)
const VendorCleanerPage = pageComponent(loadVendorCleaner, (m) => m.VendorCleanerPage)
const VendorCleanerPagerPage = pageComponent(
  loadVendorCleanerPager,
  (m) => m.VendorCleanerPagerPage
)
const TeamDashboardPage = pageComponent(loadTeamsDashboard, (m) => m.TeamDashboardPage)
const TeamBoardPage = pageComponent(loadTeamsBoard, (m) => m.TeamBoardPage)
const TeamCalendarPage = pageComponent(loadTeamsCalendar, (m) => m.TeamCalendarPage)
const TeamTechnicianPage = pageComponent(loadTeamsTechnician, (m) => m.TeamTechnicianPage)
const TeamCleanerPage = pageComponent(loadTeamsCleaner, (m) => m.TeamCleanerPage)
const TeamApprovalsPage = pageComponent(loadTeamsApprovals, (m) => m.TeamApprovalsPage)
const GuestPortalPage = pageComponent(loadGuest, (m) => m.GuestPortalPage)
const InboxPage = pageComponent(loadInbox, (m) => m.InboxPage)
const CasesPage = pageComponent(loadCases, (m) => m.CasesPage)
const FieldPage = pageComponent(loadField, (m) => m.FieldPage)
const OwnerPortalPage = pageComponent(loadOwner, (m) => m.OwnerPortalPage)
const PortfolioPage = pageComponent(loadPortfolio, (m) => m.PortfolioPage)
const DemoStagePage = pageComponent(loadDemo, (m) => m.DemoStagePage)
const DocsPage = pageComponent(loadDocs, (m) => m.DocsPage)

function pageLabelFor(pathname: string) {
  if (pathname.startsWith("/teams/board")) return "Task Board"
  if (pathname.startsWith("/teams/calendar")) return "Calendar"
  if (pathname.startsWith("/teams/technician")) return "Technician"
  if (pathname.startsWith("/teams/cleaner")) return "Cleaner"
  if (pathname.startsWith("/teams/approvals")) return "Approvals"
  if (pathname.startsWith("/teams")) return "Team Dashboard"
  if (pathname.startsWith("/technician") || pathname.startsWith("/technicial")) return "Technician"
  if (pathname.startsWith("/cleaner")) return "Cleaner"
  if (pathname.startsWith("/vendor/technician/pager")) return "Technician Pager"
  if (pathname.startsWith("/vendor/technician")) return "Technician"
  if (pathname.startsWith("/vendor/cleaner/pager")) return "Cleaner Pager"
  if (pathname.startsWith("/vendor/cleaner")) return "Cleaner"
  if (pathname.startsWith("/vendor")) return "Technician"
  if (pathname.startsWith("/admin/planner")) return "Day Planner"
  if (pathname.startsWith("/admin/tasks")) return "Task Board"
  if (pathname.startsWith("/admin/approvals")) return "Approvals"
  if (pathname.startsWith("/admin/operations")) return "Operations"
  if (pathname.startsWith("/admin")) return "Admin Dashboard"
  if (pathname.startsWith("/guest")) return "Guest Concierge"
  if (pathname.startsWith("/inbox")) return "Support Inbox"
  if (pathname.startsWith("/cases")) return "Case Board"
  if (pathname.startsWith("/field")) return "Field & Cleaning"
  if (pathname.startsWith("/owner")) return "Owner Portal"
  if (pathname.startsWith("/portfolio")) return "Units & Locks"
  if (pathname.startsWith("/docs")) return "Design System"
  return "Shift Overview"
}

function RootErrorBoundary() {
  const error = useRouteError()
  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error instanceof Error
      ? error.message
      : "Unexpected navigation error."

  return (
    <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
      <p className="text-base font-semibold text-title">Couldn&apos;t load this view</p>
      <p className="max-w-md text-sm text-muted-foreground">{message}</p>
      <Button type="button" variant="secondary" size="sm" onClick={() => window.location.reload()}>
        Reload page
      </Button>
    </div>
  )
}

function isEmbeddedFrame(): boolean {
  if (typeof window === "undefined") return false
  try {
    return window.self !== window.top
  } catch {
    return true
  }
}

function RootLayout() {
  return (
    <ArbioStoreProvider>
      <WorkspaceLayout />
    </ArbioStoreProvider>
  )
}

function WorkspaceLayout() {
  const { theme } = useTheme()
  const { pathname } = useLocation()
  const { bootstrapLoaded, bootstrapFailed } = useArbioStore()
  const [defaultSidebarOpen] = React.useState(() => !isEmbeddedFrame())
  const page = pageLabelFor(pathname)
  const waitingForData = !bootstrapLoaded && !/^\/docs(?:\/|$)/.test(pathname)

  return (
    <SidebarProvider defaultOpen={defaultSidebarOpen} className="isolate h-dvh">
      <div
        key={theme}
        aria-hidden
        className="pointer-events-none fixed inset-x-0 -top-[7px] h-3 bg-sidebar"
      />
      <AppSidebar />
      <SidebarInset className="md:peer-data-[variant=inset]:rounded-lg md:peer-data-[variant=inset]:shadow-none md:peer-data-[variant=inset]:ring-1 md:peer-data-[variant=inset]:ring-border/70">
        <div className="corner-round flex min-h-0 flex-1 flex-col overflow-hidden rounded-[inherit]">
          {waitingForData && bootstrapFailed ? (
            <>
              <SiteHeader page={page} />
              <p role="status" className="p-6 text-sm text-muted-foreground">
                Live data is temporarily unavailable. Reconnecting…
              </p>
            </>
          ) : (
            <React.Suspense fallback={<PageSkeleton page={page} />}>
              {waitingForData ? <PageSkeleton page={page} /> : <Outlet />}
            </React.Suspense>
          )}
        </div>
      </SidebarInset>
    </SidebarProvider>
  )
}

function DemoRoute() {
  return (
    <React.Suspense fallback={<div className="h-dvh w-full bg-sidebar" />}>
      <DemoStagePage />
    </React.Suspense>
  )
}

const router = createBrowserRouter([
  {
    path: "/demo",
    Component: DemoRoute,
    ErrorBoundary: RootErrorBoundary,
  },
  {
    path: "/",
    Component: RootLayout,
    ErrorBoundary: RootErrorBoundary,
    children: [
      { index: true, Component: HomePage },
      {
        path: "teams",
        children: [
          { index: true, Component: TeamDashboardPage },
          { path: "board", Component: TeamBoardPage },
          { path: "calendar", Component: TeamCalendarPage },
          { path: "technician", Component: TeamTechnicianPage },
          { path: "cleaner", Component: TeamCleanerPage },
          { path: "approvals", Component: TeamApprovalsPage },
          { path: "*", Component: TeamDashboardPage },
        ],
      },
      {
        path: "technician",
        children: [
          { index: true, Component: VendorTechnicianPage },
          { path: ":workerId", Component: VendorTechnicianPage },
          { path: "*", Component: VendorTechnicianPage },
        ],
      },
      {
        path: "technicial",
        children: [
          { index: true, Component: VendorTechnicianPage },
          { path: ":workerId", Component: VendorTechnicianPage },
          { path: "*", Component: VendorTechnicianPage },
        ],
      },
      {
        path: "cleaner",
        children: [
          { index: true, Component: VendorCleanerPage },
          { path: ":workerId", Component: VendorCleanerPage },
          { path: "*", Component: VendorCleanerPage },
        ],
      },
      {
        path: "vendor",
        children: [
          { index: true, Component: VendorTechnicianPage },
          { path: "technician", Component: VendorTechnicianPage },
          { path: "technician/pager", Component: VendorTechnicianPagerPage },
          { path: "technician/:workerId", Component: VendorTechnicianPage },
          { path: "cleaner", Component: VendorCleanerPage },
          { path: "cleaner/pager", Component: VendorCleanerPagerPage },
          { path: "cleaner/:workerId", Component: VendorCleanerPage },
          { path: "*", Component: VendorTechnicianPage },
        ],
      },
      {
        path: "admin",
        children: [
          { index: true, Component: AdminDashboardPage },
          { path: "planner", Component: AdminDayPlannerPage },
          { path: "tasks", Component: AdminTasksPage },
          { path: "approvals", Component: AdminApprovalsPage },
          { path: "operations", Component: AdminOperationsPage },
          { path: "*", Component: AdminDashboardPage },
        ],
      },
      {
        path: "guest",
        children: [
          { index: true, Component: GuestPortalPage },
          { path: "messages", Component: GuestPortalPage },
          { path: "*", Component: GuestPortalPage },
        ],
      },
      { path: "inbox", Component: InboxPage },
      { path: "cases", Component: CasesPage },
      { path: "field", Component: FieldPage },
      { path: "owner", Component: OwnerPortalPage },
      { path: "portfolio", Component: PortfolioPage },
      { path: "docs", Component: DocsPage },
      { path: "*", Component: HomePage },
    ],
  },
])

registerAppRouter(router)

export function App() {
  return <RouterProvider router={router} />
}
