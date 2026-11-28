import * as React from "react"
import {
  Link as RouterLink,
  NavLink,
  Outlet,
  useLocation as useRouterLocation,
  useNavigate,
  useParams,
  useSearchParams,
  type LinkProps,
  type NavigateOptions,
  type To,
} from "react-router"

import { preloadFor } from "@/lib/pages"

/*
  React Router v7/v8 Data Mode adapter.
  All navigation, history, query params, and nested layouts are driven by createBrowserRouter
  and RouterProvider (see App.tsx). This module provides:
  - <Link href="..."> wrapping react-router's <Link to={href}> with hover/focus preloading
  - useLocation() returning react-router's location with `hash` normalized (no leading '#')
  - navigate(to, opts) delegating directly to the active Data Router instance (HMR-safe)
  - Direct re-exports of useNavigate, useSearchParams, useParams, Outlet, NavLink
  - Docs scroll-spy active section store (HMR-safe)
*/

interface AppRouterLike {
  navigate: (to: To | number, opts?: NavigateOptions) => Promise<void> | void
}

const _globalRouterHolder = globalThis as typeof globalThis & {
  __arbioAppRouter?: AppRouterLike
  __arbioSectionListeners?: Set<() => void>
  __arbioActiveSection?: string
}

export function registerAppRouter(router: AppRouterLike) {
  _globalRouterHolder.__arbioAppRouter = router
}

export function navigate(to: string, options?: NavigateOptions) {
  const router = _globalRouterHolder.__arbioAppRouter
  if (router) {
    void router.navigate(to, options)
    return
  }
  const url = new URL(to, window.location.href)
  window.history.pushState(null, "", url.pathname + url.search + url.hash)
  window.dispatchEvent(new PopStateEvent("popstate"))
}

export function useLocation() {
  const loc = useRouterLocation()
  return React.useMemo(
    () => ({
      ...loc,
      hash: loc.hash.startsWith("#") ? loc.hash.slice(1) : loc.hash,
    }),
    [loc]
  )
}

export function Link({
  href,
  to,
  onPointerEnter,
  onFocus,
  ...props
}: Omit<LinkProps, "to"> & { href?: string; to?: To }) {
  const target: To = to ?? href ?? "/"
  const preloadTarget = typeof target === "string" ? target : (target.pathname ?? "/")

  return (
    <RouterLink
      to={target}
      onPointerEnter={(event) => {
        onPointerEnter?.(event)
        preloadFor(preloadTarget)
      }}
      onFocus={(event) => {
        onFocus?.(event)
        preloadFor(preloadTarget)
      }}
      {...props}
    />
  )
}

/* The docs section currently in view, set by the docs page's scroll spy and read by the sidebar. */
const sectionListeners =
  _globalRouterHolder.__arbioSectionListeners ??
  (_globalRouterHolder.__arbioSectionListeners = new Set<() => void>())

export function setActiveSection(id: string) {
  if (id === (_globalRouterHolder.__arbioActiveSection ?? "")) return
  _globalRouterHolder.__arbioActiveSection = id
  sectionListeners.forEach((listener) => listener())
}

function subscribeSection(listener: () => void) {
  sectionListeners.add(listener)
  return () => {
    sectionListeners.delete(listener)
  }
}

function getActiveSection() {
  return _globalRouterHolder.__arbioActiveSection ?? ""
}

export function useActiveSection() {
  return React.useSyncExternalStore(subscribeSection, getActiveSection)
}

/*
  Whether one section is the active one. The scroll spy changes the section mid-scroll, so a nav list
  subscribes per item: only the two items whose answer flips re-render, not the whole list.
*/
export function useIsActiveSection(id: string) {
  return React.useSyncExternalStore(subscribeSection, () => getActiveSection() === id)
}

export { NavLink, Outlet, useNavigate, useParams, useSearchParams }
