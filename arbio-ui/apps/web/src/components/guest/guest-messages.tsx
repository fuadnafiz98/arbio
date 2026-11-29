import * as React from "react"
import { LinearDots } from "loading-dev"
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
import { Avatar, AvatarFallback, AvatarImage } from "@workspace/ui/components/avatar"
import { Badge } from "@workspace/ui/components/badge"
import { Bubble, BubbleContent } from "@workspace/ui/components/bubble"
import { Button } from "@workspace/ui/components/button"
import { Dialog, DialogContent, DialogTitle } from "@workspace/ui/components/dialog"
import {
  ArrowLeftIcon,
  ArrowUpIcon,
  AudioWaveIcon,
  BadgeCheckIcon,
  BoltIcon,
  CheckIcon,
  CheckSeenIcon,
  CheckSentIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CopyIcon,
  EyeIcon,
  HouseIcon,
  ImageIcon,
  MicIcon,
  PhoneIcon,
  SearchIcon,
  Settings2Icon,
  XIcon,
} from "@workspace/ui/components/icons"
import { Logo } from "@workspace/ui/components/logo"
import { Marker, MarkerContent } from "@workspace/ui/components/marker"
import {
  Message,
  MessageAvatar,
  MessageContent,
  MessageFooter,
  MessageHeader,
} from "@workspace/ui/components/message"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
  useMessageScroller,
} from "@workspace/ui/components/message-scroller"
import { Shdr21 } from "@workspace/ui/components/shdr-21"
import { VoiceMessagePlayer } from "@workspace/ui/components/voice-message-player"
import { VoiceRecorderBar } from "@workspace/ui/components/voice-recorder-bar"
import {
  Drawer,
  DrawerContent,
  DrawerHeader,
  DrawerTitle,
} from "@workspace/ui/components/drawer"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { useArbioStore } from "@/data/store"
import type {
  AccessCode,
  AgentRunState,
  ArbioUnit,
  CallKind,
  CaseRecord,
  ChatMessage,
  Conversation,
  GuestEntryConsent,
  Reservation,
  SmartLockDevice,
} from "@/data/types"
import {
  resolveMediaUrl,
  type UnlockResponse,
  type VoiceNoteResponse,
} from "@/lib/api-client"
import {
  ARBIO_ORB_COLORS,
  ARBIO_ORB_PARAMS,
  formatChannelName,
  formatConfirmationCode,
  formatDateRange,
  formatDayDivider,
  formatGuestCount,
  formatListTimestamp,
  formatMessageTime,
  formatNumber,
  formatWeekdayDate,
  getHostInfo,
  getInitials,
  getUnitPhotos,
  QUICK_MESSAGE_PROMPTS,
} from "./guest-helpers"

export interface ThreadEntry {
  reservation: Reservation
  unit: ArbioUnit
  conversation?: Conversation
  isPast: boolean
}

interface GuestMessagesProps {
  threads: ThreadEntry[]
  selectedReservationId: string
  onSelectReservation: (reservationId: string) => void
  accessCodes: AccessCode[]
  smartLocks: SmartLockDevice[]
  cases: CaseRecord[]
  backendConnected?: boolean
  agentRun?: AgentRunState
  onSendMessage: (
    reservationId: string,
    body: string,
    files?: File[]
  ) => unknown | Promise<unknown>
  onSendVoiceNote?: (
    reservationId: string,
    audioBlob: Blob,
    options?: { filename?: string; wantAudioReply?: boolean; transcriptHint?: string }
  ) => Promise<VoiceNoteResponse | null>
  onMarkRead: (conversationId: string) => void
  onRemoteUnlock: (lockId: string) => { ok: boolean; message: string }
  onRemoteUnlockAsync?: (
    lockId: string,
    context?: { reservationId?: string; caseId?: string; actor?: string }
  ) => Promise<UnlockResponse>
  onGrantConsent?: (
    caseId: string,
    payload: {
      reservationResourceId: string
      kind: "entry" | "move" | "fallback_booking" | "contact"
      termsSummary: string
      attendedOnly?: boolean
    }
  ) => Promise<boolean>
  onOpenVoice: (reservationId: string, kind?: CallKind) => void
  onOpenCall: (reservationId: string) => void
  draft: string
  onDraftChange: (value: string) => void
}

interface PendingPhoto {
  id: string
  name: string
  url: string
  file?: File
}

/** Keeps the newest guest message, first live AI reply, and inline entry cards visible as they arrive. */
function AutoScrollChat({
  sendNonce,
  timelineSignature,
  viewportRef,
}: {
  sendNonce: number
  timelineSignature: string
  viewportRef: React.RefObject<HTMLDivElement | null>
}) {
  const { scrollToEnd } = useMessageScroller()
  const stickToEndRef = React.useRef(true)
  const lastSendNonceRef = React.useRef(sendNonce)

  React.useEffect(() => {
    const el = viewportRef.current
    if (!el) return
    const updateStickiness = () => {
      const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
      stickToEndRef.current = distanceFromBottom <= 160
    }
    updateStickiness()
    el.addEventListener("scroll", updateStickiness, { passive: true })
    return () => el.removeEventListener("scroll", updateStickiness)
  }, [viewportRef])

  React.useEffect(() => {
    const isExplicitSend = sendNonce > lastSendNonceRef.current
    if (isExplicitSend) {
      lastSendNonceRef.current = sendNonce
      stickToEndRef.current = true
    }
    if (!stickToEndRef.current && !isExplicitSend) return

    const ensureAtBottom = (behavior: ScrollBehavior) => {
      scrollToEnd({ behavior })
      const el = viewportRef.current
      if (el) {
        const remaining = el.scrollHeight - el.scrollTop - el.clientHeight
        if (remaining > 4) {
          el.scrollTo({ top: el.scrollHeight, behavior })
        }
      }
    }

    let raf2 = 0
    const raf1 = window.requestAnimationFrame(() => {
      ensureAtBottom("smooth")
      raf2 = window.requestAnimationFrame(() => {
        ensureAtBottom("auto")
      })
    })
    const settleTimer = window.setTimeout(() => {
      if (stickToEndRef.current) {
        ensureAtBottom("auto")
      }
    }, 120)

    return () => {
      window.cancelAnimationFrame(raf1)
      window.cancelAnimationFrame(raf2)
      window.clearTimeout(settleTimer)
    }
  }, [sendNonce, timelineSignature, scrollToEnd, viewportRef])

  return null
}

function formatFriendlyVisitAt(iso?: string | null): string {
  if (!iso) return "Time to be confirmed"
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return iso
  return new Intl.DateTimeFormat("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(parsed)
}

type GuestTimelineItem =
  | {
      kind: "message"
      at: string
      sortMs: number
      tieBreak: number
      msg: ChatMessage
    }
  | {
      kind: "entry_consent"
      at: string
      sortMs: number
      tieBreak: number
      card: GuestEntryConsent
    }

/** Pure-React inline Markdown renderer (**bold**, *italic*, `code`, [label](https://...)). */
function renderInlineMarkdown(text: string, keyPrefix: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = []
  const tokenRe =
    /(\*\*[^*\n]+\*\*|\*[^*\n]+\*|`[^`\n]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\))/g
  let lastIndex = 0
  let match: RegExpExecArray | null
  let idx = 0

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index))
    }
    const token = match[0]
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={`${keyPrefix}-b-${idx++}`} className="font-semibold">
          {token.slice(2, -2)}
        </strong>
      )
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={`${keyPrefix}-i-${idx++}`} className="italic">
          {token.slice(1, -1)}
        </em>
      )
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={`${keyPrefix}-c-${idx++}`}
          className="rounded bg-foreground/10 px-1 py-0.5 font-mono text-[0.85em]"
        >
          {token.slice(1, -1)}
        </code>
      )
    } else if (token.startsWith("[")) {
      const linkMatch = /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/.exec(token)
      if (linkMatch) {
        nodes.push(
          <a
            key={`${keyPrefix}-a-${idx++}`}
            href={linkMatch[2]}
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-2 hover:opacity-80"
          >
            {linkMatch[1]}
          </a>
        )
      } else {
        nodes.push(token)
      }
    }
    lastIndex = match.index + token.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}

/** Renders AI & guest chat messages cleanly without literal Markdown syntax (** / * bullets). */
function FormattedMessageBody({ text }: { text: string }) {
  const lines = text.split("\n")
  const blocks: React.ReactNode[] = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i] ?? ""
    if (!line.trim()) {
      i += 1
      continue
    }

    // Unordered list block (- item, * item, • item)
    if (/^\s*[-*•]\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i] ?? "")) {
        items.push((lines[i] ?? "").replace(/^\s*[-*•]\s+/, ""))
        i += 1
      }
      blocks.push(
        <ul key={`ul-${i}`} className="flex list-disc flex-col gap-1 pl-4">
          {items.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInlineMarkdown(item, `ul-${i}-${idx}`)}
            </li>
          ))}
        </ul>
      )
      continue
    }

    // Ordered list block (1. item)
    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i] ?? "")) {
        items.push((lines[i] ?? "").replace(/^\s*\d+\.\s+/, ""))
        i += 1
      }
      blocks.push(
        <ol key={`ol-${i}`} className="flex list-decimal flex-col gap-1 pl-4">
          {items.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInlineMarkdown(item, `ol-${i}-${idx}`)}
            </li>
          ))}
        </ol>
      )
      continue
    }

    // Heading line (### Title) -> bold paragraph
    if (/^\s*#{1,3}\s+/.test(line)) {
      const heading = line.replace(/^\s*#{1,3}\s+/, "")
      blocks.push(
        <p key={`h-${i}`} className="font-semibold">
          {renderInlineMarkdown(heading, `h-${i}`)}
        </p>
      )
      i += 1
      continue
    }

    // Regular paragraph (merge consecutive plain lines)
    const paraLines: string[] = []
    while (
      i < lines.length &&
      (lines[i] ?? "").trim() !== "" &&
      !/^\s*[-*•]\s+/.test(lines[i] ?? "") &&
      !/^\s*\d+\.\s+/.test(lines[i] ?? "") &&
      !/^\s*#{1,3}\s+/.test(lines[i] ?? "")
    ) {
      paraLines.push(lines[i] ?? "")
      i += 1
    }
    blocks.push(
      <p key={`p-${i}`} className="leading-relaxed">
        {paraLines.map((pl, idx) => (
          <React.Fragment key={idx}>
            {idx > 0 && <br />}
            {renderInlineMarkdown(pl, `p-${i}-${idx}`)}
          </React.Fragment>
        ))}
      </p>
    )
  }

  return <div className="flex flex-col gap-2">{blocks}</div>
}

