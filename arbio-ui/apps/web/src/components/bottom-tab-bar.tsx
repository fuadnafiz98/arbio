import type * as React from "react"
import { cn } from "@workspace/ui/lib/utils"

import { Link } from "@/lib/router"

export interface BottomTabItem<T extends string = string> {
  id: T
  label: string
  icon: React.ComponentType<{ className?: string }>
  href?: string
  badge?: number
  badgeTone?: "destructive" | "brand" | "warning" | "neutral"
}

type BottomTabBarProps<T extends string> = {
  ariaLabel: string
  activeTab: T
} & (
  | { tabs: readonly BottomTabItem<T>[]; onSelect: (tab: T) => void }
  | { tabs: readonly (BottomTabItem<T> & { href: string })[]; onSelect?: never }
)

export function BottomTabBar<T extends string>({
  ariaLabel,
  tabs,
  activeTab,
  onSelect,
}: BottomTabBarProps<T>) {
  return (
    <nav
      aria-label={ariaLabel}
      className="z-20 shrink-0 border-t border-border/70 bg-background px-4 pt-1.5 pb-[max(0.5rem,env(safe-area-inset-bottom,0px))] lg:hidden"
    >
      <div
        role={onSelect ? "tablist" : undefined}
        aria-label={onSelect ? ariaLabel : undefined}
        className="grid gap-1"
        style={{ gridTemplateColumns: `repeat(${tabs.length}, minmax(0, 1fr))` }}
      >
        {tabs.map((tab) => {
          const Icon = tab.icon
          const active = tab.id === activeTab
          const hasCount = typeof tab.badge === "number" && tab.badge > 0
          const showAlertDot =
            hasCount && (tab.badgeTone === "destructive" || tab.badgeTone === "warning")
          const showInlineCount =
            hasCount &&
            (tab.badgeTone === "destructive" ||
              tab.badgeTone === "warning" ||
              tab.badgeTone === "brand")

          const className = cn(
            "flex min-h-13 flex-col items-center justify-center gap-0.5 rounded-xl px-1 py-1.5 outline-none transition-transform duration-100 ease-out select-none focus-visible:ring-2 focus-visible:ring-ring/30 motion-safe:active:scale-[0.96]",
            active ? "bg-panel text-title" : "text-muted-foreground active:bg-panel/60"
          )
          const content = (
            <>
              <span aria-hidden="true" className="relative inline-flex items-center justify-center">
                <Icon className="size-4.5 shrink-0" />
                {showAlertDot && (
                  <span
                    aria-hidden="true"
                    className={cn(
                      "absolute -top-0.5 -right-1.5 size-1.5 rounded-full ring-2",
                      active ? "ring-panel" : "ring-background",
                      tab.badgeTone === "destructive" ? "bg-destructive" : "bg-warning"
                    )}
                  />
                )}
              </span>

              <span className="flex max-w-full items-baseline justify-center gap-1 text-[11px] leading-[1.35] font-medium">
                <span className="truncate">{tab.label}</span>
                {showInlineCount && (
                  <span
                    className={cn(
                      "shrink-0 font-mono text-[10px] leading-[1.35] tabular-nums",
                      tab.badgeTone === "destructive"
                        ? "text-destructive"
                        : tab.badgeTone === "warning"
                          ? "text-warning"
                          : active
                            ? "text-muted-foreground"
                            : "text-faint"
                    )}
                  >
                    {tab.badge}
                  </span>
                )}
              </span>
            </>
          )
          return tab.href ? (
            <Link
              key={tab.id}
              href={tab.href}
              aria-current={active ? "page" : undefined}
              className={className}
            >
              {content}
            </Link>
          ) : (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => onSelect?.(tab.id)}
              className={className}
            >
              {content}
            </button>
          )
        })}
      </div>
    </nav>
  )
}
