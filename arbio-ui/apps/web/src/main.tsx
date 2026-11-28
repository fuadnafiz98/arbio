import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import "@workspace/ui/globals.css"
import { ButtonDefs } from "@workspace/ui/components/button"
import { Toaster } from "@workspace/ui/components/toast"
import { TooltipProvider } from "@workspace/ui/components/tooltip"
import { App } from "./App.tsx"
import { ThemeProvider } from "@/components/theme-provider.tsx"
import { ArbioStoreProvider } from "@/data/store"
import { loaderFor, preloadPagesWhenIdle } from "@/lib/pages"

const firstPage = loaderFor(window.location.pathname)().catch(() => undefined)

void firstPage.then(() =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <ThemeProvider>
        <TooltipProvider>
          <ArbioStoreProvider>
            <App />
            <Toaster />
            <ButtonDefs />
          </ArbioStoreProvider>
        </TooltipProvider>
      </ThemeProvider>
    </StrictMode>
  )
)

preloadPagesWhenIdle()
