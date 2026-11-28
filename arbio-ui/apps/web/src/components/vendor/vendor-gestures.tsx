import * as React from "react"
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
} from "@workspace/ui/components/drawer"
import { CheckIcon } from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

/**
 * Swipe-to-complete / 1-tap toggle row following gesture-driven UI rules:
 * - Track phase: 1:1 direct `transform: translate3d(...)` writes on the element (zero React state per move).
 * - Rubber-band resistance (0.2 elasticity) past threshold.
 * - Release phase: triggers on distance (>= 88px) OR velocity (>= 420px/s), settles smoothly.
 * - `touch-action: pan-y` so vertical scroll never fights horizontal swipe.
 * - Tap / click / keyboard always works in 1 click (swipe is a physical accelerator, never required).
 */
export interface SwipeChecklistRowProps {
  label: string
  checked: boolean
  disabled?: boolean
  sublabel?: string
  onToggle: () => void
  className?: string
}

const SWIPE_THRESHOLD_PX = 84
const SWIPE_VELOCITY_PX_S = 420
const MAX_SWIPE_PX = 128

export function SwipeChecklistRow({
  label,
  checked,
  disabled = false,
  sublabel,
  onToggle,
  className,
}: SwipeChecklistRowProps) {
  const rowRef = React.useRef<HTMLDivElement>(null)
  const revealRef = React.useRef<HTMLDivElement>(null)
  const suppressNextClickRef = React.useRef(false)
  const dragRef = React.useRef<{
    pointerId: number
    startX: number
    startY: number
    lastX: number
    lastTime: number
    velocityX: number
    locked: "none" | "horizontal" | "vertical"
    didSwipe: boolean
  } | null>(null)

  const prefersReducedMotion = React.useCallback(() => {
    return (
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    )
  }, [])

  const resetPosition = React.useCallback(
    (animate = true, velocityPxS = 0, triggered = false) => {
      const el = rowRef.current
      const reveal = revealRef.current
      if (!el) return
      const reduced = prefersReducedMotion()
      // Velocity-seeded release: fast flick settles briskly; slight physical settle bounce only after drag trigger
      const speedBoost = Math.min(80, Math.abs(velocityPxS) / 14)
      const durMs = animate && !reduced ? Math.round(Math.max(140, 230 - speedBoost)) : 0
      const curve = triggered && !reduced ? "cubic-bezier(0.22, 1.15, 0.36, 1)" : "cubic-bezier(0.22, 1, 0.36, 1)"
      el.style.transition = durMs > 0 ? `transform ${durMs}ms ${curve}` : "none"
      el.style.transform = "translate3d(0px, 0px, 0px)"
      if (reveal) {
        reveal.style.transition = durMs > 0 ? `opacity ${Math.max(120, durMs - 30)}ms ease-out` : "none"
        reveal.style.opacity = "0"
      }
    },
    [prefersReducedMotion]
  )

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (disabled || e.button !== 0) return
    // Interruptibility: catch mid-flight snap-back at its exact live translateX position
    let currentX = 0
    const el = rowRef.current
    if (el && typeof window !== "undefined") {
      const matrix = new DOMMatrixReadOnly(window.getComputedStyle(el).transform)
      if (Number.isFinite(matrix.m41) && Math.abs(matrix.m41) > 0.5) {
        currentX = matrix.m41
        el.style.transition = "none"
        el.style.transform = `translate3d(${currentX}px, 0px, 0px)`
      }
    }
    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX - currentX,
      startY: e.clientY,
      lastX: e.clientX,
      lastTime: performance.now(),
      velocityX: 0,
      locked: Math.abs(currentX) > 6 ? "horizontal" : "none",
      didSwipe: Math.abs(currentX) > 6,
    }
  }

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const state = dragRef.current
    if (!state || state.pointerId !== e.pointerId) return

    const dx = e.clientX - state.startX
    const dy = e.clientY - state.startY

    if (state.locked === "none") {
      if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx)) {
        state.locked = "vertical"
        return
      }
      if (Math.abs(dx) > 8 && Math.abs(dx) > Math.abs(dy)) {
        state.locked = "horizontal"
        state.didSwipe = true
        e.currentTarget.setPointerCapture(e.pointerId)
      } else {
        return
      }
    }

    if (state.locked !== "horizontal") return
    // Prevent parent vertical drawers from competing with horizontal checklist swipes
    e.stopPropagation()

    const now = performance.now()
    const dt = Math.max(1, now - state.lastTime)
    state.velocityX = ((e.clientX - state.lastX) / dt) * 1000
    state.lastX = e.clientX
    state.lastTime = now

    // Only swipe right to toggle/complete; left drags rubber-band subtly
    let visualX: number
    if (dx > 0) {
      visualX =
        dx <= SWIPE_THRESHOLD_PX
          ? dx
          : SWIPE_THRESHOLD_PX + (dx - SWIPE_THRESHOLD_PX) * 0.22
      visualX = Math.min(visualX, MAX_SWIPE_PX)
    } else {
      visualX = Math.max(-18, dx * 0.15)
    }

    const el = rowRef.current
    const reveal = revealRef.current
    if (el) {
      el.style.transition = "none"
      el.style.transform = `translate3d(${visualX}px, 0px, 0px)`
    }
    if (reveal) {
      const progress = Math.min(1, Math.max(0, visualX / SWIPE_THRESHOLD_PX))
      reveal.style.transition = "none"
      reveal.style.opacity = String(progress)
    }
  }

  const finishGesture = (e: React.PointerEvent<HTMLDivElement>, cancelled = false) => {
    const state = dragRef.current
    if (!state || state.pointerId !== e.pointerId) return
    dragRef.current = null

    if (state.locked === "horizontal") {
      e.stopPropagation()
      const dx = e.clientX - state.startX
      const triggered =
        !cancelled &&
        dx > 24 &&
        (dx >= SWIPE_THRESHOLD_PX || state.velocityX >= SWIPE_VELOCITY_PX_S)

      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId)
      }

      // Suppress the synthetic post-pointerup click so swiping never double-toggles
      if (state.didSwipe) {
        suppressNextClickRef.current = true
        window.setTimeout(() => {
          suppressNextClickRef.current = false
        }, 250)
      }

      resetPosition(true, state.velocityX, triggered)

      if (triggered) {
        onToggle()
      }
    }
  }

  const handleClick = () => {
    if (suppressNextClickRef.current) {
      suppressNextClickRef.current = false
      return
    }
    if (disabled) return
    onToggle()
  }

  return (
    <div
      data-vaul-no-drag=""
      className={cn(
        "relative overflow-hidden rounded-lg bg-brand-muted select-none",
        disabled && "opacity-60",
        className
      )}
    >
      {/* Behind-the-row swipe reveal layer */}
      <div
        ref={revealRef}
        aria-hidden="true"
        style={{ opacity: 0 }}
        className="pointer-events-none absolute inset-0 flex items-center gap-2 px-3.5 text-xs font-semibold text-title"
      >
        <span className="inline-flex size-5 items-center justify-center rounded-md bg-brand text-brand-foreground">
          <CheckIcon className="size-3.5" />
        </span>
        <span>{checked ? "Undo step" : "Mark done"}</span>
      </div>

      {/* 1:1 finger-tracked foreground row */}
      <div
        ref={rowRef}
        role="checkbox"
        aria-checked={checked}
        aria-disabled={disabled || undefined}
        tabIndex={disabled ? -1 : 0}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={(e) => finishGesture(e, false)}
        onPointerCancel={(e) => finishGesture(e, true)}
        onClick={handleClick}
        onKeyDown={(e) => {
          if (disabled) return
          if (e.key === " " || e.key === "Enter") {
            e.preventDefault()
            onToggle()
          }
        }}
        style={{ touchAction: "pan-y" }}
        className={cn(
          "relative flex min-h-12 cursor-pointer items-center gap-3 rounded-lg bg-background px-3.5 py-2.5 ring-1 ring-border/60 outline-none will-change-transform focus-visible:ring-2 focus-visible:ring-ring/30",
          !disabled &&
            "[@media(hover:hover)_and_(pointer:fine)]:hover:bg-panel active:bg-panel/80",
          disabled && "cursor-default"
        )}
      >
        <span
          aria-hidden="true"
          className={cn(
            "inline-flex size-5 shrink-0 items-center justify-center rounded-md transition-transform duration-150 ease-out sm:size-4.5",
            checked
              ? "bg-title text-background dark:bg-brand dark:text-brand-foreground"
              : "bg-panel ring-1 ring-border"
          )}
        >
          {checked && <CheckIcon className="size-3.5" />}
        </span>

        <div className="min-w-0 flex-1">
          <p
            className={cn(
              "text-sm leading-snug text-pretty",
              checked ? "text-faint line-through" : "font-medium text-title"
            )}
          >
            {label}
          </p>
          {sublabel && <p className="mt-0.5 truncate text-xs text-muted-foreground">{sublabel}</p>}
        </div>
      </div>
    </div>
  )
}

