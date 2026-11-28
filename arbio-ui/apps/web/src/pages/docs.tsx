import * as React from "react"

import { ScrollArea } from "@workspace/ui/components/scroll-area"

import { SiteHeader } from "@/components/site-header"
import { navGroups, titleFor } from "@/lib/nav"
import { setActiveSection, useActiveSection, useLocation } from "@/lib/router"
import { ComponentsAtoD } from "@/pages/docs/components-a-d"
import { ComponentsEtoZ } from "@/pages/docs/components-e-z"
import { ConversationSections } from "@/pages/docs/conversation"
import { FoundationsSections } from "@/pages/docs/foundations"
import { TypographySections } from "@/pages/docs/typography"
import { DocGroupHeading } from "@/components/doc-section"

/*
  Every foundation and component on one scrolling page, shadcn-style. A link to /docs#id scrolls its
  section into view; the scroll spy reports the section at the top so the sidebar can mark it.
*/
/* The page's groups, in order. Each section builds its own previews when it nears the screen. */
const groups = [
  { title: "Foundations", ids: navGroups[0].items.map((i) => i.id), render: () => <FoundationsSections /> },
  { title: "Typography", ids: navGroups[1].items.map((i) => i.id), render: () => <TypographySections /> },
  {
    title: "Components",
    ids: navGroups[2].items.slice(0, navGroups[2].items.findIndex((i) => i.id === "empty")).map((i) => i.id),
    render: () => <ComponentsAtoD />,
  },
  {
    title: null,
    ids: navGroups[2].items.slice(navGroups[2].items.findIndex((i) => i.id === "empty")).map((i) => i.id),
    render: () => <ComponentsEtoZ />,
  },
  { title: "Conversation", ids: navGroups[3].items.map((i) => i.id), render: () => <ConversationSections /> },
]

/*
  The header is the only part of the page that shows the active section, so it subscribes on its own.
  If the page subscribed, every section boundary the scroll spy crosses would re-render every mounted
  section's previews inside the scroll event (about 300ms a crossing, measured).
*/
function DocsHeader() {
  const active = useActiveSection()
  return <SiteHeader page="Docs" section={titleFor(active)} />
}

export function DocsPage() {
  const { hash } = useLocation()
  const rootRef = React.useRef<HTMLDivElement>(null)

  React.useLayoutEffect(() => {
    const viewport = rootRef.current?.querySelector<HTMLElement>("[data-slot=scroll-area-viewport]")
    if (!viewport) return
    const target = hash ? document.getElementById(hash) : null
    if (!target) {
      viewport.scrollTop = 0
      return
    }
    target.scrollIntoView({ block: "start" })
    setActiveSection(hash)
    /*
      Sections render their real height the first time they come on screen (content-visibility), so
      the ones just above the target can grow after the jump. Keep the target pinned to the top while
      the page settles, until the user scrolls themselves or a second has passed.
    */
    let pinning = true
    const stop = () => {
      pinning = false
    }
    const pin = () => {
      if (pinning) target.scrollIntoView({ block: "start" })
    }
    const observer = new ResizeObserver(pin)
    observer.observe(viewport.firstElementChild ?? viewport)
    const timer = window.setTimeout(stop, 1000)
    viewport.addEventListener("wheel", stop, { passive: true })
    viewport.addEventListener("touchstart", stop, { passive: true })
    window.addEventListener("keydown", stop)
    return () => {
      stop()
      observer.disconnect()
      window.clearTimeout(timer)
      viewport.removeEventListener("wheel", stop)
      viewport.removeEventListener("touchstart", stop)
      window.removeEventListener("keydown", stop)
    }
  }, [hash])

  React.useEffect(() => {
    const viewport = rootRef.current?.querySelector<HTMLElement>("[data-slot=scroll-area-viewport]")
    if (!viewport) return
    const onScroll = () => {
      const sections = Array.from(viewport.querySelectorAll<HTMLElement>("[data-doc-section]"))
      const top = viewport.getBoundingClientRect().top + 96
      let current = sections[0]?.id ?? ""
      for (const section of sections) {
        if (section.getBoundingClientRect().top <= top) current = section.id
        else break
      }
      setActiveSection(current)
    }
    onScroll()
    viewport.addEventListener("scroll", onScroll, { passive: true })
    return () => viewport.removeEventListener("scroll", onScroll)
  }, [])

  return (
    <div ref={rootRef} className="flex min-h-0 flex-1 flex-col">
      <DocsHeader />
      <ScrollArea className="min-h-0 flex-1">
        <main className="mx-auto flex w-full max-w-[1040px] flex-col gap-14 px-4 pt-8 pb-24 sm:px-8 sm:pt-10">
          {groups.map((group, index) => (
            <React.Fragment key={index}>
              {group.title ? <DocGroupHeading>{group.title}</DocGroupHeading> : null}
              {group.render()}
            </React.Fragment>
          ))}
        </main>
      </ScrollArea>
    </div>
  )
}
