import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  BoltIcon,
  CheckIcon,
  CircleCheckIcon,
  SendIcon,
  SparklesIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Shdr21 } from "@workspace/ui/components/shdr-21"
import { cn } from "@workspace/ui/lib/utils"

import {
  buildInitialAgentBriefing,
  generateCaseAgentReply,
  type AdminAgentAction,
  type AdminAgentMessage,
} from "@/components/admin/admin-helpers"
import { ARBIO_ORB_COLORS, ARBIO_ORB_PARAMS } from "@/components/guest/guest-helpers"
import { useArbioStore } from "@/data/store"
import type { CaseRecord, Conversation } from "@/data/types"

const QUICK_PROMPTS = [
  "Draft guest reply",
  "Check backup units",
  "Review budget & refund",
  "Inspect lock & jobs",
] as const

interface TaskAiChatProps {
  activeCase: CaseRecord
  conversation?: Conversation
  messagesByCase: Record<string, AdminAgentMessage[]>
  onUpdateMessages: (
    caseId: string,
    updater: (prev: AdminAgentMessage[]) => AdminAgentMessage[]
  ) => void
  executedActionIds: Set<string>
  onMarkActionExecuted: (actionId: string) => void
  onLoadDraftToGuest?: (draftText: string) => void
  onSwitchToGuest?: () => void
}

function renderFormattedText(body: string, inverted = false) {
  return body.split("\n").map((line, lineIndex) => {
    if (!line.trim()) {
      return <div key={lineIndex} className="h-1.5" />
    }

    const segments = line.split(/(\*\*[^*]+\*\*)/g)
    return (
      <p key={lineIndex} className="leading-relaxed">
        {segments.map((segment, segIndex) => {
          if (segment.startsWith("**") && segment.endsWith("**")) {
            return (
              <strong
                key={segIndex}
                className={cn(
                  "font-semibold",
                  inverted ? "text-primary-foreground" : "text-title"
                )}
              >
                {segment.slice(2, -2)}
              </strong>
            )
          }
          return <React.Fragment key={segIndex}>{segment}</React.Fragment>
        })}
      </p>
    )
  })
}