/**
 * Native-feeling gesture-driven Bottom Sheet Drawer built on @base-ui/react/drawer.
 * Tracks drag 1:1, velocity-dismisses smoothly, links overlay opacity to swipe progress,
 * respects safe-area-inset-bottom, and uses solid Mono floating surfaces.
 */
export interface VendorBottomDrawerProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  children: React.ReactNode
  footer?: React.ReactNode
}

export function VendorBottomDrawer({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
}: VendorBottomDrawerProps) {
  return (
    <Drawer open={open} onOpenChange={onOpenChange} showSwipeHandle swipeDirection="down">
      <DrawerContent className="mx-auto w-full max-w-xl rounded-t-xl border-t border-border/70 bg-background text-foreground shadow-float ring-1 ring-foreground/10 sm:mb-4 sm:rounded-xl sm:border sm:after:hidden">
        <DrawerHeader className="border-b border-border/60 px-5 pt-2.5 pb-3.5 text-left!">
          <DrawerTitle className="text-base font-semibold tracking-tight text-balance text-title">
            {title}
          </DrawerTitle>
          {description && (
            <DrawerDescription className="font-mono text-xs text-pretty text-muted-foreground">
              {description}
            </DrawerDescription>
          )}
        </DrawerHeader>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain px-5 py-4">
          {children}
        </div>

        {footer && (
          <DrawerFooter className="border-t border-border/70 bg-background px-5 pt-3 pb-[max(0.875rem,env(safe-area-inset-bottom))]">
            {footer}
          </DrawerFooter>
        )}
      </DrawerContent>
    </Drawer>
  )
}
