import { Skeleton } from "@workspace/ui/components/skeleton"

import { SiteHeader } from "@/components/site-header"

/*
  Stand-ins while something is still being built. SectionSkeleton holds a docs section's place
  until its previews mount; PageSkeleton fills the page while its code downloads (a link clicked
  before the page was preloaded). Both are shaped like what replaces them, so nothing jumps.
*/
export function SectionSkeleton() {
  return (
    <div
      aria-hidden
      className="flex min-h-80 flex-col gap-3.5 rounded-xl bg-panel p-4 ring-1 ring-border/50 ring-inset"
    >
      <Skeleton className="h-3 w-20" />
      <div className="flex flex-1 flex-col justify-center gap-3">
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-8 w-1/2" />
        <Skeleton className="h-24 w-full" />
      </div>
    </div>
  )
}

export function PageSkeleton({ page }: { page: string }) {
  return (
    <div aria-busy="true" className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page={page} />
      <div className="mx-auto flex w-full max-w-[1040px] flex-col gap-4 overflow-hidden px-4 pt-8 sm:px-8 sm:pt-10">
        <span className="sr-only">Loading {page}</span>
        <div aria-hidden className="flex flex-col gap-2">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-4 w-full max-w-md" />
        </div>
        <SectionSkeleton />
        <SectionSkeleton />
      </div>
    </div>
  )
}
