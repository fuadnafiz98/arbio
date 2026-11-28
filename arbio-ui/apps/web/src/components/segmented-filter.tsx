import { cn } from "@workspace/ui/lib/utils"

export interface SegmentedOption<T extends string> {
  value: T
  label: string
}

/**
 * Single consistent filter / switcher control across all Arbio UI views:
 * recessed bg-panel track with a calm bg-background active pill (never competing
 * solid primary/brand fills) and horizontal scroll on narrow viewports.
 */
export function SegmentedFilter<T extends string>({
  value,
  onChange,
  options,
  ariaLabel,
  compact = false,
  className,
}: {
  value: T
  onChange: (value: T) => void
  options: readonly SegmentedOption<T>[]
  ariaLabel: string
  compact?: boolean
  className?: string
}) {
  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={cn(
        "flex max-w-full items-center gap-0.5 overflow-x-auto rounded-lg bg-panel p-1",
        className
      )}
    >
      {options.map((opt) => {
        const active = opt.value === value
        return (
          <button
            key={opt.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(opt.value)}
            className={cn(
              "shrink-0 rounded-[calc(var(--radius-lg)-3px)] py-1 text-xs font-medium whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
              compact ? "px-2" : "px-2.5",
              active
                ? "bg-background text-title ring-1 ring-border/70"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            {opt.label}
          </button>
        )
      })}
    </div>
  )
}
