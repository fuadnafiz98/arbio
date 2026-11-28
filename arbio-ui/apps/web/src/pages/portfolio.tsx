import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BoltIcon,
  BookOpenIcon,
  MailIcon,
  SearchIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Progress } from "@workspace/ui/components/progress"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"

import { SiteHeader } from "@/components/site-header"
import { useArbioStore } from "@/data/store"

export function PortfolioPage() {
  const { units, smartLocks, knowledge, emails, triggerRemoteUnlock } = useArbioStore()
  const [kbQuery, setKbQuery] = React.useState("")

  const filteredKnowledge = React.useMemo(() => {
    const q = kbQuery.trim().toLowerCase()
    if (!q) return knowledge
    return knowledge.filter(
      (k) =>
        k.title.toLowerCase().includes(q) ||
        k.bodyMarkdown.toLowerCase().includes(q) ||
        k.tags.some((t) => t.toLowerCase().includes(q))
    )
  }, [knowledge, kbQuery])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page="Units & Locks" />

      <div className="flex-1 overflow-y-auto px-5 py-6 md:px-8">
        <div className="mx-auto max-w-6xl space-y-6">
          <div className="space-y-1">
            <h1 className="text-2xl font-semibold tracking-tight text-balance text-title">
              Portfolio, Smart Locks &amp; Knowledge Base
            </h1>
            <p className="text-base text-pretty text-muted-foreground sm:text-sm">
              Live ground truth across Berlin and Vienna: apartment inventory, keypad battery
              levels, shared ops mailbox, and team knowledge entries.
            </p>
          </div>

          <Tabs defaultValue="units" className="space-y-5">
            <TabsList>
              <TabsTrigger value="units">Apartments ({units.length})</TabsTrigger>
              <TabsTrigger value="locks">Smart Locks ({smartLocks.length})</TabsTrigger>
              <TabsTrigger value="knowledge">Knowledge ({knowledge.length})</TabsTrigger>
              <TabsTrigger value="emails">Ops Mailbox ({emails.length})</TabsTrigger>
            </TabsList>

            <TabsContent value="units" className="grid gap-4 md:grid-cols-2">
              {units.map((u) => {
                const oos = u.amenities.filter((a) => a.status !== "operational")
                const locksForUnit = smartLocks.filter((l) => u.lockIds.includes(l.resourceId))
                return (
                  <div
                    key={u.resourceId}
                    className="space-y-3 rounded-2xl bg-panel p-5 dark:ring-1 dark:ring-white/5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <Badge variant="brand" className="rounded-md font-mono text-[10px]">
                            {u.city}
                          </Badge>
                          <span className="font-mono text-[11px] text-faint">{u.resourceId}</span>
                        </div>
                        <h2 className="mt-1.5 text-base font-semibold text-title">{u.name}</h2>
                        <p className="text-xs text-muted-foreground">{u.headline}</p>
                      </div>
                      <span className="shrink-0 font-mono text-xs text-faint tabular-nums">
                        ★ {u.avgRating}
                      </span>
                    </div>

                    <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                      <span>{u.area} m²</span>
                      <span>· Floor {u.floor}</span>
                      <span>
                        · {u.bedrooms} BR / {u.bathrooms} BA
                      </span>
                      <span>· Max {u.maxOccupancy} guests</span>
                    </div>

                    {oos.length > 0 && (
                      <div className="flex items-center gap-2 rounded-xl bg-destructive-muted px-3 py-2 text-xs text-destructive">
                        <TriangleAlertIcon className="size-3.5 shrink-0" />
                        <span>Out of service: {oos.map((a) => a.name).join(", ")}</span>
                      </div>
                    )}

                    {locksForUnit.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 border-t border-border/60 pt-2.5">
                        {locksForUnit.map((l) => (
                          <Badge
                            key={l.resourceId}
                            variant={
                              l.batteryLevel !== null && l.batteryLevel <= 15
                                ? "destructive"
                                : "secondary"
                            }
                            className="rounded-md font-mono text-[10px]"
                          >
                            {l.name}
                            {l.batteryLevel !== null ? ` · ${l.batteryLevel}%` : " · Wired"}
                          </Badge>
                        ))}
                      </div>
                    )}
                  </div>
                )
              })}
            </TabsContent>

            <TabsContent value="locks" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {smartLocks.map((lock) => {
                const isLow = lock.batteryLevel !== null && lock.batteryLevel <= 15
                return (
                  <div
                    key={lock.resourceId}
                    className="space-y-3 rounded-2xl bg-panel p-5 dark:ring-1 dark:ring-white/5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <span className="font-mono text-[11px] text-faint">{lock.resourceId}</span>
                        <h3 className="text-sm font-semibold text-title">{lock.name}</h3>
                        <p className="text-xs text-muted-foreground">
                          {lock.provider} · {lock.deviceKind}
                        </p>
                      </div>
                      <Badge
                        variant={isLow ? "destructive" : "success"}
                        className="shrink-0 rounded-md text-[10px] uppercase"
                      >
                        {isLow ? "Battery Critical" : lock.status}
                      </Badge>
                    </div>

                    {lock.batteryLevel !== null ? (
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-muted-foreground">Battery Level</span>
                          <span className="font-mono font-medium text-title tabular-nums">
                            {lock.batteryLevel}%
                          </span>
                        </div>
                        <Progress value={lock.batteryLevel} />
                      </div>
                    ) : (
                      <div className="rounded-lg bg-background px-3 py-2 text-xs text-muted-foreground">
                        Mains-powered keypad (no battery replacement needed).
                      </div>
                    )}

                    <div className="flex items-center justify-between border-t border-border/60 pt-3">
                      <span className="font-mono text-[10px] text-faint">
                        Seen {lock.lastSeenAt.slice(11, 16)}
                      </span>
                      <Button
                        variant="tactile-soft"
                        size="xs"
                        onClick={() => triggerRemoteUnlock(lock.resourceId)}
                      >
                        <BoltIcon className="size-3 shrink-0" />
                        Test Unlock
                      </Button>
                    </div>
                  </div>
                )
              })}
            </TabsContent>

            <TabsContent value="knowledge" className="space-y-4">
              <div className="relative max-w-md">
                <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-faint" />
                <Input
                  value={kbQuery}
                  onChange={(e) => setKbQuery(e.target.value)}
                  placeholder="Search playbooks, Wi-Fi notes, parking rules…"
                  className="pl-8"
                />
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                {filteredKnowledge.map((entry) => (
                  <div
                    key={entry.resourceId}
                    className="space-y-2.5 rounded-2xl bg-panel p-5 dark:ring-1 dark:ring-white/5"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <BookOpenIcon className="size-3.5 shrink-0 text-faint" />
                      <span className="font-mono text-[11px] text-faint">{entry.resourceId}</span>
                      <Badge
                        variant={entry.aiEligible ? "brand" : "secondary"}
                        className="rounded-md text-[10px]"
                      >
                        {entry.aiEligible ? "AI Eligible" : "Internal Only"}
                      </Badge>
                      <Badge variant="outline" className="ml-auto rounded-md text-[10px] capitalize">
                        {entry.status}
                      </Badge>
                    </div>
                    <h3 className="text-sm font-semibold text-title">{entry.title}</h3>
                    <p className="line-clamp-4 whitespace-pre-line text-xs leading-relaxed text-muted-foreground">
                      {entry.bodyMarkdown}
                    </p>
                  </div>
                ))}
              </div>
            </TabsContent>

            <TabsContent value="emails" className="space-y-3">
              {emails.map((mail) => (
                <div
                  key={mail.id}
                  className="space-y-2.5 rounded-2xl bg-panel p-5 dark:ring-1 dark:ring-white/5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <MailIcon className="size-4 shrink-0 text-title" />
                      <span className="truncate text-sm font-semibold text-title">
                        {mail.subject}
                      </span>
                    </div>
                    <span className="shrink-0 font-mono text-[11px] text-faint">
                      {mail.receivedAt.slice(0, 16).replace("T", " ")}
                    </span>
                  </div>
                  <div className="text-xs text-muted-foreground">
                    From: <strong className="text-foreground">{mail.from.name}</strong> (
                    {mail.from.email})
                  </div>
                  <p className="whitespace-pre-line rounded-xl bg-background p-3.5 text-xs leading-relaxed text-foreground">
                    {mail.body}
                  </p>
                  {mail.attachments.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {mail.attachments.map((att) => (
                        <Badge key={att} variant="brand" className="rounded-md font-mono text-[10px]">
                          {att}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </TabsContent>
          </Tabs>
        </div>
      </div>
    </div>
  )
}
