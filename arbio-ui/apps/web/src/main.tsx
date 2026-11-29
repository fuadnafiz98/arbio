import { Component, StrictMode, type ReactNode } from "react"
import { createRoot } from "react-dom/client"

import "@workspace/ui/globals.css"
import { ButtonDefs } from "@workspace/ui/components/button"
import { Toaster } from "@workspace/ui/components/toast"
import { TooltipProvider } from "@workspace/ui/components/tooltip"
import { App } from "./App.tsx"
import { ThemeProvider } from "@/components/theme-provider.tsx"
import { ArbioStoreProvider } from "@/data/store"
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

void firstPage.then(() =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <TopLevelErrorBoundary>
        <ThemeProvider>
          <TooltipProvider>
            <ArbioStoreProvider>
              <App />
              <Toaster />
              <ButtonDefs />
            </ArbioStoreProvider>
          </TooltipProvider>
        </ThemeProvider>
      </TopLevelErrorBoundary>
    </StrictMode>
  )
)

preloadPagesWhenIdle()
