import * as React from "react"

type PageLoader<T> = (() => Promise<T>) & { loaded: () => T | undefined }

function once<T>(load: () => Promise<T>): PageLoader<T> {
  let promise: Promise<T> | undefined
  let value: T | undefined
  const loader = () =>
    (promise ??= load().then((module) => {
      value = module
      return module
    }))
  return Object.assign(loader, { loaded: () => value })
}

export const loadHome = once(() => import("@/pages/home"))
export const loadAdminDashboard = once(() => import("@/pages/admin-dashboard"))
export const loadAdminPlanner = once(() => import("@/pages/admin-day-planner"))
export const loadAdminTasks = once(() => import("@/pages/admin-tasks"))
export const loadAdminApprovals = once(() => import("@/pages/admin-approvals"))
export const loadAdminOperations = once(() => import("@/pages/admin-operations"))
export const loadVendorTechnician = once(() => import("@/pages/vendor-technician"))
export const loadVendorTechnicianPager = once(() => import("@/pages/vendor-technician-pager"))
export const loadVendorCleaner = once(() => import("@/pages/vendor-cleaner"))
export const loadVendorCleanerPager = once(() => import("@/pages/vendor-cleaner-pager"))
export const loadTeamsDashboard = once(() => import("@/pages/teams/dashboard"))
export const loadTeamsBoard = once(() => import("@/pages/teams/board"))
export const loadTeamsCalendar = once(() => import("@/pages/teams/calendar"))
export const loadTeamsTechnician = once(() => import("@/pages/teams/technician"))
export const loadTeamsCleaner = once(() => import("@/pages/teams/cleaner"))
export const loadTeamsApprovals = once(() => import("@/pages/teams/approvals"))
export const loadGuest = once(() => import("@/pages/guest-portal"))
export const loadInbox = once(() => import("@/pages/inbox"))
export const loadCases = once(() => import("@/pages/cases"))
export const loadField = once(() => import("@/pages/field"))
export const loadOwner = once(() => import("@/pages/owner-portal"))
export const loadPortfolio = once(() => import("@/pages/portfolio"))
export const loadDocs = once(() => import("@/pages/docs"))
export const loadDemo = once(() => import("@/pages/demo"))

export function loaderFor(href: string) {
  if (href.startsWith("/teams/board")) return loadTeamsBoard
  if (href.startsWith("/teams/calendar")) return loadTeamsCalendar
  if (href.startsWith("/teams/technician")) return loadTeamsTechnician
  if (href.startsWith("/teams/cleaner")) return loadTeamsCleaner
  if (href.startsWith("/teams/approvals")) return loadTeamsApprovals
  if (href.startsWith("/teams")) return loadTeamsDashboard
  if (href.startsWith("/vendor/technician/pager")) return loadVendorTechnicianPager
  if (href.startsWith("/vendor/technician")) return loadVendorTechnician
  if (href.startsWith("/vendor/cleaner/pager")) return loadVendorCleanerPager
  if (href.startsWith("/vendor/cleaner")) return loadVendorCleaner
  if (href.startsWith("/vendor")) return loadVendorTechnician
  if (href.startsWith("/admin/planner")) return loadAdminPlanner
  if (href.startsWith("/admin/tasks")) return loadAdminTasks
  if (href.startsWith("/admin/approvals")) return loadAdminApprovals
  if (href.startsWith("/admin/operations")) return loadAdminOperations
  if (href.startsWith("/admin")) return loadAdminDashboard
  if (href.startsWith("/guest")) return loadGuest
  if (href.startsWith("/inbox")) return loadInbox
  if (href.startsWith("/cases")) return loadCases
  if (href.startsWith("/field")) return loadField
  if (href.startsWith("/owner")) return loadOwner
  if (href.startsWith("/portfolio")) return loadPortfolio
  if (href.startsWith("/docs")) return loadDocs
  if (href.startsWith("/demo")) return loadDemo
  return loadHome
}

export function preloadFor(href: string) {
  void loaderFor(href)()
}

export function preloadPagesWhenIdle() {
  const run = () => {
    void loadTeamsDashboard()
    void loadTeamsBoard()
    void loadTeamsCalendar()
    void loadTeamsTechnician()
    void loadTeamsCleaner()
    void loadTeamsApprovals()
    void loadAdminDashboard()
    void loadAdminPlanner()
    void loadAdminTasks()
    void loadAdminApprovals()
    void loadAdminOperations()
    void loadVendorTechnician()
    void loadVendorTechnicianPager()
    void loadVendorCleaner()
    void loadVendorCleanerPager()
    void loadGuest()
    void loadInbox()
    void loadCases()
    void loadField()
    void loadOwner()
    void loadPortfolio()
  }
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(run, { timeout: 3000 })
  } else {
    setTimeout(run, 1500)
  }
}

export function pageComponent<M, P extends object>(
  loader: PageLoader<M>,
  pick: (module: M) => React.ComponentType<P>
) {
  const Lazy = React.lazy(() => loader().then((module) => ({ default: pick(module) })))
  return function Page(props: P) {
    const module = loader.loaded()
    const Component = module ? pick(module) : Lazy
    return React.createElement(Component as React.ComponentType<P>, props)
  }
}
