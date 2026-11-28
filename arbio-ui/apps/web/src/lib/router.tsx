import * as React from "react"

import { preloadFor } from "@/lib/pages"

/*
  A tiny History API router: two routes (/ and /docs) and hash links into the docs page don't need a
  library. navigate() pushes a URL and tells every subscriber; Link turns plain left clicks into
  navigate() calls and leaves modified clicks (new tab, etc.) to the browser.
*/
type Location = { pathname: string; hash: string }

const listeners = new Set<() => void>()
let current: Location = read()

function read(): Location {
  return { pathname: window.location.pathname, hash: window.location.hash.slice(1) }
}

function emit() {
  current = read()
  listeners.forEach((listener) => listener())
}

window.addEventListener("popstate", emit)

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useLocation() {
  return React.useSyncExternalStore(subscribe, () => current)
}

export function navigate(to: string) {
  const url = new URL(to, window.location.href)
  if (url.pathname + url.hash === window.location.pathname + window.location.hash) {
    emit()
    return
  }
  window.history.pushState(null, "", url.pathname + url.search + url.hash)
  emit()
}

export function Link({ href, onClick, onPointerEnter, onFocus, ...props }: React.ComponentProps<"a"> & { href: string }) {
  return (
    <a
      href={href}
      onPointerEnter={(event) => {
        onPointerEnter?.(event)
        preloadFor(href)
      }}
      onFocus={(event) => {
        onFocus?.(event)
        preloadFor(href)
      }}
      onClick={(event) => {
        onClick?.(event)
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
          return
        }
        event.preventDefault()
        navigate(href)
      }}
      {...props}
    />
  )
}

/* The docs section currently in view, set by the docs page's scroll spy and read by the sidebar. */
const sectionListeners = new Set<() => void>()
let activeSection = ""

export function setActiveSection(id: string) {
  if (id === activeSection) return
  activeSection = id
  sectionListeners.forEach((listener) => listener())
}

function subscribeSection(listener: () => void) {
  sectionListeners.add(listener)
  return () => sectionListeners.delete(listener)
}

export function useActiveSection() {
  return React.useSyncExternalStore(subscribeSection, () => activeSection)
}

/*
  Whether one section is the active one. The scroll spy changes the section mid-scroll, so a nav list
  subscribes per item: only the two items whose answer flips re-render, not the whole list.
*/
export function useIsActiveSection(id: string) {
  return React.useSyncExternalStore(subscribeSection, () => activeSection === id)
}
