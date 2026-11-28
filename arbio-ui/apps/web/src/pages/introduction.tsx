import * as React from "react"
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts"

import { Avatar, AvatarFallback, AvatarGroup, AvatarGroupCount } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Calendar } from "@workspace/ui/components/calendar"
import {
  Breadcrumb,
  BreadcrumbEllipsis,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@workspace/ui/components/breadcrumb"
import { Button } from "@workspace/ui/components/button"
import { Card, CardAction, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@workspace/ui/components/chart"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@workspace/ui/components/field"
import {
  ArrowRightIcon,
  BellIcon,
  BoxIcon,
  CheckIcon,
  ChevronRightIcon,
  CreditCardIcon,
  DownloadIcon,
  FileIcon,
  HistoryIcon,
  HouseIcon,
  LayersIcon,
  MoreHorizontalIcon,
  PieChartIcon,
  PlusIcon,
  SendIcon,
  SettingsIcon,
  TagIcon,
  TerminalIcon,
  UserIcon,
  UsersIcon,
  XIcon,
  BadgeCheckIcon,
  TriangleAlertIcon,
  ArrowDownIcon,
  MailIcon,
  UploadIcon,
  BotIcon,
  RefreshIcon,
  BoltIcon,
  CopyIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { InputGroup, InputGroupAddon, InputGroupInput, InputGroupText } from "@workspace/ui/components/input-group"
import { Item, ItemActions, ItemContent, ItemDescription, ItemGroup, ItemMedia, ItemTitle } from "@workspace/ui/components/item"
import { Kbd } from "@workspace/ui/components/kbd"
import { Logo } from "@workspace/ui/components/logo"
import { Progress, ProgressLabel, ProgressValue } from "@workspace/ui/components/progress"
import { ScrollArea } from "@workspace/ui/components/scroll-area"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@workspace/ui/components/select"
import { Slider } from "@workspace/ui/components/slider"
import { Switch } from "@workspace/ui/components/switch"
import { Textarea } from "@workspace/ui/components/textarea"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"
import { Trace, TraceDescription, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace"
import { Attachment, AttachmentAction, AttachmentActions, AttachmentContent, AttachmentDescription, AttachmentMedia, AttachmentTitle } from "@workspace/ui/components/attachment"
import { Bubble, BubbleContent } from "@workspace/ui/components/bubble"
import { InputOTP, InputOTPGroup, InputOTPSeparator, InputOTPSlot } from "@workspace/ui/components/input-otp"
import { Message, MessageAvatar, MessageContent, MessageFooter, MessageGroup } from "@workspace/ui/components/message"
import { RadioGroup, RadioGroupItem } from "@workspace/ui/components/radio-group"
import { Spinner } from "@workspace/ui/components/spinner"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"
import { cn } from "@workspace/ui/lib/utils"

import { DocSection, Preview } from "@/components/doc-section"
import { SiteHeader } from "@/components/site-header"
import {
  AlertsCard,
  DoneCard,
  EqCard,
  FaqCard,
  GenresCard,
  KpiCard,
  LoadingCard,
  LyricsCard,
  NoInvoicesCard,
  PayoutMethodCard,
  ProfileCard,
  ReleasesPageCard,
  SearchCard,
  StatementCard,
} from "@/pages/introduction-more"

export function IntroductionPage() {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page="Introduction" />
      <ScrollArea className="min-h-0 flex-1">
        <main className="flex w-full flex-col gap-16 p-1.5 pb-0">
          <Bento />
          <DocSection
            id="examples"
            title="Examples"
            description="Whole screens built only from these components, to show how the pieces sit together. Scroll sideways for more."
            className="px-2.5 sm:px-4"
          >
            {/*
              A wide canvas of fixed-width columns that runs off the right edge: scroll sideways
              (trackpad, shift-wheel or the overlay bar) for more. Columns keep a card's width stable,
              so nothing reflows while you scroll; on a window wider than the gallery they grow to fill
              it instead of leaving a gap on the right.
            */}
            <ScrollArea scrollbars="horizontal" stickyScrollbar className="-mx-2.5 min-w-0 sm:-mx-4">
              <div className="flex w-max min-w-full items-start gap-4 px-2.5 pb-4 sm:px-4">
                {galleryColumns.map((column, index) => (
                  <div key={index} className={cn("flex shrink-0 grow flex-col gap-4", column.width)}>
                    {column.cards.map((Card, cardIndex) => (
                      <Card key={cardIndex} />
                    ))}
                  </div>
                ))}
              </div>
            </ScrollArea>
          </DocSection>
        </main>
      </ScrollArea>
    </div>
  )
}

/* ------------------------------------------------------------------ bento */

function Bento() {
  return (
    <section
      id="overview"
      aria-labelledby="overview-title"
      className="grid grid-cols-1 gap-1.5 sm:grid-flow-row-dense sm:grid-cols-2 lg:grid-flow-row lg:auto-rows-[84px] lg:grid-cols-5"
    >
      <Preview center className="sm:col-span-2 lg:row-span-4">
        <WorkspaceField />
      </Preview>
      <Preview center className="lg:row-span-4">
        <Button variant="outline">
          Continue
          <ArrowRightIcon data-icon="inline-end" />
        </Button>
      </Preview>
      <Preview center className="sm:col-span-2 lg:row-span-2">
        <TypeSpecimen />
      </Preview>
      <Preview center className="sm:col-span-1 lg:col-span-2 lg:row-span-2">
        <ElapsedTrace />
      </Preview>
      <Preview center className="lg:row-span-6">
        <ReleaseSteps />
      </Preview>
      <Preview center className="order-first min-h-80 overflow-hidden sm:col-span-2 lg:order-none lg:col-span-3 lg:row-span-6">
        <TitleSpecimen />
      </Preview>
      <Preview center className="lg:row-span-2">
        <InvoiceCheckboxes />
      </Preview>
      <Preview center className="lg:row-span-4">
        <AvatarGroup>
          {["MR", "JO", "AK", "SL"].map((initials) => (
            <Avatar key={initials} size="lg">
              <AvatarFallback>{initials}</AvatarFallback>
            </Avatar>
          ))}
          <AvatarGroupCount>+5</AvatarGroupCount>
        </AvatarGroup>
      </Preview>
      <Preview center className="lg:row-span-4">
        <SquircleCompare />
      </Preview>
      <Preview center className="lg:col-span-2 lg:row-span-4">
        <DigestMenu />
      </Preview>
      <Preview center className="lg:col-span-2 lg:row-span-4">
        <LogoMeasure />
      </Preview>
    </section>
  )
}

function WorkspaceField() {
  const id = React.useId()
  return (
    <Field className="max-w-xs">
      <FieldLabel htmlFor={id}>Workspace name</FieldLabel>
      <Input id={id} name="workspace" placeholder="Halcyon Records" autoComplete="organization" />
    </Field>
  )
}

function TitleSpecimen() {
  return (
    <div className="flex flex-col items-center gap-6 py-10 text-center">
      <h1 id="overview-title" className="flex flex-col text-5xl leading-[1.05] tracking-tight text-title sm:text-6xl xl:text-7xl">
        {["Nafiz", "Design System"].map((line) => (
          <span key={line} className="relative">
            <span aria-hidden="true" className="absolute -inset-x-[100vw] top-[0.2em] bottom-[0.14em] border-y border-dashed border-border bg-chip/30" />
            <span className="relative">{line}</span>
          </span>
        ))}
      </h1>
      <p className="max-w-[36ch] text-base text-pretty text-muted-foreground sm:text-sm">
        Components, tokens and patterns for quiet, dense product screens.
      </p>
    </div>
  )
}

/* The tooltip shows while its word is fully on screen, so the font is named without a hover. */
function TypeSpecimen() {
  const ref = React.useRef<HTMLSpanElement>(null)
  const [open, setOpen] = React.useState(false)

  React.useEffect(() => {
    const node = ref.current
    if (!node) return
    const root = node.closest<HTMLElement>("[data-slot=scroll-area-viewport]")
    const observer = new IntersectionObserver(([entry]) => setOpen(Boolean(entry?.isIntersecting)), {
      root,
      threshold: 1,
      rootMargin: "-48px 0px 0px 0px",
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  return (
    <p className="max-w-full text-center text-2xl tracking-tight text-pretty">
      Every pixel earns its{" "}
      <Tooltip open={open} onOpenChange={setOpen}>
        <TooltipTrigger
          render={
            <span ref={ref} tabIndex={0} className="rounded-sm bg-chip px-0.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/25" />
          }
        >
          place
        </TooltipTrigger>
        <TooltipContent>
          <span className="text-background/60">Font family</span> Allo 550
        </TooltipContent>
      </Tooltip>{" "}
      on the screen
    </p>
  )
}

function formatElapsed(total: number) {
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return minutes ? minutes + "m " + seconds + "s" : seconds + "s"
}

function ElapsedTrace() {
  const [elapsed, setElapsed] = React.useState(107)

  React.useEffect(() => {
    const timer = setInterval(() => setElapsed((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [])

  return (
    <Trace className="w-fit max-w-full">
      <TraceLine status="running" className="gap-3 rounded-full bg-background px-3.5 py-1.5 ring-1 ring-border">
        <TraceTitle>Reconciling payouts</TraceTitle>
        <TraceDescription>{formatElapsed(elapsed)}</TraceDescription>
      </TraceLine>
    </Trace>
  )
}

const releaseSteps = [
  { title: "Masters uploaded", note: "6 tracks, 24-bit WAV", state: "done" },
  { title: "Loudness check", note: "−14 LUFS, passed", state: "done" },
  { title: "Artwork review", note: "Waiting on the label", state: "current" },
  { title: "Store delivery", note: "Spotify, Apple Music, Bandcamp", state: "todo" },
  { title: "Release day", note: "Friday, March 6", state: "todo" },
] as const

function ReleaseSteps() {
  return (
    <ol aria-label="Release progress" className="flex flex-col">
      {releaseSteps.map((step, index) => (
        <li key={step.title} aria-current={step.state === "current" ? "step" : undefined} className="flex gap-3">
          <div className="flex flex-col items-center">
            <span
              className={cn(
                "mt-1.5 size-2 shrink-0 rounded-full",
                step.state === "done" && "bg-primary",
                step.state === "current" && "bg-primary ring-4 ring-primary/15",
                step.state === "todo" && "bg-chip ring-1 ring-border"
              )}
            />
            {index < releaseSteps.length - 1 ? (
              <span className={cn("my-1.5 min-h-7 w-px flex-1", step.state === "done" ? "bg-primary" : "bg-border")} />
            ) : null}
          </div>
          <div className="flex min-w-0 flex-col gap-0.5 pb-5">
            <p className={cn("text-sm", step.state === "todo" && "text-muted-foreground")}>{step.title}</p>
            <p className="text-xs text-faint">{step.note}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}

function InvoiceCheckboxes() {
  const id = React.useId()
  return (
    <FieldGroup className="w-40 gap-3">
      <Field orientation="horizontal">
        <Checkbox id={id + "-renew"} name="auto-renew" defaultChecked />
        <FieldLabel htmlFor={id + "-renew"}>Auto-renew plan</FieldLabel>
      </Field>
      <Field orientation="horizontal">
        <Checkbox id={id + "-paper"} name="paper-invoices" />
        <FieldLabel htmlFor={id + "-paper"}>Paper invoices</FieldLabel>
      </Field>
    </FieldGroup>
  )
}

function SquircleCompare() {
  return (
    <div className="flex gap-4">
      <figure className="flex flex-col items-center gap-2">
        <div className="size-20 rounded-3xl bg-primary" />
        <figcaption className="text-xs text-faint">Squircle</figcaption>
      </figure>
      <figure className="flex flex-col items-center gap-2">
        <div className="corner-round size-20 rounded-3xl bg-chip ring-1 ring-border ring-inset" />
        <figcaption className="text-xs text-faint">Round</figcaption>
      </figure>
    </div>
  )
}

const digestOptions = [
  { value: "daily", label: "Daily", key: "D" },
  { value: "weekly", label: "Weekly", key: "W" },
  { value: "monthly", label: "Monthly", key: "M" },
]

/* A dropdown menu drawn open in place: same surface and rows, no trigger. */
function DigestMenu() {
  const [digest, setDigest] = React.useState("monthly")
  const id = React.useId()
  const row = "flex w-full items-center gap-1.5 rounded-md px-1.5 py-1 text-sm outline-none select-none hover:bg-accent focus-visible:bg-accent"

  return (
    <div className="flex w-60 flex-col rounded-lg bg-popover p-1 text-popover-foreground shadow-float ring-1 ring-foreground/10">
      <p className="px-1.5 py-1 text-xs text-muted-foreground">Spending digest</p>
      <div role="radiogroup" aria-label="Spending digest" className="flex flex-col">
        {digestOptions.map((option) => (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={digest === option.value}
            onClick={() => setDigest(option.value)}
            className={row}
          >
            <span className="flex size-4 items-center justify-center">
              {digest === option.value ? <CheckIcon className="size-4" /> : null}
            </span>
            {option.label}
            <Kbd className="ml-auto">{option.key}</Kbd>
          </button>
        ))}
      </div>
      <div className="-mx-1 my-1 h-px bg-border" />
      <label htmlFor={id + "-weekends"} className={cn(row, "py-1.5 pl-7")}>
        Include weekends
        <Switch id={id + "-weekends"} size="sm" className="ml-auto" />
      </label>
      <label htmlFor={id + "-pending"} className={cn(row, "py-1.5 pl-7")}>
        Show pending charges
        <Switch id={id + "-pending"} size="sm" className="ml-auto" defaultChecked />
      </label>
    </div>
  )
}

function LogoMeasure() {
  return (
    <figure className="flex items-center gap-3">
      <div className="relative size-28 text-title">
        <span aria-hidden="true" className="absolute -inset-px border border-dashed border-border" />
        <Logo title="Nafiz logo" className="relative size-full" />
      </div>
      <div aria-hidden="true" className="flex h-28 items-center gap-1.5 text-muted-foreground">
        <div className="flex h-full flex-col items-center">
          <span className="h-px w-2 bg-current" />
          <span className="w-px flex-1 bg-current" />
          <span className="h-px w-2 bg-current" />
        </div>
        <span className="font-mono text-xs text-faint">112px</span>
      </div>
      <figcaption className="sr-only">The logo at 112 pixels square</figcaption>
    </figure>
  )
}

/* --------------------------------------------------------------- examples */

const currencies = {
  eur: "EUR — Euro",
  usd: "USD — US dollar",
  gbp: "GBP — Pound sterling",
  jpy: "JPY — Japanese yen",
}

const euro = new Intl.NumberFormat("en-GB", { style: "currency", currency: "EUR", maximumFractionDigits: 0 })
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" })

function PayoutRulesCard() {
  const id = React.useId()
  const [minimum, setMinimum] = React.useState(750)

  return (
    <Card>
      <CardHeader>
        <CardTitle>Payout rules</CardTitle>
        <CardDescription>Hold royalties until they reach a minimum, then pay out on the 1st.</CardDescription>
        <CardAction>
          <Button variant="ghost" size="icon-sm" aria-label="Close payout rules">
            <XIcon />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor={id + "-currency"}>Payout currency</FieldLabel>
            <Select name="currency" items={currencies} defaultValue="eur">
              <SelectTrigger id={id + "-currency"} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {Object.entries(currencies).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </Field>
          <Field>
            <div className="flex items-baseline justify-between gap-3">
              <FieldLabel id={id + "-minimum"}>Minimum payout</FieldLabel>
              <span className="text-2xl tracking-tight tabular-nums">{euro.format(minimum)}</span>
            </div>
            <Slider
              aria-labelledby={id + "-minimum"}
              value={minimum}
              onValueChange={(value) => setMinimum(Array.isArray(value) ? (value[0] ?? 0) : value)}
              min={50}
              max={5000}
              step={50}
            />
            <div className="flex justify-between text-xs text-faint tabular-nums">
              <span>€50 min</span>
              <span>€5,000 max</span>
            </div>
          </Field>
          <Field>
            <FieldLabel htmlFor={id + "-note"}>Note for finance</FieldLabel>
            <Textarea id={id + "-note"} name="note" placeholder="Anything finance should know about this payout…" className="min-h-20" />
          </Field>
        </FieldGroup>
      </CardContent>
      <CardFooter>
        <Button className="w-full">Save rules</Button>
      </CardFooter>
    </Card>
  )
}

const streams = [
  { month: "Jun", plays: 142 },
  { month: "Jul", plays: 168 },
  { month: "Aug", plays: 151 },
  { month: "Sep", plays: 203 },
  { month: "Oct", plays: 247 },
  { month: "Nov", plays: 281 },
]

const streamsConfig = {
  plays: { label: "Plays (k)", color: "var(--chart-4)" },
} satisfies ChartConfig

function StreamsChartCard() {
  return (
    <Card>
      <CardHeader>
        <CardDescription>Streams, last 6 months</CardDescription>
        <CardTitle className="text-3xl tracking-tight tabular-nums">1.19M</CardTitle>
        <CardAction>
          <Badge variant="secondary">+18%</Badge>
        </CardAction>
      </CardHeader>
      <CardContent>
        <ChartContainer config={streamsConfig} className="aspect-auto h-44 w-full">
          <BarChart data={streams} accessibilityLayer margin={{ left: 0, right: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="month" tickLine={false} axisLine={false} tickMargin={8} />
            <ChartTooltip cursor={false} content={<ChartTooltipContent hideLabel />} />
            <Bar dataKey="plays" fill="var(--color-plays)" radius={4} isAnimationActive={false} />
          </BarChart>
        </ChartContainer>
      </CardContent>
      <CardFooter className="text-sm text-muted-foreground">October’s playlist add carried into November.</CardFooter>
    </Card>
  )
}

const workspaceLinks = [
  { label: "Overview", icon: HouseIcon },
  { label: "Releases", icon: LayersIcon },
  { label: "Royalties", icon: PieChartIcon },
  { label: "Payouts", icon: CreditCardIcon },
]

const accountLinks = [
  { label: "Profile", icon: UserIcon },
  { label: "Billing", icon: FileIcon },
  { label: "Notifications", icon: BellIcon },
  { label: "Preferences", icon: SettingsIcon },
]

function NavList({ label, links, defaultActive }: { label: string; links: typeof workspaceLinks; defaultActive: string }) {
  const [active, setActive] = React.useState(defaultActive)
  return (
    <nav aria-label={label} className="flex min-w-0 flex-col gap-0.5">
      <p className="px-2 pb-1 text-xs text-faint">{label}</p>
      {links.map(({ label: linkLabel, icon: Icon }) => (
        <Button
          key={linkLabel}
          variant="ghost"
          aria-current={active === linkLabel ? "page" : undefined}
          onClick={() => setActive(linkLabel)}
          className="justify-start text-muted-foreground aria-[current=page]:bg-chip aria-[current=page]:text-foreground"
        >
          <Icon data-icon="inline-start" />
          <span className="truncate">{linkLabel}</span>
        </Button>
      ))}
    </nav>
  )
}

function WorkspaceNavCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Halcyon Records</CardTitle>
        <CardDescription>Label plan, 6 of 10 seats used</CardDescription>
      </CardHeader>
      <CardContent className="grid grid-cols-2 gap-3">
        <NavList label="Workspace" links={workspaceLinks} defaultActive="Overview" />
        <NavList label="Account" links={accountLinks} defaultActive="Billing" />
      </CardContent>
    </Card>
  )
}

const transactions = [
  { name: "Lumen Labs", detail: "Client payment · Today", amount: 6800, icon: SendIcon },
  { name: "Figma", detail: "Software · Yesterday", amount: -45, icon: BoxIcon },
  { name: "Hetzner Cloud", detail: "Infrastructure · Nov 24", amount: -212.48, icon: TerminalIcon },
  { name: "Ferro Studio rental", detail: "Recording · Nov 22", amount: -380, icon: TagIcon },
  { name: "Train to Lisbon", detail: "Travel · Nov 21", amount: -62.1, icon: CreditCardIcon },
]

function TransactionsCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent transactions</CardTitle>
        <CardDescription>Business account, last 7 days.</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm">
            View all
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col divide-y divide-border">
          {transactions.map(({ name, detail, amount, icon: Icon }) => (
            <li key={name} className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-chip text-muted-foreground">
                <Icon className="size-4" />
              </span>
              <div className="flex min-w-0 flex-1 flex-col">
                <p className="truncate text-sm">{name}</p>
                <p className="truncate text-sm text-muted-foreground">{detail}</p>
              </div>
              <span className={cn("shrink-0 text-sm tabular-nums", amount < 0 && "text-muted-foreground")}>
                {amount > 0 ? "+" : "−"}
                {usd.format(Math.abs(amount))}
              </span>
              <DropdownMenu>
                <DropdownMenuTrigger
                  render={<Button variant="ghost" size="icon-sm" aria-label={"Actions for " + name} className="-mr-1.5" />}
                >
                  <MoreHorizontalIcon />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-40">
                  <DropdownMenuGroup>
                    <DropdownMenuItem>
                      <DownloadIcon />
                      Download receipt
                    </DropdownMenuItem>
                    <DropdownMenuItem>
                      <TagIcon />
                      Recategorise
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem variant="destructive">
                      <XIcon />
                      Dispute charge
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

const goals = [
  { label: "Monthly listeners", value: 182400, target: 250000 },
  { label: "Pre-saves", value: 4120, target: 10000 },
]

function ReleaseGoalsCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Release goals</CardTitle>
        <CardDescription>Targets for the spring EP, “Low Tide”.</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm">
            <PlusIcon data-icon="inline-start" />
            New goal
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {goals.map((goal) => {
          const percent = Math.round((goal.value / goal.target) * 100)
          return (
            <div key={goal.label} className="flex flex-col gap-3 rounded-lg bg-panel p-3 ring-1 ring-border/50 ring-inset">
              <div className="flex flex-col gap-0.5">
                <p className="text-xs text-muted-foreground">{goal.label}</p>
                <p className="text-3xl tracking-tight tabular-nums">{goal.value.toLocaleString("en-US")}</p>
              </div>
              <Progress value={percent} aria-label={goal.label + " progress"} />
              <div className="flex justify-between text-sm text-muted-foreground tabular-nums">
                <span>{percent}% of goal</span>
                <span>{goal.target.toLocaleString("en-US")}</span>
              </div>
            </div>
          )
        })}
      </CardContent>
      <CardFooter className="text-sm text-muted-foreground">Pre-saves lag; the single drops on the 14th.</CardFooter>
    </Card>
  )
}

const payoutSettings = [
  { title: "Payout schedule", description: "Monthly on the 1st. Switch to weekly or on demand.", icon: HistoryIcon },
  { title: "Tax documents", description: "W-8BEN on file until December 2027.", icon: FileIcon },
  { title: "Bank accounts", description: "Two linked, Main checking is the default.", icon: CreditCardIcon },
]

function PayoutSettingsCard() {
  return (
    <Card>
      <CardHeader>
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem>
              <BreadcrumbLink render={<button type="button" />}>Settings</BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbEllipsis />
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbPage>Payouts</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <CardTitle className="pt-2">Payouts</CardTitle>
        <CardDescription>Where your royalties go and when.</CardDescription>
      </CardHeader>
      <CardContent>
        <ItemGroup className="gap-1.5">
          {payoutSettings.map(({ title, description, icon: Icon }) => (
            <Item key={title} variant="muted" render={<button type="button" />} className="text-left">
              <ItemMedia variant="icon">
                <Icon />
              </ItemMedia>
              <ItemContent>
                <ItemTitle>{title}</ItemTitle>
                <ItemDescription>{description}</ItemDescription>
              </ItemContent>
              <ItemActions>
                <ChevronRightIcon className="size-4 text-muted-foreground" />
              </ItemActions>
            </Item>
          ))}
        </ItemGroup>
      </CardContent>
    </Card>
  )
}

const billingAccounts = {
  ops: "Operations (··4421)",
  main: "Main checking (··8402)",
}

function TopUpCard() {
  const id = React.useId()
  const [amount, setAmount] = React.useState("1200")
  const value = Number.parseFloat(amount.replace(/,/g, "")) || 0
  const bonus = value >= 1000 ? value * 0.05 : 0

  return (
    <Card>
      <CardHeader>
        <CardTitle>Top up render credits</CardTitle>
        <CardDescription>Prepay GPU hours for the render farm.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor={id + "-amount"}>Amount</FieldLabel>
            <InputGroup>
              <InputGroupAddon>
                <InputGroupText>$</InputGroupText>
              </InputGroupAddon>
              <InputGroupInput
                id={id + "-amount"}
                name="amount"
                inputMode="decimal"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                className="tabular-nums"
              />
              <InputGroupAddon align="inline-end">
                <InputGroupText>USD</InputGroupText>
              </InputGroupAddon>
            </InputGroup>
            <FieldDescription>Top-ups of $1,000 or more earn 5% extra.</FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor={id + "-account"}>Pay from</FieldLabel>
            <Select name="account" items={billingAccounts} defaultValue="ops">
              <SelectTrigger id={id + "-account"} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {Object.entries(billingAccounts).map(([key, label]) => (
                    <SelectItem key={key} value={key}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </Field>
        </FieldGroup>
        <dl className="flex flex-col gap-1.5 rounded-lg bg-panel p-3 text-sm ring-1 ring-border/50 ring-inset">
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">Credits</dt>
            <dd className="tabular-nums">{usd.format(value)}</dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">Bonus</dt>
            <dd className="tabular-nums">+{usd.format(bonus)}</dd>
          </div>
          <div className="mt-1.5 flex justify-between gap-3 border-t border-border pt-2.5">
            <dt>Total due</dt>
            <dd className="tabular-nums">{usd.format(value)}</dd>
          </div>
        </dl>
      </CardContent>
      <CardFooter>
        <Button className="w-full" disabled={value <= 0}>
          Review top-up
        </Button>
      </CardFooter>
    </Card>
  )
}

const roles = {
  owner: "Owner",
  editor: "Editor",
  viewer: "Viewer",
}

const members = [
  { name: "Maya Rahman", email: "maya@halcyon.fm", initials: "MR", role: "owner" },
  { name: "Jonas Okafor", email: "jonas@halcyon.fm", initials: "JO", role: "editor" },
  { name: "Aiko Kimura", email: "aiko@halcyon.fm", initials: "AK", role: "editor" },
  { name: "Sol Lindqvist", email: "sol@lindqvist.audio", initials: "SL", role: "viewer" },
]

function TeamCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Team</CardTitle>
        <CardDescription>Who can manage releases and payouts.</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm">
            <UsersIcon data-icon="inline-start" />
            Invite
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col gap-3.5">
          {members.map((member) => (
            <li key={member.email} className="flex items-center gap-3">
              <Avatar>
                <AvatarFallback>{member.initials}</AvatarFallback>
              </Avatar>
              <div className="flex min-w-0 flex-1 flex-col">
                <p className="truncate text-sm">{member.name}</p>
                <p className="truncate text-sm text-muted-foreground">{member.email}</p>
              </div>
              <Select items={roles} defaultValue={member.role}>
                <SelectTrigger size="sm" aria-label={"Role for " + member.name} className="w-24">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent align="end">
                  <SelectGroup>
                    {Object.entries(roles).map(([value, label]) => (
                      <SelectItem key={value} value={value}>
                        {label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

const deploySteps = [
  { title: "Build image", time: "48s", status: "done" },
  { title: "Run migrations", time: "12s", status: "done" },
  { title: "Shift 10% of traffic", time: "1m 03s", status: "running" },
  { title: "Shift all traffic", time: "", status: "pending" },
] as const

function DeployCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Deploy #2817</CardTitle>
        <CardDescription>payments-api to production, eu-west.</CardDescription>
        <CardAction>
          <Badge variant="secondary">Canary</Badge>
        </CardAction>
      </CardHeader>
      <CardContent>
        <Trace>
          {deploySteps.map((step) => (
            <TraceLine key={step.title} status={step.status === "done" ? undefined : step.status}>
              <TraceIcon>{step.status === "done" ? <CheckIcon /> : <ArrowRightIcon />}</TraceIcon>
              <TraceTitle>{step.title}</TraceTitle>
              {step.time ? <TraceDescription>{step.time}</TraceDescription> : null}
            </TraceLine>
          ))}
        </Trace>
      </CardContent>
      <CardFooter className="gap-2">
        <Button variant="outline" size="sm">
          View logs
        </Button>
        <Button variant="destructive" size="sm" className="ml-auto">
          Roll back
        </Button>
      </CardFooter>
    </Card>
  )
}

/* ------------------------------------------------------------------ more examples */

function SecurityCard() {
  const id = React.useId()
  const [email, setEmail] = React.useState("ines@halcyon.fm")
  return (
    <Card>
      <CardHeader>
        <CardTitle>Sign-in and security</CardTitle>
        <CardDescription>Change the email and password you sign in with.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor={id + "-email"}>Email</FieldLabel>
            <Input id={id + "-email"} type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" />
          </Field>
          <Field>
            <FieldLabel htmlFor={id + "-password"}>Current password</FieldLabel>
            <Input id={id + "-password"} type="password" placeholder="••••••••••" autoComplete="current-password" />
          </Field>
          <Button>
            <BadgeCheckIcon data-icon="inline-start" />
            Update credentials
          </Button>
        </FieldGroup>
        <Item variant="muted">
          <ItemMedia variant="icon" className="text-destructive">
            <TriangleAlertIcon />
          </ItemMedia>
          <ItemContent>
            <ItemTitle>Close workspace</ItemTitle>
            <ItemDescription>Archives every release and stops payouts.</ItemDescription>
          </ItemContent>
          <ItemActions>
            <Button variant="destructive" size="sm">
              Close
            </Button>
          </ItemActions>
        </Item>
      </CardContent>
    </Card>
  )
}

function BalanceCard() {
  return (
    <Card>
      <CardHeader>
        <CardDescription>Royalty balance</CardDescription>
        <CardTitle className="text-3xl tracking-tight tabular-nums">€12,940.18</CardTitle>
        <CardAction>
          <Badge variant="secondary">EUR</Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="text-sm text-muted-foreground tabular-nums">€2,410.06 clears on 1 December</CardContent>
    </Card>
  )
}

const yearly = [
  { month: "J", hours: 41 },
  { month: "F", hours: 52 },
  { month: "M", hours: 38 },
  { month: "A", hours: 61 },
  { month: "M", hours: 47 },
  { month: "J", hours: 55 },
  { month: "J", hours: 29 },
  { month: "A", hours: 22 },
  { month: "S", hours: 58 },
  { month: "O", hours: 66 },
  { month: "N", hours: 49 },
  { month: "D", hours: 35 },
]

const yearlyConfig = { hours: { label: "Studio hours", color: "var(--chart-4)" } } satisfies ChartConfig

function StudioHoursCard() {
  return (
    <Card>
      <CardHeader>
        <CardDescription>Studio hours, 2026</CardDescription>
        <CardTitle className="text-2xl tracking-tight tabular-nums">573 h</CardTitle>
      </CardHeader>
      <CardContent>
        <ChartContainer config={yearlyConfig} className="aspect-auto h-24 w-full">
          <BarChart data={yearly} accessibilityLayer margin={{ left: 0, right: 0, top: 4 }}>
            <XAxis dataKey="month" tickLine={false} axisLine={false} tickMargin={6} interval={0} />
            <ChartTooltip cursor={false} content={<ChartTooltipContent hideLabel />} />
            <Bar dataKey="hours" fill="var(--color-hours)" radius={3} isAnimationActive={false} />
          </BarChart>
        </ChartContainer>
      </CardContent>
    </Card>
  )
}

const accounts = {
  main: "Main account (··8402)",
  savings: "Tax reserve (··1197)",
  label: "Label float (··3310)",
}

function TransferCard() {
  const id = React.useId()
  const [amount, setAmount] = React.useState("1,200.00")
  return (
    <Card>
      <CardHeader>
        <CardTitle>Move money</CardTitle>
        <CardDescription>Between your own accounts, instantly.</CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor={id + "-amount"}>Amount</FieldLabel>
            <InputGroup>
              <InputGroupAddon>
                <InputGroupText>€</InputGroupText>
              </InputGroupAddon>
              <InputGroupInput
                id={id + "-amount"}
                inputMode="decimal"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                className="tabular-nums"
              />
            </InputGroup>
          </Field>
          {(
            [
              ["from", "From", "main"],
              ["to", "To", "savings"],
            ] as const
          ).map(([key, label, initial]) => (
            <Field key={key}>
              <FieldLabel htmlFor={id + "-" + key}>{label}</FieldLabel>
              <Select name={key} items={accounts} defaultValue={initial}>
                <SelectTrigger id={id + "-" + key} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {Object.entries(accounts).map(([value, text]) => (
                      <SelectItem key={value} value={value}>
                        {text}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>
          ))}
        </FieldGroup>
      </CardContent>
      <CardFooter>
        <Button className="w-full">
          Transfer
          <ArrowRightIcon data-icon="inline-end" />
        </Button>
      </CardFooter>
    </Card>
  )
}

const alerts = [
  { key: "payouts", title: "Payouts", description: "When money leaves or lands.", on: true },
  { key: "releases", title: "Release status", description: "Delivery, takedowns and store errors.", on: true },
  { key: "digest", title: "Weekly digest", description: "Streams and top tracks every Monday.", on: false },
]

function NotificationsCard() {
  const id = React.useId()
  return (
    <Card>
      <CardHeader>
        <CardTitle>Notifications</CardTitle>
        <CardDescription>Email only; nothing is ever sent at night.</CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          {alerts.map((alert) => (
            <Field key={alert.key} orientation="horizontal">
              <div className="flex flex-1 flex-col gap-0.5">
                <FieldLabel htmlFor={id + alert.key}>{alert.title}</FieldLabel>
                <FieldDescription>{alert.description}</FieldDescription>
              </div>
              <Switch id={id + alert.key} defaultChecked={alert.on} />
            </Field>
          ))}
        </FieldGroup>
      </CardContent>
    </Card>
  )
}

function SessionBookingCard() {
  const [date, setDate] = React.useState<Date | undefined>(() => {
    const d = new Date()
    d.setDate(d.getDate() + 3)
    return d
  })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Book a mixing session</CardTitle>
        <CardDescription>
          {date ? date.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }) : "Pick a day"}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex justify-center">
        <Calendar mode="single" selected={date} onSelect={setDate} className="p-0" />
      </CardContent>
      <CardFooter className="gap-2">
        <Button variant="outline" className="flex-1">
          <ArrowDownIcon data-icon="inline-start" />
          Add to calendar
        </Button>
        <Button className="flex-1">Book</Button>
      </CardFooter>
    </Card>
  )
}

const galleryColumns: { width: string; cards: React.ComponentType[] }[] = [
  { width: "w-[21rem]", cards: [StreamsChartCard, BalanceCard, WorkspaceNavCard, KpiCard] },
  { width: "w-[22rem]", cards: [PayoutRulesCard, TopUpCard, ProfileCard] },
  { width: "w-[30rem]", cards: [ReleaseGoalsCard, TransactionsCard, StatementCard] },
  { width: "w-[22rem]", cards: [PayoutSettingsCard, SecurityCard, AlertsCard] },
  { width: "w-[21rem]", cards: [StudioHoursCard, TransferCard, TeamCard, GenresCard] },
  { width: "w-[22rem]", cards: [NotificationsCard, SessionBookingCard, DeployCard, DoneCard] },
  { width: "w-[22rem]", cards: [InviteCard, StatusCard, ShortcutsCard, NoInvoicesCard] },
  { width: "w-[21rem]", cards: [PricingCard, TwoFactorCard, ActivityCard, EqCard] },
  { width: "w-[24rem]", cards: [AssistantCard, ChecklistCard, SearchCard] },
  { width: "w-[22rem]", cards: [UsageCard, SplitsCard, PayoutMethodCard, LoadingCard] },
  { width: "w-[22rem]", cards: [FeedbackCard, UploadsCard, ReleasesPageCard] },
  { width: "w-[22rem]", cards: [FaqCard, LyricsCard] },
]

/* ------------------------------------------------------------------ examples, second set */

const inviteRoles = { editor: "Editor", viewer: "Viewer", owner: "Owner" }

function InviteCard() {
  const id = React.useId()
  const [email, setEmail] = React.useState("")
  const pending = [
    ["leo@northfold.studio", "Editor"],
    ["accounts@halcyon.fm", "Viewer"],
  ]
  return (
    <Card>
      <CardHeader>
        <CardTitle>Invite to Halcyon</CardTitle>
        <CardDescription>Invites expire after 7 days.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <Field>
          <FieldLabel htmlFor={id}>Email address</FieldLabel>
          <div className="flex gap-2">
            <InputGroup className="flex-1">
              <InputGroupAddon>
                <MailIcon />
              </InputGroupAddon>
              <InputGroupInput
                id={id}
                type="email"
                placeholder="name@company.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </InputGroup>
            <Select name="role" items={inviteRoles} defaultValue="editor">
              <SelectTrigger aria-label="Role" className="w-26">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {Object.entries(inviteRoles).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
        </Field>
        <ItemGroup className="gap-1">
          <p className="text-xs text-faint">Pending</p>
          {pending.map(([address, role]) => (
            <Item key={address} size="sm" className="px-0">
              <ItemContent>
                <ItemTitle className="truncate">{address}</ItemTitle>
                <ItemDescription>{role}</ItemDescription>
              </ItemContent>
              <ItemActions>
                <Button variant="ghost" size="sm">
                  Resend
                </Button>
              </ItemActions>
            </Item>
          ))}
        </ItemGroup>
      </CardContent>
      <CardFooter>
        <Button className="w-full" disabled={!email.includes("@")}>
          Send invite
        </Button>
      </CardFooter>
    </Card>
  )
}

const usage = [
  { label: "Storage", value: 68, detail: "136 of 200 GB" },
  { label: "Seats", value: 60, detail: "6 of 10" },
  { label: "Render minutes", value: 91, detail: "2,730 of 3,000" },
]

function UsageCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Label plan</CardTitle>
        <CardDescription>Resets on 1 December.</CardDescription>
        <CardAction>
          <Badge variant="secondary">Annual</Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {usage.map((row) => (
          <div key={row.label} className="flex flex-col gap-1.5">
            <Progress value={row.value}>
              <ProgressLabel>{row.label}</ProgressLabel>
              <ProgressValue />
            </Progress>
            <p className="text-xs text-faint tabular-nums">{row.detail}</p>
          </div>
        ))}
      </CardContent>
      <CardFooter className="gap-2">
        <Button variant="outline" className="flex-1">
          Compare plans
        </Button>
        <Button className="flex-1">
          <BoltIcon data-icon="inline-start" />
          Upgrade
        </Button>
      </CardFooter>
    </Card>
  )
}

function TwoFactorCard() {
  const id = React.useId()
  const [code, setCode] = React.useState("")
  return (
    <Card>
      <CardHeader>
        <CardTitle>Confirm it’s you</CardTitle>
        <CardDescription>Enter the 6-digit code from your authenticator app.</CardDescription>
      </CardHeader>
      <CardContent>
        <Field className="items-center">
          <FieldLabel htmlFor={id} className="sr-only">
            Verification code
          </FieldLabel>
          <InputOTP id={id} name="otp" maxLength={6} value={code} onChange={setCode}>
            <InputOTPGroup>
              <InputOTPSlot index={0} />
              <InputOTPSlot index={1} />
              <InputOTPSlot index={2} />
            </InputOTPGroup>
            <InputOTPSeparator />
            <InputOTPGroup>
              <InputOTPSlot index={3} />
              <InputOTPSlot index={4} />
              <InputOTPSlot index={5} />
            </InputOTPGroup>
          </InputOTP>
          <FieldDescription className="text-center">Lost your device? Use a recovery code.</FieldDescription>
        </Field>
      </CardContent>
      <CardFooter>
        <Button className="w-full" disabled={code.length < 6}>
          <BadgeCheckIcon data-icon="inline-start" />
          Verify
        </Button>
      </CardFooter>
    </Card>
  )
}

const tiers = {
  monthly: { price: "€24", note: "per seat, billed monthly" },
  yearly: { price: "€19", note: "per seat, billed yearly" },
}

function PricingCard() {
  const [period, setPeriod] = React.useState<keyof typeof tiers>("yearly")
  const tier = tiers[period]
  return (
    <Card>
      <CardHeader>
        <CardTitle>Studio</CardTitle>
        <CardDescription>For labels shipping every week.</CardDescription>
        <CardAction>
          <ToggleGroup
            variant="outline"
            size="sm"
            spacing={0}
            value={[period]}
            onValueChange={(value: string[]) => value[0] && setPeriod(value[0] as keyof typeof tiers)}
            aria-label="Billing period"
          >
            <ToggleGroupItem value="monthly">Monthly</ToggleGroupItem>
            <ToggleGroupItem value="yearly">Yearly</ToggleGroupItem>
          </ToggleGroup>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex items-baseline gap-2">
          <span className="text-4xl tracking-tight tabular-nums">{tier.price}</span>
          <span className="text-sm text-muted-foreground">{tier.note}</span>
        </div>
        <ul role="list" className="flex flex-col gap-2">
          {["Unlimited releases", "Split payouts to 12 collaborators", "Stems and lossless delivery", "Priority store support"].map((feature) => (
            <li key={feature} className="flex items-center gap-2 text-sm">
              <CheckIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
              {feature}
            </li>
          ))}
        </ul>
      </CardContent>
      <CardFooter>
        <Button className="w-full">Start 14-day trial</Button>
      </CardFooter>
    </Card>
  )
}

const checklistItems = [
  { key: "masters", label: "Masters approved", done: true },
  { key: "artwork", label: "Artwork at 3000 × 3000", done: true },
  { key: "isrc", label: "ISRC codes assigned", done: true },
  { key: "credits", label: "Credits and splits signed", done: false },
  { key: "pitch", label: "Editorial pitch sent", done: false },
]

function ChecklistCard() {
  const id = React.useId()
  const [done, setDone] = React.useState(() => new Set(checklistItems.filter((i) => i.done).map((i) => i.key)))
  const toggle = (key: string, checked: boolean) =>
    setDone((prev) => {
      const next = new Set(prev)
      if (checked) next.add(key)
      else next.delete(key)
      return next
    })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Release checklist</CardTitle>
        <CardDescription>“Low Tide” EP, out 6 March.</CardDescription>
        <CardAction>
          <span className="text-sm text-muted-foreground tabular-nums">
            {done.size}/{checklistItems.length}
          </span>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <Progress value={(done.size / checklistItems.length) * 100} aria-label="Checklist progress" />
        <FieldGroup className="gap-3">
          {checklistItems.map((item) => (
            <Field key={item.key} orientation="horizontal">
              <Checkbox
                id={id + item.key}
                checked={done.has(item.key)}
                onCheckedChange={(checked) => toggle(item.key, checked === true)}
              />
              <FieldLabel htmlFor={id + item.key} className={cn(done.has(item.key) && "text-muted-foreground line-through")}>
                {item.label}
              </FieldLabel>
            </Field>
          ))}
        </FieldGroup>
      </CardContent>
    </Card>
  )
}

function FeedbackCard() {
  const id = React.useId()
  return (
    <Card>
      <CardHeader>
        <CardTitle>How did the mix land?</CardTitle>
        <CardDescription>Your notes go straight to the engineer.</CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          <FieldSet>
            <FieldLegend variant="label">Overall</FieldLegend>
            <RadioGroup name="verdict" defaultValue="tweaks">
              {[
                ["approve", "Approve as is"],
                ["tweaks", "Small tweaks"],
                ["remix", "Needs another pass"],
              ].map(([value, label]) => (
                <Field key={value} orientation="horizontal">
                  <RadioGroupItem value={value} id={id + value} />
                  <FieldLabel htmlFor={id + value}>{label}</FieldLabel>
                </Field>
              ))}
            </RadioGroup>
          </FieldSet>
          <Field>
            <FieldLabel htmlFor={id + "-notes"}>Notes</FieldLabel>
            <Textarea id={id + "-notes"} placeholder="Vocals a touch hot in the second chorus…" className="min-h-20" />
          </Field>
        </FieldGroup>
      </CardContent>
      <CardFooter className="justify-end gap-2">
        <Button variant="ghost">Skip</Button>
        <Button>Send notes</Button>
      </CardFooter>
    </Card>
  )
}

function AssistantCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Ask Halcyon</CardTitle>
        <CardDescription>Answers from your royalty statements.</CardDescription>
      </CardHeader>
      <CardContent>
        <MessageGroup>
          <Message align="end">
            <MessageContent>
              <Bubble>
                <BubbleContent>Why did Spotify drop in October?</BubbleContent>
              </Bubble>
            </MessageContent>
          </Message>
          <Message>
            <MessageAvatar className="size-7 text-muted-foreground">
              <BotIcon className="size-3.5" aria-hidden="true" />
            </MessageAvatar>
            <MessageContent>
              <Bubble variant="secondary">
                <BubbleContent>
                  Streams held steady; the per-stream rate fell 11% after the label’s new distribution deal took effect on
                  1 October.
                </BubbleContent>
              </Bubble>
              <MessageFooter className="gap-1">
                <Button variant="ghost" size="icon-xs" aria-label="Copy answer">
                  <CopyIcon />
                </Button>
                <Button variant="ghost" size="icon-xs" aria-label="Regenerate">
                  <RefreshIcon />
                </Button>
              </MessageFooter>
            </MessageContent>
          </Message>
        </MessageGroup>
      </CardContent>
      <CardFooter>
        <InputGroup>
          <InputGroupInput placeholder="Ask about payouts, splits, stores…" aria-label="Ask Halcyon" />
          <InputGroupAddon align="inline-end">
            <Button size="icon-xs" aria-label="Send">
              <SendIcon />
            </Button>
          </InputGroupAddon>
        </InputGroup>
      </CardFooter>
    </Card>
  )
}

function UploadsCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Stems</CardTitle>
        <CardDescription>WAV or AIFF, up to 2 GB each.</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm">
            <UploadIcon data-icon="inline-start" />
            Upload
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <Attachment className="w-full">
          <AttachmentMedia>
            <FileIcon />
          </AttachmentMedia>
          <AttachmentContent>
            <AttachmentTitle>low-tide_vocals.wav</AttachmentTitle>
            <AttachmentDescription>412 MB</AttachmentDescription>
          </AttachmentContent>
        </Attachment>
        <Attachment className="w-full" state="uploading">
          <AttachmentMedia>
            <Spinner />
          </AttachmentMedia>
          <AttachmentContent>
            <AttachmentTitle>low-tide_drums.wav</AttachmentTitle>
            <AttachmentDescription>Uploading, 38%</AttachmentDescription>
          </AttachmentContent>
        </Attachment>
        <Attachment className="w-full" state="error">
          <AttachmentMedia>
            <TriangleAlertIcon />
          </AttachmentMedia>
          <AttachmentContent>
            <AttachmentTitle>low-tide_bass.mp3</AttachmentTitle>
            <AttachmentDescription>MP3 isn’t accepted; export WAV.</AttachmentDescription>
          </AttachmentContent>
          <AttachmentActions>
            <AttachmentAction aria-label="Retry low-tide_bass.mp3">
              <RefreshIcon />
            </AttachmentAction>
          </AttachmentActions>
        </Attachment>
      </CardContent>
    </Card>
  )
}

const activity = [
  { who: "MR", name: "Maya Rahman", what: "approved the master for “Low Tide”", when: "2m" },
  { who: "JO", name: "Jonas Okafor", what: "changed the split on “Harbour” to 60/40", when: "1h" },
  { who: "AK", name: "Aiko Kimura", what: "uploaded artwork v3", when: "3h" },
  { who: "SL", name: "Sol Lindqvist", what: "left a note on the mix", when: "Yesterday" },
]

function ActivityCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Activity</CardTitle>
        <CardDescription>Everything that changed on the EP.</CardDescription>
      </CardHeader>
      <CardContent>
        <ItemGroup className="gap-3">
          {activity.map((entry) => (
            <div key={entry.name + entry.when} className="flex items-start gap-3">
              <Avatar size="sm">
                <AvatarFallback>{entry.who}</AvatarFallback>
              </Avatar>
              <p className="min-w-0 flex-1 text-sm text-pretty text-muted-foreground">
                <span className="text-foreground">{entry.name}</span> {entry.what}
              </p>
              <span className="shrink-0 text-xs text-faint tabular-nums">{entry.when}</span>
            </div>
          ))}
        </ItemGroup>
      </CardContent>
    </Card>
  )
}

const shortcuts: [string, string[]][] = [
  ["Search everything", ["⌘", "K"]],
  ["New release", ["N"]],
  ["Toggle sidebar", ["⌘", "B"]],
  ["Toggle theme", ["D"]],
  ["Go to payouts", ["G", "P"]],
]

function ShortcutsCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Keyboard shortcuts</CardTitle>
        <CardDescription>Faster than the mouse, once you know them.</CardDescription>
      </CardHeader>
      <CardContent>
        <ul role="list" className="flex flex-col">
          {shortcuts.map(([label, keys]) => (
            <li key={label} className="flex items-center justify-between gap-3 border-t border-border/60 py-2 text-sm first:border-t-0 first:pt-0 last:pb-0">
              <span>{label}</span>
              <span className="flex gap-1">
                {keys.map((key) => (
                  <Kbd key={key}>{key}</Kbd>
                ))}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

const uptime = Array.from({ length: 30 }, (_, i) => ({
  day: i + 1,
  uptime: [12, 19, 23].includes(i) ? 97.2 + (i % 3) * 0.6 : 99.9 + ((i * 7) % 10) / 100,
}))
const uptimeConfig = { uptime: { label: "Uptime %", color: "var(--chart-4)" } } satisfies ChartConfig

function StatusCard() {
  return (
    <Card>
      <CardHeader>
        <CardDescription>Delivery API, 30 days</CardDescription>
        <CardTitle className="text-3xl tracking-tight tabular-nums">99.87%</CardTitle>
        <CardAction>
          <Badge variant="secondary">
            <CheckIcon data-icon="inline-start" />
            Operational
          </Badge>
        </CardAction>
      </CardHeader>
      <CardContent>
        <ChartContainer config={uptimeConfig} className="aspect-auto h-20 w-full">
          <BarChart data={uptime} accessibilityLayer margin={{ left: 0, right: 0, top: 2, bottom: 0 }}>
            <YAxis hide domain={[96, 100]} />
            <ChartTooltip cursor={false} content={<ChartTooltipContent hideLabel />} />
            <Bar dataKey="uptime" fill="var(--color-uptime)" radius={2} isAnimationActive={false} />
          </BarChart>
        </ChartContainer>
      </CardContent>
      <CardFooter className="text-sm text-muted-foreground">Three short incidents, none over 12 minutes.</CardFooter>
    </Card>
  )
}

const splits = [
  { who: "MR", name: "Maya Rahman", role: "Artist", share: 50 },
  { who: "JO", name: "Jonas Okafor", role: "Producer", share: 30 },
  { who: "AK", name: "Aiko Kimura", role: "Writer", share: 20 },
]

function SplitsCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Harbour</CardTitle>
        <CardDescription>Single, released 14 November.</CardDescription>
      </CardHeader>
      <CardContent>
        <Tabs defaultValue="splits">
          <TabsList className="w-full">
            <TabsTrigger value="splits">Splits</TabsTrigger>
            <TabsTrigger value="stores">Stores</TabsTrigger>
          </TabsList>
          <TabsContent value="splits" className="flex flex-col gap-3 pt-2">
            {splits.map((s) => (
              <div key={s.name} className="flex items-center gap-3">
                <Avatar size="sm">
                  <AvatarFallback>{s.who}</AvatarFallback>
                </Avatar>
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-sm">{s.name}</span>
                  <span className="text-xs text-muted-foreground">{s.role}</span>
                </div>
                <span className="text-sm tabular-nums">{s.share}%</span>
              </div>
            ))}
          </TabsContent>
          <TabsContent value="stores" className="flex flex-col gap-2 pt-2 text-sm">
            {[
              ["Spotify", "Live"],
              ["Apple Music", "Live"],
              ["Bandcamp", "In review"],
            ].map(([store, state]) => (
              <div key={store} className="flex items-center justify-between">
                <span>{store}</span>
                <Badge variant={state === "Live" ? "secondary" : "outline"}>{state}</Badge>
              </div>
            ))}
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  )
}