export function GuestMessages({
  threads,
  selectedReservationId,
  onSelectReservation,
  accessCodes,
  smartLocks,
  cases,
  backendConnected = false,
  agentRun,
  onSendMessage,
  onSendVoiceNote,
  onMarkRead,
  onRemoteUnlock,
  onRemoteUnlockAsync,
  onOpenVoice,
  onOpenCall,
  draft,
  onDraftChange,
}: GuestMessagesProps) {
  const { guestEntryConsents, respondGuestEntryConsent } = useArbioStore()
  const [filter, setFilter] = React.useState<"all" | "unread">("all")
  const [searchOpen, setSearchOpen] = React.useState(false)
  const [searchQuery, setSearchQuery] = React.useState("")
  const [showPast, setShowPast] = React.useState(false)
  const [showReservationPanel, setShowReservationPanel] = React.useState(true)
  const [mobileSheetOpen, setMobileSheetOpen] = React.useState(false)
  const [mobileView, setMobileView] = React.useState<"list" | "thread">("thread")
  const [photoState, setPhotoState] = React.useState<{ rsvId: string; index: number }>({
    rsvId: selectedReservationId,
    index: 0,
  })
  const [copiedCode, setCopiedCode] = React.useState(false)
  const [unlockState, setUnlockState] = React.useState<{
    rsvId: string
    message: string
  } | null>(null)
  const [pendingPhotos, setPendingPhotos] = React.useState<PendingPhoto[]>([])
  const [sentPhotos, setSentPhotos] = React.useState<Record<string, PendingPhoto[]>>({})
  const [isDraggingFiles, setIsDraggingFiles] = React.useState(false)
  const [lightboxPhoto, setLightboxPhoto] = React.useState<PendingPhoto | null>(null)
  const [sending, setSending] = React.useState(false)
  const [sendErrorState, setSendErrorState] = React.useState<{
    rsvId: string
    message: string
  } | null>(null)
  const [sendNonce, setSendNonce] = React.useState(0)
  const sendingRef = React.useRef(false)
  const [recorderMode, setRecorderMode] = React.useState<"idle" | "recording" | "preview">("idle")
  const [activeMicStream, setActiveMicStream] = React.useState<MediaStream | null>(null)
  const [previewVoice, setPreviewVoice] = React.useState<{
    blob: Blob
    url: string
    filename: string
  } | null>(null)
  const [recordSeconds, setRecordSeconds] = React.useState(0)
  const [submittingConsentById, setSubmittingConsentById] = React.useState<
    Record<number, "yes" | "no">
  >({})
  const [consentErrorById, setConsentErrorById] = React.useState<Record<number, string>>({})
  const fileInputRef = React.useRef<HTMLInputElement>(null)
  const audioUploadRef = React.useRef<HTMLInputElement>(null)
  const scrollerViewportRef = React.useRef<HTMLDivElement>(null)
  const mediaRecorderRef = React.useRef<MediaRecorder | null>(null)
  const activeStreamRef = React.useRef<MediaStream | null>(null)
  const stopActionRef = React.useRef<"preview" | "send" | "cancel">("send")
  const recordedChunksRef = React.useRef<Blob[]>([])
  const carouselRef = React.useRef<HTMLDivElement>(null)
  const threadSectionRef = React.useRef<HTMLElement>(null)
  const swipeGestureRef = React.useRef<{
    pointerId: number
    startX: number
    startY: number
    startTime: number
    lastX: number
    active: boolean
  } | null>(null)

  const photoIndex = photoState.rsvId === selectedReservationId ? photoState.index : 0
  const unlockNote = unlockState?.rsvId === selectedReservationId ? unlockState.message : null
  const sendError = sendErrorState?.rsvId === selectedReservationId ? sendErrorState.message : null

  const selectedThread =
    threads.find((t) => t.reservation.resourceId === selectedReservationId) ?? threads[0]

  const activeReservation = selectedThread?.reservation
  const activeUnit = selectedThread?.unit
  const activeConversation = selectedThread?.conversation

  const activeCode = accessCodes.find(
    (c) => c.reservationResourceId === activeReservation?.resourceId && c.status !== "expired"
  )
  const activeLock = smartLocks.find(
    (l) => activeUnit?.lockIds.includes(l.resourceId) && l.provider === "vendor_b"
  )
  const activeCase = activeReservation
    ? cases.find((c) => c.reservationResourceIds.includes(activeReservation.resourceId)) ??
      (activeReservation.lifecycleState === "during_stay" && activeUnit
        ? cases.find(
            (c) => c.scope === "building" && c.unitResourceIds.includes(activeUnit.resourceId)
          )
        : undefined)
    : undefined

  const isAgentWorking = backendConnected ? Boolean(agentRun?.active) : sending

  const filteredActiveThreads = React.useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return threads.filter((t) => {
      if (t.isPast) return false
      if (filter === "unread" && !t.conversation?.hasUnreadMessages) return false
      if (!q) return true
      return (
        t.unit.name.toLowerCase().includes(q) ||
        t.unit.city.toLowerCase().includes(q) ||
        (t.conversation?.messages.some((m) => m.body.toLowerCase().includes(q)) ?? false)
      )
    })
  }, [threads, filter, searchQuery])

  const pastThreads = React.useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return threads.filter((t) => {
      if (!t.isPast) return false
      if (!q) return true
      return t.unit.name.toLowerCase().includes(q) || t.unit.city.toLowerCase().includes(q)
    })
  }, [threads, searchQuery])

  const unreadCount = threads.filter((t) => !t.isPast && t.conversation?.hasUnreadMessages).length

  const handleSelectThread = (entry: ThreadEntry) => {
    onSelectReservation(entry.reservation.resourceId)
    if (entry.conversation?.hasUnreadMessages) {
      onMarkRead(entry.conversation.id)
    }
    setMobileView("thread")
  }

  const addImageFiles = React.useCallback((files: FileList | File[]) => {
    const valid = Array.from(files).filter((f) => f.type.startsWith("image/"))
    if (valid.length === 0) {
      toast.add({
        title: "Only image files are supported",
        description: "Please choose a JPG, PNG, or WebP photo.",
        type: "warning",
      })
      return
    }

    for (const file of valid.slice(0, 6)) {
      const reader = new FileReader()
      reader.onload = () => {
        if (typeof reader.result !== "string") return
        setPendingPhotos((prev) => [
          ...prev.slice(0, 5),
          {
            id: `photo-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            name: file.name,
            url: reader.result as string,
            file,
          },
        ])
      }
      reader.readAsDataURL(file)
    }
  }, [])

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!activeReservation || sendingRef.current) return
    const trimmed = draft.trim()
    if (!trimmed && pendingPhotos.length === 0) return

    const previousDraft = draft
    const previousPhotos = [...pendingPhotos]
    const outgoingText =
      trimmed ||
      (previousPhotos.length === 1
        ? "Sent a photo"
        : `Sent ${previousPhotos.length} photos`)

    const filesToSend = previousPhotos
      .map((p) => p.file)
      .filter((f): f is File => Boolean(f))

    const nextGuestIndex =
      activeConversation?.messages.filter((m) => m.isIncoming).length ?? 0
    const reservationId = activeReservation.resourceId

    sendingRef.current = true
    setSending(true)
    setSendErrorState(null)
    setPendingPhotos([])
    onDraftChange("")
    setSendNonce((n) => n + 1)
    try {
      const result = await onSendMessage(
        reservationId,
        outgoingText,
        filesToSend.length > 0 ? filesToSend : undefined
      )
      if (result === null || result === false) {
        throw new Error("Could not send your message. Please try again.")
      }
      if (previousPhotos.length > 0 && !backendConnected) {
        const key = `${reservationId}:${nextGuestIndex}`
        setSentPhotos((prev) => ({ ...prev, [key]: previousPhotos }))
      }
    } catch (err) {
      onDraftChange(previousDraft)
      setPendingPhotos(previousPhotos)
      setSendErrorState({
        rsvId: reservationId,
        message:
          err instanceof Error && err.message
            ? err.message
            : "Could not send your message. Please try again.",
      })
    } finally {
      sendingRef.current = false
      setSending(false)
    }
  }

  const handleQuickPrompt = async (prompt: string) => {
    if (!activeReservation || sendingRef.current) return
    const reservationId = activeReservation.resourceId

    sendingRef.current = true
    setSending(true)
    setSendErrorState(null)
    setSendNonce((n) => n + 1)
    try {
      const result = await onSendMessage(reservationId, prompt)
      if (result === null || result === false) {
        throw new Error("Could not send your message. Please try again.")
      }
    } catch (err) {
      onDraftChange(prompt)
      setSendErrorState({
        rsvId: reservationId,
        message:
          err instanceof Error && err.message
            ? err.message
            : "Could not send your message. Please try again.",
      })
    } finally {
      sendingRef.current = false
      setSending(false)
    }
  }

  React.useEffect(() => {
    if (recorderMode !== "recording") return
    const timer = window.setInterval(() => setRecordSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(timer)
  }, [recorderMode])

  React.useEffect(() => {
    return () => {
      activeStreamRef.current?.getTracks().forEach((t) => t.stop())
      activeStreamRef.current = null
      if (previewVoice?.url) URL.revokeObjectURL(previewVoice.url)
    }
  }, [previewVoice])

  const dispatchVoiceNoteBlob = React.useCallback(
    async (blob: Blob, filename?: string) => {
      if (!activeReservation || !onSendVoiceNote || sendingRef.current) return
      sendingRef.current = true
      setSending(true)
      setSendNonce((n) => n + 1)
      try {
        const res = await onSendVoiceNote(activeReservation.resourceId, blob, {
          filename,
          wantAudioReply: true,
        })
        if (res?.aiAudioUrl) {
          const url = resolveMediaUrl(res.aiAudioUrl)
          if (url) {
            const audio = new Audio(url)
            void audio.play().catch(() => {})
          }
        }
      } finally {
        sendingRef.current = false
        setSending(false)
      }
    },
    [activeReservation, onSendVoiceNote]
  )

  const handleStartVoiceRecord = async () => {
    if (recorderMode !== "idle") return
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
        audioUploadRef.current?.click()
        return
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const recorder = new MediaRecorder(stream)
      recordedChunksRef.current = []
      activeStreamRef.current = stream
      stopActionRef.current = "send"

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) recordedChunksRef.current.push(ev.data)
      }
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        if (activeStreamRef.current === stream) activeStreamRef.current = null
        setActiveMicStream(null)
        mediaRecorderRef.current = null

        const action = stopActionRef.current
        const blob = new Blob(recordedChunksRef.current, {
          type: recorder.mimeType || "audio/webm",
        })
        recordedChunksRef.current = []

        if (action === "cancel" || blob.size === 0) {
          setRecorderMode("idle")
          setRecordSeconds(0)
          return
        }
        if (action === "preview") {
          const url = URL.createObjectURL(blob)
          setPreviewVoice((prev) => {
            if (prev?.url) URL.revokeObjectURL(prev.url)
            return { blob, url, filename: "voice-note.webm" }
          })
          setRecorderMode("preview")
          return
        }
        setRecorderMode("idle")
        setRecordSeconds(0)
        void dispatchVoiceNoteBlob(blob, "voice-note.webm")
      }
      mediaRecorderRef.current = recorder
      recorder.start(100)
      setActiveMicStream(stream)
      setRecordSeconds(0)
      setRecorderMode("recording")
    } catch {
      audioUploadRef.current?.click()
    }
  }

  const handleStopVoiceRecord = React.useCallback(() => {
    const rec = mediaRecorderRef.current
    if (rec && rec.state !== "inactive") {
      stopActionRef.current = "preview"
      rec.stop()
    }
  }, [])

  const handleCancelVoiceRecord = React.useCallback(() => {
    const rec = mediaRecorderRef.current
    if (rec && rec.state !== "inactive") {
      stopActionRef.current = "cancel"
      rec.stop()
    } else {
      activeStreamRef.current?.getTracks().forEach((t) => t.stop())
      activeStreamRef.current = null
      setActiveMicStream(null)
    }
    setPreviewVoice((prev) => {
      if (prev?.url) URL.revokeObjectURL(prev.url)
      return null
    })
    setRecorderMode("idle")
    setRecordSeconds(0)
  }, [])

  const handleSendVoiceRecord = React.useCallback(() => {
    const rec = mediaRecorderRef.current
    if (rec && rec.state !== "inactive") {
      stopActionRef.current = "send"
      rec.stop()
      return
    }
    if (previewVoice) {
      const { blob, url, filename } = previewVoice
      URL.revokeObjectURL(url)
      setPreviewVoice(null)
      setRecorderMode("idle")
      setRecordSeconds(0)
      void dispatchVoiceNoteBlob(blob, filename)
    }
  }, [previewVoice, dispatchVoiceNoteBlob])

  const handleAudioUploadChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) {
      void dispatchVoiceNoteBlob(file, file.name)
    }
    e.target.value = ""
  }

  const handleTriggerUpload = () => {
    fileInputRef.current?.click()
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      addImageFiles(e.target.files)
    }
    e.target.value = ""
  }

  const handleRemovePendingPhoto = (id: string) => {
    setPendingPhotos((prev) => prev.filter((p) => p.id !== id))
  }

  const handleCopyCode = () => {
    if (!activeCode || activeCode.code.startsWith("vault:")) return
    void navigator.clipboard?.writeText(activeCode.code)
    setCopiedCode(true)
    toast.add({
      title: "Door code copied",
      description: `Code ${activeCode.code} ready to enter on the keypad.`,
    })
    setTimeout(() => setCopiedCode(false), 1800)
  }

  const handleUnlock = async () => {
    if (!activeLock || !activeReservation) return
    if (onRemoteUnlockAsync) {
      const result = await onRemoteUnlockAsync(activeLock.resourceId, {
        reservationId: activeReservation.resourceId,
        caseId: activeCase?.id,
        actor: "guest",
      })
      setUnlockState({ rsvId: activeReservation.resourceId, message: result.message })
      return
    }
    const result = onRemoteUnlock(activeLock.resourceId)
    setUnlockState({ rsvId: activeReservation.resourceId, message: result.message })
  }

  // Strictly scope entry consent cards to the currently selected guest reservation
  const scopedEntryConsents = React.useMemo(() => {
    if (!activeReservation) return []
    return guestEntryConsents.filter(
      (c) => c.reservationResourceId === activeReservation.resourceId
    )
  }, [guestEntryConsents, activeReservation])

  const handleEntryConsentAnswer = React.useCallback(
    async (card: GuestEntryConsent, answer: "yes" | "no") => {
      if (!activeReservation || card.reservationResourceId !== activeReservation.resourceId) {
        return
      }
      if (card.status !== "pending") return
      if (submittingConsentById[card.decisionTicketId]) return

      setSubmittingConsentById((prev) => ({ ...prev, [card.decisionTicketId]: answer }))
      setConsentErrorById((prev) => {
        if (!(card.decisionTicketId in prev)) return prev
        const next = { ...prev }
        delete next[card.decisionTicketId]
        return next
      })
      try {
        const res = await respondGuestEntryConsent(card, answer)
        if (!res.ok) {
          setConsentErrorById((prev) => ({
            ...prev,
            [card.decisionTicketId]: res.error ?? "Could not save your response. Please try again.",
          }))
        }
      } finally {
        setSubmittingConsentById((prev) => {
          if (!(card.decisionTicketId in prev)) return prev
          const next = { ...prev }
          delete next[card.decisionTicketId]
          return next
        })
      }
    },
    [activeReservation, respondGuestEntryConsent, submittingConsentById]
  )

  const groupedTimeline = React.useMemo(() => {
    const combined: GuestTimelineItem[] = []
    const messages = activeConversation?.messages ?? []
    for (let idx = 0; idx < messages.length; idx++) {
      const msg = messages[idx]!
      const parsed = Date.parse(msg.sentAt)
      combined.push({
        kind: "message",
        at: msg.sentAt,
        sortMs: Number.isFinite(parsed) ? parsed : idx,
        tieBreak: idx,
        msg,
      })
    }
    for (let idx = 0; idx < scopedEntryConsents.length; idx++) {
      const card = scopedEntryConsents[idx]!
      const parsed = Date.parse(card.requestedAt)
      combined.push({
        kind: "entry_consent",
        at: card.requestedAt,
        sortMs: Number.isFinite(parsed) ? parsed : Number.MAX_SAFE_INTEGER - 1000 + idx,
        tieBreak: 1_000_000 + card.decisionTicketId,
        card,
      })
    }
    combined.sort((a, b) => {
      if (a.sortMs !== b.sortMs) return a.sortMs - b.sortMs
      return a.tieBreak - b.tieBreak
    })

    const groups: { day: string; items: GuestTimelineItem[] }[] = []
    for (const item of combined) {
      const day = formatDayDivider(item.at)
      const last = groups[groups.length - 1]
      if (!last || last.day !== day) {
        groups.push({ day, items: [item] })
      } else {
        last.items.push(item)
      }
    }
    return groups
  }, [activeConversation?.messages, scopedEntryConsents])

  const timelineSignature = React.useMemo(() => {
    const msgs = activeConversation?.messages ?? []
    const lastMsg = msgs[msgs.length - 1]
    const consentSig = scopedEntryConsents
      .map((c) => `${c.decisionTicketId}:${c.status}:${c.updatedAt}`)
      .join(",")
    return [
      activeReservation?.resourceId ?? "",
      msgs.length,
      lastMsg?.id ?? "",
      lastMsg?.body.length ?? 0,
      consentSig,
      isAgentWorking ? "working" : "idle",
      agentRun?.streamingText.length ?? 0,
    ].join("|")
  }, [
    activeConversation?.messages,
    scopedEntryConsents,
    activeReservation?.resourceId,
    isAgentWorking,
    agentRun?.streamingText.length,
  ])

  const guestMessageIndexById = React.useMemo(() => {
    const map = new Map<string, number>()
    let count = 0
    for (const msg of activeConversation?.messages ?? []) {
      if (msg.isIncoming) {
        map.set(msg.id, count)
        count += 1
      }
    }
    return map
  }, [activeConversation?.messages])

  const seenGuestMessageIds = React.useMemo(() => {
    const msgs = activeConversation?.messages ?? []
    let lastHostIdx = -1
    for (let i = msgs.length - 1; i >= 0; i--) {
      if (!msgs[i]?.isIncoming) {
        lastHostIdx = i
        break
      }
    }
    const seen = new Set<string>()
    for (let i = 0; i < msgs.length; i++) {
      const m = msgs[i]
      if (m && m.isIncoming && !m.id.startsWith("msg-opt-") && i < lastHostIdx) {
        seen.add(m.id)
      }
    }
    return seen
  }, [activeConversation?.messages])

  if (!activeReservation || !activeUnit) return null

  const host = getHostInfo(activeUnit.city)
  const photos = getUnitPhotos(activeUnit.resourceId)

  const scrollToPhoto = (index: number) => {
    setPhotoState({ rsvId: activeReservation.resourceId, index })
    const el = carouselRef.current
    if (el) {
      el.scrollTo({ left: index * el.clientWidth, behavior: "smooth" })
    }
  }

  // Mobile left-edge swipe back to conversation list (1:1 DOM transform tracking, zero React state per move)
  const handleThreadPointerDown = (e: React.PointerEvent<HTMLElement>) => {
    if (e.pointerType === "mouse" || window.innerWidth >= 1024) return
    if (e.clientX > 28) return
    const target = e.target as HTMLElement | null
    if (target?.closest("form, textarea, button, [data-no-edge-swipe]")) return
    swipeGestureRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      startTime: performance.now(),
      lastX: e.clientX,
      active: false,
    }
  }

  const handleThreadPointerMove = (e: React.PointerEvent<HTMLElement>) => {
    const g = swipeGestureRef.current
    if (!g || g.pointerId !== e.pointerId) return
    const dx = e.clientX - g.startX
    const dy = e.clientY - g.startY
    if (!g.active) {
      if (Math.abs(dy) > Math.abs(dx) && Math.abs(dy) > 10) {
        swipeGestureRef.current = null
        return
      }
      if (dx > 10) {
        g.active = true
      } else {
        return
      }
    }
    g.lastX = e.clientX
    const clamped = Math.max(0, dx)
    const section = threadSectionRef.current
    if (section) {
      section.style.transition = "none"
      section.style.transform = `translate3d(${clamped}px, 0, 0)`
    }
  }

  const handleThreadPointerEnd = (e: React.PointerEvent<HTMLElement>) => {
    const g = swipeGestureRef.current
    if (!g || g.pointerId !== e.pointerId) return
    swipeGestureRef.current = null
    const section = threadSectionRef.current
    if (!g.active || !section) return

    const dx = Math.max(0, e.clientX - g.startX)
    const dt = Math.max(16, performance.now() - g.startTime)
    const velocity = dx / dt // px/ms
    const shouldGoBack = dx > 72 || velocity > 0.45

    if (shouldGoBack) {
      section.style.transition = ""
      section.style.transform = ""
      setMobileView("list")
    } else {
      section.style.transition = "transform 220ms cubic-bezier(0.23, 1, 0.32, 1)"
      section.style.transform = "translate3d(0, 0, 0)"
      window.setTimeout(() => {
        if (threadSectionRef.current) {
          threadSectionRef.current.style.transition = ""
          threadSectionRef.current.style.transform = ""
        }
      }, 240)
    }
  }

  const reservationPanelBody = (
    <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-5 py-4 pb-[max(1.5rem,env(safe-area-inset-bottom))]">
      {/* Native horizontal touch-swipeable photo carousel (scroll-snap) */}
      <div className="relative aspect-[16/10] w-full overflow-hidden rounded-xl bg-panel">
        <div
          ref={carouselRef}
          onScroll={(e) => {
            const el = e.currentTarget
            if (el.clientWidth <= 0) return
            const nextIdx = Math.round(el.scrollLeft / el.clientWidth)
            if (nextIdx !== photoIndex && nextIdx >= 0 && nextIdx < photos.length) {
              setPhotoState({ rsvId: activeReservation.resourceId, index: nextIdx })
            }
          }}
          className="flex size-full snap-x snap-mandatory overflow-x-auto overscroll-x-contain touch-pan-x [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {photos.map((src, idx) => (
            <img
              key={`${src}-${idx}`}
              src={src}
              alt=""
              className="size-full shrink-0 snap-center object-cover outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10"
            />
          ))}
        </div>
        {photos.length > 1 && (
          <>
            <button
              type="button"
              aria-label="Previous photo"
              onClick={() => scrollToPhoto((photoIndex - 1 + photos.length) % photos.length)}
              className="absolute top-1/2 left-2.5 flex size-7 -translate-y-1/2 items-center justify-center rounded-full bg-background/90 text-title shadow-float ring-1 ring-black/10 outline-none transition-transform duration-100 ease-out hover:bg-background focus-visible:ring-2 focus-visible:ring-ring/30 active:scale-95 dark:shadow-none"
            >
              <span
                className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                aria-hidden="true"
              />
              <ChevronLeftIcon className="size-3.5 shrink-0" />
            </button>
            <button
              type="button"
              aria-label="Next photo"
              onClick={() => scrollToPhoto((photoIndex + 1) % photos.length)}
              className="absolute top-1/2 right-2.5 flex size-7 -translate-y-1/2 items-center justify-center rounded-full bg-background/90 text-title shadow-float ring-1 ring-black/10 outline-none transition-transform duration-100 ease-out hover:bg-background focus-visible:ring-2 focus-visible:ring-ring/30 active:scale-95 dark:shadow-none"
            >
              <span
                className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                aria-hidden="true"
              />
              <ChevronRightIcon className="size-3.5 shrink-0" />
            </button>
            <div className="pointer-events-none absolute inset-x-0 bottom-2.5 flex items-center justify-center gap-1.5">
              {photos.map((src, idx) => (
                <span
                  key={`${src}-${idx}`}
                  className={cn(
                    "size-1.5 rounded-full transition-colors duration-150",
                    idx === photoIndex % photos.length ? "bg-white" : "bg-white/50"
                  )}
                />
              ))}
            </div>
          </>
        )}
      </div>

      {/* Apartment Title + Host avatar & Arbio A mark */}
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 space-y-0.5">
          <h3
            dir="auto"
            className="text-xl font-semibold tracking-tight text-title [overflow-wrap:anywhere]"
          >
            {activeUnit.name}
          </h3>
          <p className="text-base text-muted-foreground sm:text-sm">
            Hosted by {host.leadName} · {host.shortHost}
          </p>
        </div>
        <div className="flex shrink-0 items-center -space-x-2">
          <Avatar className="size-8 rounded-full ring-2 ring-background outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
            <AvatarImage src={host.avatarUrl} alt="" />
            <AvatarFallback className="bg-panel text-xs font-medium text-title">
              {host.initials}
            </AvatarFallback>
          </Avatar>
          <div className="flex size-8 items-center justify-center rounded-full bg-brand text-brand-foreground ring-2 ring-background outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
            <Logo className="size-3.5" />
          </div>
        </div>
      </div>

      {/* Quick Voice, AI Video & Call actions */}
      <div className="grid grid-cols-3 gap-2">
        <Button
          type="button"
          variant="tactile-soft"
          size="sm"
          onClick={() => {
            setMobileSheetOpen(false)
            onOpenVoice(activeReservation.resourceId, "ai_voice")
          }}
          className="h-10 justify-center rounded-lg px-2 text-xs transition-transform duration-100 ease-out active:scale-[0.98] sm:h-8"
        >
          <AudioWaveIcon className="size-3.5 shrink-0" />
          AI Voice
        </Button>
        <Button
          type="button"
          variant="tactile-soft"
          size="sm"
          onClick={() => {
            setMobileSheetOpen(false)
            onOpenVoice(activeReservation.resourceId, "ai_video")
          }}
          className="h-10 justify-center rounded-lg px-2 text-xs transition-transform duration-100 ease-out active:scale-[0.98] sm:h-8"
        >
          <EyeIcon className="size-3.5 shrink-0" />
          AI Video
        </Button>
        <Button
          type="button"
          variant="tactile-soft"
          size="sm"
          onClick={() => {
            setMobileSheetOpen(false)
            onOpenCall(activeReservation.resourceId)
          }}
          className="h-10 justify-center rounded-lg px-2 text-xs transition-transform duration-100 ease-out active:scale-[0.98] sm:h-8"
        >
          <PhoneIcon className="size-3.5 shrink-0" />
          Call host
        </Button>
      </div>

      {/* Check-in / Checkout box */}
      <div className="grid grid-cols-2 divide-x divide-border/70 rounded-xl bg-panel p-3.5 dark:inset-ring dark:inset-ring-white/5">
        <div className="min-w-0 space-y-0.5 pr-3">
          <p className="text-xs font-medium text-title">Check-in</p>
          <p className="text-sm text-foreground tabular-nums">
            {formatWeekdayDate(activeReservation.arrivalDate)}
          </p>
          <p className="text-xs text-muted-foreground tabular-nums">
            {activeReservation.checkInTime}
          </p>
        </div>
        <div className="min-w-0 space-y-0.5 pl-3">
          <p className="text-xs font-medium text-title">Checkout</p>
          <p className="text-sm text-foreground tabular-nums">
            {formatWeekdayDate(activeReservation.departureDate)}
          </p>
          <p className="text-xs text-muted-foreground tabular-nums">
            {activeReservation.checkOutTime}
          </p>
        </div>
      </div>

      {/* Your place row */}
      {(activeUnit.locationInBuilding || activeUnit.headline) && (
        <div className="flex items-start gap-3 border-b border-border/70 pb-5">
          <div className="flex h-lh shrink-0 items-center text-base sm:text-sm">
            <HouseIcon className="size-4 shrink-0 text-title" />
          </div>
          <div className="min-w-0 space-y-0.5">
            <p className="text-base font-medium text-title sm:text-sm">Your place</p>
            <p
              dir="auto"
              className="text-sm text-pretty text-muted-foreground [overflow-wrap:anywhere] sm:text-xs"
            >
              {activeUnit.locationInBuilding || activeUnit.headline}
            </p>
          </div>
        </div>
      )}

      {/* Door Access quick block */}
      <div className="space-y-2.5 border-b border-border/70 pb-5">
        <div className="flex items-center justify-between gap-2">
          <p className="text-base font-medium text-title sm:text-sm">Door access</p>
          {activeCode && !activeCode.code.startsWith("vault:") && (
            <button
              type="button"
              onClick={handleCopyCode}
              className="relative inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm font-medium text-muted-foreground outline-none transition-colors duration-100 ease-out hover:bg-panel hover:text-title focus-visible:ring-2 focus-visible:ring-ring/30 active:bg-panel sm:text-xs"
            >
              <span
                className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                aria-hidden="true"
              />
              {copiedCode ? (
                <CheckIcon className="size-3.5 shrink-0" />
              ) : (
                <CopyIcon className="size-3.5 shrink-0" />
              )}
              {copiedCode ? "Copied" : "Copy"}
            </button>
          )}
        </div>
        <div className="flex items-center justify-between gap-2 rounded-xl bg-panel px-3.5 py-2.5 dark:inset-ring dark:inset-ring-white/5">
          <p className="min-w-0 truncate font-mono text-sm font-semibold tracking-wide text-title tabular-nums">
            {activeCode
              ? activeCode.code.startsWith("vault:")
                ? "Vault-protected · Active"
                : activeCode.code
              : "Sent 48h prior"}
          </p>
          {activeLock && activeCode && (
            <Button
              type="button"
              variant="tactile-soft"
              size="xs"
              onClick={() => void handleUnlock()}
              className="shrink-0 transition-transform duration-100 ease-out active:scale-95"
            >
              <BoltIcon className="size-3 shrink-0" />
              Unlock
            </Button>
          )}
        </div>
        {unlockNote && <p className="text-xs text-pretty text-muted-foreground">{unlockNote}</p>}
      </div>

      {/* Reservation details <dl> */}
      <div className="space-y-4">
        <h4 className="text-sm font-semibold text-title">Reservation details</h4>
        <dl className="space-y-3.5 text-sm">
          <div className="space-y-0.5">
            <dt className="font-medium text-title">Who&apos;s coming</dt>
            <dd className="text-muted-foreground">{formatGuestCount(activeReservation)}</dd>
          </div>
          <div className="space-y-0.5">
            <dt className="font-medium text-title">Confirmation code</dt>
            <dd className="font-mono text-muted-foreground tabular-nums">
              {formatConfirmationCode(activeReservation.resourceId)}
            </dd>
          </div>
          <div className="space-y-0.5">
            <dt className="font-medium text-title">Booking channel</dt>
            <dd className="text-muted-foreground">
              {formatChannelName(activeReservation.channelName)}
            </dd>
          </div>
          {activeCase && (
            <div className="space-y-1">
              <dt className="font-medium text-title">Active support status</dt>
              <dd className="text-pretty text-muted-foreground">{activeCase.guestFacingStatus}</dd>
            </div>
          )}
        </dl>
      </div>
    </div>
  )

  return (
    <div className="flex min-h-0 flex-1 overflow-hidden bg-background">
      {/* LEFT COLUMN: Single-user messages list */}
      <aside
        aria-label="Conversations"
        className={cn(
          "flex min-h-0 w-full shrink-0 flex-col border-r border-border/70 bg-background lg:w-80 xl:w-[336px]",
          mobileView === "thread" && "max-lg:hidden"
        )}
      >
        <div className="shrink-0 space-y-3 px-4 pt-4 pb-3">
          <div className="flex items-center justify-between gap-2">
            <h1 className="text-xl font-semibold tracking-tight text-title">Messages</h1>
            <div className="flex items-center gap-1.5">
              <Button
                type="button"
                variant={searchOpen ? "secondary" : "ghost"}
                size="icon"
                aria-label="Search messages"
                aria-expanded={searchOpen}
                onClick={() => {
                  setSearchOpen((prev) => !prev)
                  if (searchOpen) setSearchQuery("")
                }}
                className="size-10 rounded-full sm:size-8"
              >
                <SearchIcon className="size-4 shrink-0" />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Toggle unread filter"
                aria-pressed={filter === "unread"}
                onClick={() => setFilter((f) => (f === "all" ? "unread" : "all"))}
                className="size-10 rounded-full sm:size-8"
              >
                <Settings2Icon className="size-4 shrink-0" />
              </Button>
            </div>
          </div>

          {searchOpen && (
            <input
              type="search"
              name="message-search"
              aria-label="Search conversations"
              enterKeyHint="search"
              autoComplete="off"
              autoCorrect="off"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search stays or messages…"
              className="w-full rounded-xl border border-border bg-panel px-3 py-2 text-base text-foreground placeholder:text-faint outline-none focus:border-ring sm:text-sm"
            />
          )}

          {/* Airbnb-style filter pills */}
          <div className="flex items-center gap-2" role="tablist" aria-label="Message filter">
            <button
              type="button"
              role="tab"
              aria-selected={filter === "all"}
              onClick={() => setFilter("all")}
              className={cn(
                "rounded-full px-3.5 py-1.5 text-sm font-medium outline-none transition-transform duration-100 ease-out focus-visible:ring-2 focus-visible:ring-ring/30 active:scale-[0.97] sm:text-xs",
                filter === "all"
                  ? "bg-primary text-primary-foreground"
                  : "bg-panel text-muted-foreground hover:text-title"
              )}
            >
              All
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={filter === "unread"}
              onClick={() => setFilter("unread")}
              className={cn(
                "rounded-full px-3.5 py-1.5 text-sm font-medium tabular-nums outline-none transition-transform duration-100 ease-out focus-visible:ring-2 focus-visible:ring-ring/30 active:scale-[0.97] sm:text-xs",
                filter === "unread"
                  ? "bg-primary text-primary-foreground"
                  : "bg-panel text-muted-foreground hover:text-title"
              )}
            >
              Unread{unreadCount > 0 ? ` (${formatNumber(unreadCount)})` : ""}
            </button>
          </div>
        </div>

        {/* Thread list */}
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-[max(1rem,env(safe-area-inset-bottom))]">
          {filteredActiveThreads.length === 0 ? (
            <div className="px-4 py-8 text-center">
              <p className="text-sm text-muted-foreground">No matching conversations.</p>
            </div>
          ) : (
            <ul role="list" className="space-y-1">
              {filteredActiveThreads.map((entry) => {
                const isSelected = entry.reservation.resourceId === activeReservation.resourceId
                const lastMsg =
                  entry.conversation?.messages[entry.conversation.messages.length - 1]
                const unread = Boolean(entry.conversation?.hasUnreadMessages)

                return (
                  <li key={entry.reservation.resourceId}>
                    <button
                      type="button"
                      onClick={() => handleSelectThread(entry)}
                      className={cn(
                        "flex w-full items-start gap-3 rounded-xl px-3 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                        isSelected ? "bg-panel" : "hover:bg-panel/60"
                      )}
                    >
                      {/* Apartment photo + Arbio A mark badge */}
                      <div className="relative shrink-0">
                        <img
                          src={getUnitPhotos(entry.unit.resourceId)[0]}
                          alt=""
                          className="size-12 rounded-xl object-cover outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10"
                        />
                        <div className="absolute -right-1 -bottom-1 flex size-5 items-center justify-center rounded-full bg-brand text-brand-foreground ring-2 ring-background">
                          <Logo className="size-2.5" />
                        </div>
                      </div>

                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex items-baseline justify-between gap-2">
                          <p className="truncate text-sm font-semibold text-title">
                            {entry.unit.name}
                          </p>
                          <p className="shrink-0 font-mono text-xs text-faint tabular-nums">
                            {lastMsg ? formatListTimestamp(lastMsg.sentAt) : "New"}
                          </p>
                        </div>
                        <p className="truncate text-xs text-muted-foreground">
                          {lastMsg
                            ? `${!lastMsg.isIncoming ? "Arbio: " : "You: "}${lastMsg.body}`
                            : "Start a conversation with Arbio"}
                        </p>
                        <div className="flex items-center justify-between gap-2 pt-0.5">
                          <p className="truncate text-xs text-faint tabular-nums">
                            {formatDateRange(
                              entry.reservation.arrivalDate,
                              entry.reservation.departureDate
                            )}{" "}
                            · {entry.unit.city}
                          </p>
                          {unread && (
                            <span
                              aria-label="Unread messages"
                              className="size-2 shrink-0 rounded-full bg-brand-foreground dark:bg-brand"
                            />
                          )}
                        </div>
                      </div>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}

          {/* Past conversations collapsible */}
          {pastThreads.length > 0 && (
            <div className="mt-4 border-t border-border/60 px-2 pt-3">
              <button
                type="button"
                aria-expanded={showPast}
                onClick={() => setShowPast((prev) => !prev)}
                className="flex w-full items-center justify-between rounded-lg px-2 py-2 text-left text-xs font-medium text-muted-foreground outline-none hover:bg-panel/60 hover:text-title focus-visible:ring-2 focus-visible:ring-ring/30"
              >
                <span>Past conversations</span>
                <ChevronRightIcon
                  className={cn(
                    "size-3.5 shrink-0 transition-transform duration-200",
                    showPast && "rotate-90"
                  )}
                />
              </button>

              {showPast && (
                <ul role="list" className="mt-1 space-y-1">
                  {pastThreads.map((entry) => {
                    const isSelected =
                      entry.reservation.resourceId === activeReservation.resourceId
                    const lastMsg =
                      entry.conversation?.messages[entry.conversation.messages.length - 1]
                    return (
                      <li key={entry.reservation.resourceId}>
                        <button
                          type="button"
                          onClick={() => handleSelectThread(entry)}
                          className={cn(
                            "flex w-full items-center gap-3 rounded-xl px-2.5 py-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/30",
                            isSelected ? "bg-panel" : "hover:bg-panel/60"
                          )}
                        >
                          <img
                            src={getUnitPhotos(entry.unit.resourceId)[0]}
                            alt=""
                            className="size-10 shrink-0 rounded-lg object-cover outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex items-baseline justify-between gap-2">
                              <p className="truncate text-xs font-medium text-title">
                                {entry.unit.name}
                              </p>
                              <p className="shrink-0 font-mono text-[0.6875rem] text-faint tabular-nums">
                                {lastMsg ? formatListTimestamp(lastMsg.sentAt) : ""}
                              </p>
                            </div>
                            <p className="truncate text-xs text-faint">
                              {formatDateRange(
                                entry.reservation.arrivalDate,
                                entry.reservation.departureDate
                              )}{" "}
                              · {entry.unit.city}
                            </p>
                          </div>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          )}
        </div>
      </aside>

      {/* CENTER COLUMN: Active chat thread (supports mobile left-edge swipe back) */}
      <section
        ref={threadSectionRef}
        aria-label="Active conversation"
        onPointerDown={handleThreadPointerDown}
        onPointerMove={handleThreadPointerMove}
        onPointerUp={handleThreadPointerEnd}
        onPointerCancel={handleThreadPointerEnd}
        className={cn(
          "flex min-h-0 min-w-0 flex-1 flex-col bg-background touch-pan-y",
          mobileView === "list" && "max-lg:hidden"
        )}
      >
        {/* Thread header with subtle live Shdr21 shader + Voice & Call buttons */}
        <div className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border/70 px-4 sm:h-16 sm:px-6">
          <h1 className="sr-only lg:hidden">
            {host.teamTitle} — {activeUnit.name}
          </h1>
          <div className="flex min-w-0 items-center gap-2.5">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label="Back to conversations"
              onClick={() => setMobileView("list")}
              className="-ml-2 size-10 shrink-0 rounded-full sm:size-8 lg:hidden"
            >
              <ArrowLeftIcon className="size-4 shrink-0" />
            </Button>

            {/* Live mini Arbio Shdr-21 volumetric cloud orb (borderless) */}
            <button
              type="button"
              onClick={() => onOpenVoice(activeReservation.resourceId)}
              aria-label="Open Arbio Voice Concierge"
              className="relative flex size-8 shrink-0 items-center justify-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
            >
              <Shdr21
                size={32}
                state="idle"
                wrapper="none"
                params={ARBIO_ORB_PARAMS}
                stateColors={ARBIO_ORB_COLORS}
              />
            </button>

            <div className="flex min-w-0 flex-col justify-center">
              <div className="flex items-center gap-1.5 leading-tight">
                <h2 className="truncate text-sm font-semibold leading-tight text-title">
                  {host.teamTitle}
                </h2>
                <Badge variant="secondary" className="max-sm:hidden rounded-full text-[0.6875rem]">
                  {activeUnit.name}
                </Badge>
              </div>
              <p className="truncate text-xs leading-tight text-muted-foreground">
                Concierge &amp; Host · {activeReservation.guest.preferredLanguage.toUpperCase()}
              </p>
            </div>
          </div>

          {/* Call + Reservation panel toggle */}
          <div className="flex shrink-0 items-center gap-2">
            <Button
              type="button"
              variant="tactile-soft"
              size="sm"
              aria-label="Call host"
              title="Call host"
              onClick={() => onOpenCall(activeReservation.resourceId)}
              className="h-10 rounded-lg max-sm:w-10 max-sm:px-0 sm:h-8"
            >
              <PhoneIcon className="size-3.5 shrink-0" aria-hidden="true" />
              <span className="hidden sm:inline">Call host</span>
            </Button>

            {!showReservationPanel && (
              <Button
                type="button"
                variant="tactile-soft"
                size="sm"
                onClick={() => setShowReservationPanel(true)}
                className="h-8 max-xl:hidden"
              >
                Reservation
                <ChevronRightIcon className="size-3.5 shrink-0" />
              </Button>
            )}
            <Button
              type="button"
              variant="tactile-soft"
              size="sm"
              onClick={() => setMobileSheetOpen(true)}
              className="h-10 sm:h-8 xl:hidden"
            >
              Details
            </Button>
          </div>
        </div>

        {/* Scrollable message feed powered by shadcn MessageScroller + Message + Bubble + Trace */}
        <MessageScrollerProvider
          key={activeReservation.resourceId}
          autoScroll
          defaultScrollPosition="end"
        >
          <AutoScrollChat
            sendNonce={sendNonce}
            timelineSignature={timelineSignature}
            viewportRef={scrollerViewportRef}
          />
          <MessageScroller className="min-h-0 flex-1">
            <MessageScrollerViewport ref={scrollerViewportRef} className="px-4 py-5 sm:px-6">
              <MessageScrollerContent
                role="log"
                aria-live="polite"
                aria-relevant="additions"
                aria-label="Conversation messages"
                aria-busy={isAgentWorking}
                className="mx-auto w-full max-w-2xl gap-4 pb-2"
              >
                {groupedTimeline.length === 0 && !isAgentWorking ? (
                  <MessageScrollerItem messageId="empty-welcome">
                    <div className="rounded-2xl bg-panel px-5 py-8 text-center">
                      <p className="text-base font-medium text-title sm:text-sm">
                        Welcome to {activeUnit.name}
                      </p>
                      <p className="mt-1 text-base text-pretty text-muted-foreground sm:text-sm">
                        Write a message below or tap the voice wave button to speak with Arbio anytime.
                      </p>
                    </div>
                  </MessageScrollerItem>
                ) : (
                  groupedTimeline.map((group) => (
                    <React.Fragment key={group.day}>
                      {/* Date separator using shadcn Marker */}
                      <MessageScrollerItem messageId={`day-${group.day}`}>
                        <Marker variant="separator" className="py-1 text-xs">
                          <MarkerContent>{group.day}</MarkerContent>
                        </Marker>
                      </MessageScrollerItem>

                      {group.items.map((item) => {
                        if (item.kind === "entry_consent") {
                          const card = item.card
                          const submittingAnswer = submittingConsentById[card.decisionTicketId]
                          const isBusy = Boolean(submittingAnswer)
                          const cardError = consentErrorById[card.decisionTicketId]
                          const statusBadge =
                            card.status === "granted"
                              ? { label: "Allowed", variant: "success" as const }
                              : card.status === "declined"
                                ? { label: "Declined", variant: "destructive" as const }
                                : card.status === "expired"
                                  ? { label: "Expired", variant: "secondary" as const }
                                  : card.status === "cancelled"
                                    ? { label: "Cancelled", variant: "secondary" as const }
                                    : { label: "Action needed", variant: "warning" as const }

                          return (
                            <MessageScrollerItem
                              key={`entry-consent-${card.decisionTicketId}`}
                              messageId={`entry-consent-${card.decisionTicketId}`}
                            >
                              <Message align="start">
                                <MessageAvatar className="size-8 bg-brand text-brand-foreground outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
                                  <Logo className="size-3.5" />
                                </MessageAvatar>
                                <MessageContent className="gap-1.5">
                                  <MessageHeader className="gap-2 px-0">
                                    <span>Arbio</span>
                                    <span className="font-mono text-[0.6875rem] text-faint tabular-nums">
                                      {formatMessageTime(card.requestedAt)}
                                    </span>
                                  </MessageHeader>

                                  <div
                                    role="region"
                                    aria-label={`Visit permission request for ${card.vendorName || "technician"}`}
                                    data-testid={`entry-consent-card-${card.decisionTicketId}`}
                                    className="w-full max-w-md space-y-3 rounded-2xl border border-border bg-panel p-4 text-sm shadow-xs dark:border-white/10"
                                  >
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                      <p className="text-sm font-semibold text-title">
                                        Technician visit request
                                      </p>
                                      <Badge
                                        variant={statusBadge.variant}
                                        className="rounded-full text-[11px]"
                                      >
                                        {statusBadge.label}
                                      </Badge>
                                    </div>

                                    <p className="leading-relaxed text-pretty text-foreground">
                                      {card.question ||
                                        "May our technician enter the apartment to complete this repair?"}
                                    </p>

                                    <dl className="grid grid-cols-1 gap-2 rounded-xl bg-background px-3 py-2.5 text-xs ring-1 ring-border/60 sm:grid-cols-2">
                                      <div className="min-w-0">
                                        <dt className="text-[11px] text-faint">Technician</dt>
                                        <dd className="mt-0.5 truncate font-medium text-title">
                                          {card.vendorName || "Assigned technician"}
                                        </dd>
                                      </div>
                                      <div className="min-w-0">
                                        <dt className="text-[11px] text-faint">Planned visit</dt>
                                        <dd className="mt-0.5 font-medium text-title tabular-nums">
                                          {formatFriendlyVisitAt(card.visitAt)}
                                        </dd>
                                      </div>
                                    </dl>

                                    {card.status === "pending" ? (
                                      <div className="space-y-2 pt-0.5">
                                        <div className="flex flex-wrap items-center gap-2">
                                          <Button
                                            type="button"
                                            variant="brand"
                                            size="sm"
                                            disabled={isBusy}
                                            onClick={() => void handleEntryConsentAnswer(card, "yes")}
                                            className="min-h-11 flex-1 justify-center gap-1.5 sm:min-h-9"
                                          >
                                            <CheckIcon className="size-3.5 shrink-0" />
                                            <span>
                                              {submittingAnswer === "yes" ? "Allowing…" : "Allow"}
                                            </span>
                                          </Button>
                                          <Button
                                            type="button"
                                            variant="outline"
                                            size="sm"
                                            disabled={isBusy}
                                            onClick={() => void handleEntryConsentAnswer(card, "no")}
                                            className="min-h-11 flex-1 justify-center gap-1.5 sm:min-h-9"
                                          >
                                            <XIcon className="size-3.5 shrink-0" />
                                            <span>
                                              {submittingAnswer === "no" ? "Declining…" : "Decline"}
                                            </span>
                                          </Button>
                                        </div>
                                        {cardError && (
                                          <p
                                            role="alert"
                                            className="rounded-lg bg-destructive-muted px-3 py-2 text-xs font-medium text-destructive"
                                          >
                                            {cardError}
                                          </p>
                                        )}
                                      </div>
                                    ) : (
                                      <div
                                        role="status"
                                        className={cn(
                                          "flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-medium",
                                          card.status === "granted"
                                            ? "bg-success-muted text-success"
                                            : card.status === "declined"
                                              ? "bg-destructive-muted text-destructive"
                                              : "bg-background text-muted-foreground ring-1 ring-border/60"
                                        )}
                                      >
                                        {card.status === "granted" ? (
                                          <BadgeCheckIcon className="size-4 shrink-0" />
                                        ) : (
                                          <XIcon className="size-3.5 shrink-0" />
                                        )}
                                        <span>
                                          {card.status === "granted"
                                            ? `You allowed entry for ${card.vendorName || "the technician"}${card.answeredAt ? ` · ${formatMessageTime(card.answeredAt)}` : ""}`
                                            : card.status === "declined"
                                              ? `You declined entry${card.answeredAt ? ` · ${formatMessageTime(card.answeredAt)}` : ""}`
                                              : card.status === "expired"
                                                ? "This visit request expired"
                                                : "This visit request was cancelled"}
                                        </span>
                                      </div>
                                    )}
                                  </div>
                                </MessageContent>
                              </Message>
                            </MessageScrollerItem>
                          )
                        }

                        const msg = item.msg
                        const isGuest = msg.isIncoming
                        const rawSender = msg.sentBy ?? host.shortHost
                        const isSafetyDesk = rawSender === "Arbio Safety Desk"
                        const isAutomated =
                          !isSafetyDesk &&
                          (rawSender.includes("AI") ||
                            rawSender.includes("Auto") ||
                            rawSender.includes("Arbio"))
                        const senderLabel = isGuest
                          ? "You"
                          : isSafetyDesk
                            ? "Arbio Safety Desk"
                            : isAutomated
                              ? "Arbio"
                              : rawSender

                        const serverAtts = msg.attachments ?? []
                        const serverImages: PendingPhoto[] = serverAtts
                          .filter(
                            (a) =>
                              a.url &&
                              (a.kind === "image" ||
                                a.kind === "keyframe" ||
                                a.mimeType?.startsWith("image/"))
                          )
                          .map((a, idx) => ({
                            id: a.id ?? `${msg.id}-img-${idx}`,
                            name: a.filename ?? "Uploaded photo",
                            url: resolveMediaUrl(a.url) ?? a.url!,
                          }))
                        const serverAudio = serverAtts.filter(
                          (a) =>
                            a.url &&
                            (a.kind === "audio" || a.mimeType?.startsWith("audio/"))
                        )
                        const gIdx = guestMessageIndexById.get(msg.id)
                        const localPhotos =
                          gIdx !== undefined
                            ? sentPhotos[`${activeReservation.resourceId}:${gIdx}`]
                            : undefined
                        const displayPhotos =
                          serverImages.length > 0 ? serverImages : (localPhotos ?? [])
                        const hidePhotoOnlyPlaceholder =
                          isGuest &&
                          (msg.body === "Sent a photo" ||
                            /^Sent \d+ photos$/.test(msg.body)) &&
                          displayPhotos.length > 0

                        const isOptimistic = isGuest && msg.id.startsWith("msg-opt-")
                        const isSeen = isGuest && !isOptimistic && seenGuestMessageIds.has(msg.id)
                        const showFooter =
                          isGuest ||
                          (!isGuest && isAutomated && msg.claimCheck?.passed)

                        return (
                          <MessageScrollerItem
                            key={msg.clientKey ?? msg.id}
                            messageId={msg.id}
                          >
                            <Message align={isGuest ? "end" : "start"}>
                              {!isGuest && (
                                <MessageAvatar
                                  className={cn(
                                    "size-8",
                                    isSafetyDesk
                                      ? "bg-destructive/15 text-destructive outline-1 -outline-offset-1 outline-destructive/30"
                                      : isAutomated &&
                                          "bg-brand text-brand-foreground outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10"
                                  )}
                                >
                                  {isAutomated || isSafetyDesk ? (
                                    <Logo className="size-3.5" />
                                  ) : (
                                    <Avatar className="size-8">
                                      <AvatarImage
                                        src={host.avatarUrl}
                                        alt={senderLabel}
                                        className="object-cover"
                                      />
                                      <AvatarFallback className="bg-panel text-[0.625rem] font-medium text-title">
                                        {getInitials(senderLabel)}
                                      </AvatarFallback>
                                    </Avatar>
                                  )}
                                </MessageAvatar>
                              )}

                              <MessageContent className="gap-1.5">
                                <MessageHeader
                                  className={cn(
                                    "gap-2 px-0",
                                    isGuest && "justify-end"
                                  )}
                                >
                                  {!isGuest && (
                                    <span className={cn(isSafetyDesk && "font-semibold text-destructive")}>
                                      {senderLabel}
                                    </span>
                                  )}
                                  {isSafetyDesk && (
                                    <Badge variant="destructive" className="rounded-full px-1.5 py-0 text-[0.625rem]">
                                      Urgent
                                    </Badge>
                                  )}
                                  <span className="font-mono text-[0.6875rem] text-faint tabular-nums">
                                    {formatMessageTime(msg.sentAt)}
                                  </span>
                                </MessageHeader>

                                {/* Image attachments using shadcn AttachmentGroup + Attachment */}
                                {displayPhotos.length > 0 && (
                                  <AttachmentGroup
                                    className={cn(
                                      "max-w-full",
                                      isGuest && "justify-end"
                                    )}
                                  >
                                    {displayPhotos.map((photo) => (
                                      <Attachment
                                        key={photo.id}
                                        state="done"
                                        orientation="vertical"
                                        className="w-36"
                                      >
                                        <AttachmentTrigger
                                          aria-label={`Preview ${photo.name}`}
                                          onClick={() => setLightboxPhoto(photo)}
                                        />
                                        <AttachmentMedia variant="image" className="w-full">
                                          <img src={photo.url} alt={photo.name} />
                                        </AttachmentMedia>
                                        <AttachmentContent>
                                          <AttachmentTitle className="text-xs">
                                            {photo.name}
                                          </AttachmentTitle>
                                        </AttachmentContent>
                                      </Attachment>
                                    ))}
                                  </AttachmentGroup>
                                )}

                                {/* Voice note + message surface: lock to identical width when both exist */}
                                {serverAudio.length > 0 ? (
                                  <div
                                    className={cn(
                                      "flex w-fit max-w-[80%] min-w-0 flex-col gap-1.5 sm:max-w-[min(80%,26rem)]",
                                      isGuest && "self-end"
                                    )}
                                  >
                                    {serverAudio.map((att, idx) => {
                                      const audioSrc = resolveMediaUrl(att.url)
                                      if (!audioSrc) return null
                                      return (
                                        <VoiceMessagePlayer
                                          key={att.id ?? `${msg.id}-aud-${idx}`}
                                          src={audioSrc}
                                          variant={isGuest ? "primary" : "muted"}
                                          durationHintSec={
                                            att.durationMs ? att.durationMs / 1000 : undefined
                                          }
                                          className="w-full max-w-none sm:max-w-none"
                                        />
                                      )
                                    })}

                                    {!hidePhotoOnlyPlaceholder && (
                                      <Bubble
                                        variant={
                                          isGuest
                                            ? "default"
                                            : isSafetyDesk
                                              ? "destructive"
                                              : "muted"
                                        }
                                        align={isGuest ? "end" : "start"}
                                        className="w-full max-w-full"
                                      >
                                        <BubbleContent
                                          dir="auto"
                                          className="w-full rounded-2xl px-4 py-2.5 text-base text-pretty [overflow-wrap:anywhere] sm:text-sm"
                                        >
                                          <FormattedMessageBody text={msg.body} />
                                        </BubbleContent>
                                      </Bubble>
                                    )}
                                  </div>
                                ) : (
                                  !hidePhotoOnlyPlaceholder && (
                                    <Bubble
                                      variant={
                                        isGuest ? "default" : isSafetyDesk ? "destructive" : "muted"
                                      }
                                      align={isGuest ? "end" : "start"}
                                    >
                                      <BubbleContent
                                        dir="auto"
                                        className="rounded-2xl px-4 py-2.5 text-base text-pretty [overflow-wrap:anywhere] sm:text-sm"
                                      >
                                        <FormattedMessageBody text={msg.body} />
                                      </BubbleContent>
                                    </Bubble>
                                  )
                                )}

                                {showFooter && (
                                  <MessageFooter className="gap-1.5 px-0 text-[0.6875rem] text-faint">
                                    {isGuest ? (
                                      isOptimistic ? (
                                        <span className="inline-flex items-center gap-1 text-faint">
                                          Sending…
                                        </span>
                                      ) : (
                                        <span
                                          className="inline-flex items-center"
                                          title={isSeen ? "Seen" : "Sent"}
                                        >
                                          {isSeen ? (
                                            <>
                                              <CheckSeenIcon
                                                aria-hidden="true"
                                                className="size-3.5 shrink-0 text-muted-foreground"
                                              />
                                              <span className="sr-only">Seen</span>
                                            </>
                                          ) : (
                                            <>
                                              <CheckSentIcon
                                                aria-hidden="true"
                                                className="size-3.5 shrink-0 text-faint"
                                              />
                                              <span className="sr-only">Sent</span>
                                            </>
                                          )}
                                        </span>
                                      )
                                    ) : (
                                      <>
                                        <BadgeCheckIcon
                                          aria-hidden="true"
                                          className="size-3 shrink-0"
                                        />
                                        <span>Verified against stay records</span>
                                      </>
                                    )}
                                  </MessageFooter>
                                )}
                              </MessageContent>
                            </Message>
                          </MessageScrollerItem>
                        )
                      })}
                    </React.Fragment>
                  ))
                )}

                {/* Minimal three-dot typing indicator (no background pill, no internal steps) & live stream */}
                {isAgentWorking && (
                  <MessageScrollerItem messageId="agent-live-turn">
                    <Message align="start" className={!agentRun?.streamingText ? "items-center" : undefined}>
                      <MessageAvatar className="size-8 bg-brand text-brand-foreground outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10">
                        <Logo className="size-3.5" />
                      </MessageAvatar>
                      <MessageContent className="gap-1.5">
                        {agentRun?.streamingText ? (
                          <>
                            <MessageHeader className="gap-2 px-1">
                              <span>Arbio</span>
                            </MessageHeader>
                            <Bubble variant="muted" align="start">
                              <BubbleContent
                                dir="auto"
                                className="rounded-2xl px-4 py-2.5 text-base text-pretty [overflow-wrap:anywhere] sm:text-sm"
                              >
                                <FormattedMessageBody text={agentRun.streamingText} />
                              </BubbleContent>
                            </Bubble>
                          </>
                        ) : (
                          <div
                            role="status"
                            aria-label="Arbio is typing"
                            className="arbio-typing-indicator flex h-8 items-center gap-1.5 px-0.5 text-xs text-muted-foreground"
                          >
                            <span>Typing</span>
                            <LinearDots size={22} className="mt-0.5 text-muted-foreground" />
                          </div>
                        )}
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                )}
              </MessageScrollerContent>
            </MessageScrollerViewport>
            <MessageScrollerButton className="rounded-full shadow-md" />
          </MessageScroller>
        </MessageScrollerProvider>

        {/* Bottom Airbnb-style composer with Voice Wave button + safe-area inset */}
        <div className="shrink-0 px-4 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6">
          <div className="mx-auto max-w-2xl space-y-2.5">
            <p className="text-center text-xs text-faint">
              Typical response time: instant with Arbio
            </p>

            {/* Quick-ask pills aligned to the 16px rails with scroll-aware edge fade on both ends */}
            <div
              data-no-edge-swipe
              className="flex scroll-fade-x snap-x snap-proximity items-center gap-1.5 overflow-x-auto pb-0.5 touch-pan-x [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
            >
              {QUICK_MESSAGE_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  disabled={sending}
                  onClick={() => void handleQuickPrompt(item.prompt)}
                  className="shrink-0 snap-start rounded-full bg-panel px-3.5 py-1.5 text-sm font-medium text-muted-foreground outline-none transition-[transform,background-color] duration-100 ease-out hover:bg-secondary hover:text-title focus-visible:ring-2 focus-visible:ring-ring/30 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-50 sm:px-3 sm:py-1 sm:text-xs"
                >
                  {item.label}
                </button>
              ))}
            </div>

            {sendError && (
              <div
                role="alert"
                className="flex items-center justify-between gap-2 rounded-xl border border-destructive/25 bg-destructive-muted px-3 py-2 text-xs text-destructive"
              >
                <span className="min-w-0 flex-1 font-medium text-pretty">{sendError}</span>
                <div className="flex shrink-0 items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={sending || (!draft.trim() && pendingPhotos.length === 0)}
                    onClick={() => void handleSubmit()}
                    className="h-7 border-destructive/30 bg-background text-destructive hover:bg-destructive/10"
                  >
                    Retry
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label="Dismiss send error"
                    onClick={() => setSendErrorState(null)}
                    className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                  >
                    <XIcon className="size-3.5 shrink-0" />
                  </Button>
                </div>
              </div>
            )}

            {/* Hidden media pickers kept mounted across composer & voice recorder modes */}
            <input
              ref={fileInputRef}
              type="file"
              name="guest-photos"
              accept="image/*"
              multiple
              aria-label="Upload photos"
              onChange={handleFileChange}
              className="hidden"
            />
            <input
              ref={audioUploadRef}
              type="file"
              name="guest-voice-note"
              accept="audio/*"
              aria-label="Upload voice note"
              onChange={handleAudioUploadChange}
              className="hidden"
            />

            {recorderMode !== "idle" ? (
              <VoiceRecorderBar
                stream={activeMicStream}
                recording={recorderMode === "recording"}
                elapsedSeconds={recordSeconds}
                previewUrl={previewVoice?.url ?? null}
                onStop={handleStopVoiceRecord}
                onCancel={handleCancelVoiceRecord}
                onSend={handleSendVoiceRecord}
                sending={sending}
              />
            ) : (
              /* Rounded bordered composer box with real photo upload, drag & drop, and paste */
              <form
                onSubmit={handleSubmit}
                onDragOver={(e) => {
                  e.preventDefault()
                  setIsDraggingFiles(true)
                }}
                onDragLeave={() => setIsDraggingFiles(false)}
                onDrop={(e) => {
                  e.preventDefault()
                  setIsDraggingFiles(false)
                  if (e.dataTransfer.files?.length) {
                    addImageFiles(e.dataTransfer.files)
                  }
                }}
                className={cn(
                  "rounded-2xl border border-border bg-background px-3.5 pt-2.5 pb-2 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/20 dark:border-white/15",
                  isDraggingFiles && "border-ring bg-panel/50 ring-2 ring-ring/25"
                )}
              >
                {/* Pending photo attachments using shadcn AttachmentGroup + Attachment */}
                {pendingPhotos.length > 0 && (
                  <AttachmentGroup className="pb-2">
                    {pendingPhotos.map((photo) => (
                      <Attachment key={photo.id} state="done" size="sm">
                        <AttachmentMedia variant="image">
                          <img src={photo.url} alt={photo.name} />
                        </AttachmentMedia>
                        <AttachmentContent>
                          <AttachmentTitle>{photo.name}</AttachmentTitle>
                          <AttachmentDescription>Ready to send</AttachmentDescription>
                        </AttachmentContent>
                        <AttachmentActions>
                          <AttachmentAction
                            aria-label={`Remove ${photo.name}`}
                            onClick={() => handleRemovePendingPhoto(photo.id)}
                          >
                            <XIcon />
                          </AttachmentAction>
                        </AttachmentActions>
                      </Attachment>
                    ))}
                  </AttachmentGroup>
                )}

                <textarea
                  name="guest-message"
                  aria-label={`Write a message to ${host.shortHost}`}
                  enterKeyHint="send"
                  rows={2}
                  value={draft}
                  onChange={(e) => onDraftChange(e.target.value)}
                  onPaste={(e) => {
                    const files = e.clipboardData?.files
                    if (files && files.length > 0) {
                      const images = Array.from(files).filter((f) => f.type.startsWith("image/"))
                      if (images.length > 0) {
                        e.preventDefault()
                        addImageFiles(images)
                      }
                    }
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault()
                      void handleSubmit()
                    }
                  }}
                  placeholder={
                    isDraggingFiles ? "Drop photos here to attach..." : "Write a message..."
                  }
                  className="w-full resize-none bg-transparent text-base text-foreground placeholder:text-faint outline-none sm:text-sm"
                />
                <div className="flex items-center justify-between gap-2 pt-1.5">
                  <div className="-ml-1 flex items-center gap-2">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      aria-label="Upload photo"
                      onClick={handleTriggerUpload}
                      className="size-10 shrink-0 rounded-lg text-muted-foreground hover:text-title sm:size-8"
                    >
                      <ImageIcon className="size-4 shrink-0" />
                    </Button>

                    {onSendVoiceNote && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label="Record voice note"
                        onClick={() => void handleStartVoiceRecord()}
                        className="size-10 shrink-0 rounded-lg text-muted-foreground hover:text-title sm:size-8"
                      >
                        <MicIcon className="size-4 shrink-0" />
                      </Button>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      variant="tactile-soft"
                      size="sm"
                      aria-label="Start AI voice call"
                      onClick={() => onOpenVoice(activeReservation.resourceId, "ai_voice")}
                      className="h-10 shrink-0 rounded-lg sm:h-8"
                    >
                      <AudioWaveIcon className="size-4 shrink-0" aria-hidden="true" />
                      AI voice
                    </Button>

                    <Button
                      type="submit"
                      variant="default"
                      size="icon"
                      disabled={sending || (!draft.trim() && pendingPhotos.length === 0)}
                      aria-label={sending ? "Sending message" : "Send message"}
                      aria-busy={sending || undefined}
                      className="size-10 shrink-0 rounded-lg sm:size-8"
                    >
                      {sending ? (
                        <span
                          aria-hidden="true"
                          className="size-4 animate-spin rounded-full border-2 border-current border-t-transparent"
                        />
                      ) : (
                        <ArrowUpIcon className="size-4 shrink-0" aria-hidden="true" />
                      )}
                    </Button>
                  </div>
                </div>
              </form>
            )}
          </div>
        </div>
      </section>

      {/* RIGHT COLUMN: Reservation panel (desktop xl+) */}
      {showReservationPanel && (
        <aside
          aria-label="Reservation details"
          className="flex min-h-0 w-[340px] shrink-0 flex-col border-l border-border/70 bg-background max-xl:hidden"
        >
          <div className="flex h-16 shrink-0 items-center justify-between border-b border-border/70 px-5">
            <h2 className="text-base font-semibold text-title">Reservation</h2>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Close reservation panel"
              onClick={() => setShowReservationPanel(false)}
              className="rounded-full bg-panel hover:bg-secondary"
            >
              <XIcon className="size-3.5 shrink-0" />
            </Button>
          </div>
          {reservationPanelBody}
        </aside>
      )}

      {/* Mobile / tablet gesture-driven bottom Drawer for Reservation details */}
      <Drawer
        open={mobileSheetOpen}
        onOpenChange={setMobileSheetOpen}
        swipeDirection="down"
        showSwipeHandle
      >
        <DrawerContent className="max-h-[88dvh]">
          <DrawerHeader className="flex flex-row items-center justify-between gap-2 border-b border-border/70 px-5 pt-3 pb-3.5 text-left">
            <DrawerTitle className="text-base font-semibold text-title">Reservation</DrawerTitle>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Close reservation details"
              onClick={() => setMobileSheetOpen(false)}
              className="relative rounded-full bg-panel hover:bg-secondary active:scale-95"
            >
              <span
                className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
                aria-hidden="true"
              />
              <XIcon className="size-3.5 shrink-0" />
            </Button>
          </DrawerHeader>
          {reservationPanelBody}
        </DrawerContent>
      </Drawer>

      {/* Lightbox preview for sent photos */}
      <Dialog
        open={Boolean(lightboxPhoto)}
        onOpenChange={(open) => {
          if (!open) setLightboxPhoto(null)
        }}
      >
        <DialogContent className="overflow-hidden p-3 sm:max-w-xl">
          <DialogTitle className="sr-only">{lightboxPhoto?.name ?? "Uploaded photo"}</DialogTitle>
          {lightboxPhoto && (
            <img
              src={lightboxPhoto.url}
              alt={lightboxPhoto.name}
              className="max-h-[75svh] w-full rounded-xl object-contain"
            />
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
