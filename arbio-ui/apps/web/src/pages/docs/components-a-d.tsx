import * as React from "react"
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Line, LineChart, XAxis, YAxis } from "recharts"

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@workspace/ui/components/accordion"
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogMedia,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@workspace/ui/components/alert-dialog"
import { AspectRatio } from "@workspace/ui/components/aspect-ratio"
import { Avatar, AvatarBadge, AvatarFallback, AvatarGroup, AvatarGroupCount } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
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
import { ButtonGroup, ButtonGroupSeparator, ButtonGroupText } from "@workspace/ui/components/button-group"
import { Calendar } from "@workspace/ui/components/calendar"
import { Card, CardAction, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Carousel, CarouselContent, CarouselItem, CarouselNext, CarouselPrevious, type CarouselApi } from "@workspace/ui/components/carousel"
import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@workspace/ui/components/chart"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockCopyButton,
  CodeBlockHeader,
  CodeBlockLine,
  CodeBlockTitle,
} from "@workspace/ui/components/code-block"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@workspace/ui/components/collapsible"
import {
  Combobox,
  ComboboxChip,
  ComboboxChips,
  ComboboxChipsInput,
  ComboboxCollection,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxInput,
  ComboboxItem,
  ComboboxLabel,
  ComboboxList,
  ComboboxValue,
  useComboboxAnchor,
} from "@workspace/ui/components/combobox"
import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@workspace/ui/components/command"
import {
  ContextMenu,
  ContextMenuCheckboxItem,
  ContextMenuContent,
  ContextMenuGroup,
  ContextMenuItem,
  ContextMenuLabel,
  ContextMenuRadioGroup,
  ContextMenuRadioItem,
  ContextMenuSeparator,
  ContextMenuShortcut,
  ContextMenuSub,
  ContextMenuSubContent,
  ContextMenuSubTrigger,
  ContextMenuTrigger,
} from "@workspace/ui/components/context-menu"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@workspace/ui/components/dialog"
import {
  Drawer,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
  DrawerTrigger,
} from "@workspace/ui/components/drawer"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import { Field, FieldContent, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@workspace/ui/components/field"
import {
  ArrowRightIcon,
  BellIcon,
  BookOpenIcon,
  BoxIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  ChevronsUpDownIcon,
  CircleCheckIcon,
  CopyIcon,
  DownloadIcon,
  FileIcon,
  FolderIcon,
  HistoryIcon,
  ImageIcon,
  InfoIcon,
  LayersIcon,
  LinkIcon,
  LogOutIcon,
  MailIcon,
  MoreHorizontalIcon,
  PenIcon,
  PlusIcon,
  RefreshIcon,
  SearchIcon,
  SettingsIcon,
  ShareIcon,
  StarIcon,
  SunMoonIcon,
  TerminalIcon,
  Trash2Icon,
  TriangleAlertIcon,
  UploadIcon,
  UserIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Kbd, KbdGroup } from "@workspace/ui/components/kbd"
import { Logo } from "@workspace/ui/components/logo"
import { Spinner } from "@workspace/ui/components/spinner"
import { Switch } from "@workspace/ui/components/switch"

import { DocSection, Preview, PreviewGrid } from "@/components/doc-section"
import { DiffSection } from "@/pages/docs/diff"

/* ── Data ────────────────────────────────────────────────────────────── */

const frameworks = ["Next.js", "Remix", "Astro", "SvelteKit", "Nuxt", "Vite"]

const timezones = [
  { value: "Americas", items: ["(GMT−8) Los Angeles", "(GMT−5) New York", "(GMT−3) São Paulo"] },
  { value: "Europe", items: ["(GMT+0) London", "(GMT+1) Berlin", "(GMT+2) Helsinki"] },
  { value: "Asia Pacific", items: ["(GMT+5:30) Mumbai", "(GMT+9) Tokyo", "(GMT+10) Sydney"] },
]

const labels = ["Bug", "Feature", "Design", "Docs", "Performance", "Security"]

const deploys = [
  { day: "Mon", production: 18, preview: 42 },
  { day: "Tue", production: 24, preview: 51 },
  { day: "Wed", production: 21, preview: 47 },
  { day: "Thu", production: 29, preview: 63 },
  { day: "Fri", production: 14, preview: 38 },
  { day: "Sat", production: 3, preview: 9 },
  { day: "Sun", production: 5, preview: 12 },
]

const deployConfig = {
  production: { label: "Production", color: "var(--chart-4)" },
  preview: { label: "Preview", color: "var(--chart-2)" },
} satisfies ChartConfig

const latency = [
  { date: "Nov 13", p95: 182 },
  { date: "Nov 14", p95: 176 },
  { date: "Nov 15", p95: 190 },
  { date: "Nov 16", p95: 171 },
  { date: "Nov 17", p95: 168 },
  { date: "Nov 18", p95: 344 },
  { date: "Nov 19", p95: 361 },
  { date: "Nov 20", p95: 352 },
  { date: "Nov 21", p95: 198 },
  { date: "Nov 22", p95: 174 },
  { date: "Nov 23", p95: 166 },
  { date: "Nov 24", p95: 162 },
  { date: "Nov 25", p95: 170 },
  { date: "Nov 26", p95: 158 },
]

const latencyConfig = {
  p95: { label: "p95 (ms)", color: "var(--chart-4)" },
} satisfies ChartConfig

const errorRates = [
  { month: "Jun", europe: 0.42, americas: 0.61 },
  { month: "Jul", europe: 0.38, americas: 0.55 },
  { month: "Aug", europe: 0.47, americas: 0.52 },
  { month: "Sep", europe: 0.31, americas: 0.44 },
  { month: "Oct", europe: 0.26, americas: 0.39 },
  { month: "Nov", europe: 0.22, americas: 0.31 },
]

const errorConfig = {
  europe: { label: "Europe", color: "var(--chart-4)" },
  americas: { label: "Americas", color: "var(--chart-2)" },
} satisfies ChartConfig

const highlights: [string, string, string][] = [
  ["v2.14", "Squircles everywhere", "Every rounded box now uses the same superellipse, in CSS and in SVG."],
  ["v2.13", "Preview comments", "Pin a comment to any element on a preview URL and it shows up in the run."],
  ["v2.12", "Faster cold starts", "Builds reuse the dependency cache across branches, so first runs take half the time."],
  ["v2.11", "Agent traces", "See every file an agent read and every command it ran, step by step."],
  ["v2.10", "Keyboard first", "Every action has a shortcut, and the command palette finds the rest."],
]

const templates: [string, string, typeof FolderIcon][] = [
  ["Docs site", "MDX, search and versioned pages.", BookOpenIcon],
  ["API service", "Routes, a Postgres schema and tests.", TerminalIcon],
  ["Design system", "Tokens, components and this page.", LayersIcon],
  ["Image pipeline", "Resize and cache on upload.", ImageIcon],
]

const checks: [string, string][] = [
  ["Lint", "12s"],
  ["Typecheck", "31s"],
  ["Unit tests", "1m 04s"],
  ["Build", "48s"],
]

const schemaDiff: ["default" | "added" | "removed", string][] = [
  ["default", "create table runs ("],
  ["default", "  id uuid primary key,"],
  ["default", "  project_id uuid not null,"],
  ["default", "  started_at timestamptz not null"],
  ["default", ");"],
  ["default", ""],
  ["removed", "create index runs_started_at_idx on runs (started_at);"],
  ["added", "create index runs_project_started_idx"],
  ["added", "  on runs (project_id, started_at desc);"],
]

const changelog: [string, string][] = [
  ["v2.14.0", "Squircle corners on every rounded surface, including charts and avatars."],
  ["v2.13.2", "The command palette remembers your last five searches."],
  ["v2.13.1", "Fixed a flash of the wrong theme when a preview first loads."],
  ["v2.13.0", "Comments on preview URLs, pinned to the element you clicked."],
  ["v2.12.4", "Run logs stream twice as fast on long builds."],
  ["v2.12.3", "Drawers follow your finger and settle with the same curve as sheets."],
  ["v2.12.0", "Shared dependency cache across branches."],
  ["v2.11.1", "Agent traces show the exact command and its exit code."],
  ["v2.11.0", "Agent traces, step by step."],
  ["v2.10.0", "Every action has a keyboard shortcut."],
]

/* ── Demos with state ────────────────────────────────────────────────── */

function ReleaseCarousel() {
  const [api, setApi] = React.useState<CarouselApi>()
  const [slide, setSlide] = React.useState({ current: 0, count: highlights.length })

  React.useEffect(() => {
    if (!api) return
    const update = () => setSlide({ current: api.selectedScrollSnap(), count: api.scrollSnapList().length })
    update()
    api.on("select", update)
    api.on("reInit", update)
    return () => {
      api.off("select", update)
      api.off("reInit", update)
    }
  }, [api])

  return (
    <Carousel setApi={setApi} opts={{ align: "start" }} className="flex flex-col gap-3" aria-label="Release highlights">
      <CarouselContent>
        {highlights.map(([version, title, body]) => (
          <CarouselItem key={version} className="sm:basis-1/2 lg:basis-1/3">
            <div className="flex h-full flex-col gap-1 rounded-lg bg-background p-4 ring-1 ring-border/50 ring-inset">
              <p className="font-mono text-xs text-faint">{version}</p>
              <p className="text-sm text-foreground">{title}</p>
              <p className="text-sm text-pretty text-muted-foreground">{body}</p>
            </div>
          </CarouselItem>
        ))}
      </CarouselContent>
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-faint tabular-nums" aria-live="polite">
          {slide.current + 1} of {slide.count}
        </p>
        <div className="flex gap-1.5">
          <CarouselPrevious className="static" />
          <CarouselNext className="static" />
        </div>
      </div>
    </Carousel>
  )
}

function CommandPaletteDialog() {
  const [open, setOpen] = React.useState(false)
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <SearchIcon data-icon="inline-start" />
        Search commands
        <KbdGroup className="ml-2">
          <Kbd>⌘</Kbd>
          <Kbd>J</Kbd>
        </KbdGroup>
      </Button>
      <CommandDialog open={open} onOpenChange={setOpen} title="Command palette" description="Search for a command to run.">
        <Command label="Command palette">
          <CommandInput placeholder="Type a command or search…" />
          <CommandList>
            <CommandEmpty>No commands found.</CommandEmpty>
            <CommandGroup heading="Projects">
              <CommandItem onSelect={() => setOpen(false)}>
                <FolderIcon /> Design system
              </CommandItem>
              <CommandItem onSelect={() => setOpen(false)}>
                <FolderIcon /> Marketing site
              </CommandItem>
              <CommandItem onSelect={() => setOpen(false)}>
                <FolderIcon /> Mobile app
              </CommandItem>
            </CommandGroup>
            <CommandSeparator />
            <CommandGroup heading="Actions">
              <CommandItem onSelect={() => setOpen(false)}>
                <PlusIcon /> New project <CommandShortcut>⌘N</CommandShortcut>
              </CommandItem>
              <CommandItem onSelect={() => setOpen(false)}>
                <UsersIcon /> Invite people
              </CommandItem>
              <CommandItem onSelect={() => setOpen(false)}>
                <SunMoonIcon /> Switch theme <CommandShortcut>D</CommandShortcut>
              </CommandItem>
            </CommandGroup>
          </CommandList>
        </Command>
      </CommandDialog>
    </>
  )
}

