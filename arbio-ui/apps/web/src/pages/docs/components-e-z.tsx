import * as React from "react"

import { Avatar, AvatarFallback, AvatarGroup } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@workspace/ui/components/empty"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSeparator,
  FieldSet,
  FieldTitle,
} from "@workspace/ui/components/field"
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@workspace/ui/components/hover-card"
import {
  ArrowUpIcon,
  BellIcon,
  BookOpenIcon,
  BookmarkIcon,
  BoxIcon,
  ChevronRightIcon,
  CircleCheckIcon,
  CopyIcon,
  CreditCardIcon,
  EyeIcon,
  FileIcon,
  FolderIcon,
  HeartIcon,
  HistoryIcon,
  HouseIcon,
  InfoIcon,
  LayersIcon,
  LifeBuoyIcon,
  MailIcon,
  MoreHorizontalIcon,
  PaperclipIcon,
  PenIcon,
  PlusIcon,
  SearchIcon,
  SendIcon,
  SettingsIcon,
  StarIcon,
  TerminalIcon,
  Trash2Icon,
  UploadIcon,
  UsersIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
  InputGroupText,
  InputGroupTextarea,
} from "@workspace/ui/components/input-group"
import { InputOTP, InputOTPGroup, InputOTPSeparator, InputOTPSlot } from "@workspace/ui/components/input-otp"
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemSeparator,
  ItemTitle,
} from "@workspace/ui/components/item"
import { Kbd, KbdGroup } from "@workspace/ui/components/kbd"
import { Label } from "@workspace/ui/components/label"
import {
  Menubar,
  MenubarCheckboxItem,
  MenubarContent,
  MenubarGroup,
  MenubarItem,
  MenubarLabel,
  MenubarMenu,
  MenubarRadioGroup,
  MenubarRadioItem,
  MenubarSeparator,
  MenubarShortcut,
  MenubarSub,
  MenubarSubContent,
  MenubarSubTrigger,
  MenubarTrigger,
} from "@workspace/ui/components/menubar"
import { NativeSelect, NativeSelectOptGroup, NativeSelectOption } from "@workspace/ui/components/native-select"
import {
  NavigationMenu,
  NavigationMenuContent,
  NavigationMenuItem,
  NavigationMenuLink,
  NavigationMenuList,
  NavigationMenuTrigger,
  navigationMenuTriggerStyle,
} from "@workspace/ui/components/navigation-menu"
import {
  Pagination,
  PaginationContent,
  PaginationEllipsis,
  PaginationItem,
  PaginationLink,
  PaginationNext,
  PaginationPrevious,
} from "@workspace/ui/components/pagination"
import { Popover, PopoverContent, PopoverDescription, PopoverHeader, PopoverTitle, PopoverTrigger } from "@workspace/ui/components/popover"
import { Progress, ProgressLabel, ProgressValue } from "@workspace/ui/components/progress"
import { RadioGroup, RadioGroupItem } from "@workspace/ui/components/radio-group"
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@workspace/ui/components/resizable"
import { ScrollArea } from "@workspace/ui/components/scroll-area"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { Separator } from "@workspace/ui/components/separator"
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@workspace/ui/components/sheet"
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSkeleton,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarSeparator,
} from "@workspace/ui/components/sidebar"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { Slider } from "@workspace/ui/components/slider"
import { Spinner } from "@workspace/ui/components/spinner"
import { Switch } from "@workspace/ui/components/switch"
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@workspace/ui/components/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { Textarea } from "@workspace/ui/components/textarea"
import { toast } from "@workspace/ui/components/toast"
import { Toggle } from "@workspace/ui/components/toggle"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"

import { DocSection, Preview, PreviewGrid } from "@/components/doc-section"

/* Demo links point nowhere; a bare "#" would clear the docs hash and jump to the top. */
const stay = (event: React.MouseEvent) => event.preventDefault()

const regions = [
  { label: "Frankfurt (eu-central)", value: "fra" },
  { label: "London (eu-west)", value: "lhr" },
  { label: "Ohio (us-east)", value: "cmh" },
  { label: "Oregon (us-west)", value: "pdx" },
  { label: "Tokyo (ap-northeast)", value: "nrt" },
  { label: "Singapore (ap-southeast)", value: "sin" },
]

const timezones = [
  { label: "Europe/London", value: "europe-london" },
  { label: "Europe/Berlin", value: "europe-berlin" },
  { label: "America/New_York", value: "america-new-york" },
  { label: "America/Los_Angeles", value: "america-los-angeles" },
  { label: "Asia/Tokyo", value: "asia-tokyo" },
]

const productLinks: [string, string][] = [
  ["Runs", "Every build and deploy, with logs and timings."],
  ["Previews", "A live URL for each branch, shared in one click."],
  ["Insights", "Latency, error rates and cost per project."],
  ["Agents", "Assistants that read your runs and propose fixes."],
]

const resourceLinks: [string, string, typeof BookOpenIcon][] = [
  ["Documentation", "Guides and API reference.", BookOpenIcon],
  ["Changelog", "What shipped this week.", HistoryIcon],
  ["Community", "Questions, answers and show-and-tell.", UsersIcon],
]

const releases: [string, string][] = [
  ["v2.14.0", "Nov 24"],
  ["v2.13.2", "Nov 19"],
  ["v2.13.1", "Nov 18"],
  ["v2.13.0", "Nov 12"],
  ["v2.12.4", "Nov 5"],
  ["v2.12.3", "Oct 31"],
  ["v2.12.0", "Oct 22"],
  ["v2.11.1", "Oct 14"],
  ["v2.11.0", "Oct 8"],
  ["v2.10.0", "Sep 30"],
  ["v2.9.2", "Sep 18"],
  ["v2.9.0", "Sep 9"],
]

const branches: [string, string][] = [
  ["main", "Production"],
  ["feat/squircles", "Preview"],
  ["fix/toast-stack", "Preview"],
  ["chore/deps", "Preview"],
  ["feat/agent-trace", "Preview"],
  ["docs/sidebar", "Preview"],
]

const files: [string, string][] = [
  ["runs.ts", "apps/api/src/routes"],
  ["schema.sql", "apps/api/db"],
  ["button.tsx", "packages/ui/src"],
  ["globals.css", "packages/ui/src/styles"],
]

const runs: { id: string; branch: string; status: "Passed" | "Failed" | "Queued"; duration: string; seconds: number }[] = [
  { id: "#1042", branch: "main", status: "Passed", duration: "2m 14s", seconds: 134 },
  { id: "#1041", branch: "fix/toast-stack", status: "Failed", duration: "48s", seconds: 48 },
  { id: "#1040", branch: "feat/squircles", status: "Passed", duration: "2m 02s", seconds: 122 },
  { id: "#1039", branch: "chore/deps", status: "Passed", duration: "1m 37s", seconds: 97 },
  { id: "#1038", branch: "docs/sidebar", status: "Queued", duration: "–", seconds: 0 },
]

function PasswordInput() {
  const [shown, setShown] = React.useState(false)
  return (
    <Field>
      <FieldLabel htmlFor="ez-ig-token">API token</FieldLabel>
      <InputGroup>
        <InputGroupInput
          id="ez-ig-token"
          name="token"
          type={shown ? "text" : "password"}
          defaultValue="mono_live_7f3a9c2e41b8"
          autoComplete="off"
          spellCheck={false}
        />
        <InputGroupAddon align="inline-end">
          <InputGroupButton onClick={() => setShown((s) => !s)} aria-pressed={shown}>
            {shown ? "Hide" : "Show"}
          </InputGroupButton>
        </InputGroupAddon>
      </InputGroup>
    </Field>
  )
}

function UploadProgress() {
  const [value, setValue] = React.useState(64)
  return (
    <div className="flex flex-col gap-3">
      <Progress value={value}>
        <ProgressLabel>Uploading assets</ProgressLabel>
        <ProgressValue />
      </Progress>
      <div className="flex gap-2">
        <Button size="sm" variant="secondary" onClick={() => setValue((v) => Math.max(0, v - 16))}>
          Less
        </Button>
        <Button size="sm" variant="secondary" onClick={() => setValue((v) => Math.min(100, v + 16))}>
          More
        </Button>
      </div>
    </div>
  )
}

function BudgetSlider() {
  const [value, setValue] = React.useState(240)
  return (
    <Field>
      <div className="flex items-center justify-between gap-2">
        <FieldLabel htmlFor="ez-budget">Monthly budget</FieldLabel>
        <p className="text-sm text-muted-foreground tabular-nums">${value}</p>
      </div>
      <Slider
        id="ez-budget"
        name="budget"
        value={value}
        onValueChange={(v) => setValue(Array.isArray(v) ? v[0] : v)}
        min={0}
        max={500}
        step={20}
      />
      <FieldDescription>Runs pause when the workspace reaches this amount.</FieldDescription>
    </Field>
  )
}

function SaveButton() {
  const [saving, setSaving] = React.useState(false)
  return (
    <Button
      variant="outline"
      disabled={saving}
      onClick={() => {
        setSaving(true)
        setTimeout(() => setSaving(false), 1600)
      }}
    >
      {saving ? <Spinner data-icon="inline-start" /> : null}
      {saving ? "Saving…" : "Save changes"}
    </Button>
  )
}

