import * as React from "react"

import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@workspace/ui/components/command"
import { SearchIcon } from "@workspace/ui/components/icons"
import { Kbd, KbdGroup } from "@workspace/ui/components/kbd"

import { useArbioStore } from "@/data/store"
import { arbioViews, navGroups } from "@/lib/nav"
import { navigate } from "@/lib/router"

export function SearchCommand() {
  const [open, setOpen] = React.useState(false)
  const { bootstrapLoaded, cases, units } = useArbioStore()

  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        setOpen((value) => !value)
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [])

  const go = (href: string) => {
    setOpen(false)
    navigate(href)
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex h-8 w-full items-center gap-2 rounded-lg bg-background px-2.5 text-sm text-muted-foreground ring-1 ring-border/70 outline-none ring-inset group-data-[collapsible=icon]:hidden hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/25 [&_svg]:size-3.5"
      >
        <SearchIcon className="shrink-0" />
        <span className="min-w-0 flex-1 truncate text-left">Search…</span>
        <KbdGroup className="shrink-0">
          <Kbd>⌘</Kbd>
          <Kbd>K</Kbd>
        </KbdGroup>
      </button>
      <CommandDialog
        open={open}
        onOpenChange={setOpen}
        title="Arbio Quick Search"
        description="Jump to any user view, live case, apartment, or design system section"
      >
        <Command label="Search">
          <CommandInput placeholder="Search views, cases, units, components…" />
          <CommandList>
            <CommandEmpty>Nothing matches that.</CommandEmpty>
            <CommandGroup heading="ADMIN UI">
              {arbioViews
                .filter((view) => view.group === "admin")
                .map((view) => (
                  <CommandItem
                    key={view.id}
                    value={`admin ${view.title} ${view.subtitle}`}
                    onSelect={() => go(view.href)}
                  >
                    <span className="flex-1">{view.title}</span>
                    <span className="text-xs text-faint">{view.subtitle}</span>
                  </CommandItem>
                ))}
            </CommandGroup>
            <CommandGroup heading="VENDOR UI">
              {arbioViews
                .filter((view) => view.group === "vendor")
                .map((view) => (
                  <CommandItem
                    key={view.id}
                    value={`vendor ${view.title} ${view.subtitle}`}
                    onSelect={() => go(view.href)}
                  >
                    <span className="flex-1">{view.title}</span>
                    <span className="text-xs text-faint">{view.subtitle}</span>
                  </CommandItem>
                ))}
            </CommandGroup>
            <CommandGroup heading="Teams UI">
              {arbioViews
                .filter((view) => view.group === "teams")
                .map((view) => (
                  <CommandItem
                    key={view.id}
                    value={`teams ${view.title} ${view.subtitle}`}
                    onSelect={() => go(view.href)}
                  >
                    <span className="flex-1">{view.title}</span>
                    <span className="text-xs text-faint">{view.subtitle}</span>
                  </CommandItem>
                ))}
            </CommandGroup>
            <CommandGroup heading="User Interfaces">
              {arbioViews
                .filter(
                  (view) =>
                    view.group !== "admin" && view.group !== "vendor" && view.group !== "teams"
                )
                .map((view) => (
                  <CommandItem
                    key={view.id}
                    value={`${view.title} ${view.subtitle}`}
                    onSelect={() => go(view.href)}
                  >
                    <span className="flex-1">{view.title}</span>
                    <span className="text-xs text-faint">{view.subtitle}</span>
                  </CommandItem>
                ))}
            </CommandGroup>
            <CommandGroup heading="Active Tasks">
              {bootstrapLoaded && cases.map((cs) => (
                <CommandItem
                  key={cs.id}
                  value={`${cs.id} ${cs.title} ${cs.city} ${cs.ownerTeam}`}
                  onSelect={() => go(`/admin/tasks#${cs.id}`)}
                >
                  <span className="font-mono text-xs text-faint">{cs.id}</span>
                  <span className="truncate">{cs.title}</span>
                </CommandItem>
              ))}
            </CommandGroup>
            <CommandGroup heading="Apartments">
              {bootstrapLoaded && units.map((u) => (
                <CommandItem
                  key={u.resourceId}
                  value={`${u.name} ${u.city} ${u.resourceId}`}
                  onSelect={() => go("/portfolio")}
                >
                  <span className="flex-1">{u.name}</span>
                  <span className="font-mono text-xs text-faint">{u.city}</span>
                </CommandItem>
              ))}
            </CommandGroup>
            {navGroups.slice(0, 2).map((group) => (
              <CommandGroup key={group.title} heading={`Design System · ${group.title}`}>
                {group.items.map((item) => (
                  <CommandItem
                    key={item.id}
                    value={`docs ${group.title} ${item.title}`}
                    onSelect={() => go(item.href)}
                  >
                    {item.title}
                  </CommandItem>
                ))}
              </CommandGroup>
            ))}
          </CommandList>
        </Command>
      </CommandDialog>
    </>
  )
}
