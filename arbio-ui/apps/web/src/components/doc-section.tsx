import * as React from "react"

import { cn } from "@workspace/ui/lib/utils"

import { SectionSkeleton } from "@/components/page-skeleton"

/*
  Background mounting, one section per idle slot: sections queue here instead of each asking for idle
  time on its own, which let several mount in one batch and stall a slow machine.
*/
const idleQueue: Array<() => void> = []
let idleScheduled = false

function scheduleIdleMount(mount: () => void) {
  idleQueue.push(mount)
  if (!idleScheduled) runIdleQueue()
  return () => {
    const index = idleQueue.indexOf(mount)
    if (index >= 0) idleQueue.splice(index, 1)
  }
}

function runIdleQueue() {
  if (!idleQueue.length) {
    idleScheduled = false
    return
  }
  idleScheduled = true
  const next = () => {
    idleQueue.shift()?.()
    runIdleQueue()
  }
  if (typeof window.requestIdleCallback === "function") window.requestIdleCallback(next, { timeout: 2000 })
  else setTimeout(next, 80)
}

/*
  One docs section: an anchor (the nav id), a title and a one-line description, then its previews.
  The docs page's scroll spy finds sections by data-doc-section.

  content-visibility: auto lets the browser skip layout, paint and animation for sections that are
  off screen, so the page isn't laid out in full every time something measures (charts measure their
  axis labels). contain-intrinsic-size: auto remembers each section's real height once it has been
  rendered, so scrolling back doesn't jump; 480px is the guess before that.
*/
export function DocSection({
  id,
  title,
  description,
  children,
  className,
}: {
  id: string
  title: string
  description: React.ReactNode
  children: React.ReactNode
  className?: string
}) {
  const ref = React.useRef<HTMLElement>(null)
  /* The section a link points at builds in the first render, without waiting for the observer. */
  const [mounted, setMounted] = React.useState(() => window.location.hash.slice(1) === id)

  /*
    The previews render when the section comes within about half a screen of view, and otherwise in idle
    time, one section per idle slot, so opening the page or jumping to a section only builds what is
    on screen. Until then the section is its heading plus the content-visibility placeholder height,
    so mounting offscreen changes no layout.
  */
  React.useEffect(() => {
    const node = ref.current
    if (!node || mounted) return
    const mount = () => setMounted(true)
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) mount()
      },
      { root: node.closest("[data-slot=scroll-area-viewport]"), rootMargin: "600px 0px" }
    )
    observer.observe(node)
    const cancelIdle = scheduleIdleMount(() => React.startTransition(mount))
    return () => {
      observer.disconnect()
      cancelIdle()
    }
  }, [mounted])

  return (
    <section
      ref={ref}
      id={id}
      data-doc-section=""
      aria-labelledby={`${id}-title`}
      className={cn(
        "flex scroll-mt-6 flex-col gap-4 [contain-intrinsic-size:auto_480px] [content-visibility:auto]",
        className
      )}
    >
      <div className="flex flex-col gap-1">
        <h2 id={`${id}-title`} className="text-lg text-balance">
          {title}
        </h2>
        <p className="max-w-[65ch] text-base text-pretty text-muted-foreground sm:text-sm">{description}</p>
      </div>
      {mounted ? children : <SectionSkeleton />}
    </section>
  )
}

/* The heading above a run of sections: Foundations, Typography, Components, Conversation. */
export function DocGroupHeading({ children }: { children: React.ReactNode }) {
  return <p className="-mb-6 text-xs text-faint">{children}</p>
}

/*
  A preview well: the recessed panel each example sits in. label is a quiet caption above the
  example; center puts a single small component in the middle of a roomy well.
*/
export function Preview({
  label,
  center = false,
  className,
  children,
}: {
  label?: string
  center?: boolean
  className?: string
  children: React.ReactNode
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-3.5 rounded-xl bg-panel p-4 ring-1 ring-border/50 ring-inset", className)}>
      {label ? <p className="text-xs text-faint">{label}</p> : null}
      <div className={cn("min-w-0", center && "flex min-h-40 flex-1 flex-wrap items-center justify-center gap-3")}>{children}</div>
    </div>
  )
}

/* A responsive grid of previews: one column on phones, two from md (three with cols={3}). */
export function PreviewGrid({ cols = 2, className, children }: { cols?: 2 | 3; className?: string; children: React.ReactNode }) {
  return (
    <div className={cn("grid gap-4", cols === 2 ? "md:grid-cols-2" : "md:grid-cols-2 lg:grid-cols-3", className)}>
      {children}
    </div>
  )
}
