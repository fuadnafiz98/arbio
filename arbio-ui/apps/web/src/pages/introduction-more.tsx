import * as React from "react"

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@workspace/ui/components/accordion"
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Avatar, AvatarFallback } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { ButtonGroup } from "@workspace/ui/components/button-group"
import { Card, CardAction, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@workspace/ui/components/card"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@workspace/ui/components/command"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@workspace/ui/components/empty"
import { Field, FieldDescription, FieldLabel } from "@workspace/ui/components/field"
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CircleCheckIcon,
  CopyIcon,
  CreditCardIcon,
  FileIcon,
  FolderIcon,
  InfoIcon,
  LayersIcon,
  PlusIcon,
  ShareIcon,
  TriangleAlertIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import {
  Pagination,
  PaginationContent,
  PaginationItem,
  PaginationNext,
  PaginationPrevious,
} from "@workspace/ui/components/pagination"
import { RadioGroup, RadioGroupItem } from "@workspace/ui/components/radio-group"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { Slider } from "@workspace/ui/components/slider"
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { Textarea } from "@workspace/ui/components/textarea"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"

/* The third set of example cards for the Introduction gallery. */

const statement = [
  { store: "Spotify", streams: "612,408", amount: "€1,842.10" },
  { store: "Apple Music", streams: "201,955", amount: "€1,410.37" },
  { store: "YouTube Music", streams: "148,002", amount: "€296.00" },
  { store: "Bandcamp", streams: "1,204", amount: "€2,108.40" },
]

export function StatementCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>October statement</CardTitle>
        <CardDescription>Net of store fees, before splits.</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm">
            <ArrowDownIcon data-icon="inline-start" />
            CSV
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Store</TableHead>
              <TableHead className="text-right">Streams</TableHead>
              <TableHead className="text-right">Earned</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {statement.map((row) => (
              <TableRow key={row.store}>
                <TableCell>{row.store}</TableCell>
                <TableCell className="text-right text-muted-foreground">{row.streams}</TableCell>
                <TableCell className="text-right">{row.amount}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          <TableFooter>
            <TableRow>
              <TableCell colSpan={2}>Total</TableCell>
              <TableCell className="text-right">€5,656.87</TableCell>
            </TableRow>
          </TableFooter>
        </Table>
      </CardContent>
    </Card>
  )
}

export function SearchCard() {
  return (
    <Card className="gap-0 py-0">
      <Command label="Search the catalogue" className="bg-transparent">
        <CommandInput placeholder="Search releases, people, payouts…" />
        <CommandList className="max-h-none">
          <CommandEmpty>Nothing in the catalogue matches.</CommandEmpty>
          <CommandGroup heading="Releases">
            <CommandItem>
              <LayersIcon />
              Low Tide
              <CommandShortcut>EP</CommandShortcut>
            </CommandItem>
            <CommandItem>
              <LayersIcon />
              Harbour
              <CommandShortcut>Single</CommandShortcut>
            </CommandItem>
          </CommandGroup>
          <CommandSeparator />
          <CommandGroup heading="People">
            <CommandItem>
              <UsersIcon />
              Maya Rahman
            </CommandItem>
            <CommandItem>
              <UsersIcon />
              Jonas Okafor
            </CommandItem>
          </CommandGroup>
          <CommandSeparator />
          <CommandGroup heading="Files">
            <CommandItem>
              <FileIcon />
              split-sheet_harbour.pdf
            </CommandItem>
          </CommandGroup>
        </CommandList>
      </Command>
    </Card>
  )
}

export function NoInvoicesCard() {
  return (
    <Card>
      <CardContent>
        <Empty className="p-4">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <FolderIcon />
            </EmptyMedia>
            <EmptyTitle>No invoices yet</EmptyTitle>
            <EmptyDescription>Bill a venue or a sync licence and it shows up here.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Button>
              <PlusIcon data-icon="inline-start" />
              New invoice
            </Button>
          </EmptyContent>
        </Empty>
      </CardContent>
    </Card>
  )
}

export function AlertsCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Store delivery</CardTitle>
        <CardDescription>“Low Tide”, submitted this morning.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Alert>
          <InfoIcon />
          <AlertTitle>Apple Music is reviewing it</AlertTitle>
          <AlertDescription>Reviews usually take one to two working days.</AlertDescription>
        </Alert>
        <Alert variant="destructive">
          <TriangleAlertIcon />
          <AlertTitle>Bandcamp rejected the artwork</AlertTitle>
          <AlertDescription>The cover has a URL in it. Upload a clean version to resubmit.</AlertDescription>
        </Alert>
      </CardContent>
    </Card>
  )
}