export function TaskAiChat({
  activeCase,
  conversation,
  messagesByCase,
  onUpdateMessages,
  executedActionIds,
  onMarkActionExecuted,
  onLoadDraftToGuest,
  onSwitchToGuest,
}: TaskAiChatProps) {
  const {
    units,
    reservations,
    smartLocks,
    accessCodes,
    jobs,
    knowledge,
    ownerApprovals,
    sendAgentMessage,
    addCaseTask,
    reassignCaseTeam,
    updateCaseStatus,
    respondOwnerApproval,
    triggerRemoteUnlock,
    recordCaseDecision,
    simulateNextEvent,
  } = useArbioStore()

  const [draft, setDraft] = React.useState("")
  const [isThinking, setIsThinking] = React.useState(false)
  const scrollEndRef = React.useRef<HTMLDivElement | null>(null)
  const timerRef = React.useRef<number | null>(null)

  const initialBriefing = React.useMemo(
    () =>
      buildInitialAgentBriefing({
        cs: activeCase,
        units,
        reservations,
        smartLocks,
        ownerApprovals,
        conversation,
      }),
    [activeCase, units, reservations, smartLocks, ownerApprovals, conversation]
  )

  const messages = React.useMemo(() => {
    const existing = messagesByCase[activeCase.id]
    if (existing && existing.length > 0) return existing
    return [initialBriefing]
  }, [messagesByCase, activeCase.id, initialBriefing])

  const latestGuestMsg = React.useMemo(() => {
    if (!conversation) return null
    for (let i = conversation.messages.length - 1; i >= 0; i--) {
      if (conversation.messages[i]?.isIncoming) return conversation.messages[i]
    }
    return null
  }, [conversation])

  React.useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" })
  }, [messages.length, isThinking])

  React.useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current)
      }
    }
  }, [])

  const sendPrompt = React.useCallback(
    (promptText: string) => {
      const trimmed = promptText.trim()
      if (!trimmed || isThinking) return

      const adminMsg: AdminAgentMessage = {
        id: `admin-${Date.now()}`,
        role: "admin",
        body: trimmed,
        time: "Just now",
      }

      onUpdateMessages(activeCase.id, (prev) => {
        const base = prev.length > 0 ? prev : [initialBriefing]
        return [...base, adminMsg]
      })
      setDraft("")
      setIsThinking(true)

      const caseIdSnapshot = activeCase.id
      const reply = generateCaseAgentReply({
        prompt: trimmed,
        cs: activeCase,
        units,
        reservations,
        smartLocks,
        accessCodes,
        jobs,
        knowledge,
        ownerApprovals,
        conversation,
      })

      timerRef.current = window.setTimeout(() => {
        onUpdateMessages(caseIdSnapshot, (prev) => [...prev, reply])
        setIsThinking(false)
      }, 240)
    },
    [
      activeCase,
      accessCodes,
      conversation,
      initialBriefing,
      isThinking,
      jobs,
      knowledge,
      onUpdateMessages,
      ownerApprovals,
      reservations,
      smartLocks,
      units,
    ]
  )

  const handleExecuteAction = React.useCallback(
    (action: AdminAgentAction) => {
      if (executedActionIds.has(action.id)) return

      switch (action.kind) {
        case "send_guest_reply": {
          const targetConversationId = action.payload.conversationId ?? conversation?.id
          if (targetConversationId && action.payload.text) {
            sendAgentMessage(targetConversationId, action.payload.text)
          }
          break
        }
        case "add_task": {
          if (action.payload.text) {
            addCaseTask(
              activeCase.id,
              action.payload.text,
              action.payload.team ?? activeCase.ownerTeam
            )
          }
          break
        }
        case "reassign_team": {
          if (action.payload.team) {
            reassignCaseTeam(activeCase.id, action.payload.team)
          }
          break
        }
        case "update_status": {
          if (action.payload.status) {
            updateCaseStatus(activeCase.id, action.payload.status)
          }
          break
        }
        case "approve_quote": {
          if (action.payload.approvalId) {
            respondOwnerApproval(
              action.payload.approvalId,
              "approved",
              "Approved via AI Agent"
            )
          }
          break
        }
        case "unlock_door": {
          if (action.payload.lockId) {
            triggerRemoteUnlock(action.payload.lockId)
          }
          break
        }
        case "record_decision": {
          if (action.payload.text) {
            recordCaseDecision(activeCase.id, action.payload.text)
          }
          break
        }
        case "simulate_event": {
          simulateNextEvent(activeCase.id)
          break
        }
      }

      onMarkActionExecuted(action.id)
    },
    [
      activeCase.id,
      activeCase.ownerTeam,
      addCaseTask,
      conversation?.id,
      executedActionIds,
      onMarkActionExecuted,
      reassignCaseTeam,
      recordCaseDecision,
      respondOwnerApproval,
      sendAgentMessage,
      simulateNextEvent,
      triggerRemoteUnlock,
      updateCaseStatus,
    ]
  )

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    sendPrompt(draft)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-panel">
      {/* Pinned 1-line guest context peek — block <p> with truncate so it NEVER overlaps Reply! */}
      {latestGuestMsg && conversation && (
        <div className="flex shrink-0 items-center justify-between gap-2.5 border-b border-border/70 bg-background px-4 py-2.5 text-xs">
          <p className="min-w-0 flex-1 truncate text-muted-foreground">
            <span className="font-medium text-title">{conversation.recipientName}: </span>
            &ldquo;{latestGuestMsg.body}&rdquo;
          </p>
          {onSwitchToGuest && (
            <button
              type="button"
              onClick={onSwitchToGuest}
              className="shrink-0 rounded-md bg-panel px-2 py-1 text-xs font-medium text-title hover:bg-chip"
            >
              Reply
            </button>
          )}
        </div>
      )}

      {/* Calm Message Stream */}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4 sm:px-5">
        {messages.map((msg) => {
          const isAgent = msg.role === "agent"
          return (
            <div
              key={msg.id}
              className={cn("flex flex-col gap-2.5", isAgent ? "items-start" : "items-end")}
            >
              {isAgent ? (
                <div className="w-full space-y-1.5">
                  <div className="flex items-center gap-2">
                    <Shdr21
                      size={18}
                      state="idle"
                      wrapper="none"
                      params={ARBIO_ORB_PARAMS}
                      stateColors={ARBIO_ORB_COLORS}
                    />
                    <span className="text-xs font-semibold text-title">Arbio Agent</span>
                    <span className="font-mono text-[11px] text-faint tabular-nums">
                      {msg.time}
                    </span>
                  </div>
                  <div className="rounded-xl bg-background px-4 py-3 text-sm text-foreground">
                    <div className="space-y-1.5 text-pretty">
                      {renderFormattedText(msg.body, false)}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="max-w-[85%] rounded-xl bg-primary px-3.5 py-2.5 text-sm text-primary-foreground">
                  <div className="space-y-1 text-pretty">
                    {renderFormattedText(msg.body, true)}
                  </div>
                </div>
              )}

              {/* Executable Actions */}
              {isAgent && msg.actions && msg.actions.length > 0 && (
                <div className="flex w-full flex-col gap-2">
                  {msg.actions.map((action) => {
                    const isDone = executedActionIds.has(action.id)
                    return (
                      <div
                        key={action.id}
                        className={cn(
                          "flex items-center justify-between gap-3 rounded-xl px-3.5 py-2.5",
                          isDone ? "bg-success-muted" : "bg-background"
                        )}
                      >
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <div className="flex items-center gap-2">
                            {isDone ? (
                              <CircleCheckIcon className="size-4 shrink-0 text-success" />
                            ) : (
                              <span className="flex size-5 shrink-0 items-center justify-center rounded-md bg-brand text-brand-foreground">
                                <BoltIcon className="size-3" />
                              </span>
                            )}
                            <span className="truncate text-xs font-semibold text-title">
                              {action.label}
                            </span>
                          </div>
                          <p className="truncate pl-7 text-xs text-muted-foreground">
                            {action.description}
                          </p>
                        </div>

                        {isDone ? (
                          <Badge variant="success" className="shrink-0 rounded-md">
                            <CheckIcon className="size-3 shrink-0" />
                            Done
                          </Badge>
                        ) : (
                          <div className="flex shrink-0 items-center gap-1.5">
                            {action.kind === "send_guest_reply" &&
                              action.payload.text &&
                              onLoadDraftToGuest && (
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="xs"
                                  onClick={() => onLoadDraftToGuest(action.payload.text!)}
                                >
                                  Edit
                                </Button>
                              )}
                            <Button
                              type="button"
                              variant="tactile-soft"
                              size="sm"
                              onClick={() => handleExecuteAction(action)}
                            >
                              Run
                            </Button>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )
        })}

        {isThinking && (
          <div className="inline-flex items-center gap-2 rounded-xl bg-background px-3.5 py-2 text-xs text-muted-foreground">
            <SparklesIcon className="size-3.5 text-title" />
            <span>Checking unit, locks &amp; playbooks…</span>
          </div>
        )}
        <div ref={scrollEndRef} />
      </div>

      {/* Clean Anchored Composer */}
      <div className="shrink-0 space-y-2.5 border-t border-border/70 bg-panel px-4 py-3 sm:px-5">
        <div className="flex gap-1.5 overflow-x-auto pb-0.5">
          {QUICK_PROMPTS.map((chip) => (
            <button
              key={chip}
              type="button"
              disabled={isThinking}
              onClick={() => sendPrompt(chip)}
              className="shrink-0 rounded-lg bg-background px-2.5 py-1 text-xs font-medium text-muted-foreground outline-none transition-transform duration-150 ease-out hover:bg-chip hover:text-title focus-visible:ring-2 focus-visible:ring-ring/25 disabled:opacity-50 motion-safe:active:scale-[0.97]"
            >
              {chip}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <Input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={`Ask Agent about ${activeCase.id}…`}
            aria-label="Message Arbio Ops AI Agent"
            enterKeyHint="send"
            className="h-9 flex-1 rounded-lg bg-background max-sm:text-base"
          />
          <Button
            type="submit"
            variant={draft.trim() ? "brand" : "tactile-soft"}
            size="icon"
            disabled={!draft.trim() || isThinking}
            aria-label="Send message"
            className="size-9 shrink-0 rounded-lg"
          >
            <SendIcon className="size-4" />
          </Button>
        </form>
      </div>
    </div>
  )
}
