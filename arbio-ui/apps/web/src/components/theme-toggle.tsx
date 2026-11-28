import { cn } from "@workspace/ui/lib/utils"
import { Button } from "@workspace/ui/components/button"
import { SunMoonIcon } from "@workspace/ui/components/icons"
import { Kbd } from "@workspace/ui/components/kbd"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"

import { useTheme } from "@/components/theme-provider"

/**
 * Icon-only theme toggle button.
 */
export function ThemeToggle({ className }: { className?: string } = {}) {
  const { theme, setTheme } = useTheme()
  const dark =
    theme === "dark" ||
    (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches)

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
            onClick={() => setTheme(dark ? "light" : "dark")}
            className={cn("relative shrink-0 rounded-full", className)}
          />
        }
      >
        <span
          className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
          aria-hidden="true"
        />
        <SunMoonIcon className="size-4 shrink-0" />
      </TooltipTrigger>
      <TooltipContent>
        {dark ? "Light mode" : "Dark mode"} <Kbd>D</Kbd>
      </TooltipContent>
    </Tooltip>
  )
}