function DeleteProjectDialog() {
  const [open, setOpen] = React.useState(false)
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogTrigger render={<Button variant="destructive" />}>
        <Trash2Icon data-icon="inline-start" />
        Delete project
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete “Marketing site”?</AlertDialogTitle>
          <AlertDialogDescription>
            This removes the project, its 248 runs and every preview URL. It can’t be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={() => setOpen(false)}>
            Delete project
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function NotificationsDialog() {
  const [open, setOpen] = React.useState(false)
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogTrigger render={<Button variant="outline" />}>Turn on notifications</AlertDialogTrigger>
      <AlertDialogContent size="sm">
        <AlertDialogHeader>
          <AlertDialogMedia>
            <BellIcon />
          </AlertDialogMedia>
          <AlertDialogTitle>Get notified when runs fail?</AlertDialogTitle>
          <AlertDialogDescription>We’ll only send a notification when a run on main fails.</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Not now</AlertDialogCancel>
          <AlertDialogAction onClick={() => setOpen(false)}>Allow</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function RangeCalendar() {
  const [range, setRange] = React.useState<{ from: Date | undefined; to?: Date | undefined } | undefined>({
    from: new Date(2026, 10, 12),
    to: new Date(2026, 10, 19),
  })
  return (
    <Calendar
      mode="range"
      defaultMonth={new Date(2026, 10)}
      numberOfMonths={2}
      selected={range}
      onSelect={setRange}
      className="rounded-lg ring-1 ring-border/50"
    />
  )
}

function SingleCalendar() {
  const [date, setDate] = React.useState<Date | undefined>(new Date(2026, 10, 27))
  return (
    <Calendar
      mode="single"
      defaultMonth={new Date(2026, 10)}
      selected={date}
      onSelect={setDate}
      className="rounded-lg ring-1 ring-border/50"
    />
  )
}

function DropdownCalendar() {
  const [date, setDate] = React.useState<Date | undefined>(new Date(1990, 4, 14))
  return (
    <Calendar
      mode="single"
      captionLayout="dropdown"
      defaultMonth={new Date(1990, 4)}
      startMonth={new Date(1940, 0)}
      endMonth={new Date(2026, 11)}
      selected={date}
      onSelect={setDate}
      className="rounded-lg ring-1 ring-border/50"
    />
  )
}

function LabelsCombobox() {
  const anchor = useComboboxAnchor()
  return (
    <Field className="w-full max-w-xs">
      <FieldLabel htmlFor="cb-labels">Labels</FieldLabel>
      <Combobox multiple autoHighlight items={labels} defaultValue={["Bug", "Design"]}>
        <ComboboxChips ref={anchor}>
          <ComboboxValue>
            {(values: string[]) => (
              <React.Fragment>
                {values.map((value) => (
                  <ComboboxChip key={value}>{value}</ComboboxChip>
                ))}
                <ComboboxChipsInput id="cb-labels" placeholder={values.length ? "" : "Add labels"} />
              </React.Fragment>
            )}
          </ComboboxValue>
        </ComboboxChips>
        <ComboboxContent anchor={anchor}>
          <ComboboxEmpty>No labels found.</ComboboxEmpty>
          <ComboboxList>
            {(item: string) => (
              <ComboboxItem key={item} value={item}>
                {item}
              </ComboboxItem>
            )}
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
    </Field>
  )
}

function useTextField(initial: string) {
  const [value, setValue] = React.useState(initial)
  return { value, onChange: (event: React.ChangeEvent<HTMLInputElement>) => setValue(event.target.value) }
}

/* ── Sections ────────────────────────────────────────────────────────── */

export function ComponentsAtoD() {
  // Base UI's Input warns when given defaultValue, so the text fields here are controlled.
  const projectName = useTextField("marketing-site")
  const buildCommand = useTextField("bun run build")
  const outputDir = useTextField("dist")
  const profileName = useTextField("Ada Lovelace")
  const username = useTextField("ada")

  return (
    <>
      <DocSection
        id="accordion"
        title="Accordion"
        description="A stack of headings that each reveal a section of content, for FAQs and settings that don’t all need to show at once."
      >
        <PreviewGrid>
          <Preview label="Single, one open at a time">
            <Accordion defaultValue={["billing"]}>
              <AccordionItem value="billing">
                <AccordionTrigger>How is usage billed?</AccordionTrigger>
                <AccordionContent>
                  Build minutes and bandwidth are counted per workspace and billed on the first of each month.
                </AccordionContent>
              </AccordionItem>
              <AccordionItem value="seats">
                <AccordionTrigger>Can I add people mid-month?</AccordionTrigger>
                <AccordionContent>Yes. New seats are prorated to the day they join.</AccordionContent>
              </AccordionItem>
              <AccordionItem value="cancel">
                <AccordionTrigger>What happens if I cancel?</AccordionTrigger>
                <AccordionContent>Your projects stay read-only for 30 days, so you can export runs and logs.</AccordionContent>
              </AccordionItem>
            </Accordion>
          </Preview>
          <Preview label="Multiple, with a disabled item">
            <Accordion multiple defaultValue={["runs", "previews"]}>
              <AccordionItem value="runs">
                <AccordionTrigger>Runs</AccordionTrigger>
                <AccordionContent>Every push starts a run: install, lint, typecheck, test, build.</AccordionContent>
              </AccordionItem>
              <AccordionItem value="previews">
                <AccordionTrigger>Previews</AccordionTrigger>
                <AccordionContent>Each branch gets a live URL that updates when its run passes.</AccordionContent>
              </AccordionItem>
              <AccordionItem value="sso" disabled>
                <AccordionTrigger>Single sign-on (Enterprise)</AccordionTrigger>
                <AccordionContent>SAML and SCIM for teams on the Enterprise plan.</AccordionContent>
              </AccordionItem>
            </Accordion>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="alert" title="Alert" description="A callout inside the page that draws attention to something the reader should know.">
        <PreviewGrid>
          <Preview label="Default">
            <Alert>
              <InfoIcon />
              <AlertTitle>Deploys pause on Friday evenings</AlertTitle>
              <AlertDescription>Production deploys are held from 18:00 on Friday until Monday morning.</AlertDescription>
            </Alert>
          </Preview>
          <Preview label="Destructive">
            <Alert variant="destructive">
              <TriangleAlertIcon />
              <AlertTitle>Build failed</AlertTitle>
              <AlertDescription>Two tests failed in packages/ui. Open the run log to see which.</AlertDescription>
            </Alert>
          </Preview>
          <Preview label="With an action">
            <Alert>
              <CircleCheckIcon />
              <AlertTitle>Your domain is verified</AlertTitle>
              <AlertDescription>acme.dev now serves your production build.</AlertDescription>
              <AlertAction>
                <Button size="xs" variant="outline">
                  Visit
                </Button>
              </AlertAction>
            </Alert>
          </Preview>
          <Preview label="Title only">
            <Alert>
              <HistoryIcon />
              <AlertTitle>Your trial ends in 3 days.</AlertTitle>
            </Alert>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection
        id="alert-dialog"
        title="Alert dialog"
        description="A modal that interrupts to confirm an important or destructive action before it happens."
      >
        <PreviewGrid>
          <Preview label="Destructive confirmation" center>
            <DeleteProjectDialog />
          </Preview>
          <Preview label="Small, with media" center>
            <NotificationsDialog />
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="aspect-ratio" title="Aspect ratio" description="A box that keeps its width-to-height ratio as it resizes, for images, video and embeds.">
        <PreviewGrid>
          <Preview label="16 : 9, video">
            <AspectRatio ratio={16 / 9} className="overflow-hidden rounded-lg bg-background ring-1 ring-border/50 ring-inset">
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-muted-foreground">
                <div className="flex size-10 items-center justify-center rounded-full bg-chip">
                  <ArrowRightIcon className="size-4" />
                </div>
                <p className="text-sm">Product tour, 2:41</p>
              </div>
            </AspectRatio>
          </Preview>
          <Preview label="1200 × 630, social card">
            <AspectRatio ratio={1200 / 630} className="overflow-hidden rounded-lg bg-background ring-1 ring-border/50 ring-inset">
              <div className="absolute inset-0 flex flex-col justify-between p-5">
                <div className="flex items-center gap-2">
                  <div className="flex size-6 shrink-0 items-center justify-center rounded-md bg-primary text-primary-foreground">
                    <Logo className="size-3.5" />
                  </div>
                  <p className="text-sm">Mono</p>
                </div>
                <div className="flex flex-col gap-1">
                  <p className="text-xl tracking-tight text-balance text-title">Squircles, everywhere</p>
                  <p className="text-sm text-muted-foreground">mono.example.com/changelog</p>
                </div>
              </div>
            </AspectRatio>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="avatar" title="Avatar" description="A small picture or initials that stand for a person or a team.">
        <PreviewGrid cols={3}>
          <Preview label="Sizes" center>
            <Avatar size="sm">
              <AvatarFallback>AL</AvatarFallback>
            </Avatar>
            <Avatar>
              <AvatarFallback>AL</AvatarFallback>
            </Avatar>
            <Avatar size="lg">
              <AvatarFallback>AL</AvatarFallback>
            </Avatar>
          </Preview>
          <Preview label="With a status badge" center>
            <Avatar>
              <AvatarFallback>GH</AvatarFallback>
              <AvatarBadge />
            </Avatar>
            <Avatar size="lg">
              <AvatarFallback>KJ</AvatarFallback>
              <AvatarBadge>
                <CheckIcon />
              </AvatarBadge>
            </Avatar>
          </Preview>
          <Preview label="Group" center>
            <AvatarGroup>
              <Avatar>
                <AvatarFallback>AL</AvatarFallback>
              </Avatar>
              <Avatar>
                <AvatarFallback>GH</AvatarFallback>
              </Avatar>
              <Avatar>
                <AvatarFallback>KJ</AvatarFallback>
              </Avatar>
              <AvatarGroupCount>+4</AvatarGroupCount>
            </AvatarGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="badge" title="Badge" description="A short label for a status, a count or a category.">
        <PreviewGrid>
          <Preview label="Variants" center>
            <Badge>Default</Badge>
            <Badge variant="secondary">Secondary</Badge>
            <Badge variant="outline">Outline</Badge>
            <Badge variant="destructive">Destructive</Badge>
            <Badge variant="ghost">Ghost</Badge>
            <Badge variant="link">Link</Badge>
          </Preview>
          <Preview label="With icons and counts" center>
            <Badge variant="secondary">
              <CheckIcon data-icon="inline-start" />
              Passed
            </Badge>
            <Badge variant="destructive">
              <TriangleAlertIcon data-icon="inline-start" />
              Failed
            </Badge>
            <Badge variant="outline">
              <Spinner data-icon="inline-start" />
              Building
            </Badge>
            <Badge className="tabular-nums">3</Badge>
            <Badge variant="secondary" className="tabular-nums">
              99+
            </Badge>
            <Badge render={<a href="#badge" />} variant="outline">
              Changelog
              <ArrowRightIcon data-icon="inline-end" />
            </Badge>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="breadcrumb" title="Breadcrumb" description="The path from the top of the site to the current page, so people can step back up.">
        <PreviewGrid>
          <Preview label="Default" center>
            <Breadcrumb>
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink href="#breadcrumb">Acme</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbLink href="#breadcrumb">Projects</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbPage>Design system</BreadcrumbPage>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
          </Preview>
          <Preview label="Collapsed, with a menu" center>
            <Breadcrumb>
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink href="#breadcrumb">Acme</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <DropdownMenu>
                    <DropdownMenuTrigger render={<Button variant="ghost" size="icon-xs" aria-label="Show hidden pages" />}>
                      <BreadcrumbEllipsis />
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="start" className="w-44">
                      <DropdownMenuGroup>
                        <DropdownMenuItem>Projects</DropdownMenuItem>
                        <DropdownMenuItem>Design system</DropdownMenuItem>
                        <DropdownMenuItem>Runs</DropdownMenuItem>
                      </DropdownMenuGroup>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbPage>Run #1042</BreadcrumbPage>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
          </Preview>
          <Preview label="Custom separator" center>
            <Breadcrumb>
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink href="#breadcrumb">Docs</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator className="text-faint">/</BreadcrumbSeparator>
                <BreadcrumbItem>
                  <BreadcrumbLink href="#breadcrumb">Components</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator className="text-faint">/</BreadcrumbSeparator>
                <BreadcrumbItem>
                  <BreadcrumbPage>Breadcrumb</BreadcrumbPage>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
          </Preview>
          <Preview label="With icons" center>
            <Breadcrumb>
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink href="#breadcrumb" className="flex items-center gap-1.5">
                    <FolderIcon className="size-3.5" />
                    apps
                  </BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbLink href="#breadcrumb" className="flex items-center gap-1.5">
                    <FolderIcon className="size-3.5" />
                    api
                  </BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbPage className="flex items-center gap-1.5">
                    <FileIcon className="size-3.5" />
                    runs.ts
                  </BreadcrumbPage>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection
        id="button"
        title="Button"
        description="Starts an action: submits a form, opens a dialog or runs a command."
      >
        <div className="flex flex-col gap-4">
          <Preview label="Variants" center>
            <Button>Default</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="outline">Outline</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="destructive">Destructive</Button>
            <Button variant="link">Link</Button>
          </Preview>
          <PreviewGrid>
            <Preview label="Sizes" center>
              <Button size="xs">Extra small</Button>
              <Button size="sm">Small</Button>
              <Button>Default</Button>
              <Button size="lg">Large</Button>
            </Preview>
            <Preview label="Icon only" center>
              <Button size="icon-xs" variant="outline" aria-label="Add">
                <PlusIcon />
              </Button>
              <Button size="icon-sm" variant="outline" aria-label="Add">
                <PlusIcon />
              </Button>
              <Button size="icon" variant="outline" aria-label="Add">
                <PlusIcon />
              </Button>
              <Button size="icon-lg" variant="outline" aria-label="Add">
                <PlusIcon />
              </Button>
              <Button size="icon" variant="secondary" aria-label="Settings">
                <SettingsIcon />
              </Button>
              <Button size="icon" variant="ghost" aria-label="Notifications">
                <BellIcon />
              </Button>
            </Preview>
            <Preview label="With icons" center>
              <Button>
                <PlusIcon data-icon="inline-start" />
                New project
              </Button>
              <Button variant="outline">
                <DownloadIcon data-icon="inline-start" />
                Export
              </Button>
              <Button variant="secondary">
                Continue
                <ArrowRightIcon data-icon="inline-end" />
              </Button>
              <Button variant="destructive">
                <Trash2Icon data-icon="inline-start" />
                Delete
              </Button>
            </Preview>
            <Preview label="Loading and disabled" center>
              <Button disabled>
                <Spinner data-icon="inline-start" />
                Saving…
              </Button>
              <Button variant="outline" disabled>
                <Spinner data-icon="inline-start" />
                Deploying…
              </Button>
              <Button size="icon" variant="secondary" disabled aria-label="Refreshing">
                <Spinner />
              </Button>
              <Button disabled>Disabled</Button>
              <Button variant="outline" disabled>
                Disabled
              </Button>
            </Preview>
            <Preview label="Tactile (proposal): ink" center className="md:col-span-2">
              <Button variant="tactile">
                <PlusIcon data-icon="inline-start" />
                Add team member
              </Button>
              <Button variant="tactile">Save</Button>
              <Button variant="tactile" size="icon" aria-label="Add">
                <PlusIcon />
              </Button>
              <Button variant="tactile" disabled>
                Disabled
              </Button>
            </Preview>
            <Preview label="Tactile (proposal): neutral" center className="md:col-span-2">
              <Button variant="tactile-soft">
                <BoxIcon data-icon="inline-start" />
                Create a new project
              </Button>
              <Button variant="tactile-soft">
                <SearchIcon data-icon="inline-start" />
                Research a topic
              </Button>
              <Button variant="tactile-soft">
                <UsersIcon data-icon="inline-start" />
                Set up new team
              </Button>
              <Button variant="tactile-soft" size="icon" aria-label="Settings">
                <SettingsIcon />
              </Button>
            </Preview>
          </PreviewGrid>
        </div>
      </DocSection>

      <DocSection id="button-group" title="Button group" description="Joins related buttons into one control, such as a split button or a set of actions on the same item.">
        <PreviewGrid>
          <Preview label="Actions on one item" center>
            <ButtonGroup>
              <Button variant="outline">Archive</Button>
              <Button variant="outline">Report</Button>
              <Button variant="outline">Snooze</Button>
            </ButtonGroup>
          </Preview>
          <Preview label="Split button" center>
            <ButtonGroup>
              <Button variant="outline">Merge pull request</Button>
              <DropdownMenu>
                <DropdownMenuTrigger render={<Button variant="outline" size="icon" aria-label="More merge options" />}>
                  <ChevronDownIcon />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-52">
                  <DropdownMenuGroup>
                    <DropdownMenuItem>Create a merge commit</DropdownMenuItem>
                    <DropdownMenuItem>Squash and merge</DropdownMenuItem>
                    <DropdownMenuItem>Rebase and merge</DropdownMenuItem>
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>
            </ButtonGroup>
          </Preview>
          <Preview label="With an input" center>
            <ButtonGroup className="w-full max-w-xs">
              <Input name="search-runs" aria-label="Search runs" placeholder="Search runs…" />
              <Button variant="outline" size="icon" aria-label="Search">
                <SearchIcon />
              </Button>
            </ButtonGroup>
          </Preview>
          <Preview label="Text and separator" center>
            <ButtonGroup>
              <ButtonGroupText>https://</ButtonGroupText>
              <Button variant="outline">acme.dev</Button>
            </ButtonGroup>
            <ButtonGroup>
              <Button variant="secondary" size="sm">
                <CopyIcon data-icon="inline-start" />
                Copy
              </Button>
              <ButtonGroupSeparator />
              <Button variant="secondary" size="icon-sm" aria-label="Copy as link">
                <LinkIcon />
              </Button>
            </ButtonGroup>
          </Preview>
          <Preview label="Nested groups" center>
            <ButtonGroup>
              <ButtonGroup>
                <Button variant="outline" size="icon-sm" aria-label="Previous page">
                  <ChevronLeftIcon />
                </Button>
                <Button variant="outline" size="icon-sm" aria-label="Next page">
                  <ChevronRightIcon />
                </Button>
              </ButtonGroup>
              <ButtonGroup>
                <Button variant="outline" size="sm">
                  1
                </Button>
                <Button variant="outline" size="sm">
                  2
                </Button>
                <Button variant="outline" size="sm">
                  3
                </Button>
              </ButtonGroup>
            </ButtonGroup>
          </Preview>
          <Preview label="Vertical" center>
            <ButtonGroup orientation="vertical" aria-label="Zoom">
              <Button variant="outline" size="icon" aria-label="Zoom in">
                <PlusIcon />
              </Button>
              <Button variant="outline" size="icon" aria-label="Fit to screen">
                <ChevronsUpDownIcon />
              </Button>
            </ButtonGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="calendar" title="Calendar" description="A month grid for picking a single date or a range of dates.">
        <div className="flex flex-col gap-4">
          <PreviewGrid>
            <Preview label="Single date" center>
              <SingleCalendar />
            </Preview>
            <Preview label="Month and year dropdowns" center>
              <DropdownCalendar />
            </Preview>
          </PreviewGrid>
          <Preview label="Range, two months" center>
            <RangeCalendar />
          </Preview>
        </div>
      </DocSection>

      <DocSection id="card" title="Card" description="A container that groups a heading, content and actions about one subject.">
        <PreviewGrid>
          <Preview label="With a form" center>
            <Card className="w-full max-w-sm">
              <CardHeader>
                <CardTitle>Sign in to Mono</CardTitle>
                <CardDescription>Use your work email to continue.</CardDescription>
                <CardAction>
                  <Button variant="link" size="sm">
                    Sign up
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent>
                <FieldGroup>
                  <Field>
                    <FieldLabel htmlFor="card-email">Email</FieldLabel>
                    <Input id="card-email" name="email" type="email" autoComplete="email" placeholder="ada@acme.dev" />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="card-password">Password</FieldLabel>
                    <Input id="card-password" name="password" type="password" autoComplete="current-password" />
                  </Field>
                </FieldGroup>
              </CardContent>
              <CardFooter className="flex-col gap-2">
                <Button className="w-full">Sign in</Button>
                <Button variant="outline" className="w-full">
                  Continue with SSO
                </Button>
              </CardFooter>
            </Card>
          </Preview>
          <div className="flex min-w-0 flex-col gap-4">
            <Preview label="Stat" center>
              <Card className="w-full max-w-sm">
                <CardHeader>
                  <CardDescription>Deploys this week</CardDescription>
                  <CardTitle className="text-2xl tracking-tight tabular-nums">383</CardTitle>
                  <CardAction>
                    <Badge variant="secondary">+12%</Badge>
                  </CardAction>
                </CardHeader>
                <CardFooter className="text-muted-foreground">Production and preview, Mon to Sun.</CardFooter>
              </Card>
            </Preview>
            <Preview label="Small" center>
              <Card size="sm" className="w-full max-w-sm">
                <CardHeader>
                  <CardTitle>Invite your team</CardTitle>
                  <CardDescription>Runs are easier to fix with someone to review them.</CardDescription>
                </CardHeader>
                <CardContent className="flex items-center gap-3">
                  <AvatarGroup>
                    <Avatar size="sm">
                      <AvatarFallback>AL</AvatarFallback>
                    </Avatar>
                    <Avatar size="sm">
                      <AvatarFallback>GH</AvatarFallback>
                    </Avatar>
                  </AvatarGroup>
                  <p className="text-muted-foreground">2 people so far</p>
                </CardContent>
                <CardFooter>
                  <Button size="sm" variant="secondary" className="w-full">
                    <MailIcon data-icon="inline-start" />
                    Send invites
                  </Button>
                </CardFooter>
              </Card>
            </Preview>
          </div>
        </PreviewGrid>
      </DocSection>

      <DocSection id="carousel" title="Carousel" description="A row of slides that scrolls sideways, for content that doesn’t need to be seen all at once.">
        <div className="flex flex-col gap-4">
          <Preview label="Several per view, with a counter">
            <ReleaseCarousel />
          </Preview>
          <Preview label="One per view" center>
            <Carousel className="w-full max-w-48 sm:max-w-xs" aria-label="Templates">
              <CarouselContent>
                {templates.map(([name, body, Icon]) => (
                  <CarouselItem key={name}>
                    <div className="flex aspect-[4/3] flex-col justify-between rounded-lg bg-background p-4 ring-1 ring-border/50 ring-inset">
                      <div className="flex size-8 items-center justify-center rounded-md bg-chip text-muted-foreground">
                        <Icon className="size-4" />
                      </div>
                      <div className="flex flex-col gap-0.5">
                        <p className="text-sm text-foreground">{name}</p>
                        <p className="text-sm text-pretty text-muted-foreground">{body}</p>
                      </div>
                    </div>
                  </CarouselItem>
                ))}
              </CarouselContent>
              <CarouselPrevious />
              <CarouselNext />
            </Carousel>
          </Preview>
        </div>
      </DocSection>

      <DocSection id="chart" title="Chart" description="Area, bar and line charts built on Recharts, coloured from the grey chart ramp.">
        <PreviewGrid>
          <Preview label="Area">
            <div className="flex flex-col gap-0.5">
              <p className="text-2xl tracking-tight tabular-nums">158 ms</p>
              <p className="text-sm text-muted-foreground">p95 for /api/runs, back to normal after the index fix.</p>
            </div>
            <ChartContainer config={latencyConfig} className="aspect-auto h-56 w-full">
              <AreaChart data={latency} accessibilityLayer margin={{ left: 0, right: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} />
                <ChartTooltip cursor={false} content={<ChartTooltipContent indicator="line" />} />
                <Area
                  dataKey="p95"
                  type="monotone"
                  stroke="var(--color-p95)"
                  strokeWidth={1.5}
                  fill="var(--color-p95)"
                  fillOpacity={0.08}
                  isAnimationActive={false}
                />
              </AreaChart>
            </ChartContainer>
          </Preview>
          <Preview label="Stacked bar">
            <div className="flex flex-col gap-0.5">
              <p className="text-2xl tracking-tight tabular-nums">383</p>
              <p className="text-sm text-muted-foreground">Deploys this week, 12% more than last week.</p>
            </div>
            <ChartContainer config={deployConfig} className="aspect-auto h-56 w-full">
              <BarChart data={deploys} accessibilityLayer margin={{ left: 0, right: 0 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="day" tickLine={false} axisLine={false} tickMargin={8} />
                <ChartTooltip cursor={false} content={<ChartTooltipContent />} />
                <ChartLegend content={<ChartLegendContent />} />
                <Bar dataKey="production" stackId="deploys" fill="var(--color-production)" radius={[0, 0, 3, 3]} isAnimationActive={false} />
                <Bar dataKey="preview" stackId="deploys" fill="var(--color-preview)" radius={[3, 3, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ChartContainer>
          </Preview>
          <Preview label="Line, two series" className="md:col-span-2">
            <div className="flex flex-col gap-0.5">
              <p className="text-2xl tracking-tight tabular-nums">0.22%</p>
              <p className="text-sm text-muted-foreground">Error rate in Europe this month, half what it was in June.</p>
            </div>
            <ChartContainer config={errorConfig} className="aspect-auto h-56 w-full">
              <LineChart data={errorRates} accessibilityLayer margin={{ left: 4, right: 8, top: 8 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="month" tickLine={false} axisLine={false} tickMargin={8} />
                <YAxis tickLine={false} axisLine={false} tickMargin={8} width={48} tickFormatter={(v: number) => v + "%"} />
                <ChartTooltip cursor={false} content={<ChartTooltipContent />} />
                <ChartLegend content={<ChartLegendContent />} />
                <Line dataKey="europe" type="monotone" stroke="var(--color-europe)" strokeWidth={1.5} dot={false} isAnimationActive={false} />
                <Line
                  dataKey="americas"
                  type="monotone"
                  stroke="var(--color-americas)"
                  strokeWidth={1.5}
                  strokeDasharray="4 4"
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ChartContainer>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="checkbox" title="Checkbox" description="Turns one option on or off, or picks any number of options from a list.">
        <PreviewGrid>
          <Preview label="With a label and description" center>
            <FieldGroup className="max-w-xs">
              <Field orientation="horizontal">
                <Checkbox id="cb-terms" name="terms" defaultChecked />
                <FieldLabel htmlFor="cb-terms">Accept the terms of service</FieldLabel>
              </Field>
              <Field orientation="horizontal">
                <Checkbox id="cb-marketing" name="marketing" />
                <FieldContent>
                  <FieldLabel htmlFor="cb-marketing">Product updates</FieldLabel>
                  <FieldDescription>One email a month about what shipped. Unsubscribe any time.</FieldDescription>
                </FieldContent>
              </Field>
              <Field orientation="horizontal" data-disabled>
                <Checkbox id="cb-disabled" name="sso" disabled />
                <FieldLabel htmlFor="cb-disabled">Require SSO (Enterprise)</FieldLabel>
              </Field>
            </FieldGroup>
          </Preview>
          <Preview label="A group of options" center>
            <FieldSet className="max-w-xs">
              <FieldLegend variant="label">Email me when</FieldLegend>
              <FieldDescription>Notifications go to ada@acme.dev.</FieldDescription>
              <FieldGroup className="gap-3">
                <Field orientation="horizontal">
                  <Checkbox id="cb-failed" name="notify" value="failed" defaultChecked />
                  <FieldLabel htmlFor="cb-failed" className="font-normal">
                    A run on main fails
                  </FieldLabel>
                </Field>
                <Field orientation="horizontal">
                  <Checkbox id="cb-mention" name="notify" value="mention" defaultChecked />
                  <FieldLabel htmlFor="cb-mention" className="font-normal">
                    Someone mentions me
                  </FieldLabel>
                </Field>
                <Field orientation="horizontal">
                  <Checkbox id="cb-review" name="notify" value="review" />
                  <FieldLabel htmlFor="cb-review" className="font-normal">
                    A preview is ready for review
                  </FieldLabel>
                </Field>
              </FieldGroup>
            </FieldSet>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="code-block" title="Code block" description="Shows code or command output in a monospaced, scrollable block with an optional title and copy button.">
        <div className="flex flex-col gap-4">
          <Preview label="With a title, line numbers and a diff">
            <CodeBlock>
              <CodeBlockHeader>
                <CodeBlockTitle>
                  <FileIcon />
                  apps/api/db/schema.sql
                </CodeBlockTitle>
                <CodeBlockActions>
                  <CodeBlockCopyButton
                    value={schemaDiff
                      .filter(([v]) => v !== "removed")
                      .map(([, line]) => line)
                      .join("\n")}
                  />
                </CodeBlockActions>
              </CodeBlockHeader>
              <CodeBlockContent lineNumbers aria-label="Schema diff">
                {schemaDiff.map(([variant, line], i) => (
                  <CodeBlockLine key={i} variant={variant}>
                    {line}
                  </CodeBlockLine>
                ))}
              </CodeBlockContent>
            </CodeBlock>
          </Preview>
          <PreviewGrid>
            <Preview label="Small, copy on hover">
              <CodeBlock size="sm">
                <CodeBlockActions>
                  <CodeBlockCopyButton value="bunx --bun shadcn@latest add button" />
                </CodeBlockActions>
                <CodeBlockContent aria-label="Install command">{"bunx --bun shadcn@latest add button"}</CodeBlockContent>
              </CodeBlock>
            </Preview>
            <Preview label="Destructive, wrapped">
              <CodeBlock size="sm" variant="destructive">
                <CodeBlockContent wrap aria-label="Error output">
                  {"error TS2322: Type 'string' is not assignable to type 'number'.\n  at apps/api/src/routes/runs.ts:42:7"}
                </CodeBlockContent>
              </CodeBlock>
            </Preview>
          </PreviewGrid>
        </div>
      </DocSection>

      <DocSection id="collapsible" title="Collapsible" description="Shows and hides one panel of detail behind a trigger.">
        <PreviewGrid>
          <Preview label="Run checks">
            <Collapsible defaultOpen className="flex flex-col gap-2">
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm">4 checks passed</p>
                <CollapsibleTrigger render={<Button variant="ghost" size="sm" />}>
                  Details
                  <ChevronsUpDownIcon data-icon="inline-end" />
                </CollapsibleTrigger>
              </div>
              <div className="flex items-center gap-2 rounded-lg bg-background px-3 py-2 ring-1 ring-border/50 ring-inset">
                <CircleCheckIcon className="size-4 shrink-0 text-success" />
                <p className="min-w-0 flex-1 truncate text-sm">Deploy to preview</p>
                <p className="font-mono text-xs text-faint tabular-nums">2m 14s</p>
              </div>
              <CollapsibleContent className="h-(--collapsible-panel-height) overflow-hidden transition-[height] duration-200 ease-out data-ending-style:h-0 data-starting-style:h-0">
                <ul role="list" className="flex flex-col gap-2">
                  {checks.map(([name, time]) => (
                    <li key={name} className="flex items-center gap-2 rounded-lg bg-background px-3 py-2 ring-1 ring-border/50 ring-inset">
                      <CircleCheckIcon className="size-4 shrink-0 text-success" />
                      <p className="min-w-0 flex-1 truncate text-sm">{name}</p>
                      <p className="font-mono text-xs text-faint tabular-nums">{time}</p>
                    </li>
                  ))}
                </ul>
              </CollapsibleContent>
            </Collapsible>
          </Preview>
          <Preview label="Advanced options in a form">
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="col-name">Project name</FieldLabel>
                <Input id="col-name" name="project" autoComplete="off" {...projectName} />
              </Field>
              <Collapsible className="flex flex-col gap-3">
                <CollapsibleTrigger render={<Button variant="ghost" size="sm" className="-ml-2 self-start" />}>
                  <SettingsIcon data-icon="inline-start" />
                  Build settings
                  <ChevronDownIcon data-icon="inline-end" className="transition-transform duration-200 ease-out group-aria-expanded/button:rotate-180" />
                </CollapsibleTrigger>
                <CollapsibleContent className="h-(--collapsible-panel-height) overflow-hidden transition-[height] duration-200 ease-out data-ending-style:h-0 data-starting-style:h-0">
                  <FieldGroup>
                    <Field>
                      <FieldLabel htmlFor="col-build">Build command</FieldLabel>
                      <Input id="col-build" name="build" className="font-mono" {...buildCommand} autoComplete="off" />
                    </Field>
                    <Field>
                      <FieldLabel htmlFor="col-out">Output directory</FieldLabel>
                      <Input id="col-out" name="output" className="font-mono" {...outputDir} autoComplete="off" />
                    </Field>
                  </FieldGroup>
                </CollapsibleContent>
              </Collapsible>
            </FieldGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="combobox" title="Combobox" description="A text input with a filtered list of suggestions, for picking from more options than a select can hold.">
        <PreviewGrid>
          <Preview label="Basic, with a clear button" center>
            <Field className="w-full max-w-xs">
              <FieldLabel htmlFor="cb-framework">Framework</FieldLabel>
              <Combobox items={frameworks} defaultValue="Astro">
                <ComboboxInput id="cb-framework" placeholder="Search frameworks…" showClear />
                <ComboboxContent>
                  <ComboboxEmpty>No framework found.</ComboboxEmpty>
                  <ComboboxList>
                    {(item: string) => (
                      <ComboboxItem key={item} value={item}>
                        {item}
                      </ComboboxItem>
                    )}
                  </ComboboxList>
                </ComboboxContent>
              </Combobox>
            </Field>
          </Preview>
          <Preview label="Grouped" center>
            <Field className="w-full max-w-xs">
              <FieldLabel htmlFor="cb-timezone">Timezone</FieldLabel>
              <Combobox items={timezones}>
                <ComboboxInput id="cb-timezone" placeholder="Select a timezone" />
                <ComboboxContent>
                  <ComboboxEmpty>No timezones found.</ComboboxEmpty>
                  <ComboboxList>
                    {(group: (typeof timezones)[number]) => (
                      <ComboboxGroup key={group.value} items={group.items}>
                        <ComboboxLabel>{group.value}</ComboboxLabel>
                        <ComboboxCollection>
                          {(item: string) => (
                            <ComboboxItem key={item} value={item}>
                              {item}
                            </ComboboxItem>
                          )}
                        </ComboboxCollection>
                      </ComboboxGroup>
                    )}
                  </ComboboxList>
                </ComboboxContent>
              </Combobox>
            </Field>
          </Preview>
          <Preview label="Multiple, as chips" center>
            <LabelsCombobox />
          </Preview>
          <Preview label="Disabled" center>
            <Field className="w-full max-w-xs" data-disabled>
              <FieldLabel htmlFor="cb-region">Region</FieldLabel>
              <Combobox items={["Europe (Frankfurt)", "United States (Ohio)"]} defaultValue="Europe (Frankfurt)" disabled>
                <ComboboxInput id="cb-region" disabled />
                <ComboboxContent>
                  <ComboboxList>
                    {(item: string) => (
                      <ComboboxItem key={item} value={item}>
                        {item}
                      </ComboboxItem>
                    )}
                  </ComboboxList>
                </ComboboxContent>
              </Combobox>
              <FieldDescription>The region is fixed once a project has data.</FieldDescription>
            </Field>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="command" title="Command" description="A searchable list of actions, used inline or as a command palette opened from the keyboard.">
        <PreviewGrid>
          <Preview label="Inline">
            <Command label="Commands" className="h-auto rounded-lg! ring-1 ring-foreground/10">
              <CommandInput placeholder="Type a command or search…" />
              <CommandList>
                <CommandEmpty>No commands found.</CommandEmpty>
                <CommandGroup heading="Suggestions">
                  <CommandItem>
                    <PlusIcon /> Create issue <CommandShortcut>C</CommandShortcut>
                  </CommandItem>
                  <CommandItem>
                    <FolderIcon /> Go to projects <CommandShortcut>G P</CommandShortcut>
                  </CommandItem>
                  <CommandItem>
                    <BookOpenIcon /> Search the docs
                  </CommandItem>
                </CommandGroup>
                <CommandSeparator />
                <CommandGroup heading="Settings">
                  <CommandItem>
                    <UsersIcon /> Invite people
                  </CommandItem>
                  <CommandItem>
                    <SunMoonIcon /> Switch theme <CommandShortcut>D</CommandShortcut>
                  </CommandItem>
                  <CommandItem>
                    <SettingsIcon /> Preferences <CommandShortcut>⌘,</CommandShortcut>
                  </CommandItem>
                </CommandGroup>
              </CommandList>
            </Command>
          </Preview>
          <Preview label="In a dialog" center>
            <CommandPaletteDialog />
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="context-menu" title="Context menu" description="A menu of actions for whatever is under the pointer, opened by right-click or long-press.">
        <PreviewGrid>
          <Preview label="File actions, with a submenu">
            <ContextMenu>
              <ContextMenuTrigger className="flex min-h-40 flex-1 flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-border p-4 text-center">
                <div className="flex items-center gap-2.5 rounded-lg bg-background py-2 pr-3 pl-2 ring-1 ring-border/50 ring-inset">
                  <FileIcon className="size-4 shrink-0 text-muted-foreground" />
                  <p className="text-sm">Q3 roadmap.pdf</p>
                </div>
                <p className="text-xs text-faint">Right-click the file, or long-press on touch.</p>
              </ContextMenuTrigger>
              <ContextMenuContent className="w-52">
                <ContextMenuGroup>
                  <ContextMenuItem>
                    <PenIcon /> Rename <ContextMenuShortcut>F2</ContextMenuShortcut>
                  </ContextMenuItem>
                  <ContextMenuItem>
                    <CopyIcon /> Duplicate <ContextMenuShortcut>⌘D</ContextMenuShortcut>
                  </ContextMenuItem>
                  <ContextMenuItem>
                    <LinkIcon /> Copy link
                  </ContextMenuItem>
                  <ContextMenuSub>
                    <ContextMenuSubTrigger>
                      <FolderIcon /> Move to
                    </ContextMenuSubTrigger>
                    <ContextMenuSubContent>
                      <ContextMenuGroup>
                        <ContextMenuItem>Design system</ContextMenuItem>
                        <ContextMenuItem>Marketing site</ContextMenuItem>
                        <ContextMenuItem>Mobile app</ContextMenuItem>
                      </ContextMenuGroup>
                    </ContextMenuSubContent>
                  </ContextMenuSub>
                </ContextMenuGroup>
                <ContextMenuSeparator />
                <ContextMenuGroup>
                  <ContextMenuItem>
                    <BoxIcon /> Archive
                  </ContextMenuItem>
                  <ContextMenuItem variant="destructive">
                    <Trash2Icon /> Delete
                  </ContextMenuItem>
                </ContextMenuGroup>
              </ContextMenuContent>
            </ContextMenu>
          </Preview>
          <Preview label="Checkbox and radio items">
            <ContextMenu>
              <ContextMenuTrigger className="flex min-h-40 flex-1 flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border p-4 text-center">
                <p className="text-sm">Canvas</p>
                <p className="text-xs text-faint">Right-click anywhere in this area.</p>
              </ContextMenuTrigger>
              <ContextMenuContent className="w-52">
                <ContextMenuGroup>
                  <ContextMenuLabel>View</ContextMenuLabel>
                  <ContextMenuCheckboxItem defaultChecked>Show grid</ContextMenuCheckboxItem>
                  <ContextMenuCheckboxItem defaultChecked>Snap to grid</ContextMenuCheckboxItem>
                  <ContextMenuCheckboxItem>Show rulers</ContextMenuCheckboxItem>
                </ContextMenuGroup>
                <ContextMenuSeparator />
                <ContextMenuGroup>
                  <ContextMenuLabel>Zoom</ContextMenuLabel>
                  <ContextMenuRadioGroup defaultValue="100">
                    <ContextMenuRadioItem value="50">50%</ContextMenuRadioItem>
                    <ContextMenuRadioItem value="100">100%</ContextMenuRadioItem>
                    <ContextMenuRadioItem value="200">200%</ContextMenuRadioItem>
                  </ContextMenuRadioGroup>
                </ContextMenuGroup>
              </ContextMenuContent>
            </ContextMenu>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="dialog" title="Dialog" description="A window over the page for a focused task, such as editing a record or sharing a link.">
        <PreviewGrid cols={3}>
          <Preview label="With a form" center>
            <Dialog>
              <DialogTrigger render={<Button variant="outline" />}>Edit profile</DialogTrigger>
              <DialogContent>
                <form className="contents" onSubmit={(e) => e.preventDefault()}>
                  <DialogHeader>
                    <DialogTitle>Edit profile</DialogTitle>
                    <DialogDescription>Your name and username show on runs and comments.</DialogDescription>
                  </DialogHeader>
                  <FieldGroup>
                    <Field>
                      <FieldLabel htmlFor="dlg-name">Name</FieldLabel>
                      <Input id="dlg-name" name="name" {...profileName} autoComplete="name" />
                    </Field>
                    <Field>
                      <FieldLabel htmlFor="dlg-username">Username</FieldLabel>
                      <Input id="dlg-username" name="username" {...username} autoComplete="username" spellCheck={false} />
                    </Field>
                  </FieldGroup>
                  <DialogFooter>
                    <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
                    <Button type="submit">Save changes</Button>
                  </DialogFooter>
                </form>
              </DialogContent>
            </Dialog>
          </Preview>
          <Preview label="Share a link" center>
            <Dialog>
              <DialogTrigger render={<Button variant="outline" />}>
                <ShareIcon data-icon="inline-start" />
                Share
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Share preview</DialogTitle>
                  <DialogDescription>Anyone with the link can view this preview until it expires.</DialogDescription>
                </DialogHeader>
                <Field>
                  <FieldLabel htmlFor="dlg-link" className="sr-only">
                    Link
                  </FieldLabel>
                  <ButtonGroup className="w-full">
                    <Input id="dlg-link" name="link" readOnly value="https://pr-418.acme.dev" />
                    <Button variant="outline" size="icon" aria-label="Copy link">
                      <CopyIcon />
                    </Button>
                  </ButtonGroup>
                </Field>
                <DialogFooter showCloseButton />
              </DialogContent>
            </Dialog>
          </Preview>
          <Preview label="Scrolling content" center>
            <Dialog>
              <DialogTrigger render={<Button variant="outline" />}>What’s new</DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Changelog</DialogTitle>
                  <DialogDescription>The last ten releases.</DialogDescription>
                </DialogHeader>
                <ul role="list" className="-mx-4 flex max-h-[50vh] flex-col overflow-y-auto px-4">
                  {changelog.map(([version, note]) => (
                    <li key={version} className="flex flex-col gap-0.5 border-t border-border py-2.5 first:border-t-0 first:pt-0">
                      <p className="font-mono text-xs text-faint">{version}</p>
                      <p className="text-sm text-pretty">{note}</p>
                    </li>
                  ))}
                </ul>
              </DialogContent>
            </Dialog>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DiffSection />

      <DocSection id="drawer" title="Drawer" description="A panel that slides in from an edge of the screen and can be swiped away.">
        <PreviewGrid>
          <Preview label="Bottom, with a swipe handle" center>
            <Drawer showSwipeHandle>
              <DrawerTrigger render={<Button variant="outline" />}>Run details</DrawerTrigger>
              <DrawerContent>
                <div className="mx-auto flex w-full max-w-md flex-col">
                  <DrawerHeader>
                    <DrawerTitle>Run #1042</DrawerTitle>
                    <DrawerDescription>Passed on main in 2m 14s.</DrawerDescription>
                  </DrawerHeader>
                  <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 p-4 text-sm">
                    <dt className="text-foreground">Commit</dt>
                    <dd className="truncate text-muted-foreground">4f2a9c1 Tighten squircle radius on chips</dd>
                    <dt className="text-foreground">Triggered by</dt>
                    <dd className="text-muted-foreground">Ada Lovelace</dd>
                    <dt className="text-foreground">Environment</dt>
                    <dd className="text-muted-foreground">Preview</dd>
                  </dl>
                  <DrawerFooter>
                    <Button>
                      <UploadIcon data-icon="inline-start" />
                      Promote to production
                    </Button>
                    <DrawerClose render={<Button variant="outline" />}>Close</DrawerClose>
                  </DrawerFooter>
                </div>
              </DrawerContent>
            </Drawer>
          </Preview>
          <Preview label="From the side" center>
            <Drawer swipeDirection="right">
              <DrawerTrigger render={<Button variant="outline" />}>
                <BellIcon data-icon="inline-start" />
                Notifications
              </DrawerTrigger>
              <DrawerContent>
                <DrawerHeader>
                  <DrawerTitle>Notifications</DrawerTitle>
                  <DrawerDescription>Choose what reaches your inbox.</DrawerDescription>
                </DrawerHeader>
                <FieldGroup className="p-4">
                  <Field orientation="horizontal">
                    <Switch id="dr-failed" name="failed" defaultChecked />
                    <FieldLabel htmlFor="dr-failed">Failed runs</FieldLabel>
                  </Field>
                  <Field orientation="horizontal">
                    <Switch id="dr-mentions" name="mentions" defaultChecked />
                    <FieldLabel htmlFor="dr-mentions">Mentions</FieldLabel>
                  </Field>
                  <Field orientation="horizontal">
                    <Switch id="dr-digest" name="digest" />
                    <FieldLabel htmlFor="dr-digest">Weekly digest</FieldLabel>
                  </Field>
                </FieldGroup>
                <DrawerFooter>
                  <DrawerClose render={<Button variant="outline" />}>Done</DrawerClose>
                </DrawerFooter>
              </DrawerContent>
            </Drawer>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="dropdown-menu" title="Dropdown menu" description="A list of actions or options that opens from a button.">
        <PreviewGrid>
          <Preview label="Account menu, with a submenu" center>
            <DropdownMenu>
              <DropdownMenuTrigger render={<Button variant="outline" />}>
                <UserIcon data-icon="inline-start" />
                Account
              </DropdownMenuTrigger>
              <DropdownMenuContent className="w-56">
                <DropdownMenuGroup>
                  <DropdownMenuLabel>ada@acme.dev</DropdownMenuLabel>
                  <DropdownMenuItem>
                    <UserIcon /> Profile <DropdownMenuShortcut>⇧⌘P</DropdownMenuShortcut>
                  </DropdownMenuItem>
                  <DropdownMenuItem>
                    <SettingsIcon /> Settings <DropdownMenuShortcut>⌘,</DropdownMenuShortcut>
                  </DropdownMenuItem>
                  <DropdownMenuSub>
                    <DropdownMenuSubTrigger>
                      <UsersIcon /> Invite people
                    </DropdownMenuSubTrigger>
                    <DropdownMenuSubContent className="w-44">
                      <DropdownMenuGroup>
                        <DropdownMenuItem>
                          <MailIcon /> By email
                        </DropdownMenuItem>
                        <DropdownMenuItem>
                          <LinkIcon /> Copy invite link
                        </DropdownMenuItem>
                      </DropdownMenuGroup>
                    </DropdownMenuSubContent>
                  </DropdownMenuSub>
                </DropdownMenuGroup>
                <DropdownMenuSeparator />
                <DropdownMenuGroup>
                  <DropdownMenuItem variant="destructive">
                    <LogOutIcon /> Log out
                  </DropdownMenuItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </Preview>
          <Preview label="Checkbox items" center>
            <DropdownMenu>
              <DropdownMenuTrigger render={<Button variant="outline" />}>
                Columns
                <ChevronDownIcon data-icon="inline-end" />
              </DropdownMenuTrigger>
              <DropdownMenuContent className="w-48">
                <DropdownMenuGroup>
                  <DropdownMenuLabel>Show columns</DropdownMenuLabel>
                  <DropdownMenuCheckboxItem defaultChecked>Status</DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem defaultChecked>Assignee</DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem>Priority</DropdownMenuCheckboxItem>
                  <DropdownMenuCheckboxItem disabled>Due date</DropdownMenuCheckboxItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </Preview>
          <Preview label="Radio items" center>
            <DropdownMenu>
              <DropdownMenuTrigger render={<Button variant="outline" />}>
                Sort
                <ChevronDownIcon data-icon="inline-end" />
              </DropdownMenuTrigger>
              <DropdownMenuContent className="w-48">
                <DropdownMenuGroup>
                  <DropdownMenuLabel>Sort runs by</DropdownMenuLabel>
                  <DropdownMenuRadioGroup defaultValue="newest">
                    <DropdownMenuRadioItem value="newest">Newest first</DropdownMenuRadioItem>
                    <DropdownMenuRadioItem value="oldest">Oldest first</DropdownMenuRadioItem>
                    <DropdownMenuRadioItem value="duration">Longest duration</DropdownMenuRadioItem>
                  </DropdownMenuRadioGroup>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </Preview>
          <Preview label="From an icon button" center>
            <div className="flex w-full max-w-xs items-center gap-3 rounded-lg bg-background py-2 pr-2 pl-3 ring-1 ring-border/50 ring-inset">
              <CircleCheckIcon className="size-4 shrink-0 text-success" />
              <div className="flex min-w-0 flex-1 flex-col">
                <p className="truncate text-sm">Run #1042</p>
                <p className="truncate text-xs text-faint">main · 2m 14s</p>
              </div>
              <DropdownMenu>
                <DropdownMenuTrigger render={<Button variant="ghost" size="icon-sm" aria-label="Run actions" />}>
                  <MoreHorizontalIcon />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-44">
                  <DropdownMenuGroup>
                    <DropdownMenuItem>
                      <TerminalIcon /> Open logs
                    </DropdownMenuItem>
                    <DropdownMenuItem>
                      <RefreshIcon /> Re-run
                    </DropdownMenuItem>
                    <DropdownMenuItem>
                      <StarIcon /> Pin
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem variant="destructive">
                      <Trash2Icon /> Delete run
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>
    </>
  )
}
