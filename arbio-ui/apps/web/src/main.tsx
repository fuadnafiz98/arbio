import { Component, StrictMode, type ReactNode } from "react"
import { createRoot } from "react-dom/client"

import "@workspace/ui/globals.css"
import { ButtonDefs } from "@workspace/ui/components/button"
import { Toaster } from "@workspace/ui/components/toast"
import { TooltipProvider } from "@workspace/ui/components/tooltip"
import { App } from "./App.tsx"
import { ThemeProvider } from "@/components/theme-provider.tsx"
import { loaderFor, preloadPagesWhenIdle } from "@/lib/pages"

class TopLevelErrorBoundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex min-h-dvh flex-col items-center justify-center gap-3 p-6 text-center">
          <p className="text-base font-semibold">Something went wrong</p>
          <p className="max-w-md text-sm opacity-75">
            {this.state.error.message || "Unexpected application error."}
          </p>
          <button
            type="button"
            className="rounded-md border px-3 py-1.5 text-sm font-medium"
            onClick={() => window.location.reload()}
          >
            Reload page
          </button>
        </div>
      )
    }
    return this.props.children
  }
}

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
      <TopLevelErrorBoundary>
        <ThemeProvider>
          <TooltipProvider>
            <App />
            <Toaster />
            <ButtonDefs />
          </TooltipProvider>
        </ThemeProvider>
      </TopLevelErrorBoundary>
    </StrictMode>
  )
)

preloadPagesWhenIdle()