export function ComponentsEtoZ() {
  const [expiredCode, setExpiredCode] = React.useState("482913")

  return (
    <>
      <DocSection id="empty" title="Empty" description="Empty fills a space that has no content yet and says what to do next.">
        <PreviewGrid>
          <Preview label="Default" className="bg-background">
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <FolderIcon />
                </EmptyMedia>
                <EmptyTitle>No projects yet</EmptyTitle>
                <EmptyDescription>Create a project to start tracking runs, or import one from GitHub.</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <div className="flex gap-2">
                  <Button>
                    <PlusIcon data-icon="inline-start" /> New project
                  </Button>
                  <Button variant="outline">Import</Button>
                </div>
              </EmptyContent>
            </Empty>
          </Preview>
          <Preview label="Outline" className="bg-background">
            <Empty className="border">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <UploadIcon />
                </EmptyMedia>
                <EmptyTitle>Drop files to attach</EmptyTitle>
                <EmptyDescription>PDF, PNG or CSV, up to 25 MB each.</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Button variant="outline" size="sm">
                  Browse files
                </Button>
              </EmptyContent>
            </Empty>
          </Preview>
          <Preview label="With avatars" className="bg-background">
            <Empty>
              <EmptyHeader>
                <EmptyMedia>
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
                  </AvatarGroup>
                </EmptyMedia>
                <EmptyTitle>Nobody else is here</EmptyTitle>
                <EmptyDescription>Invite your team to review runs and share previews.</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Button variant="secondary" size="sm">
                  <UsersIcon data-icon="inline-start" /> Invite people
                </Button>
              </EmptyContent>
            </Empty>
          </Preview>
          <Preview label="No results" className="bg-background">
            <Empty>
              <EmptyHeader>
                <EmptyTitle>No runs match “deploy-eu”</EmptyTitle>
                <EmptyDescription>Check the spelling or search all branches.</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <InputGroup className="max-w-64">
                  <InputGroupInput aria-label="Search runs" name="empty-search" placeholder="Search runs" autoComplete="off" />
                  <InputGroupAddon>
                    <SearchIcon />
                  </InputGroupAddon>
                </InputGroup>
                <EmptyDescription>
                  Need help? <a href="#" onClick={stay}>Contact support</a>
                </EmptyDescription>
              </EmptyContent>
            </Empty>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="field" title="Field" description="Field pairs a control with its label, description and error, and groups fields into accessible forms.">
        <PreviewGrid>
          <Preview label="Form" className="md:row-span-2">
            <form className="flex flex-col" onSubmit={(e) => e.preventDefault()}>
              <FieldGroup>
                <FieldSet>
                  <FieldLegend>Profile</FieldLegend>
                  <FieldDescription>This is how people see you in comments and runs.</FieldDescription>
                  <FieldGroup>
                    <Field>
                      <FieldLabel htmlFor="ez-field-name">Full name</FieldLabel>
                      <Input id="ez-field-name" name="name" autoComplete="name" placeholder="Ada Lovelace" />
                    </Field>
                    <Field>
                      <FieldLabel htmlFor="ez-field-handle">Username</FieldLabel>
                      <InputGroup>
                        <InputGroupInput id="ez-field-handle" name="handle" autoComplete="username" spellCheck={false} placeholder="ada" className="pl-0.5!" />
                        <InputGroupAddon>
                          <InputGroupText>mono.app/</InputGroupText>
                        </InputGroupAddon>
                      </InputGroup>
                      <FieldDescription>Letters, numbers and dashes only.</FieldDescription>
                    </Field>
                    <Field>
                      <FieldLabel htmlFor="ez-field-bio">Bio</FieldLabel>
                      <Textarea id="ez-field-bio" name="bio" placeholder="Design engineer at Acme." />
                    </Field>
                  </FieldGroup>
                </FieldSet>
                <FieldSeparator />
                <Field orientation="horizontal">
                  <Checkbox id="ez-field-public" name="public" defaultChecked />
                  <FieldLabel htmlFor="ez-field-public">Show my profile to other workspaces</FieldLabel>
                </Field>
                <Field orientation="horizontal">
                  <Button type="submit">Save profile</Button>
                  <Button type="button" variant="outline">
                    Cancel
                  </Button>
                </Field>
              </FieldGroup>
            </form>
          </Preview>
          <Preview label="Horizontal and choices">
            <FieldGroup>
              <Field orientation="horizontal">
                <FieldContent>
                  <FieldLabel htmlFor="ez-field-mfa">Two-factor authentication</FieldLabel>
                  <FieldDescription>Ask for a code from your authenticator app at sign-in.</FieldDescription>
                </FieldContent>
                <Switch id="ez-field-mfa" name="mfa" defaultChecked />
              </Field>
              <FieldSeparator />
              <FieldSet>
                <FieldLegend variant="label">Email me about</FieldLegend>
                <FieldGroup data-slot="checkbox-group">
                  {[
                    ["ez-field-failed", "Failed runs", true],
                    ["ez-field-mentions", "Mentions and replies", true],
                    ["ez-field-digest", "The weekly digest", false],
                  ].map(([id, label, on]) => (
                    <Field key={id as string} orientation="horizontal">
                      <Checkbox id={id as string} name={id as string} defaultChecked={on as boolean} />
                      <FieldLabel htmlFor={id as string}>{label}</FieldLabel>
                    </Field>
                  ))}
                </FieldGroup>
              </FieldSet>
            </FieldGroup>
          </Preview>
          <Preview label="Invalid and disabled">
            <FieldGroup>
              <Field data-invalid>
                <FieldLabel htmlFor="ez-field-domain">Custom domain</FieldLabel>
                <Input id="ez-field-domain" name="domain" defaultValue="acme..dev" aria-invalid spellCheck={false} />
                <FieldError>Enter a domain like docs.acme.dev.</FieldError>
              </Field>
              <Field data-disabled>
                <FieldLabel htmlFor="ez-field-org">Organisation</FieldLabel>
                <Input id="ez-field-org" name="org" defaultValue="Acme Inc." disabled />
                <FieldDescription>Only owners can rename the organisation.</FieldDescription>
              </Field>
            </FieldGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="hover-card" title="Hover card" description="Hover card previews what sits behind a link when a pointer rests on it.">
        <PreviewGrid>
          <Preview label="Profile" center>
            <p className="text-sm text-muted-foreground">
              Reviewed by{" "}
              <HoverCard>
                <HoverCardTrigger href="#" onClick={stay} className="text-foreground underline underline-offset-4">
                  @ada
                </HoverCardTrigger>
                <HoverCardContent className="flex w-72 gap-3">
                  <Avatar size="lg">
                    <AvatarFallback>AL</AvatarFallback>
                  </Avatar>
                  <div className="flex min-w-0 flex-col gap-1">
                    <p className="text-sm text-foreground">Ada Lovelace</p>
                    <p className="text-sm text-pretty text-muted-foreground">Design engineer. Owns the component library and the squircle maths.</p>
                    <p className="text-xs text-faint">Joined March 2024</p>
                  </div>
                </HoverCardContent>
              </HoverCard>{" "}
              two hours ago.
            </p>
          </Preview>
          <Preview label="Project, opening to the right" center>
            <HoverCard>
              <HoverCardTrigger render={<Button variant="outline" />}>
                <FolderIcon data-icon="inline-start" /> design-system
              </HoverCardTrigger>
              <HoverCardContent side="right" align="start" className="flex flex-col gap-2">
                <div className="flex flex-col gap-0.5">
                  <p className="text-sm text-foreground">acme/design-system</p>
                  <p className="text-sm text-muted-foreground">Mono theme, Allo type and Nucleo icons.</p>
                </div>
                <div className="flex items-center gap-3 text-xs text-faint">
                  <span className="flex items-center gap-1">
                    <StarIcon className="size-3" /> 1.2k
                  </span>
                  <span>Updated Nov 24</span>
                </div>
              </HoverCardContent>
            </HoverCard>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="input" title="Input" description="Input takes a single line of text, a number, a date or a file.">
        <PreviewGrid>
          <Preview label="Default" center>
            <Input name="ez-input-default" aria-label="Email" type="email" placeholder="you@example.com" className="max-w-72" />
          </Preview>
          <Preview label="With label and description" center>
            <Field className="max-w-72">
              <FieldLabel htmlFor="ez-input-email">Email</FieldLabel>
              <Input id="ez-input-email" name="email" type="email" autoComplete="email" placeholder="you@example.com" />
              <FieldDescription>We only use it to sign you in.</FieldDescription>
            </Field>
          </Preview>
          <Preview label="Disabled" center>
            <Field data-disabled className="max-w-72">
              <FieldLabel htmlFor="ez-input-disabled">Workspace ID</FieldLabel>
              <Input id="ez-input-disabled" name="workspace" defaultValue="ws_8f2a91c4" disabled />
            </Field>
          </Preview>
          <Preview label="Invalid" center>
            <Field data-invalid className="max-w-72">
              <FieldLabel htmlFor="ez-input-invalid">Email</FieldLabel>
              <Input id="ez-input-invalid" name="email-invalid" type="email" defaultValue="ada@acme" aria-invalid />
              <FieldError>Enter a full email address.</FieldError>
            </Field>
          </Preview>
          <Preview label="File" center>
            <Field className="max-w-72">
              <FieldLabel htmlFor="ez-input-file">Logo</FieldLabel>
              <Input id="ez-input-file" name="logo" type="file" accept="image/*" />
            </Field>
          </Preview>
          <Preview label="With a button" center>
            <form className="flex w-full max-w-80 gap-2" onSubmit={(e) => e.preventDefault()}>
              <Input name="invite" type="email" aria-label="Email to invite" placeholder="teammate@acme.dev" />
              <Button type="submit" variant="secondary">
                Invite
              </Button>
            </form>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="input-group" title="Input group" description="Input group adds icons, text, buttons and shortcuts inside an input or textarea.">
        <PreviewGrid>
          <Preview label="Icon and shortcut" className="bg-background">
            <InputGroup>
              <InputGroupInput name="ez-ig-search" aria-label="Search" autoComplete="off" spellCheck={false} placeholder="Issues, projects and people" />
              <InputGroupAddon>
                <SearchIcon />
              </InputGroupAddon>
              <InputGroupAddon align="inline-end">
                <KbdGroup>
                  <Kbd>⌘</Kbd>
                  <Kbd>K</Kbd>
                </KbdGroup>
              </InputGroupAddon>
            </InputGroup>
          </Preview>
          <Preview label="Text" className="bg-background">
            <Field>
              <FieldLabel htmlFor="ez-ig-domain">Preview domain</FieldLabel>
              <InputGroup>
                <InputGroupAddon>
                  <InputGroupText>https://</InputGroupText>
                </InputGroupAddon>
                <InputGroupInput id="ez-ig-domain" name="domain" autoComplete="off" spellCheck={false} defaultValue="acme-web" className="pl-0.5!" />
                <InputGroupAddon align="inline-end">
                  <InputGroupText>.mono.app</InputGroupText>
                </InputGroupAddon>
              </InputGroup>
            </Field>
          </Preview>
          <Preview label="Button" className="bg-background">
            <PasswordInput />
          </Preview>
          <Preview label="Loading" className="bg-background">
            <Field>
              <FieldLabel htmlFor="ez-ig-slug">Project slug</FieldLabel>
              <InputGroup>
                <InputGroupInput id="ez-ig-slug" name="slug" defaultValue="design-system" spellCheck={false} />
                <InputGroupAddon align="inline-end">
                  <Spinner />
                </InputGroupAddon>
              </InputGroup>
              <FieldDescription>Checking if the slug is free…</FieldDescription>
            </Field>
          </Preview>
          <Preview label="Textarea" className="bg-background md:col-span-2">
            <InputGroup>
              <InputGroupTextarea name="ez-ig-reply" aria-label="Reply" rows={2} placeholder="Ask about this run, or type / for commands" />
              <InputGroupAddon align="block-end">
                <InputGroupButton size="icon-xs" aria-label="Attach a file">
                  <PaperclipIcon />
                </InputGroupButton>
                <InputGroupText className="ml-auto text-xs">52 of 2,000</InputGroupText>
                <InputGroupButton size="icon-xs" variant="default" aria-label="Send">
                  <ArrowUpIcon />
                </InputGroupButton>
              </InputGroupAddon>
            </InputGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="input-otp" title="Input OTP" description="Input OTP collects a one-time code one character per slot, and accepts a pasted code.">
        <PreviewGrid>
          <Preview label="With separator" center>
            <Field className="w-fit">
              <FieldLabel htmlFor="ez-otp">Verification code</FieldLabel>
              <InputOTP id="ez-otp" name="otp" maxLength={6}>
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
              <FieldDescription>We sent it to ada@acme.dev.</FieldDescription>
            </Field>
          </Preview>
          <Preview label="Digits only" center>
            <Field className="w-fit">
              <FieldLabel htmlFor="ez-otp-pin">Four-digit PIN</FieldLabel>
              <InputOTP id="ez-otp-pin" name="pin" maxLength={4} pattern="^\d+$" inputMode="numeric">
                <InputOTPGroup>
                  <InputOTPSlot index={0} />
                  <InputOTPSlot index={1} />
                  <InputOTPSlot index={2} />
                  <InputOTPSlot index={3} />
                </InputOTPGroup>
              </InputOTP>
            </Field>
          </Preview>
          <Preview label="Invalid" center>
            <Field data-invalid className="w-fit">
              <FieldLabel htmlFor="ez-otp-invalid">Verification code</FieldLabel>
              <InputOTP id="ez-otp-invalid" name="otp-invalid" maxLength={6} value={expiredCode} onChange={setExpiredCode}>
                <InputOTPGroup>
                  {[0, 1, 2, 3, 4, 5].map((i) => (
                    <InputOTPSlot key={i} index={i} aria-invalid />
                  ))}
                </InputOTPGroup>
              </InputOTP>
              <FieldError>That code has expired. Request a new one.</FieldError>
            </Field>
          </Preview>
          <Preview label="Disabled" center>
            <InputOTP name="otp-disabled" aria-label="Verification code" maxLength={6} value="104729" disabled>
              <InputOTPGroup>
                {[0, 1, 2, 3, 4, 5].map((i) => (
                  <InputOTPSlot key={i} index={i} />
                ))}
              </InputOTPGroup>
            </InputOTP>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="item" title="Item" description="Item lays out a row of media, title, description and actions for lists, settings and search results.">
        <PreviewGrid>
          <Preview label="Variants" className="bg-background">
            <div className="flex flex-col gap-3">
              <Item>
                <ItemContent>
                  <ItemTitle>Default</ItemTitle>
                  <ItemDescription>No border or fill, for dense lists.</ItemDescription>
                </ItemContent>
                <ItemActions>
                  <Button variant="outline" size="sm">
                    Open
                  </Button>
                </ItemActions>
              </Item>
              <Item variant="outline">
                <ItemContent>
                  <ItemTitle>Outline</ItemTitle>
                  <ItemDescription>A hairline border, for items that stand alone.</ItemDescription>
                </ItemContent>
                <ItemActions>
                  <Button variant="outline" size="sm">
                    Open
                  </Button>
                </ItemActions>
              </Item>
              <Item variant="muted">
                <ItemContent>
                  <ItemTitle>Muted</ItemTitle>
                  <ItemDescription>A soft fill, for secondary content.</ItemDescription>
                </ItemContent>
                <ItemActions>
                  <Button variant="outline" size="sm">
                    Open
                  </Button>
                </ItemActions>
              </Item>
            </div>
          </Preview>
          <Preview label="Sizes" className="bg-background">
            <div className="flex flex-col gap-3">
              <Item variant="outline">
                <ItemMedia variant="icon">
                  <CircleCheckIcon />
                </ItemMedia>
                <ItemContent>
                  <ItemTitle>Your profile is verified</ItemTitle>
                  <ItemDescription>Default size, with a description.</ItemDescription>
                </ItemContent>
              </Item>
              <Item variant="outline" size="sm">
                <ItemMedia variant="icon">
                  <MailIcon />
                </ItemMedia>
                <ItemContent>
                  <ItemTitle>3 unread messages</ItemTitle>
                </ItemContent>
                <ItemActions>
                  <ChevronRightIcon className="size-4 text-muted-foreground" />
                </ItemActions>
              </Item>
              <Item variant="outline" size="xs">
                <ItemMedia variant="icon">
                  <FileIcon />
                </ItemMedia>
                <ItemContent>
                  <ItemTitle>Q3 roadmap.pdf</ItemTitle>
                </ItemContent>
                <ItemActions>
                  <span className="text-xs text-faint tabular-nums">2.4 MB</span>
                </ItemActions>
              </Item>
            </div>
          </Preview>
          <Preview label="Group with avatars" className="bg-background">
            <ItemGroup className="gap-0">
              {[
                ["AL", "Ada Lovelace", "ada@acme.dev", "Owner"],
                ["GH", "Grace Hopper", "grace@acme.dev", "Admin"],
                ["KJ", "Katherine Johnson", "katherine@acme.dev", "Member"],
              ].map(([initials, name, email, role], i) => (
                <React.Fragment key={email}>
                  {i > 0 ? <ItemSeparator className="my-0" /> : null}
                  <Item role="listitem" size="sm">
                    <ItemMedia>
                      <Avatar>
                        <AvatarFallback>{initials}</AvatarFallback>
                      </Avatar>
                    </ItemMedia>
                    <ItemContent>
                      <ItemTitle>{name}</ItemTitle>
                      <ItemDescription>{email}</ItemDescription>
                    </ItemContent>
                    <ItemActions>
                      <Badge variant={role === "Owner" ? "secondary" : "outline"}>{role}</Badge>
                    </ItemActions>
                  </Item>
                </React.Fragment>
              ))}
            </ItemGroup>
          </Preview>
          <Preview label="As links" className="bg-background">
            <ItemGroup className="gap-2">
              {(
                [
                  ["Quarterly report", "Updated 2 hours ago", FolderIcon],
                  ["Invoices", "12 files", CreditCardIcon],
                  ["Team inbox", "3 unread", MailIcon],
                ] as const
              ).map(([title, desc, Icon]) => (
                <Item key={title} role="listitem" variant="outline" render={<a href="#" onClick={stay} />}>
                  <ItemMedia variant="icon">
                    <Icon />
                  </ItemMedia>
                  <ItemContent>
                    <ItemTitle>{title}</ItemTitle>
                    <ItemDescription>{desc}</ItemDescription>
                  </ItemContent>
                  <ItemActions>
                    <ChevronRightIcon className="size-4 text-muted-foreground" />
                  </ItemActions>
                </Item>
              ))}
            </ItemGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="kbd" title="Kbd" description="Kbd shows a key or a key combination the reader can press.">
        <PreviewGrid>
          <Preview label="Keys and combinations" center className="bg-background">
            <div className="flex flex-col items-center gap-4">
              <div className="flex flex-wrap items-center justify-center gap-2">
                <Kbd>⌘</Kbd>
                <Kbd>⇧</Kbd>
                <Kbd>⌥</Kbd>
                <Kbd>⌃</Kbd>
                <Kbd>↵</Kbd>
                <Kbd>Esc</Kbd>
                <Kbd>Tab</Kbd>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-4">
                <KbdGroup>
                  <Kbd>⌘</Kbd>
                  <Kbd>K</Kbd>
                </KbdGroup>
                <KbdGroup>
                  <Kbd>Ctrl</Kbd>
                  <Kbd>⇧</Kbd>
                  <Kbd>P</Kbd>
                </KbdGroup>
                <KbdGroup>
                  <Kbd>G</Kbd>
                  <span className="px-0.5 font-sans text-xs text-faint">then</span>
                  <Kbd>I</Kbd>
                </KbdGroup>
              </div>
            </div>
          </Preview>
          <Preview label="In text, a button and a tooltip" center className="bg-background">
            <div className="flex flex-col items-center gap-4">
              <p className="text-sm text-muted-foreground">
                Press{" "}
                <KbdGroup>
                  <Kbd>⌘</Kbd>
                  <Kbd>K</Kbd>
                </KbdGroup>{" "}
                to search everything.
              </p>
              <div className="flex flex-wrap items-center justify-center gap-2">
                <Button variant="outline">
                  Accept <Kbd>↵</Kbd>
                </Button>
                <Tooltip>
                  <TooltipTrigger render={<Button variant="outline" />}>Save</TooltipTrigger>
                  <TooltipContent>
                    Save draft{" "}
                    <KbdGroup>
                      <Kbd>⌘</Kbd>
                      <Kbd>S</Kbd>
                    </KbdGroup>
                  </TooltipContent>
                </Tooltip>
              </div>
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="label" title="Label" description="Label names a control, and clicking it focuses or toggles that control.">
        <PreviewGrid>
          <Preview label="With a checkbox and a switch" center>
            <div className="flex flex-col gap-4">
              <div className="flex items-center gap-2">
                <Checkbox id="ez-label-terms" name="terms" />
                <Label htmlFor="ez-label-terms">Accept the terms of service</Label>
              </div>
              <div className="flex items-center gap-2">
                <Switch id="ez-label-beta" name="beta" />
                <Label htmlFor="ez-label-beta">Try beta features</Label>
              </div>
            </div>
          </Preview>
          <Preview label="With an input, and disabled" center>
            <div className="flex w-full max-w-72 flex-col gap-4">
              <div className="flex flex-col gap-2">
                <Label htmlFor="ez-label-name">Project name</Label>
                <Input id="ez-label-name" name="project" placeholder="Design system" />
              </div>
              <div className="group flex flex-col gap-2" data-disabled="true">
                <Label htmlFor="ez-label-key">Project key</Label>
                <Input id="ez-label-key" name="key" defaultValue="DS" disabled />
              </div>
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="menubar" title="Menubar" description="Menubar keeps an app’s commands in a row of menus, like a desktop application.">
        <Preview center>
          <Menubar className="w-fit">
            <MenubarMenu>
              <MenubarTrigger>File</MenubarTrigger>
              <MenubarContent className="w-52">
                <MenubarGroup>
                  <MenubarItem>
                    New issue <MenubarShortcut>C</MenubarShortcut>
                  </MenubarItem>
                  <MenubarItem>
                    New project <MenubarShortcut>⇧P</MenubarShortcut>
                  </MenubarItem>
                </MenubarGroup>
                <MenubarSeparator />
                <MenubarGroup>
                  <MenubarSub>
                    <MenubarSubTrigger>Export</MenubarSubTrigger>
                    <MenubarSubContent>
                      <MenubarGroup>
                        <MenubarItem>CSV</MenubarItem>
                        <MenubarItem>JSON</MenubarItem>
                        <MenubarItem>Markdown</MenubarItem>
                      </MenubarGroup>
                    </MenubarSubContent>
                  </MenubarSub>
                  <MenubarItem>
                    Print <MenubarShortcut>⌘P</MenubarShortcut>
                  </MenubarItem>
                </MenubarGroup>
              </MenubarContent>
            </MenubarMenu>
            <MenubarMenu>
              <MenubarTrigger>Edit</MenubarTrigger>
              <MenubarContent className="w-52">
                <MenubarGroup>
                  <MenubarItem>
                    Undo <MenubarShortcut>⌘Z</MenubarShortcut>
                  </MenubarItem>
                  <MenubarItem>
                    Redo <MenubarShortcut>⇧⌘Z</MenubarShortcut>
                  </MenubarItem>
                </MenubarGroup>
                <MenubarSeparator />
                <MenubarGroup>
                  <MenubarItem>
                    Copy link <MenubarShortcut>⇧⌘C</MenubarShortcut>
                  </MenubarItem>
                  <MenubarItem variant="destructive">Delete issue</MenubarItem>
                </MenubarGroup>
              </MenubarContent>
            </MenubarMenu>
            <MenubarMenu>
              <MenubarTrigger>View</MenubarTrigger>
              <MenubarContent className="w-52">
                <MenubarGroup>
                  <MenubarCheckboxItem defaultChecked>Show completed</MenubarCheckboxItem>
                  <MenubarCheckboxItem>Show sub-issues</MenubarCheckboxItem>
                </MenubarGroup>
                <MenubarSeparator />
                <MenubarGroup>
                  <MenubarLabel inset>Group by</MenubarLabel>
                  <MenubarRadioGroup defaultValue="status">
                    <MenubarRadioItem value="status">Status</MenubarRadioItem>
                    <MenubarRadioItem value="assignee">Assignee</MenubarRadioItem>
                    <MenubarRadioItem value="priority">Priority</MenubarRadioItem>
                  </MenubarRadioGroup>
                </MenubarGroup>
              </MenubarContent>
            </MenubarMenu>
            <MenubarMenu>
              <MenubarTrigger>Help</MenubarTrigger>
              <MenubarContent className="w-52">
                <MenubarGroup>
                  <MenubarItem>Documentation</MenubarItem>
                  <MenubarItem>
                    Keyboard shortcuts <MenubarShortcut>?</MenubarShortcut>
                  </MenubarItem>
                  <MenubarItem>Contact support</MenubarItem>
                </MenubarGroup>
              </MenubarContent>
            </MenubarMenu>
          </Menubar>
        </Preview>
      </DocSection>

      <DocSection id="native-select" title="Native select" description="Native select is the browser’s own select, styled to match, for long lists and mobile pickers.">
        <PreviewGrid cols={3}>
          <Preview label="Default" center>
            <Field className="max-w-56">
              <FieldLabel htmlFor="ez-ns-plan">Plan</FieldLabel>
              <NativeSelect id="ez-ns-plan" name="plan" className="w-full" defaultValue="pro">
                <NativeSelectOption value="free">Free</NativeSelectOption>
                <NativeSelectOption value="pro">Pro</NativeSelectOption>
                <NativeSelectOption value="team">Team</NativeSelectOption>
                <NativeSelectOption value="enterprise">Enterprise</NativeSelectOption>
              </NativeSelect>
            </Field>
          </Preview>
          <Preview label="Option groups" center>
            <Field className="max-w-56">
              <FieldLabel htmlFor="ez-ns-region">Region</FieldLabel>
              <NativeSelect id="ez-ns-region" name="region" className="w-full" defaultValue="fra">
                <NativeSelectOptGroup label="Europe">
                  <NativeSelectOption value="fra">Frankfurt</NativeSelectOption>
                  <NativeSelectOption value="lhr">London</NativeSelectOption>
                </NativeSelectOptGroup>
                <NativeSelectOptGroup label="Americas">
                  <NativeSelectOption value="cmh">Ohio</NativeSelectOption>
                  <NativeSelectOption value="pdx">Oregon</NativeSelectOption>
                </NativeSelectOptGroup>
                <NativeSelectOptGroup label="Asia Pacific">
                  <NativeSelectOption value="nrt">Tokyo</NativeSelectOption>
                  <NativeSelectOption value="sin">Singapore</NativeSelectOption>
                </NativeSelectOptGroup>
              </NativeSelect>
            </Field>
          </Preview>
          <Preview label="Small" center>
            <NativeSelect size="sm" name="ez-ns-sort" aria-label="Sort by" defaultValue="newest">
              <NativeSelectOption value="newest">Newest first</NativeSelectOption>
              <NativeSelectOption value="oldest">Oldest first</NativeSelectOption>
              <NativeSelectOption value="slowest">Slowest first</NativeSelectOption>
            </NativeSelect>
          </Preview>
          <Preview label="Disabled" center>
            <Field data-disabled className="max-w-56">
              <FieldLabel htmlFor="ez-ns-disabled">Billing currency</FieldLabel>
              <NativeSelect id="ez-ns-disabled" name="currency" className="w-full" disabled defaultValue="eur">
                <NativeSelectOption value="eur">Euro (EUR)</NativeSelectOption>
                <NativeSelectOption value="usd">US dollar (USD)</NativeSelectOption>
              </NativeSelect>
            </Field>
          </Preview>
          <Preview label="Invalid" center>
            <Field data-invalid className="max-w-56">
              <FieldLabel htmlFor="ez-ns-invalid">Role</FieldLabel>
              <NativeSelect id="ez-ns-invalid" name="role" className="w-full" aria-invalid defaultValue="">
                <NativeSelectOption value="" disabled>
                  Choose a role
                </NativeSelectOption>
                <NativeSelectOption value="admin">Admin</NativeSelectOption>
                <NativeSelectOption value="member">Member</NativeSelectOption>
              </NativeSelect>
              <FieldError>Choose a role to send the invite.</FieldError>
            </Field>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="navigation-menu" title="Navigation menu" description="Navigation menu holds a site’s top-level links, with panels that open for each section.">
        <Preview className="min-h-64">
          <NavigationMenu>
            <NavigationMenuList>
              <NavigationMenuItem>
                <NavigationMenuTrigger>Product</NavigationMenuTrigger>
                <NavigationMenuContent>
                  <ul role="list" className="grid w-[min(30rem,calc(100vw-2rem))] gap-0.5 sm:grid-cols-2">
                    {productLinks.map(([title, desc]) => (
                      <li key={title}>
                        <NavigationMenuLink href="#" onClick={stay} className="flex-col items-start gap-0.5">
                          <div className="text-sm text-foreground">{title}</div>
                          <div className="text-sm text-pretty text-muted-foreground">{desc}</div>
                        </NavigationMenuLink>
                      </li>
                    ))}
                  </ul>
                </NavigationMenuContent>
              </NavigationMenuItem>
              <NavigationMenuItem>
                <NavigationMenuTrigger>Resources</NavigationMenuTrigger>
                <NavigationMenuContent>
                  <ul role="list" className="grid w-[min(18rem,calc(100vw-2rem))] gap-0.5">
                    {resourceLinks.map(([title, desc, Icon]) => (
                      <li key={title}>
                        <NavigationMenuLink href="#" onClick={stay} className="items-start">
                          <Icon className="mt-0.5 shrink-0 text-muted-foreground" />
                          <div className="flex min-w-0 flex-col gap-0.5">
                            <div className="text-sm text-foreground">{title}</div>
                            <div className="text-sm text-muted-foreground">{desc}</div>
                          </div>
                        </NavigationMenuLink>
                      </li>
                    ))}
                  </ul>
                </NavigationMenuContent>
              </NavigationMenuItem>
              <NavigationMenuItem>
                <NavigationMenuLink href="#" onClick={stay} className={navigationMenuTriggerStyle()}>
                  Pricing
                </NavigationMenuLink>
              </NavigationMenuItem>
            </NavigationMenuList>
          </NavigationMenu>
        </Preview>
      </DocSection>

      <DocSection id="pagination" title="Pagination" description="Pagination moves between pages of a long list and shows where you are.">
        <PreviewGrid>
          <Preview label="Pages" center>
            <Pagination>
              <PaginationContent>
                <PaginationItem>
                  <PaginationPrevious href="#" onClick={stay} />
                </PaginationItem>
                <PaginationItem className="max-sm:hidden">
                  <PaginationLink href="#" onClick={stay}>
                    1
                  </PaginationLink>
                </PaginationItem>
                <PaginationItem className="max-sm:hidden">
                  <PaginationLink href="#" onClick={stay} isActive>
                    2
                  </PaginationLink>
                </PaginationItem>
                <PaginationItem className="max-sm:hidden">
                  <PaginationLink href="#" onClick={stay}>
                    3
                  </PaginationLink>
                </PaginationItem>
                <PaginationItem className="max-sm:hidden">
                  <PaginationEllipsis />
                </PaginationItem>
                <PaginationItem>
                  <PaginationNext href="#" onClick={stay} />
                </PaginationItem>
              </PaginationContent>
            </Pagination>
          </Preview>
          <Preview label="Previous and next only" center>
            <Pagination className="items-center justify-between gap-4">
              <p className="text-sm text-muted-foreground tabular-nums">Runs 21–40 of 312</p>
              <PaginationContent>
                <PaginationItem>
                  <PaginationPrevious href="#" onClick={stay} />
                </PaginationItem>
                <PaginationItem>
                  <PaginationNext href="#" onClick={stay} />
                </PaginationItem>
              </PaginationContent>
            </Pagination>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="popover" title="Popover" description="Popover opens rich content, such as a small form, next to the control that opened it.">
        <PreviewGrid>
          <Preview label="With a form" center>
            <Popover>
              <PopoverTrigger render={<Button variant="outline" />}>Dimensions</PopoverTrigger>
              <PopoverContent>
                <PopoverHeader>
                  <PopoverTitle>Dimensions</PopoverTitle>
                  <PopoverDescription>Set the size of the selected frame.</PopoverDescription>
                </PopoverHeader>
                <FieldGroup className="gap-2.5">
                  <Field orientation="horizontal">
                    <FieldLabel htmlFor="ez-pop-width" className="w-16">
                      Width
                    </FieldLabel>
                    <Input id="ez-pop-width" name="width" defaultValue="1200" inputMode="numeric" className="h-7" />
                  </Field>
                  <Field orientation="horizontal">
                    <FieldLabel htmlFor="ez-pop-height" className="w-16">
                      Height
                    </FieldLabel>
                    <Input id="ez-pop-height" name="height" defaultValue="630" inputMode="numeric" className="h-7" />
                  </Field>
                </FieldGroup>
              </PopoverContent>
            </Popover>
          </Preview>
          <Preview label="Alignment" center>
            {(["start", "center", "end"] as const).map((align) => (
              <Popover key={align}>
                <PopoverTrigger render={<Button variant="outline" size="sm" />}>
                  {align[0].toUpperCase() + align.slice(1)}
                </PopoverTrigger>
                <PopoverContent align={align} className="w-56">
                  <PopoverHeader>
                    <PopoverTitle>Aligned to the {align}</PopoverTitle>
                    <PopoverDescription>The popover lines up with this edge of its trigger.</PopoverDescription>
                  </PopoverHeader>
                </PopoverContent>
              </Popover>
            ))}
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="progress" title="Progress" description="Progress shows how far a task has got when its length is known.">
        <PreviewGrid>
          <Preview label="Values">
            <div className="flex flex-col gap-5">
              {[0, 25, 60, 100].map((v) => (
                <Progress key={v} value={v} aria-label={v + "% complete"} />
              ))}
            </div>
          </Preview>
          <Preview label="With label and value">
            <UploadProgress />
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="radio-group" title="Radio group" description="Radio group picks exactly one option from a short list that is visible at once.">
        <PreviewGrid>
          <Preview label="Default" center>
            <RadioGroup name="ez-density" defaultValue="comfortable" className="w-fit">
              {["Default", "Comfortable", "Compact"].map((v) => (
                <Field key={v} orientation="horizontal">
                  <RadioGroupItem value={v.toLowerCase()} id={"ez-radio-" + v.toLowerCase()} />
                  <FieldLabel htmlFor={"ez-radio-" + v.toLowerCase()}>{v}</FieldLabel>
                </Field>
              ))}
            </RadioGroup>
          </Preview>
          <Preview label="With descriptions">
            <FieldSet>
              <FieldLegend variant="label">Notify me about</FieldLegend>
              <RadioGroup name="ez-notify" defaultValue="mentions">
                {[
                  ["all", "All activity", "Every comment, run and status change."],
                  ["mentions", "Mentions only", "When someone writes your name."],
                  ["none", "Nothing", "You can still check your inbox."],
                ].map(([value, title, desc]) => (
                  <Field key={value} orientation="horizontal">
                    <RadioGroupItem value={value} id={"ez-notify-" + value} />
                    <FieldContent>
                      <FieldLabel htmlFor={"ez-notify-" + value}>{title}</FieldLabel>
                      <FieldDescription>{desc}</FieldDescription>
                    </FieldContent>
                  </Field>
                ))}
              </RadioGroup>
            </FieldSet>
          </Preview>
          <Preview label="Choice cards">
            <RadioGroup name="ez-plan" defaultValue="pro">
              {[
                ["hobby", "Hobby", "One project, community support."],
                ["pro", "Pro", "Unlimited projects and preview URLs."],
                ["team", "Team", "Roles, audit log and SSO."],
              ].map(([value, title, desc]) => (
                <FieldLabel key={value} htmlFor={"ez-plan-" + value} className="bg-background">
                  <Field orientation="horizontal">
                    <FieldContent>
                      <FieldTitle>{title}</FieldTitle>
                      <FieldDescription>{desc}</FieldDescription>
                    </FieldContent>
                    <RadioGroupItem value={value} id={"ez-plan-" + value} />
                  </Field>
                </FieldLabel>
              ))}
            </RadioGroup>
          </Preview>
          <Preview label="Disabled and invalid">
            <div className="flex flex-col gap-5">
              <RadioGroup name="ez-radio-disabled" defaultValue="weekly" disabled>
                {["Daily", "Weekly"].map((v) => (
                  <Field key={v} orientation="horizontal" data-disabled>
                    <RadioGroupItem value={v.toLowerCase()} id={"ez-radio-d-" + v.toLowerCase()} />
                    <FieldLabel htmlFor={"ez-radio-d-" + v.toLowerCase()}>{v} backups</FieldLabel>
                  </Field>
                ))}
              </RadioGroup>
              <FieldSet>
                <FieldLegend variant="label">Visibility</FieldLegend>
                <RadioGroup name="ez-radio-invalid">
                  {["Public", "Private"].map((v) => (
                    <Field key={v} orientation="horizontal" data-invalid>
                      <RadioGroupItem value={v.toLowerCase()} id={"ez-radio-i-" + v.toLowerCase()} aria-invalid />
                      <FieldLabel htmlFor={"ez-radio-i-" + v.toLowerCase()}>{v}</FieldLabel>
                    </Field>
                  ))}
                </RadioGroup>
                <FieldError>Choose who can see this project.</FieldError>
              </FieldSet>
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="resizable" title="Resizable" description="Resizable splits a region into panels the reader can drag to resize.">
        <PreviewGrid>
          <Preview label="Horizontal, with handles">
            <ResizablePanelGroup orientation="horizontal" className="h-56! overflow-hidden rounded-lg bg-background ring-1 ring-border/50 ring-inset">
              <ResizablePanel defaultSize="38%" minSize="25%">
                <div className="flex h-full min-w-0 flex-col gap-0.5 p-2">
                  <p className="px-1.5 pb-1 text-xs text-faint">Files</p>
                  {files.map(([name, dir]) => (
                    <div key={name} className="flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 first-of-type:bg-muted">
                      <FileIcon className="size-3.5 shrink-0 text-muted-foreground" />
                      <p className="min-w-0 truncate text-sm" title={dir + "/" + name}>
                        {name}
                      </p>
                    </div>
                  ))}
                </div>
              </ResizablePanel>
              <ResizableHandle withHandle />
              <ResizablePanel defaultSize="62%" minSize="30%">
                <pre className="h-full overflow-hidden p-3 font-mono text-xs/5 text-muted-foreground">
                  {'router.get("/runs", async (c) => {\n  const runs = await db.runs\n    .where("project_id", c.id)\n    .limit(50)\n})'}
                </pre>
              </ResizablePanel>
            </ResizablePanelGroup>
          </Preview>
          <Preview label="Vertical, nested">
            <ResizablePanelGroup orientation="horizontal" className="h-56! overflow-hidden rounded-lg bg-background ring-1 ring-border/50 ring-inset">
              <ResizablePanel defaultSize="50%" minSize="25%">
                <div className="flex h-full items-center justify-center p-3 text-sm text-muted-foreground">Editor</div>
              </ResizablePanel>
              <ResizableHandle />
              <ResizablePanel defaultSize="50%" minSize="25%">
                <ResizablePanelGroup orientation="vertical">
                  <ResizablePanel defaultSize="55%" minSize="25%">
                    <div className="flex h-full items-center justify-center p-3 text-sm text-muted-foreground">Preview</div>
                  </ResizablePanel>
                  <ResizableHandle />
                  <ResizablePanel defaultSize="45%" minSize="20%">
                    <pre className="h-full overflow-hidden p-3 font-mono text-xs/5 text-faint">{"$ bun test apps/api\n✓ 48 passed in 1.9s"}</pre>
                  </ResizablePanel>
                </ResizablePanelGroup>
              </ResizablePanel>
            </ResizablePanelGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="scroll-area" title="Scroll area" description="Scroll area scrolls a fixed-size region with an overlay scrollbar that fades when idle.">
        <PreviewGrid>
          <Preview label="Vertical">
            <ScrollArea className="h-56 rounded-lg bg-background ring-1 ring-border/50 ring-inset">
              <div className="p-3 pr-4">
                <p className="pb-1 text-xs text-faint">Releases</p>
                <ul role="list">
                  {releases.map(([version, date]) => (
                    <li key={version} className="flex items-baseline justify-between gap-3 border-t border-border py-2 first:border-t-0">
                      <p className="font-mono text-xs/5">{version}</p>
                      <p className="text-sm text-muted-foreground tabular-nums">{date}</p>
                    </li>
                  ))}
                </ul>
              </div>
            </ScrollArea>
          </Preview>
          <Preview label="Horizontal">
            <ScrollArea scrollbars="horizontal" className="rounded-lg bg-background ring-1 ring-border/50 ring-inset">
              <ul role="list" className="flex w-max gap-2 p-3">
                {branches.map(([branch, env]) => (
                  <li key={branch} className="flex w-40 shrink-0 flex-col gap-1 rounded-lg bg-panel p-3 ring-1 ring-border/50 ring-inset">
                    <p className="truncate font-mono text-xs">{branch}</p>
                    <p className="text-sm text-muted-foreground">{env}</p>
                  </li>
                ))}
              </ul>
            </ScrollArea>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="select" title="Select" description="Select picks one value from a list in a popup, with groups for longer lists.">
        <PreviewGrid cols={3}>
          <Preview label="Default" center>
            <Select name="ez-timezone" items={timezones} defaultValue="europe-london">
              <SelectTrigger className="w-56" aria-label="Time zone">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {timezones.map((tz) => (
                    <SelectItem key={tz.value} value={tz.value}>
                      {tz.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </Preview>
          <Preview label="Grouped" center>
            <Field className="w-56">
              <FieldLabel>Region</FieldLabel>
              <Select name="ez-region" items={regions} defaultValue={null}>
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Choose a region" />
                </SelectTrigger>
                <SelectContent alignItemWithTrigger={false}>
                  <SelectGroup>
                    <SelectLabel>Europe</SelectLabel>
                    {regions.slice(0, 2).map((r) => (
                      <SelectItem key={r.value} value={r.value}>
                        {r.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                  <SelectSeparator />
                  <SelectGroup>
                    <SelectLabel>Americas</SelectLabel>
                    {regions.slice(2, 4).map((r) => (
                      <SelectItem key={r.value} value={r.value}>
                        {r.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                  <SelectSeparator />
                  <SelectGroup>
                    <SelectLabel>Asia Pacific</SelectLabel>
                    {regions.slice(4).map((r) => (
                      <SelectItem key={r.value} value={r.value}>
                        {r.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>
          </Preview>
          <Preview label="Small" center>
            <Select
              name="ez-sort"
              items={[
                { label: "Newest", value: "newest" },
                { label: "Oldest", value: "oldest" },
                { label: "Slowest", value: "slowest" },
              ]}
              defaultValue="newest"
            >
              <SelectTrigger size="sm" aria-label="Sort by">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="newest">Newest</SelectItem>
                  <SelectItem value="oldest">Oldest</SelectItem>
                  <SelectItem value="slowest">Slowest</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </Preview>
          <Preview label="Disabled" center>
            <Select name="ez-select-disabled" items={timezones} defaultValue="asia-tokyo" disabled>
              <SelectTrigger className="w-56" aria-label="Time zone">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {timezones.map((tz) => (
                    <SelectItem key={tz.value} value={tz.value}>
                      {tz.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </Preview>
          <Preview label="Invalid" center>
            <Field data-invalid className="w-56">
              <FieldLabel>Environment</FieldLabel>
              <Select
                name="ez-env"
                items={[
                  { label: "Production", value: "production" },
                  { label: "Preview", value: "preview" },
                ]}
                defaultValue={null}
              >
                <SelectTrigger className="w-full" aria-invalid>
                  <SelectValue placeholder="Choose an environment" />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="production">Production</SelectItem>
                    <SelectItem value="preview">Preview</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
              <FieldError>Choose where this deploys.</FieldError>
            </Field>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="separator" title="Separator" description="Separator draws a hairline between groups of content, across or down.">
        <PreviewGrid>
          <Preview label="Horizontal" center>
            <div className="flex w-full max-w-72 flex-col gap-3">
              <div className="flex flex-col gap-1">
                <p className="text-sm text-foreground">Mono design system</p>
                <p className="text-sm text-muted-foreground">Components for the web app and the docs.</p>
              </div>
              <Separator />
              <p className="text-sm text-muted-foreground">Last published on Nov 24 by Ada Lovelace.</p>
            </div>
          </Preview>
          <Preview label="Vertical" center>
            <div className="flex h-5 items-center gap-3 text-sm">
              <span>Runs</span>
              <Separator orientation="vertical" />
              <span>Previews</span>
              <Separator orientation="vertical" />
              <span>Insights</span>
              <Separator orientation="vertical" />
              <span>Settings</span>
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="sheet" title="Sheet" description="Sheet slides a panel in from an edge of the screen for detail or a task that keeps the page in view.">
        <PreviewGrid>
          <Preview label="Sides" center>
            {(["top", "right", "bottom", "left"] as const).map((side) => (
              <Sheet key={side}>
                <SheetTrigger render={<Button variant="outline" />}>{side[0].toUpperCase() + side.slice(1)}</SheetTrigger>
                <SheetContent side={side}>
                  <SheetHeader>
                    <SheetTitle>Filters</SheetTitle>
                    <SheetDescription>Narrow the list of runs. This sheet opens from the {side}.</SheetDescription>
                  </SheetHeader>
                </SheetContent>
              </Sheet>
            ))}
          </Preview>
          <Preview label="With a form" center>
            <Sheet>
              <SheetTrigger render={<Button variant="outline" />}>Edit profile</SheetTrigger>
              <SheetContent>
                <SheetHeader>
                  <SheetTitle>Edit profile</SheetTitle>
                  <SheetDescription>Changes are saved when you press save.</SheetDescription>
                </SheetHeader>
                <FieldGroup className="px-4">
                  <Field>
                    <FieldLabel htmlFor="ez-sheet-name">Name</FieldLabel>
                    <Input id="ez-sheet-name" name="name" defaultValue="Ada Lovelace" autoComplete="name" />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="ez-sheet-handle">Username</FieldLabel>
                    <Input id="ez-sheet-handle" name="handle" defaultValue="ada" spellCheck={false} />
                  </Field>
                </FieldGroup>
                <SheetFooter>
                  <Button>Save changes</Button>
                  <SheetClose render={<Button variant="outline" />}>Cancel</SheetClose>
                </SheetFooter>
              </SheetContent>
            </Sheet>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection
        id="sidebar"
        title="Sidebar"
        description="Sidebar is the app’s collapsible navigation, and the one on the left of this page is the live example; below are its menu parts on their own."
      >
        <PreviewGrid>
          <Preview label="Groups, badges, actions and sub-items" center>
            <nav aria-label="Sidebar example" className="w-full max-w-64 rounded-xl border border-border bg-sidebar text-sidebar-foreground">
              <SidebarHeader>
                <SidebarMenu>
                  <SidebarMenuItem>
                    <SidebarMenuButton size="lg">
                      <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
                        <LayersIcon />
                      </div>
                      <div className="flex min-w-0 flex-col gap-0.5 leading-none">
                        <span className="truncate text-sm">Acme</span>
                        <span className="truncate text-xs text-muted-foreground">Pro plan</span>
                      </div>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                </SidebarMenu>
              </SidebarHeader>
              <SidebarGroup>
                <SidebarGroupLabel>Platform</SidebarGroupLabel>
                <SidebarMenu>
                  <SidebarMenuItem>
                    <SidebarMenuButton isActive>
                      <HouseIcon />
                      <span>Home</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                  <SidebarMenuItem>
                    <SidebarMenuButton>
                      <BellIcon />
                      <span>Inbox</span>
                    </SidebarMenuButton>
                    <SidebarMenuBadge>12</SidebarMenuBadge>
                  </SidebarMenuItem>
                  <SidebarMenuItem>
                    <SidebarMenuButton>
                      <FolderIcon />
                      <span>Projects</span>
                    </SidebarMenuButton>
                    <SidebarMenuSub>
                      <SidebarMenuSubItem>
                        <SidebarMenuSubButton href="#" onClick={stay} isActive>
                          <span>Design system</span>
                        </SidebarMenuSubButton>
                      </SidebarMenuSubItem>
                      <SidebarMenuSubItem>
                        <SidebarMenuSubButton href="#" onClick={stay}>
                          <span>Marketing site</span>
                        </SidebarMenuSubButton>
                      </SidebarMenuSubItem>
                    </SidebarMenuSub>
                  </SidebarMenuItem>
                </SidebarMenu>
              </SidebarGroup>
              <SidebarSeparator className="data-horizontal:w-auto" />
              <SidebarGroup>
                <SidebarGroupLabel>Favourites</SidebarGroupLabel>
                <SidebarMenu>
                  {["Q4 launch", "Billing revamp"].map((name) => (
                    <SidebarMenuItem key={name}>
                      <SidebarMenuButton>
                        <StarIcon />
                        <span>{name}</span>
                      </SidebarMenuButton>
                      <SidebarMenuAction aria-label={"More options for " + name}>
                        <MoreHorizontalIcon />
                      </SidebarMenuAction>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroup>
            </nav>
          </Preview>
          <Preview label="Sizes, outline and loading" center>
            <div className="flex w-full max-w-64 flex-col gap-3 rounded-xl border border-border bg-sidebar p-2 text-sidebar-foreground">
              <SidebarMenu className="gap-1">
                <SidebarMenuItem>
                  <SidebarMenuButton size="sm">
                    <TerminalIcon />
                    <span>Small</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton>
                    <TerminalIcon />
                    <span>Default</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton size="lg">
                    <TerminalIcon />
                    <span>Large</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
                <SidebarMenuItem>
                  <SidebarMenuButton variant="outline">
                    <PlusIcon />
                    <span>Outline</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
              <SidebarSeparator className="mx-0" />
              <SidebarMenu>
                {[0, 1, 2].map((i) => (
                  <SidebarMenuItem key={i}>
                    <SidebarMenuSkeleton showIcon />
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="skeleton" title="Skeleton" description="Skeleton holds the shape of content while it loads, so the page doesn’t jump when it arrives.">
        <PreviewGrid cols={3}>
          <Preview label="Profile" center>
            <div className="flex w-full max-w-64 items-center gap-3" aria-hidden>
              <Skeleton className="size-10 shrink-0 rounded-full" />
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <Skeleton className="h-3 w-3/4" />
                <Skeleton className="h-3 w-1/2" />
              </div>
            </div>
          </Preview>
          <Preview label="Card" center>
            <div className="flex w-full max-w-64 flex-col gap-3" aria-hidden>
              <Skeleton className="aspect-[1200/630] w-full rounded-lg" />
              <Skeleton className="h-3 w-4/5" />
              <Skeleton className="h-3 w-3/5" />
            </div>
          </Preview>
          <Preview label="List" center>
            <div className="flex w-full max-w-64 flex-col gap-3" aria-hidden>
              {["w-3/4", "w-1/2", "w-2/3"].map((w) => (
                <div key={w} className="flex items-center gap-3">
                  <Skeleton className="size-4 shrink-0 rounded-sm" />
                  <Skeleton className={"h-3 " + w} />
                  <Skeleton className="ml-auto h-3 w-8" />
                </div>
              ))}
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="slider" title="Slider" description="Slider picks a value or a range by dragging along a track.">
        <PreviewGrid>
          <Preview label="Default and range" center>
            <div className="flex w-full max-w-72 flex-col gap-6">
              <Slider name="ez-volume" aria-label="Volume" defaultValue={40} />
              <Slider name="ez-price" aria-label="Price range" defaultValue={[20, 80]} />
            </div>
          </Preview>
          <Preview label="With label, value and steps" center>
            <div className="w-full max-w-72">
              <BudgetSlider />
            </div>
          </Preview>
          <Preview label="Disabled" center>
            <Slider name="ez-slider-disabled" aria-label="Retention" defaultValue={60} disabled className="max-w-72" />
          </Preview>
          <Preview label="Vertical" center>
            <div className="flex h-40 items-stretch gap-8">
              <Slider name="ez-bass" aria-label="Bass" orientation="vertical" defaultValue={65} />
              <Slider name="ez-treble" aria-label="Treble" orientation="vertical" defaultValue={35} />
              <Slider name="ez-band" aria-label="Frequency band" orientation="vertical" defaultValue={[25, 70]} />
            </div>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="spinner" title="Spinner" description="Spinner shows that something is loading when its length isn’t known.">
        <PreviewGrid>
          <Preview label="Sizes" center>
            <div className="flex items-center gap-5 text-muted-foreground">
              <Spinner className="size-3" />
              <Spinner />
              <Spinner className="size-6" />
              <Spinner className="size-8" />
            </div>
          </Preview>
          <Preview label="In buttons" center>
            <Button disabled>
              <Spinner data-icon="inline-start" /> Deploying…
            </Button>
            <Button variant="outline" size="sm" disabled>
              <Spinner data-icon="inline-start" /> Loading
            </Button>
            <SaveButton />
          </Preview>
          <Preview label="In a badge and an input" center>
            <div className="flex w-full max-w-72 flex-col items-center gap-4">
              <div className="flex gap-2">
                <Badge variant="secondary">
                  <Spinner data-icon="inline-start" /> Building
                </Badge>
                <Badge variant="outline">
                  <Spinner data-icon="inline-start" /> Queued
                </Badge>
              </div>
              <InputGroup>
                <InputGroupInput name="ez-spinner-search" aria-label="Search" defaultValue="deploy" disabled />
                <InputGroupAddon align="inline-end">
                  <Spinner />
                </InputGroupAddon>
              </InputGroup>
            </div>
          </Preview>
          <Preview label="In an item" center>
            <Item variant="outline" className="max-w-80 bg-background">
              <ItemMedia>
                <Spinner />
              </ItemMedia>
              <ItemContent>
                <ItemTitle>Processing payment…</ItemTitle>
                <ItemDescription>This takes a few seconds.</ItemDescription>
              </ItemContent>
              <ItemActions>
                <span className="text-sm text-muted-foreground tabular-nums">$240.00</span>
              </ItemActions>
            </Item>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="switch" title="Switch" description="Switch turns a single setting on or off, and the change applies straight away.">
        <PreviewGrid>
          <Preview label="Default and small" center>
            <div className="flex flex-col gap-4">
              <Field orientation="horizontal">
                <Switch id="ez-switch-default" name="airplane" defaultChecked />
                <FieldLabel htmlFor="ez-switch-default">Email me when a run fails</FieldLabel>
              </Field>
              <Field orientation="horizontal">
                <Switch id="ez-switch-sm" name="compact" size="sm" />
                <FieldLabel htmlFor="ez-switch-sm">Compact rows</FieldLabel>
              </Field>
            </div>
          </Preview>
          <Preview label="Disabled and invalid" center>
            <div className="flex flex-col gap-4">
              <Field orientation="horizontal" data-disabled>
                <Switch id="ez-switch-disabled" name="sso" disabled defaultChecked />
                <FieldLabel htmlFor="ez-switch-disabled">Require SSO (Team plan)</FieldLabel>
              </Field>
              <Field orientation="horizontal" data-invalid>
                <Switch id="ez-switch-invalid" name="consent" aria-invalid />
                <FieldLabel htmlFor="ez-switch-invalid">Accept the data processing terms</FieldLabel>
              </Field>
            </div>
          </Preview>
          <Preview label="With a description" className="md:col-span-2">
            <FieldLabel htmlFor="ez-switch-card" className="bg-background">
              <Field orientation="horizontal">
                <FieldContent>
                  <FieldTitle>Share previews publicly</FieldTitle>
                  <FieldDescription>Anyone with the link can open preview deploys, without signing in.</FieldDescription>
                </FieldContent>
                <Switch id="ez-switch-card" name="public-previews" />
              </Field>
            </FieldLabel>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="table" title="Table" description="Table lays out rows of records with aligned columns for comparing values.">
        <Preview>
          <Table>
            <TableCaption>The last five runs on acme/design-system.</TableCaption>
            <TableHeader>
              <TableRow>
                <TableHead>Run</TableHead>
                <TableHead>Branch</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="text-right">Duration</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {runs.map((run) => (
                <TableRow key={run.id}>
                  <TableCell className="font-mono tabular-nums">{run.id}</TableCell>
                  <TableCell className="font-mono text-muted-foreground">{run.branch}</TableCell>
                  <TableCell>
                    <Badge variant={run.status === "Failed" ? "destructive" : run.status === "Queued" ? "outline" : "secondary"}>{run.status}</Badge>
                  </TableCell>
                  <TableCell className="text-right font-mono tabular-nums">{run.duration}</TableCell>
                </TableRow>
              ))}
            </TableBody>
            <TableFooter>
              <TableRow>
                <TableCell colSpan={3}>Total build time</TableCell>
                <TableCell className="text-right font-mono tabular-nums">
                  {Math.floor(runs.reduce((s, r) => s + r.seconds, 0) / 60)}m {runs.reduce((s, r) => s + r.seconds, 0) % 60}s
                </TableCell>
              </TableRow>
            </TableFooter>
          </Table>
        </Preview>
      </DocSection>

      <DocSection id="tabs" title="Tabs" description="Tabs switch between views of the same subject without leaving the page.">
        <PreviewGrid>
          <Preview label="Default">
            <Tabs defaultValue="overview">
              <TabsList>
                <TabsTrigger value="overview">Overview</TabsTrigger>
                <TabsTrigger value="activity">Activity</TabsTrigger>
                <TabsTrigger value="settings">Settings</TabsTrigger>
              </TabsList>
              <TabsContent value="overview" className="pt-1 text-muted-foreground">
                312 runs this month, 96% passed. The last deploy went out 2 hours ago.
              </TabsContent>
              <TabsContent value="activity" className="pt-1 text-muted-foreground">
                Ada merged “Tighten squircle radius on chips” into main.
              </TabsContent>
              <TabsContent value="settings" className="pt-1 text-muted-foreground">
                Branch protection, environment variables and webhooks.
              </TabsContent>
            </Tabs>
          </Preview>
          <Preview label="Line">
            <Tabs defaultValue="code">
              <TabsList variant="line">
                <TabsTrigger value="code">Code</TabsTrigger>
                <TabsTrigger value="runs">Runs</TabsTrigger>
                <TabsTrigger value="previews">Previews</TabsTrigger>
              </TabsList>
              <TabsContent value="code" className="pt-2 text-muted-foreground">
                48 files changed in the last week.
              </TabsContent>
              <TabsContent value="runs" className="pt-2 text-muted-foreground">
                4 runs are queued behind the deploy.
              </TabsContent>
              <TabsContent value="previews" className="pt-2 text-muted-foreground">
                6 preview URLs are live.
              </TabsContent>
            </Tabs>
          </Preview>
          <Preview label="With icons and a disabled tab">
            <Tabs defaultValue="files">
              <TabsList>
                <TabsTrigger value="files">
                  <FileIcon data-icon="inline-start" /> Files
                </TabsTrigger>
                <TabsTrigger value="terminal">
                  <TerminalIcon data-icon="inline-start" /> Terminal
                </TabsTrigger>
                <TabsTrigger value="billing" disabled>
                  <CreditCardIcon data-icon="inline-start" /> Billing
                </TabsTrigger>
              </TabsList>
            </Tabs>
          </Preview>
          <Preview label="Vertical">
            <Tabs defaultValue="general" orientation="vertical" className="flex-row gap-4">
              <TabsList>
                <TabsTrigger value="general">General</TabsTrigger>
                <TabsTrigger value="members">Members</TabsTrigger>
                <TabsTrigger value="billing">Billing</TabsTrigger>
              </TabsList>
              <TabsContent value="general" className="text-muted-foreground">
                Workspace name, URL and default region.
              </TabsContent>
              <TabsContent value="members" className="text-muted-foreground">
                8 members and 2 pending invites.
              </TabsContent>
              <TabsContent value="billing" className="text-muted-foreground">
                Pro plan, renews on Dec 1.
              </TabsContent>
            </Tabs>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="textarea" title="Textarea" description="Textarea takes several lines of text, and grows with what is typed.">
        <PreviewGrid>
          <Preview label="Default" center>
            <Textarea name="ez-textarea" aria-label="Message" placeholder="Write a message…" className="max-w-80" />
          </Preview>
          <Preview label="With label and description" center>
            <Field className="max-w-80">
              <FieldLabel htmlFor="ez-textarea-notes">Release notes</FieldLabel>
              <Textarea id="ez-textarea-notes" name="notes" placeholder="What changed in this version?" />
              <FieldDescription>Markdown is supported.</FieldDescription>
            </Field>
          </Preview>
          <Preview label="Disabled" center>
            <Field data-disabled className="max-w-80">
              <FieldLabel htmlFor="ez-textarea-disabled">Commit message</FieldLabel>
              <Textarea id="ez-textarea-disabled" name="commit" defaultValue="Tighten squircle radius on chips" disabled />
            </Field>
          </Preview>
          <Preview label="Invalid" center>
            <Field data-invalid className="max-w-80">
              <FieldLabel htmlFor="ez-textarea-invalid">Reason for rollback</FieldLabel>
              <Textarea id="ez-textarea-invalid" name="reason" aria-invalid />
              <FieldError>Add a short reason so the team knows what happened.</FieldError>
            </Field>
          </Preview>
          <Preview label="With a button" className="md:col-span-2">
            <form className="flex flex-col gap-2" onSubmit={(e) => e.preventDefault()}>
              <Textarea name="ez-textarea-feedback" aria-label="Feedback" placeholder="Tell us what you think of the new sidebar." />
              <Button type="submit" className="self-end">
                <SendIcon data-icon="inline-start" /> Send feedback
              </Button>
            </form>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="toast" title="Toast" description="Toast confirms an action or reports an event in a brief message that dismisses itself.">
        <Preview label="Press each one" center>
          <Button
            variant="outline"
            onClick={() => toast.add({ title: "Link copied", description: "Anyone in the workspace can open it." })}
          >
            Default
          </Button>
          <Button
            variant="outline"
            onClick={() => toast.add({ type: "success", title: "Project created", description: "Design Engineering is ready for its first run." })}
          >
            Success
          </Button>
          <Button
            variant="outline"
            onClick={() => toast.add({ type: "error", title: "Deploy failed", description: "Two checks failed. Open the run log to see which." })}
          >
            Error
          </Button>
          <Button
            variant="outline"
            onClick={() => toast.add({ type: "warning", title: "Usage at 90%", description: "Runs pause when the workspace reaches its limit." })}
          >
            Warning
          </Button>
          <Button
            variant="outline"
            onClick={() => toast.add({ type: "info", title: "New version available", description: "Reload to get the latest components." })}
          >
            Info
          </Button>
          <Button
            variant="outline"
            onClick={() => {
              const id = toast.add({
                title: "Project moved to archive",
                actionProps: { children: "Undo", onClick: () => toast.close(id) },
              })
            }}
          >
            With action
          </Button>
          <Button
            variant="outline"
            onClick={() =>
              toast.promise(new Promise((resolve) => setTimeout(resolve, 1800)), {
                loading: { title: "Publishing…", description: "Uploading 12 files." },
                success: { title: "Published", description: "Live at mono.example.com." },
                error: { title: "Publishing failed" },
              })
            }
          >
            Promise
          </Button>
        </Preview>
      </DocSection>

      <DocSection id="toggle" title="Toggle" description="Toggle is a button that stays pressed or unpressed, for a setting that applies to what is in view.">
        <PreviewGrid>
          <Preview label="Default and outline" center className="bg-background">
            <Toggle aria-label="Star project" defaultPressed>
              <StarIcon />
            </Toggle>
            <Toggle aria-label="Bookmark">
              <BookmarkIcon />
            </Toggle>
            <Separator orientation="vertical" className="mx-1 data-vertical:h-5 data-vertical:self-auto" />
            <Toggle variant="outline" defaultPressed>
              <EyeIcon data-icon="inline-start" /> Watch
            </Toggle>
            <Toggle variant="outline">Only mine</Toggle>
          </Preview>
          <Preview label="Sizes and disabled" center className="bg-background">
            <Toggle variant="outline" size="sm" aria-label="Like, small">
              <HeartIcon />
            </Toggle>
            <Toggle variant="outline" aria-label="Like, default">
              <HeartIcon />
            </Toggle>
            <Toggle variant="outline" size="lg" aria-label="Like, large">
              <HeartIcon />
            </Toggle>
            <Toggle variant="outline" disabled>
              <BookmarkIcon data-icon="inline-start" /> Saved
            </Toggle>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="toggle-group" title="Toggle group" description="Toggle group sets one option or several from a row of toggles.">
        <PreviewGrid>
          <Preview label="Single" center className="bg-background">
            <ToggleGroup defaultValue={["week"]} aria-label="Range">
              <ToggleGroupItem value="day">Day</ToggleGroupItem>
              <ToggleGroupItem value="week">Week</ToggleGroupItem>
              <ToggleGroupItem value="month">Month</ToggleGroupItem>
            </ToggleGroup>
          </Preview>
          <Preview label="Outline, joined" center className="bg-background">
            <ToggleGroup variant="outline" spacing={0} defaultValue={["board"]} aria-label="Layout">
              <ToggleGroupItem value="list">List</ToggleGroupItem>
              <ToggleGroupItem value="board">Board</ToggleGroupItem>
              <ToggleGroupItem value="timeline">Timeline</ToggleGroupItem>
            </ToggleGroup>
          </Preview>
          <Preview label="Multiple, small and large" center className="bg-background">
            <div className="flex flex-col items-center gap-3">
              <ToggleGroup multiple size="sm" variant="outline" defaultValue={["starred"]} aria-label="Filters">
                <ToggleGroupItem value="starred" aria-label="Starred">
                  <StarIcon />
                </ToggleGroupItem>
                <ToggleGroupItem value="saved" aria-label="Saved">
                  <BookmarkIcon />
                </ToggleGroupItem>
                <ToggleGroupItem value="liked" aria-label="Liked">
                  <HeartIcon />
                </ToggleGroupItem>
              </ToggleGroup>
              <ToggleGroup multiple size="lg" variant="outline" defaultValue={["starred", "liked"]} aria-label="Filters, large">
                <ToggleGroupItem value="starred" aria-label="Starred">
                  <StarIcon />
                </ToggleGroupItem>
                <ToggleGroupItem value="saved" aria-label="Saved">
                  <BookmarkIcon />
                </ToggleGroupItem>
                <ToggleGroupItem value="liked" aria-label="Liked">
                  <HeartIcon />
                </ToggleGroupItem>
              </ToggleGroup>
            </div>
          </Preview>
          <Preview label="Vertical and disabled" center className="bg-background">
            <ToggleGroup orientation="vertical" variant="outline" spacing={0} defaultValue={["inbox"]} aria-label="Folder">
              <ToggleGroupItem value="inbox">
                <MailIcon data-icon="inline-start" /> Inbox
              </ToggleGroupItem>
              <ToggleGroupItem value="drafts">
                <PenIcon data-icon="inline-start" /> Drafts
              </ToggleGroupItem>
              <ToggleGroupItem value="archive">
                <BoxIcon data-icon="inline-start" /> Archive
              </ToggleGroupItem>
              <ToggleGroupItem value="trash" disabled>
                <Trash2Icon data-icon="inline-start" /> Trash
              </ToggleGroupItem>
            </ToggleGroup>
          </Preview>
        </PreviewGrid>
      </DocSection>

      <DocSection id="tooltip" title="Tooltip" description="Tooltip names an icon button or adds a short hint when the pointer rests on a control or it takes focus.">
        <PreviewGrid>
          <Preview label="Sides" center>
            {(["top", "right", "bottom", "left"] as const).map((side) => (
              <Tooltip key={side}>
                <TooltipTrigger render={<Button variant="outline" />}>{side[0].toUpperCase() + side.slice(1)}</TooltipTrigger>
                <TooltipContent side={side}>Opens on the {side}</TooltipContent>
              </Tooltip>
            ))}
          </Preview>
          <Preview label="Icon buttons and shortcuts" center>
            {(
              [
                ["Copy link", CopyIcon, ["⌘", "C"]],
                ["Rename", PenIcon, ["F2"]],
                ["Settings", SettingsIcon, ["⌘", ","]],
                ["Help", LifeBuoyIcon, ["?"]],
                ["Move to trash", Trash2Icon, ["⌫"]],
                ["More info", InfoIcon, []],
              ] as const
            ).map(([label, Icon, keys]) => (
              <Tooltip key={label}>
                <TooltipTrigger render={<Button variant="ghost" size="icon" aria-label={label} />}>
                  <Icon />
                </TooltipTrigger>
                <TooltipContent>
                  {label}
                  {keys.length ? (
                    <KbdGroup>
                      {keys.map((k) => (
                        <Kbd key={k}>{k}</Kbd>
                      ))}
                    </KbdGroup>
                  ) : null}
                </TooltipContent>
              </Tooltip>
            ))}
          </Preview>
        </PreviewGrid>
      </DocSection>
    </>
  )
}
