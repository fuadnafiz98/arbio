"use client"

import { ScrollArea as ScrollAreaPrimitive } from "@base-ui/react/scroll-area"
import { cn } from "cn"

function ScrollArea({
  className,
  children,
  scrollbars = "vertical",
  stickyScrollbar = false,
  ...props
}: ScrollAreaPrimitive.Root.Props & {
  /* which overlay scrollbars to show; "horizontal" for a sideways strip, "both" for a canvas */
  scrollbars?: "vertical" | "horizontal" | "both"
  /*
    For a sideways strip taller than the window: the horizontal bar sticks to the bottom of the page's
    scroll view while the strip is on screen, instead of waiting at the strip's far end.
  */
  stickyScrollbar?: boolean
}) {
  return (
    <ScrollAreaPrimitive.Root
      data-slot="scroll-area"
      className={cn("relative", className)}
      {...props}
    >
      <ScrollAreaPrimitive.Viewport
        data-slot="scroll-area-viewport"
        /*
          Only the axes that have a scrollbar scroll. A vertical scroller never pans sideways, so content
          that pokes past its edge (a decorative bleed, a wide child) can't drag the whole page left; a
          horizontal strip keeps its sideways swipe to itself (no chaining to the page, no swipe-back).
          relative: the viewport is the containing block, so absolutely positioned content inside it
          (the hidden native inputs of switches, selects and sliders) is clipped and scrolls with it,
          instead of escaping to the root and widening the page around it.
        */
        className={cn(
          "relative size-full rounded-[inherit] transition-[color,box-shadow] outline-none focus-visible:ring-2 focus-visible:ring-ring/25 focus-visible:outline-1",
          scrollbars === "vertical" && "overflow-x-hidden!",
          scrollbars === "horizontal" && "overflow-y-hidden! overscroll-x-contain"
        )}
      >
        {children}
      </ScrollAreaPrimitive.Viewport>
      {scrollbars !== "horizontal" && <ScrollBar />}
      {scrollbars !== "vertical" && (
        <ScrollBar
          orientation="horizontal"
          className={cn(stickyScrollbar && "sticky! bottom-0! z-10 -mt-2.5 w-full")}
        />
      )}
      <ScrollAreaPrimitive.Corner />
    </ScrollAreaPrimitive.Root>
  )
}

function ScrollBar({
  className,
  orientation = "vertical",
  ...props
}: ScrollAreaPrimitive.Scrollbar.Props) {
  return (
    <ScrollAreaPrimitive.Scrollbar
      data-slot="scroll-area-scrollbar"
      data-orientation={orientation}
      orientation={orientation}
      /*
        Overlay scrollbar, like macOS: no layout space, hidden at rest, shown while scrolling or while
        the pointer is on the bar, then fades out. Native scrollbars stay unstyled so the OS keeps its
        own overlay behaviour everywhere else.
      */
      className={cn(
        "flex touch-none p-0.5 opacity-0 transition-opacity duration-300 ease-out select-none hover:opacity-100 data-scrolling:opacity-100 data-scrolling:duration-75 motion-reduce:transition-none data-horizontal:h-2.5 data-horizontal:flex-col data-vertical:h-full data-vertical:w-2.5",
        className
      )}
      {...props}
    >
      <ScrollAreaPrimitive.Thumb
        data-slot="scroll-area-thumb"
        className="relative flex-1 rounded-[999px] bg-foreground/20 transition-colors hover:bg-foreground/35 active:bg-foreground/35"
      />
    </ScrollAreaPrimitive.Scrollbar>
  )
}

export { ScrollArea, ScrollBar }