export function ProfileCard() {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-3 text-center">
        <Avatar size="lg" className="size-14">
          <AvatarFallback>SL</AvatarFallback>
        </Avatar>
        <div className="flex flex-col gap-0.5">
          <p className="text-base">Sol Lindqvist</p>
          <p className="text-sm text-muted-foreground">Mixing engineer, Gothenburg</p>
        </div>
        <div className="flex flex-wrap justify-center gap-1.5">
          <Badge variant="secondary">Dolby Atmos</Badge>
          <Badge variant="secondary">Stem mastering</Badge>
          <Badge variant="outline">Available in March</Badge>
        </div>
      </CardContent>
      <CardFooter className="gap-2">
        <Button variant="outline" className="flex-1">
          Message
        </Button>
        <Button className="flex-1">Book</Button>
      </CardFooter>
    </Card>
  )
}

const genres = ["Ambient", "Electronic", "Folk", "Jazz", "Indie", "Soul", "Classical", "Hip-hop"]

export function GenresCard() {
  const [picked, setPicked] = React.useState<string[]>(["Ambient", "Electronic"])
  return (
    <Card>
      <CardHeader>
        <CardTitle>Genres</CardTitle>
        <CardDescription>Pick up to three; stores use the first.</CardDescription>
        <CardAction>
          <span className="text-sm text-muted-foreground tabular-nums">{picked.length}/3</span>
        </CardAction>
      </CardHeader>
      <CardContent>
        <ToggleGroup
          multiple
          variant="outline"
          size="sm"
          value={picked}
          onValueChange={(value: string[]) => setPicked(value.slice(0, 3))}
          className="flex-wrap"
          aria-label="Genres"
        >
          {genres.map((genre) => (
            <ToggleGroupItem key={genre} value={genre}>
              {genre}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </CardContent>
    </Card>
  )
}

export function FaqCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Payout questions</CardTitle>
      </CardHeader>
      <CardContent>
        <Accordion defaultValue={["when"]}>
          <AccordionItem value="when">
            <AccordionTrigger>When do I get paid?</AccordionTrigger>
            <AccordionContent>On the 1st, once your balance is over your minimum payout.</AccordionContent>
          </AccordionItem>
          <AccordionItem value="splits">
            <AccordionTrigger>Who pays my collaborators?</AccordionTrigger>
            <AccordionContent>We do. Each split is paid straight to their own account.</AccordionContent>
          </AccordionItem>
          <AccordionItem value="tax">
            <AccordionTrigger>Do you withhold tax?</AccordionTrigger>
            <AccordionContent>Only where a store requires it; the statement shows every deduction.</AccordionContent>
          </AccordionItem>
        </Accordion>
      </CardContent>
    </Card>
  )
}

const releases = [
  { title: "Low Tide", kind: "EP · 5 tracks", state: "Scheduled" },
  { title: "Harbour", kind: "Single", state: "Live" },
  { title: "Night Ferry", kind: "Single", state: "Live" },
]

export function ReleasesPageCard() {
  const stay = (event: React.MouseEvent) => event.preventDefault()
  return (
    <Card>
      <CardHeader>
        <CardTitle>Releases</CardTitle>
        <CardDescription>14 in total.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col">
        {releases.map((release) => (
          <div key={release.title} className="flex items-center justify-between gap-3 border-t border-border/60 py-2.5 first:border-t-0 first:pt-0">
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-sm">{release.title}</span>
              <span className="text-xs text-muted-foreground">{release.kind}</span>
            </div>
            <Badge variant={release.state === "Live" ? "secondary" : "outline"}>{release.state}</Badge>
          </div>
        ))}
      </CardContent>
      <CardFooter>
        <Pagination className="justify-between">
          <PaginationContent className="w-full justify-between">
            <PaginationItem>
              <PaginationPrevious href="#" onClick={stay} />
            </PaginationItem>
            <PaginationItem>
              <span className="text-sm text-muted-foreground tabular-nums">Page 1 of 5</span>
            </PaginationItem>
            <PaginationItem>
              <PaginationNext href="#" onClick={stay} />
            </PaginationItem>
          </PaginationContent>
        </Pagination>
      </CardFooter>
    </Card>
  )
}

const bands = [
  { key: "low", label: "Low", initial: 2 },
  { key: "mid", label: "Mid", initial: -1 },
  { key: "high", label: "High", initial: 3 },
]

export function EqCard() {
  const [gains, setGains] = React.useState<Record<string, number>>(() =>
    Object.fromEntries(bands.map((band) => [band.key, band.initial]))
  )
  const id = React.useId()
  return (
    <Card>
      <CardHeader>
        <CardTitle>Master EQ</CardTitle>
        <CardDescription>Applied to the preview, not the master file.</CardDescription>
        <CardAction>
          <Button variant="ghost" size="sm" onClick={() => setGains({ low: 0, mid: 0, high: 0 })}>
            Reset
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {bands.map((band) => (
          <Field key={band.key}>
            <div className="flex items-baseline justify-between">
              <FieldLabel id={id + band.key}>{band.label}</FieldLabel>
              <span className="text-sm text-muted-foreground tabular-nums">
                {gains[band.key] > 0 ? "+" : ""}
                {gains[band.key]} dB
              </span>
            </div>
            <Slider
              aria-labelledby={id + band.key}
              min={-12}
              max={12}
              step={1}
              value={gains[band.key]}
              onValueChange={(value) => setGains((prev) => ({ ...prev, [band.key]: Array.isArray(value) ? (value[0] ?? 0) : value }))}
            />
          </Field>
        ))}
      </CardContent>
    </Card>
  )
}

export function LyricsCard() {
  const id = React.useId()
  return (
    <Card>
      <CardHeader>
        <CardTitle>Lyrics</CardTitle>
        <CardDescription>“Harbour”, synced to the master.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <ToggleGroup variant="outline" size="sm" spacing={0} defaultValue={["chorus"]} aria-label="Section">
          <ToggleGroupItem value="verse">Verse</ToggleGroupItem>
          <ToggleGroupItem value="chorus">Chorus</ToggleGroupItem>
          <ToggleGroupItem value="bridge">Bridge</ToggleGroupItem>
        </ToggleGroup>
        <Field>
          <FieldLabel htmlFor={id} className="sr-only">
            Chorus lyrics
          </FieldLabel>
          <Textarea
            id={id}
            className="min-h-24"
            defaultValue={"Lights on the water, the last ferry home,\nI kept the harbour, you kept the stone."}
          />
        </Field>
      </CardContent>
      <CardFooter className="justify-between">
        <span className="text-xs text-faint">Saved 2 min ago</span>
        <ButtonGroup>
          <Button variant="outline" size="sm">
            <CopyIcon data-icon="inline-start" />
            Copy
          </Button>
          <Button variant="outline" size="sm">
            <ShareIcon data-icon="inline-start" />
            Share
          </Button>
        </ButtonGroup>
      </CardFooter>
    </Card>
  )
}

const methods = [
  { value: "sepa", title: "SEPA transfer", description: "1–2 working days, no fee" },
  { value: "card", title: "Visa ··4421", description: "Instant, 1% fee" },
  { value: "paypal", title: "PayPal", description: "Instant, 2% fee" },
]

export function PayoutMethodCard() {
  const id = React.useId()
  return (
    <Card>
      <CardHeader>
        <CardTitle>Payout method</CardTitle>
        <CardDescription>Where the 1st-of-the-month payout goes.</CardDescription>
      </CardHeader>
      <CardContent>
        <RadioGroup name="method" defaultValue="sepa" className="gap-2">
          {methods.map((method) => (
            <FieldLabel key={method.value} htmlFor={id + method.value}>
              <Field orientation="horizontal">
                <CreditCardIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                <div className="flex flex-1 flex-col gap-0.5">
                  <span className="text-sm">{method.title}</span>
                  <FieldDescription>{method.description}</FieldDescription>
                </div>
                <RadioGroupItem value={method.value} id={id + method.value} />
              </Field>
            </FieldLabel>
          ))}
        </RadioGroup>
      </CardContent>
    </Card>
  )
}

const kpis = [
  { label: "Listeners", value: "182k", change: "+12%", up: true },
  { label: "Saves", value: "9.4k", change: "+4%", up: true },
  { label: "Skips", value: "21%", change: "−3%", up: false },
]

export function KpiCard() {
  return (
    <Card>
      <CardHeader>
        <CardDescription>Last 28 days</CardDescription>
        <CardTitle>Harbour</CardTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-3 gap-3">
        {kpis.map((kpi) => (
          <div key={kpi.label} className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">{kpi.label}</span>
            <span className="text-xl tracking-tight tabular-nums">{kpi.value}</span>
            <span className="flex items-center gap-0.5 text-xs text-muted-foreground tabular-nums">
              {kpi.up ? <ArrowUpIcon className="size-3" aria-hidden="true" /> : <ArrowDownIcon className="size-3" aria-hidden="true" />}
              {kpi.change}
            </span>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

export function LoadingCard() {
  return (
    <Card aria-busy="true" aria-label="Loading listener map">
      <CardHeader>
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-3 w-48" />
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Skeleton className="h-28 w-full" />
        <div className="flex gap-2">
          <Skeleton className="h-8 flex-1" />
          <Skeleton className="h-8 flex-1" />
        </div>
      </CardContent>
    </Card>
  )
}

export function DoneCard() {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-2 py-2 text-center">
        <CircleCheckIcon className="size-8 text-success" aria-hidden="true" />
        <p className="text-base">“Harbour” is live</p>
        <p className="max-w-[28ch] text-sm text-pretty text-muted-foreground">
          It reached all 42 stores. Smart link and pre-save page are ready to share.
        </p>
      </CardContent>
      <CardFooter className="gap-2">
        <Button variant="outline" className="flex-1">
          <CopyIcon data-icon="inline-start" />
          Copy link
        </Button>
        <Button className="flex-1">View release</Button>
      </CardFooter>
    </Card>
  )
}
