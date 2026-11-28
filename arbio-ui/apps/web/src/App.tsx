import * as React from "react"
import { SidebarInset, SidebarProvider } from "@workspace/ui/components/sidebar"

import { AppSidebar } from "@/components/app-sidebar"
import { PageSkeleton } from "@/components/page-skeleton"
import { useTheme } from "@/components/theme-provider"
import {
  loadAdminApprovals,
  loadAdminDashboard,
  loadAdminOperations,
  loadAdminTasks,
  loadCases,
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
  loadVendorTechnician,
  pageComponent,
} from "@/lib/pages"
import { useLocation } from "@/lib/router"

const HomePage = pageComponent(loadHome, (m) => m.HomePage)
const AdminDashboardPage = pageComponent(loadAdminDashboard, (m) => m.AdminDashboardPage)
const AdminTasksPage = pageComponent(loadAdminTasks, (m) => m.AdminTasksPage)
const AdminApprovalsPage = pageComponent(loadAdminApprovals, (m) => m.AdminApprovalsPage)
const AdminOperationsPage = pageComponent(loadAdminOperations, (m) => m.AdminOperationsPage)
const VendorTechnicianPage = pageComponent(loadVendorTechnician, (m) => m.VendorTechnicianPage)
const VendorCleanerPage = pageComponent(loadVendorCleaner, (m) => m.VendorCleanerPage)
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
const DocsPage = pageComponent(loadDocs, (m) => m.DocsPage)

function pageLabelFor(pathname: string) {
  if (pathname.startsWith("/teams/board")) return "Task Board"
  if (pathname.startsWith("/teams/calendar")) return "Calendar"
  if (pathname.startsWith("/teams/technician")) return "Technician"
  if (pathname.startsWith("/teams/cleaner")) return "Cleaner"
  if (pathname.startsWith("/teams/approvals")) return "Approvals"
  if (pathname.startsWith("/teams")) return "Team Dashboard"
  if (pathname.startsWith("/vendor/technician")) return "Technician"
  if (pathname.startsWith("/vendor/cleaner")) return "Cleaner"
  if (pathname.startsWith("/vendor")) return "Technician"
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

export function App() {
  const { theme } = useTheme()
  const { pathname } = useLocation()

  return (
    <SidebarProvider className="isolate h-dvh">
      <div
        key={theme}
        aria-hidden
        className="pointer-events-none fixed inset-x-0 -top-[7px] h-3 bg-sidebar"
      />
      <AppSidebar />
      <SidebarInset className="md:peer-data-[variant=inset]:rounded-lg md:peer-data-[variant=inset]:shadow-none md:peer-data-[variant=inset]:ring-1 md:peer-data-[variant=inset]:ring-border/70">
        <div className="corner-round flex min-h-0 flex-1 flex-col overflow-hidden rounded-[inherit]">
          <React.Suspense fallback={<PageSkeleton page={pageLabelFor(pathname)} />}>
            {pathname.startsWith("/teams/board") ? (
              <TeamBoardPage />
            ) : pathname.startsWith("/teams/calendar") ? (
              <TeamCalendarPage />
            ) : pathname.startsWith("/teams/technician") ? (
              <TeamTechnicianPage />
            ) : pathname.startsWith("/teams/cleaner") ? (
              <TeamCleanerPage />
            ) : pathname.startsWith("/teams/approvals") ? (
              <TeamApprovalsPage />
            ) : pathname.startsWith("/teams") ? (
              <TeamDashboardPage />
            ) : pathname.startsWith("/vendor/technician") ? (
              <VendorTechnicianPage />
            ) : pathname.startsWith("/vendor/cleaner") ? (
              <VendorCleanerPage />
            ) : pathname.startsWith("/vendor") ? (
              <VendorTechnicianPage />
            ) : pathname.startsWith("/admin/tasks") ? (
              <AdminTasksPage />
            ) : pathname.startsWith("/admin/approvals") ? (
              <AdminApprovalsPage />
            ) : pathname.startsWith("/admin/operations") ? (
              <AdminOperationsPage />
            ) : pathname.startsWith("/admin") ? (
              <AdminDashboardPage />
            ) : pathname.startsWith("/guest") ? (
              <GuestPortalPage />
            ) : pathname.startsWith("/inbox") ? (
              <InboxPage />
            ) : pathname.startsWith("/cases") ? (
              <CasesPage />
            ) : pathname.startsWith("/field") ? (
              <FieldPage />
            ) : pathname.startsWith("/owner") ? (
              <OwnerPortalPage />
            ) : pathname.startsWith("/portfolio") ? (
              <PortfolioPage />
            ) : pathname.startsWith("/docs") ? (
              <DocsPage />
            ) : (
              <HomePage />
            )}
          </React.Suspense>
        </div>
      </SidebarInset>
    </SidebarProvider>
  )
}
