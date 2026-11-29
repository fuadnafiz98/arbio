import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import "@workspace/ui/globals.css"
import { ButtonDefs } from "@workspace/ui/components/button"
import { Toaster } from "@workspace/ui/components/toast"
import { TooltipProvider } from "@workspace/ui/components/tooltip"
import { App } from "./App.tsx"
import { ThemeProvider } from "@/components/theme-provider.tsx"
import { loaderFor, preloadPagesWhenIdle } from "@/lib/pages"

const firstPage = loaderFor(window.location.pathname)().catch(() => undefined)

// Reveal thin scrollbars only while a pane is actively scrolling
const scrollTimers = new WeakMap<HTMLElement, number>()
window.addEventListener(
  "scroll",
  (event) => {
    const rawTarget = event.target
    const el =
      rawTarget === document || rawTarget === window
        ? document.documentElement
        : rawTarget instanceof HTMLElement
          ? rawTarget
          : null
    if (!el) return
    if (el.dataset.scrolling !== "true") {
      el.dataset.scrolling = "true"
    }
    const existing = scrollTimers.get(el)
    if (existing !== undefined) window.clearTimeout(existing)
    scrollTimers.set(
      el,
      window.setTimeout(() => {
        delete el.dataset.scrolling
        scrollTimers.delete(el)
      }, 800)
    )
  },
  { capture: true, passive: true }
)

void firstPage.then(() =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <ThemeProvider>
        <TooltipProvider>
          <App />
          <Toaster />
          <ButtonDefs />
        </TooltipProvider>
      </ThemeProvider>
    </StrictMode>
  )
)

preloadPagesWhenIdle()
