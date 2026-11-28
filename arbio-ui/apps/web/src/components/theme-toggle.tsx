import { SunMoonIcon } from "@workspace/ui/components/icons"
import { Kbd } from "@workspace/ui/components/kbd"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"
import { cn } from "@workspace/ui/lib/utils"

import { useTheme } from "@/components/theme-provider"

/**
 * Arbio-inspired Day/Night switch using the brand pill indicator.
 */
export function ThemeToggle() {
  const { theme, setTheme } = useTheme()
  const dark =
    theme === "dark" ||
    (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches)

  return (
    <Tooltip>
      <TooltipTrigger
        aria-label="Toggle day and night theme"
        onClick={() => setTheme(dark ? "light" : "dark")}
        className="flex h-7 shrink-0 items-center gap-1.5 rounded-full bg-panel px-1.5 text-xs text-muted-foreground ring-1 ring-border/70 outline-none hover:bg-chip hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/25"
      >
        <span
          className={cn(
            "flex size-5 shrink-0 items-center justify-center rounded-full bg-brand text-brand-foreground transition-transform duration-200 ease-out",
            dark && "translate-x-0.5"
          )}
        >
          <SunMoonIcon className="size-3.5" />
        </span>
        <span className="hidden pr-1 font-mono text-[11px] uppercase tracking-wide text-foreground sm:inline">
          {dark ? "Night" : "Day"}
        </span>
      </TooltipTrigger>
      <TooltipContent>
        Switch {dark ? "Day" : "Night"} mode <Kbd>D</Kbd>
      </TooltipContent>
    </Tooltip>
  )
}
