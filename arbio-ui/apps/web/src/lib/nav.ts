/*
  Arbio workspace navigation + Design System docs map.
*/
export type NavItem = { title: string; id: string; href: string }
export type NavGroup = { title: string; items: NavItem[] }

export type ArbioViewItem = {
  id: string
  title: string
  subtitle: string
  href: string
  group: "workspace" | "admin" | "vendor" | "teams" | "users" | "system"
  badgeKey?:
    | "unread"
    | "urgent"
    | "jobs"
    | "approvals"
    | "techJobs"
    | "cleanJobs"
    | "vendorTech"
    | "vendorClean"
    | "alerts"
}

export const arbioViews: ArbioViewItem[] = [
  {
    id: "home",
    title: "Shift Overview",
    subtitle: "Live status across Berlin & Vienna",
    href: "/",
    group: "workspace",
  },
  {
    id: "admin-dashboard",
    title: "Dashboard",
    subtitle: "Stats, needs attention & urgent tasks",
    href: "/admin",
    group: "admin",
  },
  {
    id: "admin-planner",
    title: "Day Planner",
    subtitle: "Building turnovers, readiness, allocations & intake",
    href: "/admin/planner",
    group: "admin",
  },
  {
    id: "admin-tasks",
    title: "Task Board",
    subtitle: "Board, AI agent & decisions",
    href: "/admin/tasks",
    group: "admin",
    badgeKey: "urgent",
  },
  {
    id: "admin-approvals",
    title: "Approvals",
    subtitle: "Owner quotes & sign-offs",
    href: "/admin/approvals",
    group: "admin",
    badgeKey: "approvals",
  },
  {
    id: "admin-operations",
    title: "Operations",
    subtitle: "Units, smart locks & field jobs",
    href: "/admin/operations",
    group: "admin",
    badgeKey: "jobs",
  },
  {
    id: "vendor-technician",
    title: "Technician",
    subtitle: "Urgent repairs, smart locks & 1-tap dispatch",
    href: "/vendor/technician",
    group: "vendor",
    badgeKey: "vendorTech",
  },
  {
    id: "vendor-technician-pager",
    title: "Technician Pager",
    subtitle: "Uber-style live urgent pings: accept, divert, or skip",
    href: "/vendor/technician/pager",
    group: "vendor",
  },
  {
    id: "vendor-cleaner",
    title: "Cleaner",
    subtitle: "Today's turnovers, swipe checklists & room info",
    href: "/vendor/cleaner",
    group: "vendor",
    badgeKey: "vendorClean",
  },
  {
    id: "vendor-cleaner-pager",
    title: "Cleaner Pager",
    subtitle: "Uber-style rush turnover pings: accept, divert, or skip",
    href: "/vendor/cleaner/pager",
    group: "vendor",
  },
  {
    id: "teams-dashboard",
    title: "Team Dashboard",
    subtitle: "Stats, urgent alerts & live notifications",
    href: "/teams/dashboard",
    group: "teams",
    badgeKey: "alerts",
  },
  {
    id: "teams-board",
    title: "Task Board",
    subtitle: "Linear-style board with AI agent & approvals",
    href: "/teams/board",
    group: "teams",
    badgeKey: "urgent",
  },
  {
    id: "teams-calendar",
    title: "Calendar",
    subtitle: "Day, week & month schedule with collision checks",
    href: "/teams/calendar",
    group: "teams",
  },
  {
    id: "teams-technician",
    title: "Technician",
    subtitle: "Simple field repairs, locks & dispatch alerts",
    href: "/teams/technician",
    group: "teams",
    badgeKey: "techJobs",
  },
  {
    id: "teams-cleaner",
    title: "Cleaner",
    subtitle: "Mobile turnover checklists & room alerts",
    href: "/teams/cleaner",
    group: "teams",
    badgeKey: "cleanJobs",
  },
  {
    id: "teams-approvals",
    title: "Approvals",
    subtitle: "1-tap spend approvals & ops decisions",
    href: "/teams/approvals",
    group: "teams",
    badgeKey: "approvals",
  },
  {
    id: "guest",
    title: "Guest Concierge",
    subtitle: "Layer 1 · Self-service stay & AI chat",
    href: "/guest",
    group: "users",
  },
  {
    id: "inbox",
    title: "Support Inbox",
    subtitle: "Layer 2 · Live threads & AI Copilot",
    href: "/inbox",
    group: "users",
    badgeKey: "unread",
  },
  {
    id: "cases",
    title: "Case Board",
    subtitle: "Layer 3 · Dynamic tickets & replay",
    href: "/cases",
    group: "users",
    badgeKey: "urgent",
  },
  {
    id: "field",
    title: "Field & Cleaning",
    subtitle: "Mobile job cards & checklists",
    href: "/field",
    group: "users",
    badgeKey: "jobs",
  },
  {
    id: "owner",
    title: "Owner Portal",
    subtitle: "Budget approvals & PM chat",
    href: "/owner",
    group: "users",
    badgeKey: "approvals",
  },
  {
    id: "portfolio",
    title: "Units & Locks",
    subtitle: "10 apartments, batteries & playbooks",
    href: "/portfolio",
    group: "system",
  },
  {
    id: "demo",
    title: "Device Stage",
    subtitle: "iPhone 18 Pro Max & Safari 3-session view",
    href: "/demo",
    group: "system",
  },
  {
    id: "docs",
    title: "Design System",
    subtitle: "Arbio × Mono tokens & components",
    href: "/docs",
    group: "system",
  },
]

const slug = (title: string) => title.toLowerCase().replace(/[^a-z0-9]+/g, "-")
const doc = (title: string, id = slug(title)): NavItem => ({ title, id, href: `/docs#${id}` })

export const introduction: NavItem = { title: "Shift Overview", id: "home", href: "/" }

export const navGroups: NavGroup[] = [
  { title: "Foundations", items: ["Brand", "Colors", "Radius", "Shadows", "Motion", "Icons"].map((t) => doc(t)) },
  { title: "Typography", items: ["Font families", "Headings", "Text", "Caption", "Code"].map((t) => doc(t)) },
  {
    title: "Components",
    items: [
      "Accordion",
      "Alert",
      "Alert dialog",
      "Aspect ratio",
      "Avatar",
      "Badge",
      "Breadcrumb",
      "Button",
      "Button group",
      "Calendar",
      "Card",
      "Carousel",
      "Chart",
      "Checkbox",
      "Code block",
      "Collapsible",
      "Combobox",
      "Command",
      "Context menu",
      "Dialog",
      "Diff",
      "Drawer",
      "Dropdown menu",
      "Empty",
      "Field",
      "Hover card",
      "Input",
      "Input group",
      "Input OTP",
      "Item",
      "Kbd",
      "Label",
      "Menubar",
      "Native select",
      "Navigation menu",
      "Pagination",
      "Popover",
      "Progress",
      "Radio group",
      "Resizable",
      "Scroll area",
      "Select",
      "Separator",
      "Sheet",
      "Sidebar",
      "Skeleton",
      "Slider",
      "Spinner",
      "Switch",
      "Table",
      "Tabs",
      "Textarea",
      "Toast",
      "Toggle",
      "Toggle group",
      "Tooltip",
    ].map((t) => doc(t)),
  },
  {
    title: "Conversation",
    items: ["Attachment", "Bubble", "Marker", "Message", "Message scroller", "Questionnaire", "Trace"].map((t) =>
      doc(t)
    ),
  },
]

export const docItems = navGroups.flatMap((group) => group.items)

export function titleFor(id: string) {
  return docItems.find((item) => item.id === id)?.title
}
