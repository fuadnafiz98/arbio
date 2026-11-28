import * as React from "react"

import {
  Attachment,
  AttachmentAction,
  AttachmentActions,
  AttachmentContent,
  AttachmentDescription,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
  AttachmentTrigger,
} from "@workspace/ui/components/attachment"
import {
  Bubble,
  BubbleContent,
  BubbleGroup,
  BubbleReactions,
} from "@workspace/ui/components/bubble"
import { Button } from "@workspace/ui/components/button"
import {
  BotIcon,
  CircleCheckIcon,
  CopyIcon,
  FileIcon,
  HistoryIcon,
  ImageIcon,
  LayersIcon,
  RefreshIcon,
  SearchIcon,
  SendIcon,
  TerminalIcon,
  ThumbsUpIcon,
  TriangleAlertIcon,
  UploadIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import {
  Marker,
  MarkerContent,
  MarkerIcon,
} from "@workspace/ui/components/marker"
import {
  Message,
  MessageAvatar,
  MessageContent,
  MessageFooter,
  MessageGroup,
  MessageHeader,
} from "@workspace/ui/components/message"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@workspace/ui/components/message-scroller"
import {
  Questionnaire,
  QuestionnaireActions,
  QuestionnaireChoice,
  QuestionnaireChoiceDescription,
  QuestionnaireChoices,
  QuestionnaireDescription,
  QuestionnaireError,
  QuestionnaireInput,
  QuestionnaireItem,
  QuestionnaireNext,
  QuestionnairePrevious,
  QuestionnaireProgress,
  QuestionnaireSkip,
  QuestionnaireSubmit,
  QuestionnaireTitle,
} from "@workspace/ui/components/questionnaire"
import { Spinner } from "@workspace/ui/components/spinner"
import { toast } from "@workspace/ui/components/toast"
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@workspace/ui/components/trace"

import { cn } from "@workspace/ui/lib/utils"

import { DocSection, Preview, PreviewGrid } from "@/components/doc-section"

/* Threads sit on the page canvas, so muted fills and avatars read against it. */
function Stage({
  children,
  className,
}: {
  children: React.ReactNode
  className?: string
}) {
  return (
    <div
      className={cn(
        "rounded-lg bg-background p-4 ring-1 ring-border/50 ring-inset",
        className
      )}
    >
      {children}
    </div>
  )
}

function AssistantAvatar() {
  return (
    <MessageAvatar className="size-8 text-muted-foreground">
      <BotIcon className="size-4" aria-hidden="true" />
    </MessageAvatar>
  )
}

/* ---------- attachment ---------- */

function AttachmentSection() {
  return (
    <DocSection
      id="attachment"
      title="Attachment"
      description="A file the user attached to a message, with its upload state and actions."
    >
      <PreviewGrid>
        <Preview label="With actions">
          <div className="flex flex-col gap-2">
            <Attachment className="w-full">
              <AttachmentMedia>
                <FileIcon />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle>Q3 board deck.pdf</AttachmentTitle>
                <AttachmentDescription>PDF, 2.4 MB</AttachmentDescription>
              </AttachmentContent>
              <AttachmentActions>
                <AttachmentAction aria-label="Remove Q3 board deck.pdf">
                  <XIcon />
                </AttachmentAction>
              </AttachmentActions>
            </Attachment>
            <Attachment className="w-full">
              <AttachmentTrigger
                aria-label="Open p95-latency.csv"
                onClick={() =>
                  toast.add({
                    title: "Opening p95-latency.csv",
                    description: "The file opens in a side panel.",
                  })
                }
              />
              <AttachmentMedia>
                <FileIcon />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle>p95-latency.csv</AttachmentTitle>
                <AttachmentDescription>
                  CSV, 48 KB · click to open
                </AttachmentDescription>
              </AttachmentContent>
            </Attachment>
          </div>
        </Preview>
        <Preview label="States">
          <div className="flex flex-col gap-2">
            <Attachment className="w-full" state="idle">
              <AttachmentMedia>
                <UploadIcon />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle>Drop a file to attach</AttachmentTitle>
                <AttachmentDescription>Up to 25 MB</AttachmentDescription>
              </AttachmentContent>
            </Attachment>
            <Attachment className="w-full" state="uploading">
              <AttachmentMedia>
                <Spinner />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle>screen-recording.mov</AttachmentTitle>
                <AttachmentDescription>Uploading, 64%</AttachmentDescription>
              </AttachmentContent>
            </Attachment>
            <Attachment className="w-full" state="processing">
              <AttachmentMedia>
                <Spinner />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle>support-tickets.json</AttachmentTitle>
                <AttachmentDescription>
                  Reading 1,204 tickets…
                </AttachmentDescription>
              </AttachmentContent>
            </Attachment>
            <Attachment className="w-full" state="error">
              <AttachmentMedia>
                <TriangleAlertIcon />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle>export-2026-11.zip</AttachmentTitle>
                <AttachmentDescription>
                  Larger than the 25 MB limit.
                </AttachmentDescription>
              </AttachmentContent>
              <AttachmentActions>
                <AttachmentAction aria-label="Retry export-2026-11.zip">
                  <RefreshIcon />
                </AttachmentAction>
              </AttachmentActions>
            </Attachment>
          </div>
        </Preview>
        <Preview label="Sizes">
          <div className="flex flex-col items-start gap-2">
            {(["default", "sm", "xs"] as const).map((size) => (
              <Attachment key={size} size={size}>
                <AttachmentMedia>
                  <FileIcon />
                </AttachmentMedia>
                <AttachmentContent>
                  <AttachmentTitle>runs.ts</AttachmentTitle>
                  <AttachmentDescription>
                    {size === "default"
                      ? "Default"
                      : size === "sm"
                        ? "Small"
                        : "Extra small"}
                  </AttachmentDescription>
                </AttachmentContent>
              </Attachment>
            ))}
          </div>
        </Preview>
        <Preview label="Vertical, in a group">
          <AttachmentGroup>
            {[
              "hero@2x.png",
              "og-image.png",
              "favicon.svg",
              "empty-state.png",
              "onboarding.png",
            ].map((name) => (
              <Attachment key={name} orientation="vertical" size="sm">
                <AttachmentMedia>
                  <ImageIcon />
                </AttachmentMedia>
                <AttachmentContent>
                  <AttachmentTitle>{name}</AttachmentTitle>
                  <AttachmentDescription>Image</AttachmentDescription>
                </AttachmentContent>
              </Attachment>
            ))}
          </AttachmentGroup>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- bubble ---------- */

const bubbleVariants: [
  (
    | "default"
    | "secondary"
    | "muted"
    | "tinted"
    | "outline"
    | "ghost"
    | "destructive"
  ),
  string,
][] = [
  ["default", "Can you rerun the load test on the preview?"],
  ["secondary", "Sure, starting it now."],
  ["muted", "This one is quieter, for system notes."],
  ["tinted", "A softer fill drawn from the primary ink."],
  ["outline", "An outlined bubble sits on any surface."],
  ["ghost", "Ghost bubbles drop the fill, for long assistant replies."],
  ["destructive", "The message couldn’t be sent. Try again."],
]

function BubbleSection() {
  return (
    <DocSection
      id="bubble"
      title="Bubble"
      description="The rounded container that holds one message’s text."
    >
      <PreviewGrid>
        <Preview label="Variants">
          <Stage className="flex flex-col gap-3">
            {bubbleVariants.map(([variant, text]) => (
              <div key={variant} className="flex flex-col gap-1">
                <span className="text-xs text-faint">{variant}</span>
                <Bubble variant={variant}>
                  <BubbleContent>{text}</BubbleContent>
                </Bubble>
              </div>
            ))}
          </Stage>
        </Preview>
        <div className="flex min-w-0 flex-col gap-4">
          <Preview label="Grouped, both sides">
            <Stage className="flex flex-col gap-4">
              <BubbleGroup>
                <Bubble variant="secondary">
                  <BubbleContent>The deploy finished.</BubbleContent>
                </Bubble>
                <Bubble variant="secondary">
                  <BubbleContent>
                    p95 is back to 162ms on /api/runs.
                  </BubbleContent>
                </Bubble>
              </BubbleGroup>
              <BubbleGroup>
                <Bubble align="end">
                  <BubbleContent>Nice. Merge it.</BubbleContent>
                </Bubble>
                <Bubble align="end">
                  <BubbleContent>And close the incident.</BubbleContent>
                </Bubble>
              </BubbleGroup>
            </Stage>
          </Preview>
          <Preview label="With reactions">
            <Stage className="pb-7">
              <Bubble variant="secondary">
                <BubbleContent>Shipped v2.14 to production.</BubbleContent>
                <BubbleReactions>
                  <ThumbsUpIcon className="size-3.5" aria-hidden="true" />
                  <span className="text-xs tabular-nums">3</span>
                </BubbleReactions>
              </Bubble>
            </Stage>
          </Preview>
          <Preview label="As buttons, for suggestions">
            <div className="flex flex-wrap gap-2">
              {["Summarise this run", "Why did it fail?", "Open the logs"].map(
                (s) => (
                  <Bubble key={s} variant="outline" className="max-w-full">
                    <BubbleContent
                      render={<button type="button" />}
                      onClick={() =>
                        toast.add({ title: "Sent", description: s })
                      }
                    >
                      {s}
                    </BubbleContent>
                  </Bubble>
                )
              )}
            </div>
          </Preview>
        </div>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- marker ---------- */

function MarkerSection() {
  return (
    <DocSection
      id="marker"
      title="Marker"
      description="A quiet line between messages that records time, progress or a change in the thread."
    >
      <PreviewGrid>
        <Preview label="With an icon">
          <div className="flex flex-col gap-3">
            <Marker>
              <MarkerIcon>
                <CircleCheckIcon />
              </MarkerIcon>
              <MarkerContent>Worked for 42s and changed 1 file</MarkerContent>
            </Marker>
            <Marker>
              <MarkerIcon>
                <Spinner />
              </MarkerIcon>
              <MarkerContent>Thinking…</MarkerContent>
            </Marker>
            <Marker>
              <MarkerIcon>
                <HistoryIcon />
              </MarkerIcon>
              <MarkerContent>
                Restored from a checkpoint. <a href="#marker">View changes</a>
              </MarkerContent>
            </Marker>
          </div>
        </Preview>
        <Preview label="Separator and border">
          <div className="flex flex-col gap-5">
            <Marker variant="separator">
              <MarkerContent>Today</MarkerContent>
            </Marker>
            <Marker variant="separator">
              <MarkerContent>Mira Chen joined the thread</MarkerContent>
            </Marker>
            <Marker variant="border">
              <MarkerContent>Earlier messages</MarkerContent>
            </Marker>
          </div>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- message ---------- */

function MessageSection() {
  return (
    <DocSection
      id="message"
      title="Message"
      description="One turn in a conversation: who said it, what they said and what you can do with it."
    >
      <PreviewGrid>
        <Preview label="Assistant and user">
          <Stage className="flex flex-col gap-5">
            <Message align="end">
              <MessageContent>
                <Bubble>
                  <BubbleContent>
                    Why did the checkout test fail on main?
                  </BubbleContent>
                </Bubble>
              </MessageContent>
            </Message>
            <Message>
              <AssistantAvatar />
              <MessageContent>
                <Bubble variant="secondary">
                  <BubbleContent>
                    The payment mock timed out once. A single retry fixes it;
                    I’ve opened a pull request.
                  </BubbleContent>
                </Bubble>
              </MessageContent>
            </Message>
          </Stage>
        </Preview>
        <Preview label="Header and footer">
          <Stage className="flex flex-col gap-5">
            <Message>
              <MessageAvatar className="size-8 text-xs text-muted-foreground">
                MC
              </MessageAvatar>
              <MessageContent>
                <MessageHeader>Mira Chen · 14:02</MessageHeader>
                <Bubble variant="secondary">
                  <BubbleContent>
                    Can we ship the fix before the 3pm freeze?
                  </BubbleContent>
                </Bubble>
                <MessageFooter>Seen</MessageFooter>
              </MessageContent>
            </Message>
            <Message>
              <AssistantAvatar />
              <MessageContent>
                <MessageHeader>Assistant</MessageHeader>
                <Bubble variant="ghost">
                  <BubbleContent>
                    Yes. The pull request is green and needs one approval.
                  </BubbleContent>
                </Bubble>
                <MessageFooter className="gap-0.5">
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    aria-label="Copy reply"
                  >
                    <CopyIcon />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    aria-label="Good reply"
                  >
                    <ThumbsUpIcon />
                  </Button>
                  <Button variant="ghost" size="icon-xs" aria-label="Try again">
                    <RefreshIcon />
                  </Button>
                </MessageFooter>
              </MessageContent>
            </Message>
          </Stage>
        </Preview>
        <Preview label="Grouped" className="md:col-span-2">
          <Stage>
            <MessageGroup>
              <Message align="end">
                <MessageContent>
                  <Bubble>
                    <BubbleContent>Deploy the fix to preview.</BubbleContent>
                  </Bubble>
                </MessageContent>
              </Message>
              <Message align="end">
                <MessageContent>
                  <Bubble>
                    <BubbleContent>Then send me the link.</BubbleContent>
                  </Bubble>
                  <MessageFooter>14:06</MessageFooter>
                </MessageContent>
              </Message>
            </MessageGroup>
          </Stage>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- message scroller ---------- */

function ThreadItems() {
  return (
    <>
      <MessageScrollerItem>
        <Marker variant="separator">
          <MarkerContent>Today</MarkerContent>
        </Marker>
      </MessageScrollerItem>
      <MessageScrollerItem>
        <Message align="end">
          <MessageContent>
            <Attachment size="sm">
              <AttachmentMedia>
                <FileIcon />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle>p95-latency.csv</AttachmentTitle>
                <AttachmentDescription>CSV, 48 KB</AttachmentDescription>
              </AttachmentContent>
            </Attachment>
            <Bubble>
              <BubbleContent>
                The p95 on /api/runs doubled after Tuesday’s deploy. Can you
                find what changed?
              </BubbleContent>
            </Bubble>
            <MessageFooter>14:02</MessageFooter>
          </MessageContent>
        </Message>
      </MessageScrollerItem>
      <MessageScrollerItem>
        <Message>
          <AssistantAvatar />
          <MessageContent>
            <Trace>
              <TraceLine>
                <TraceIcon>
                  <SearchIcon />
                </TraceIcon>
                <TraceTitle>Read 3 files</TraceTitle>
                <TraceDescription>0.8s</TraceDescription>
              </TraceLine>
              <TraceLine>
                <TraceIcon>
                  <TerminalIcon />
                </TraceIcon>
                <TraceTitle>Ran git log --since=tuesday</TraceTitle>
                <TraceDescription>1.2s</TraceDescription>
              </TraceLine>
            </Trace>
            <Bubble variant="ghost">
              <BubbleContent>
                Migration 0042 replaced the index on runs.project_id, so every
                list query now scans the table. Adding a composite index brings
                it back.
              </BubbleContent>
            </Bubble>
          </MessageContent>
        </Message>
      </MessageScrollerItem>
      <MessageScrollerItem>
        <Marker>
          <MarkerIcon>
            <CircleCheckIcon />
          </MarkerIcon>
          <MarkerContent>Worked for 42s and changed 1 file</MarkerContent>
        </Marker>
      </MessageScrollerItem>
    </>
  )
}

const replies = [
  "Deployed to preview. The link is in the run.",
  "p95 on the preview is 158ms, back under the 200ms budget.",
  "I’ve added a note to the incident and closed it.",
]

function LiveThread() {
  const [turns, setTurns] = React.useState<
    { id: number; ask: string; reply: string }[]
  >([])
  const asks = [
    "Ship it to preview.",
    "How does it look now?",
    "Close the incident.",
  ]
  const next = turns.length
  return (
    <div className="flex flex-col gap-3">
      <MessageScrollerProvider defaultScrollPosition="end" autoScroll>
        <MessageScroller className="h-80 rounded-lg bg-background ring-1 ring-border/50 ring-inset">
          <MessageScrollerViewport aria-label="Live conversation">
            <MessageScrollerContent className="gap-5 p-4">
              <ThreadItems />
              {turns.map((t) => (
                <React.Fragment key={t.id}>
                  <MessageScrollerItem>
                    <Message align="end">
                      <MessageContent>
                        <Bubble>
                          <BubbleContent>{t.ask}</BubbleContent>
                        </Bubble>
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                  <MessageScrollerItem>
                    <Message>
                      <AssistantAvatar />
                      <MessageContent>
                        <Bubble variant="secondary">
                          <BubbleContent>{t.reply}</BubbleContent>
                        </Bubble>
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                </React.Fragment>
              ))}
            </MessageScrollerContent>
          </MessageScrollerViewport>
          <MessageScrollerButton />
        </MessageScroller>
      </MessageScrollerProvider>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-faint">
          {next < asks.length
            ? "New messages scroll into view."
            : "That’s the whole thread."}
        </span>
        <div className="flex gap-2">
          <Button
            variant="ghost"
            size="sm"
            disabled={!turns.length}
            onClick={() => setTurns([])}
          >
            Reset
          </Button>
          <Button
            size="sm"
            disabled={next >= asks.length}
            onClick={() =>
              setTurns((t) => [
                ...t,
                { id: t.length, ask: asks[t.length], reply: replies[t.length] },
              ])
            }
          >
            <SendIcon data-icon="inline-start" />
            Send a message
          </Button>
        </div>
      </div>
    </div>
  )
}

function MessageScrollerSection() {
  return (
    <DocSection
      id="message-scroller"
      title="Message scroller"
      description="The scrolling thread that opens at the latest message, follows new ones and offers a way back down."
    >
      <PreviewGrid>
        <Preview label="Opens at the end">
          <MessageScrollerProvider defaultScrollPosition="end">
            <MessageScroller className="h-80 rounded-lg bg-background ring-1 ring-border/50 ring-inset">
              <MessageScrollerViewport aria-label="Conversation">
                <MessageScrollerContent className="gap-5 p-4">
                  <ThreadItems />
                  <MessageScrollerItem>
                    <Message align="end">
                      <MessageContent>
                        <Bubble>
                          <BubbleContent>Ship it to preview.</BubbleContent>
                        </Bubble>
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                  <MessageScrollerItem>
                    <Message>
                      <AssistantAvatar />
                      <MessageContent>
                        <Trace>
                          <TraceLine status="running">
                            <TraceIcon>
                              <Spinner />
                            </TraceIcon>
                            <TraceTitle>Deploying to preview</TraceTitle>
                          </TraceLine>
                        </Trace>
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                </MessageScrollerContent>
              </MessageScrollerViewport>
              <MessageScrollerButton />
            </MessageScroller>
          </MessageScrollerProvider>
        </Preview>
        <Preview label="Follows new messages">
          <LiveThread />
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- questionnaire ---------- */

function QuestionnaireSection() {
  return (
    <DocSection
      id="questionnaire"
      title="Questionnaire"
      description="A short set of questions the assistant asks inline, one at a time, with keyboard shortcuts."
    >
      <PreviewGrid>
        <Preview label="Several steps, letter shortcuts">
          <Questionnaire
            shortcuts="letters"
            onSubmit={(e) => {
              e.preventDefault()
              toast.add({
                type: "success",
                title: "Workspace tuned",
                description: "Your default views now match your answers.",
              })
            }}
          >
            <QuestionnaireProgress />
            <QuestionnaireItem name="focus" required>
              <QuestionnaireTitle>
                What do you mostly work on?
              </QuestionnaireTitle>
              <QuestionnaireDescription>
                We use this to pick your default views.
              </QuestionnaireDescription>
              <QuestionnaireChoices>
                <QuestionnaireChoice value="frontend">
                  Frontend
                </QuestionnaireChoice>
                <QuestionnaireChoice value="backend">
                  Backend and APIs
                </QuestionnaireChoice>
                <QuestionnaireChoice value="infra">
                  Infrastructure
                </QuestionnaireChoice>
              </QuestionnaireChoices>
            </QuestionnaireItem>
            <QuestionnaireItem name="tools" multiple>
              <QuestionnaireTitle>
                Which tools should we connect?
              </QuestionnaireTitle>
              <QuestionnaireChoices>
                <QuestionnaireChoice value="github">
                  GitHub
                  <QuestionnaireChoiceDescription>
                    Runs start on every push.
                  </QuestionnaireChoiceDescription>
                </QuestionnaireChoice>
                <QuestionnaireChoice value="linear">
                  Linear
                  <QuestionnaireChoiceDescription>
                    Failed runs open an issue.
                  </QuestionnaireChoiceDescription>
                </QuestionnaireChoice>
                <QuestionnaireChoice value="slack">
                  Slack
                  <QuestionnaireChoiceDescription>
                    Deploys post to a channel.
                  </QuestionnaireChoiceDescription>
                </QuestionnaireChoice>
              </QuestionnaireChoices>
            </QuestionnaireItem>
            <QuestionnaireItem name="team">
              <QuestionnaireTitle>
                How many people are on your team?
              </QuestionnaireTitle>
              <QuestionnaireInput
                type="number"
                placeholder="12"
                aria-label="Team size"
              />
            </QuestionnaireItem>
            <QuestionnaireActions>
              <QuestionnairePrevious />
              <QuestionnaireSkip />
              <QuestionnaireNext />
              <QuestionnaireSubmit>Finish</QuestionnaireSubmit>
            </QuestionnaireActions>
          </Questionnaire>
        </Preview>
        <Preview label="One required question, number shortcuts">
          <Questionnaire
            shortcuts="numbers"
            onSubmit={(e) => {
              e.preventDefault()
              toast.add({
                type: "success",
                title: "Rollback scheduled",
                description: "Production returns to v2.13.2 in a minute.",
              })
            }}
          >
            <QuestionnaireItem name="rollback" required>
              <QuestionnaireTitle>
                Production errors are up 4×. What should I do?
              </QuestionnaireTitle>
              <QuestionnaireDescription>
                Pick one; nothing changes until you confirm.
              </QuestionnaireDescription>
              <QuestionnaireChoices>
                <QuestionnaireChoice value="rollback">
                  Roll back to v2.13.2
                  <QuestionnaireChoiceDescription>
                    Takes about a minute.
                  </QuestionnaireChoiceDescription>
                </QuestionnaireChoice>
                <QuestionnaireChoice value="flag">
                  Turn off the new checkout flag
                  <QuestionnaireChoiceDescription>
                    Keeps the rest of the release.
                  </QuestionnaireChoiceDescription>
                </QuestionnaireChoice>
                <QuestionnaireChoice value="wait">
                  Keep watching for 10 minutes
                </QuestionnaireChoice>
              </QuestionnaireChoices>
              <QuestionnaireError>
                Choose an option to continue.
              </QuestionnaireError>
            </QuestionnaireItem>
            <QuestionnaireActions>
              <QuestionnaireSubmit>Confirm</QuestionnaireSubmit>
            </QuestionnaireActions>
          </Questionnaire>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

/* ---------- trace ---------- */

function TraceSection() {
  return (
    <DocSection
      id="trace"
      title="Trace"
      description="The steps an assistant took – files read, commands run – shown as compact, expandable lines."
    >
      <PreviewGrid>
        <Preview label="Statuses">
          <Trace>
            <TraceLine>
              <TraceIcon>
                <CircleCheckIcon />
              </TraceIcon>
              <TraceTitle>Ran the unit tests</TraceTitle>
              <TraceDescription>1m 04s</TraceDescription>
            </TraceLine>
            <TraceLine status="running">
              <TraceIcon>
                <Spinner />
              </TraceIcon>
              <TraceTitle>Deploying to preview</TraceTitle>
            </TraceLine>
            <TraceLine status="pending">
              <TraceIcon>
                <LayersIcon />
              </TraceIcon>
              <TraceTitle>Run the load test again</TraceTitle>
            </TraceLine>
            <TraceLine status="error">
              <TraceIcon>
                <TriangleAlertIcon />
              </TraceIcon>
              <TraceTitle>Load test timed out</TraceTitle>
              <TraceDescription>30s</TraceDescription>
            </TraceLine>
          </Trace>
        </Preview>
        <Preview label="Expandable">
          <Trace>
            <TraceCollapsible defaultOpen>
              <TraceCollapsibleTrigger>
                <TraceLine>
                  <TraceIcon>
                    <SearchIcon />
                  </TraceIcon>
                  <TraceTitle>Read 3 files</TraceTitle>
                  <TraceDescription>0.8s</TraceDescription>
                </TraceLine>
              </TraceCollapsibleTrigger>
              <TraceCollapsibleContent>
                <p className="font-mono text-xs/5">
                  apps/api/src/routes/runs.ts
                </p>
                <p className="font-mono text-xs/5">apps/api/db/schema.sql</p>
                <p className="font-mono text-xs/5">
                  apps/api/db/migrations/0042.sql
                </p>
              </TraceCollapsibleContent>
            </TraceCollapsible>
            <TraceCollapsible>
              <TraceCollapsibleTrigger>
                <TraceLine>
                  <TraceIcon>
                    <TerminalIcon />
                  </TraceIcon>
                  <TraceTitle>Ran git log --since=tuesday</TraceTitle>
                  <TraceDescription>1.2s</TraceDescription>
                </TraceLine>
              </TraceCollapsibleTrigger>
              <TraceCollapsibleContent>
                <p className="font-mono text-xs/5">
                  a41c9e2 Replace runs index (migration 0042)
                </p>
                <p className="font-mono text-xs/5">
                  7d02b11 Bump vite to 7.1.4
                </p>
              </TraceCollapsibleContent>
            </TraceCollapsible>
            <TraceCollapsible>
              <TraceCollapsibleTrigger>
                <TraceLine status="error">
                  <TraceIcon>
                    <TriangleAlertIcon />
                  </TraceIcon>
                  <TraceTitle>Typecheck failed</TraceTitle>
                </TraceLine>
              </TraceCollapsibleTrigger>
              <TraceCollapsibleContent>
                <p className="font-mono text-xs/5">
                  src/routes/runs.ts:42 – Type ‘string’ is not assignable to
                  type ‘number’.
                </p>
              </TraceCollapsibleContent>
            </TraceCollapsible>
          </Trace>
        </Preview>
        <Preview label="In a reply" className="md:col-span-2">
          <Stage>
            <Message>
              <AssistantAvatar />
              <MessageContent>
                <Trace>
                  <TraceLine>
                    <TraceIcon>
                      <SearchIcon />
                    </TraceIcon>
                    <TraceTitle>Searched for “runs_started_at_idx”</TraceTitle>
                    <TraceDescription>4 results</TraceDescription>
                  </TraceLine>
                  <TraceLine>
                    <TraceIcon>
                      <FileIcon />
                    </TraceIcon>
                    <TraceTitle>Edited apps/api/db/schema.sql</TraceTitle>
                    <TraceDescription>+2 −1</TraceDescription>
                  </TraceLine>
                </Trace>
                <Bubble variant="ghost">
                  <BubbleContent>
                    I replaced the single-column index with a composite one on
                    (project_id, started_at).
                  </BubbleContent>
                </Bubble>
              </MessageContent>
            </Message>
          </Stage>
        </Preview>
      </PreviewGrid>
    </DocSection>
  )
}

export function ConversationSections() {
  return (
    <>
      <AttachmentSection />
      <BubbleSection />
      <MarkerSection />
      <MessageSection />
      <MessageScrollerSection />
      <QuestionnaireSection />
      <TraceSection />
    </>
  )
}
