import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import {
  ArrowUpIcon,
  BadgeCheckIcon,
  BoltIcon,
  CheckIcon,
  CircleCheckIcon,
  ImageIcon,
  MicIcon,
  PlusIcon,
  TriangleAlertIcon,
  VideoIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { formatTimeShort } from "@/components/admin/admin-helpers"
import { SwipeChecklistRow, VendorBottomDrawer } from "@/components/vendor/vendor-gestures"
import { useArbioStore } from "@/data/store"
import type {
  ArbioUnit,
  CaseProofAttachment,
  CaseRecord,
  CaseTimelineItem,
  FieldJob,
  SmartLockDevice,
} from "@/data/types"
import { postVoiceNote } from "@/lib/api-client"

export interface VendorTicketDrawerProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  role: "technician" | "cleaner"
  authorName: string
  caseRecord?: CaseRecord
  job?: FieldJob
  unit?: ArbioUnit
  primaryLock?: SmartLockDevice
  onPrimaryComplete?: () => void
  primaryCompleteLabel?: string
  onOpenBlocker?: () => void
}

function formatTimer(sec: number): string {
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
}

function getInitials(name: string): string {
  return name
    .split(" ")
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase()
}

export function VendorTicketDrawer({
  open,
  onOpenChange,
  role,
  authorName,
  caseRecord,
  job,
  unit,
  primaryLock,
  onPrimaryComplete,
  primaryCompleteLabel,
  onOpenBlocker,
}: VendorTicketDrawerProps) {
  const {
    backendConnected,
    reservations,
    toggleCaseTask,
    toggleJobChecklist,
    addCaseComment,
    addJobComment,
    triggerRemoteUnlock,
  } = useArbioStore()

  // Ticket comment + multimedia proof composer state
  const [commentText, setCommentText] = React.useState("")
  const [pendingAttachments, setPendingAttachments] = React.useState<CaseProofAttachment[]>([])
  const [isTranscribing, setIsTranscribing] = React.useState(false)
  const [unlockFeedback, setUnlockFeedback] = React.useState<{ ok: boolean; message: string } | null>(
    null
  )
  const [lightboxImage, setLightboxImage] = React.useState<{ url: string; filename: string } | null>(
    null
  )

  // Audio recording state (MediaRecorder + Voice API transcription)
  const [recordingAudio, setRecordingAudio] = React.useState(false)
  const [audioSeconds, setAudioSeconds] = React.useState(0)
  const audioRecorderRef = React.useRef<MediaRecorder | null>(null)
  const audioChunksRef = React.useRef<Blob[]>([])
  const audioTimerRef = React.useRef<number | null>(null)
  const audioSecondsRef = React.useRef(0)

  // Video recording state (MediaRecorder with live camera viewfinder)
  const [recordingVideo, setRecordingVideo] = React.useState(false)
  const [videoSeconds, setVideoSeconds] = React.useState(0)
  const videoRecorderRef = React.useRef<MediaRecorder | null>(null)
  const videoChunksRef = React.useRef<Blob[]>([])
  const videoTimerRef = React.useRef<number | null>(null)
  const videoSecondsRef = React.useRef(0)
  const videoStreamRef = React.useRef<MediaStream | null>(null)
  const liveVideoPreviewRef = React.useRef<HTMLVideoElement>(null)

  const photoInputRef = React.useRef<HTMLInputElement>(null)
  const videoFileInputRef = React.useRef<HTMLInputElement>(null)

  const linkedReservationId = React.useMemo(() => {
    if (caseRecord?.reservationResourceIds[0]) return caseRecord.reservationResourceIds[0]
    if (job?.reservationResourceId) return job.reservationResourceId
    if (unit) {
      return (
        reservations.find(
          (r) => r.unitResourceId === unit.resourceId && r.lifecycleState !== "completed"
        )?.resourceId ?? reservations[0]?.resourceId
      )
    }
    return reservations[0]?.resourceId
  }, [caseRecord, job, unit, reservations])

  // Clean up active recorders/streams when drawer closes
  const cleanupMedia = React.useCallback(() => {
    if (audioTimerRef.current) {
      window.clearInterval(audioTimerRef.current)
      audioTimerRef.current = null
    }
    if (videoTimerRef.current) {
      window.clearInterval(videoTimerRef.current)
      videoTimerRef.current = null
    }
    if (audioRecorderRef.current && audioRecorderRef.current.state !== "inactive") {
      audioRecorderRef.current.stop()
    }
    if (videoRecorderRef.current && videoRecorderRef.current.state !== "inactive") {
      videoRecorderRef.current.stop()
    }
    if (videoStreamRef.current) {
      for (const track of videoStreamRef.current.getTracks()) track.stop()
      videoStreamRef.current = null
    }
    setRecordingAudio(false)
    setRecordingVideo(false)
    setAudioSeconds(0)
    setVideoSeconds(0)
  }, [])

  const handleDrawerOpenChange = (nextOpen: boolean) => {
    if (!nextOpen) {
      cleanupMedia()
      setUnlockFeedback(null)
      setLightboxImage(null)
    }
    onOpenChange(nextOpen)
  }

  // Combine timeline + job proof logs for the ticket thread
  const threadItems = React.useMemo<CaseTimelineItem[]>(() => {
    const items: CaseTimelineItem[] = []
    if (caseRecord) {
      items.push(...caseRecord.timeline)
    }
    if (job?.proofLogs) {
      for (const log of job.proofLogs) {
        if (!items.some((existing) => existing.id.startsWith(log.id))) {
          items.push(log)
        }
      }
    }
    return items
  }, [caseRecord, job])

  const proofCount = React.useMemo(
    () => threadItems.reduce((acc, item) => acc + (item.attachments?.length ?? 0), 0),
    [threadItems]
  )

  const handlePhotoFiles = (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? [])
    if (files.length === 0) return
    const next: CaseProofAttachment[] = files.map((file, idx) => ({
      id: `img-${Date.now()}-${idx}`,
      kind: "image",
      filename: file.name || `photo-proof-${idx + 1}.jpg`,
      url: URL.createObjectURL(file),
      capturedAt: "Just now",
      verifiedProof: true,
    }))
    setPendingAttachments((prev) => [...prev, ...next])
    event.target.value = ""
  }

  const handleVideoFiles = (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? [])
    if (files.length === 0) return
    const next: CaseProofAttachment[] = files.map((file, idx) => ({
      id: `vid-${Date.now()}-${idx}`,
      kind: "video",
      filename: file.name || `video-proof-${idx + 1}.mp4`,
      url: URL.createObjectURL(file),
      capturedAt: "Just now",
      verifiedProof: true,
    }))
    setPendingAttachments((prev) => [...prev, ...next])
    event.target.value = ""
  }

  const startVoiceRecording = async () => {
    if (recordingVideo) return
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
        throw new Error("Microphone recording unavailable in this browser.")
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mime = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : ""
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream)
      audioChunksRef.current = []
      audioSecondsRef.current = 0
      setAudioSeconds(0)

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) audioChunksRef.current.push(ev.data)
      }

      recorder.onstop = async () => {
        for (const t of stream.getTracks()) t.stop()
        const duration = Math.max(1, audioSecondsRef.current)
        const blob = new Blob(audioChunksRef.current, { type: recorder.mimeType || "audio/webm" })
        const url = URL.createObjectURL(blob)
        const id = `aud-${Date.now()}`
        let transcript: string | undefined

        // Connect directly to existing frontend Voice API when backend is live!
        if (backendConnected && linkedReservationId && blob.size > 0) {
          setIsTranscribing(true)
          try {
            const res = await postVoiceNote(linkedReservationId, blob, {
              filename: `vendor-proof-${Date.now()}.webm`,
              wantAudioReply: false,
            })
            if (res?.transcript) {
              transcript = res.transcript
            }
          } catch {
            // Keep local audio attachment cleanly if transcription endpoint is unreachable
          } finally {
            setIsTranscribing(false)
          }
        }

        setPendingAttachments((prev) => [
          ...prev,
          {
            id,
            kind: "audio",
            filename: `voice-note-${duration}s.webm`,
            url,
            durationSec: duration,
            transcript,
            capturedAt: "Just now",
            verifiedProof: true,
          },
        ])
      }

      audioRecorderRef.current = recorder
      recorder.start()
      setRecordingAudio(true)
      audioTimerRef.current = window.setInterval(() => {
        audioSecondsRef.current += 1
        setAudioSeconds(audioSecondsRef.current)
      }, 1000)
    } catch {
      toast.add({
        title: "Microphone access blocked",
        description: "Allow microphone permission to record voice proof, or type your update.",
        type: "warning",
      })
    }
  }

  const stopVoiceRecording = () => {
    if (audioTimerRef.current) {
      window.clearInterval(audioTimerRef.current)
      audioTimerRef.current = null
    }
    if (audioRecorderRef.current && audioRecorderRef.current.state !== "inactive") {
      audioRecorderRef.current.stop()
    }
    setRecordingAudio(false)
  }

  const startVideoRecording = async () => {
    if (recordingAudio) return
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
        videoFileInputRef.current?.click()
        return
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: true,
      })
      videoStreamRef.current = stream
      if (liveVideoPreviewRef.current) {
        liveVideoPreviewRef.current.srcObject = stream
      }

      const mime = MediaRecorder.isTypeSupported("video/webm;codecs=vp8,opus")
        ? "video/webm;codecs=vp8,opus"
        : MediaRecorder.isTypeSupported("video/webm")
          ? "video/webm"
          : ""
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream)
      videoChunksRef.current = []
      videoSecondsRef.current = 0
      setVideoSeconds(0)

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) videoChunksRef.current.push(ev.data)
      }

      recorder.onstop = () => {
        for (const t of stream.getTracks()) t.stop()
        videoStreamRef.current = null
        const duration = Math.max(1, videoSecondsRef.current)
        const blob = new Blob(videoChunksRef.current, { type: recorder.mimeType || "video/webm" })
        const url = URL.createObjectURL(blob)
        setPendingAttachments((prev) => [
          ...prev,
          {
            id: `vid-${Date.now()}`,
            kind: "video",
            filename: `video-proof-${duration}s.webm`,
            url,
            durationSec: duration,
            capturedAt: "Just now",
            verifiedProof: true,
          },
        ])
      }

      videoRecorderRef.current = recorder
      recorder.start()
      setRecordingVideo(true)
      videoTimerRef.current = window.setInterval(() => {
        videoSecondsRef.current += 1
        setVideoSeconds(videoSecondsRef.current)
      }, 1000)
    } catch {
      // Fallback cleanly to native mobile camera video picker
      videoFileInputRef.current?.click()
    }
  }

  const stopVideoRecording = () => {
    if (videoTimerRef.current) {
      window.clearInterval(videoTimerRef.current)
      videoTimerRef.current = null
    }
    if (videoRecorderRef.current && videoRecorderRef.current.state !== "inactive") {
      videoRecorderRef.current.stop()
    }
    setRecordingVideo(false)
  }

  const handleSubmitProof = (event?: React.FormEvent) => {
    event?.preventDefault()
    if (!commentText.trim() && pendingAttachments.length === 0) return
    if (caseRecord) {
      addCaseComment(caseRecord.id, commentText, authorName, {
        attachments: pendingAttachments,
        role,
      })
    } else if (job) {
      addJobComment(job.jobId, commentText, authorName, {
        attachments: pendingAttachments,
        role,
      })
    }
    setCommentText("")
    setPendingAttachments([])
  }

  const title = caseRecord?.title ?? job?.name ?? "Field Ticket"
  const subtitle = [
    caseRecord?.id ?? (job ? `#${job.jobId}` : ""),
    unit?.name,
    unit?.city,
    unit ? (unit.floor === 0 ? "Ground floor" : `Floor ${unit.floor}`) : "",
  ]
    .filter(Boolean)
    .join(" · ")

  const canPost = Boolean(commentText.trim() || pendingAttachments.length > 0) && !isTranscribing

  return (
    <VendorBottomDrawer
      open={open}
      onOpenChange={handleDrawerOpenChange}
      title={title}
      description={subtitle}
      footer={
        <div className="flex flex-wrap items-center gap-2">
          {onPrimaryComplete && (
            <Button
              type="button"
              variant="brand"
              onClick={() => {
                onPrimaryComplete()
                handleDrawerOpenChange(false)
              }}
              className="min-h-11 flex-1 gap-1.5 sm:min-h-9"
            >
              <CheckIcon className="size-4 shrink-0" />
              <span>{primaryCompleteLabel ?? (role === "technician" ? "Mark Fixed" : "Mark Ready")}</span>
            </Button>
          )}
          {primaryLock && (
            <Button
              type="button"
              variant="tactile-soft"
              onClick={() => {
                const res = triggerRemoteUnlock(primaryLock.resourceId)
                setUnlockFeedback(res)
              }}
              className="min-h-11 gap-1.5 sm:min-h-9"
            >
              <BoltIcon className="size-4 shrink-0" />
              <span>Unlock</span>
            </Button>
          )}
          {onOpenBlocker && (
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                handleDrawerOpenChange(false)
                onOpenBlocker()
              }}
              className="min-h-11 gap-1.5 text-destructive hover:bg-destructive-muted sm:min-h-9"
            >
              <TriangleAlertIcon className="size-4 shrink-0" />
              <span>Blocker</span>
            </Button>
          )}
        </div>
      }
    >
      <div className="space-y-5">
        {/* ── CONTEXT: Status Badges + Brief Summary ── */}
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {caseRecord && (
              <Badge
                variant={caseRecord.priority === "urgent" ? "destructive" : "warning"}
                className="rounded-md font-mono text-[11px] ring-1 ring-current/20 tabular-nums"
              >
                {caseRecord.slaLabel}
              </Badge>
            )}
            {job && !caseRecord && (
              <Badge variant="secondary" className="rounded-md font-mono text-[11px] tabular-nums">
                {job.scheduledDate ?? "Scheduled"} {job.scheduledTime ? `· ${job.scheduledTime}` : ""}
              </Badge>
            )}
            <Badge
              variant={proofCount > 0 ? "success" : "secondary"}
              className="gap-1 rounded-md py-0.5 pr-2 pl-1.5 font-mono text-[11px] tabular-nums"
            >
              <BadgeCheckIcon className="size-3 shrink-0" />
              <span>
                {proofCount} {proofCount === 1 ? "proof" : "proofs"}
              </span>
            </Badge>
          </div>

          {caseRecord?.summary && (
            <p className="text-sm leading-relaxed text-pretty text-muted-foreground">
              {caseRecord.summary}
            </p>
          )}
        </div>

        {/* Inline Remote Unlock feedback */}
        {unlockFeedback && (
          <div
            role="status"
            className={cn(
              "flex items-start gap-2 rounded-xl px-3.5 py-2.5 text-xs font-medium",
              unlockFeedback.ok
                ? "bg-success-muted text-success"
                : "bg-destructive-muted text-destructive"
            )}
          >
            {unlockFeedback.ok ? (
              <CircleCheckIcon className="mt-0.5 size-4 shrink-0" />
            ) : (
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
            )}
            <span>{unlockFeedback.message}</span>
          </div>
        )}

        {/* ── LAYER 1: ACTIONABLE CHECKLIST (Recessed bg-panel well so swipe rows pop cleanly) ── */}
        {caseRecord && caseRecord.tasks.length > 0 && (
          <section className="space-y-2.5 border-t border-border/60 pt-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Tasks
                </h3>
                <span className="rounded-md bg-panel px-1.5 py-0.5 font-mono text-[10px] font-semibold text-title tabular-nums">
                  {caseRecord.tasks.filter((t) => t.done).length}/{caseRecord.tasks.length}
                </span>
              </div>
              <span className="text-[11px] text-faint">Tap or swipe right</span>
            </div>
            <div className="space-y-1.5 rounded-xl bg-panel p-2">
              {caseRecord.tasks.map((task) => (
                <SwipeChecklistRow
                  key={task.id}
                  label={task.title}
                  sublabel={`${task.team} · Due ${task.dueLabel}`}
                  checked={task.done}
                  onToggle={() => toggleCaseTask(caseRecord.id, task.id)}
                />
              ))}
            </div>
          </section>
        )}

        {!caseRecord && job?.checklist && job.checklist.length > 0 && (
          <section className="space-y-2.5 border-t border-border/60 pt-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <h3 className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Checklist
                </h3>
                <span className="rounded-md bg-panel px-1.5 py-0.5 font-mono text-[10px] font-semibold text-title tabular-nums">
                  {job.checklist.filter((c) => c.done).length}/{job.checklist.length}
                </span>
              </div>
              <span className="text-[11px] text-faint">Tap or swipe right</span>
            </div>
            <div className="space-y-1.5 rounded-xl bg-panel p-2">
              {job.checklist.map((item, idx) => (
                <SwipeChecklistRow
                  key={idx}
                  label={item.label}
                  checked={item.done}
                  disabled={job.status === "finished"}
                  onToggle={() => toggleJobChecklist(job.jobId, idx)}
                />
              ))}
            </div>
          </section>
        )}

        {/* ── LAYER 2: PROOF & COMMENT COMPOSER (Text + Photo + Video + Voice API) ── */}
        <section
          aria-labelledby="vendor-proof-composer-heading"
          className="space-y-2.5 border-t border-border/60 pt-4"
        >
          <h3
            id="vendor-proof-composer-heading"
            className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase"
          >
            Add Comment &amp; Proof
          </h3>

          {/* Live Local Video Recorder Viewfinder */}
          {recordingVideo && (
            <div className="space-y-2 rounded-xl bg-destructive-muted p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-mono text-xs font-semibold text-destructive tabular-nums">
                  <span className="size-2 animate-pulse rounded-full bg-destructive" />
                  <span>REC VIDEO · {formatTimer(videoSeconds)}</span>
                </div>
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  onClick={stopVideoRecording}
                  className="min-h-9"
                >
                  Stop &amp; Attach Video
                </Button>
              </div>
              <video
                ref={liveVideoPreviewRef}
                autoPlay
                muted
                playsInline
                className="aspect-video w-full rounded-lg bg-foreground/90 object-cover"
              />
            </div>
          )}

          {/* Live Voice Note Recorder Bar */}
          {recordingAudio && (
            <div className="flex items-center justify-between gap-3 rounded-xl bg-destructive-muted px-3.5 py-2.5">
              <div className="flex items-center gap-2 font-mono text-xs font-semibold text-destructive tabular-nums">
                <span className="size-2 animate-pulse rounded-full bg-destructive" />
                <span>REC VOICE · {formatTimer(audioSeconds)}</span>
                {backendConnected && (
                  <span className="font-sans text-[11px] font-normal text-muted-foreground">
                    · Auto-transcribes via Voice API
                  </span>
                )}
              </div>
              <Button
                type="button"
                variant="destructive"
                size="sm"
                onClick={stopVoiceRecording}
                className="min-h-9"
              >
                Stop &amp; Attach
              </Button>
            </div>
          )}

          {/* Single-Surface Mono Proof Composer (zero nested box-inside-box!) */}
          <form
            onSubmit={handleSubmitProof}
            className="overflow-hidden rounded-xl bg-panel ring-1 ring-border/70 focus-within:bg-background focus-within:ring-foreground/25"
          >
            <textarea
              name="vendorTicketComment"
              value={commentText}
              onChange={(e) => setCommentText(e.target.value)}
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                  e.preventDefault()
                  handleSubmitProof()
                }
              }}
              rows={2}
              placeholder={
                role === "technician"
                  ? "Log repair steps, readings, parts replaced, or proof notes…"
                  : "Log turnover notes, room condition, or before/after proof…"
              }
              aria-label="Add ticket comment and proof note"
              enterKeyHint="send"
              className="field-sizing-content min-h-14 w-full resize-none border-0 bg-transparent px-3.5 pt-3 pb-1.5 text-base leading-relaxed text-foreground outline-none placeholder:text-faint sm:text-sm"
            />

            {/* Pending Proof Attachment Previews */}
            {(pendingAttachments.length > 0 || isTranscribing) && (
              <div className="space-y-2 px-3 pb-2">
                {isTranscribing && (
                  <p className="font-mono text-[11px] text-muted-foreground">
                    Transcribing voice proof via Arbio Voice API…
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  {pendingAttachments.map((att) => (
                    <div
                      key={att.id}
                      className="flex items-center gap-2 rounded-lg bg-background px-2 py-1.5 ring-1 ring-border/70"
                    >
                      {att.kind === "image" ? (
                        <img
                          src={att.url}
                          alt={att.filename}
                          className="size-9 rounded-md object-cover"
                        />
                      ) : att.kind === "video" ? (
                        <span className="inline-flex size-9 items-center justify-center rounded-md bg-brand-muted text-title">
                          <VideoIcon className="size-4" />
                        </span>
                      ) : (
                        <span className="inline-flex size-9 items-center justify-center rounded-md bg-brand-muted text-title">
                          <MicIcon className="size-4" />
                        </span>
                      )}
                      <div className="max-w-36 min-w-0">
                        <p className="truncate text-xs font-medium text-title">{att.filename}</p>
                        <p className="truncate font-mono text-[10px] text-faint">
                          {att.kind.toUpperCase()}
                          {att.durationSec ? ` · ${att.durationSec}s` : ""}
                          {att.transcript ? " · Transcribed" : ""}
                        </p>
                      </div>
                      <button
                        type="button"
                        aria-label={`Remove ${att.filename}`}
                        onClick={() =>
                          setPendingAttachments((prev) => prev.filter((item) => item.id !== att.id))
                        }
                        className="inline-flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-panel hover:text-title"
                      >
                        <XIcon className="size-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Hidden Native Mobile Camera & Video Inputs */}
            <input
              ref={photoInputRef}
              type="file"
              name="proofPhotos"
              accept="image/*"
              capture="environment"
              multiple
              onChange={handlePhotoFiles}
              className="hidden"
            />
            <input
              ref={videoFileInputRef}
              type="file"
              name="proofVideo"
              accept="video/*"
              capture="environment"
              onChange={handleVideoFiles}
              className="hidden"
            />

            {/* Single-row Chat-style Action Bar: [+] popup (Photo / Video) on left · [Mic] + [↑] on right */}
            <div className="flex items-center justify-between gap-2 px-2.5 pt-1 pb-2.5">
              <div className="flex items-center gap-1">
                <DropdownMenu>
                  <DropdownMenuTrigger
                    render={
                      <Button
                        type="button"
                        variant="tactile-soft"
                        size="icon-sm"
                        aria-label="Attach photo or video"
                        className="relative rounded-lg text-title"
                      >
                        <span
                          className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,2.75rem)] -translate-1/2"
                          aria-hidden="true"
                        />
                        <PlusIcon className="size-4 shrink-0" />
                      </Button>
                    }
                  />
                  <DropdownMenuContent side="top" align="start" sideOffset={8} className="w-48 p-1.5">
                    <DropdownMenuItem
                      onClick={() => photoInputRef.current?.click()}
                      className="min-h-10 gap-2.5 px-2.5 py-2 text-sm sm:min-h-8 sm:py-1.5"
                    >
                      <ImageIcon className="size-4 shrink-0 text-muted-foreground" />
                      <span>Photo</span>
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      onClick={() =>
                        recordingVideo ? stopVideoRecording() : void startVideoRecording()
                      }
                      className="min-h-10 gap-2.5 px-2.5 py-2 text-sm sm:min-h-8 sm:py-1.5"
                    >
                      <VideoIcon className="size-4 shrink-0 text-muted-foreground" />
                      <span>{recordingVideo ? "Stop video" : "Record video"}</span>
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      onClick={() => videoFileInputRef.current?.click()}
                      className="min-h-10 gap-2.5 px-2.5 py-2 text-sm sm:min-h-8 sm:py-1.5"
                    >
                      <VideoIcon className="size-4 shrink-0 text-muted-foreground" />
                      <span>Upload video</span>
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>

              <div className="flex items-center gap-1.5">
                <Button
                  type="button"
                  variant={recordingAudio ? "destructive" : "ghost"}
                  size="icon-sm"
                  aria-label={recordingAudio ? "Stop voice note" : "Record voice note"}
                  onClick={() =>
                    recordingAudio ? stopVoiceRecording() : void startVoiceRecording()
                  }
                  className={cn(
                    "relative rounded-lg",
                    !recordingAudio && "text-muted-foreground hover:bg-chip hover:text-title"
                  )}
                >
                  <span
                    className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,2.75rem)] -translate-1/2"
                    aria-hidden="true"
                  />
                  <MicIcon className="size-4 shrink-0" />
                </Button>

                <Button
                  type="submit"
                  variant="default"
                  size="icon-sm"
                  disabled={!canPost}
                  aria-label="Post update"
                  className="relative rounded-lg"
                >
                  <span
                    className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,2.75rem)] -translate-1/2"
                    aria-hidden="true"
                  />
                  <ArrowUpIcon className="size-4 shrink-0" />
                </Button>
              </div>
            </div>
          </form>
        </section>

        {/* ── LAYER 3: ACTIVITY & COMMENTS THREAD (Comments elevated; system logs quiet) ── */}
        <section
          aria-labelledby="vendor-ticket-thread-heading"
          className="space-y-3 border-t border-border/60 pt-4"
        >
          <div className="flex items-center gap-2">
            <h3
              id="vendor-ticket-thread-heading"
              className="font-mono text-[11px] font-semibold tracking-wide text-muted-foreground uppercase"
            >
              Activity
            </h3>
            <span className="rounded-md bg-panel px-1.5 py-0.5 font-mono text-[10px] font-semibold text-muted-foreground tabular-nums">
              {threadItems.length}
            </span>
          </div>

          {threadItems.length === 0 ? (
            <p className="rounded-xl bg-panel px-4 py-4 text-center text-xs text-muted-foreground">
              No comments or proof logged yet. Add a photo, video, or voice note above.
            </p>
          ) : (
            <ul role="list" className="space-y-2.5">
              {threadItems.map((item) => {
                const isComment = item.kind === "comment" || Boolean(item.attachments?.length)

                // System / automated log event — quiet secondary visual weight
                if (!isComment) {
                  return (
                    <li
                      key={item.id}
                      className="flex items-start gap-2.5 border-l-2 border-border/70 py-1 pl-3"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="text-xs font-medium text-muted-foreground">
                            {item.actor}
                          </span>
                          <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                            {formatTimeShort(item.at)}
                          </span>
                        </div>
                        <p className="whitespace-pre-wrap text-xs leading-relaxed text-pretty text-muted-foreground">
                          {item.text}
                        </p>
                      </div>
                    </li>
                  )
                }

                // Human comment & proof post — elevated structured card surface
                return (
                  <li
                    key={item.id}
                    className="space-y-2 rounded-xl bg-panel p-3.5 ring-1 ring-border/50"
                  >
                    <div className="flex items-center gap-2">
                      <span className="inline-flex size-6 shrink-0 items-center justify-center rounded-md bg-brand-muted font-mono text-[10px] font-semibold text-title">
                        {getInitials(item.actor)}
                      </span>
                      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                        <span className="text-xs font-semibold text-title">{item.actor}</span>
                        {item.role && (
                          <Badge variant="secondary" className="h-4 rounded-md px-1.5 text-[10px] capitalize">
                            {item.role}
                          </Badge>
                        )}
                        {item.attachments && item.attachments.length > 0 && (
                          <Badge variant="success" className="h-4 rounded-md px-1.5 text-[10px]">
                            Verified proof
                          </Badge>
                        )}
                      </div>
                      <span className="shrink-0 font-mono text-[11px] text-faint tabular-nums">
                        {formatTimeShort(item.at)}
                      </span>
                    </div>

                    {item.text && (
                      <p className="whitespace-pre-wrap text-sm leading-relaxed text-pretty text-foreground">
                        {item.text}
                      </p>
                    )}

                    {/* Proof Attachments rendered cleanly inline */}
                    {item.attachments && item.attachments.length > 0 && (
                      <div className="space-y-2 pt-0.5">
                        {/* Photo grid */}
                        {item.attachments.some((a) => a.kind === "image") && (
                          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                            {item.attachments
                              .filter((a) => a.kind === "image")
                              .map((img) => (
                                <button
                                  key={img.id}
                                  type="button"
                                  onClick={() =>
                                    setLightboxImage({ url: img.url, filename: img.filename })
                                  }
                                  className="group overflow-hidden rounded-lg bg-background ring-1 ring-border/60 outline-none focus-visible:ring-2 focus-visible:ring-ring/30"
                                >
                                  <img
                                    src={img.url}
                                    alt={img.filename}
                                    className="aspect-4/3 w-full object-cover"
                                  />
                                </button>
                              ))}
                          </div>
                        )}

                        {/* Audio proof clips + Voice API transcript */}
                        {item.attachments
                          .filter((a) => a.kind === "audio")
                          .map((aud) => (
                            <div
                              key={aud.id}
                              className="space-y-1.5 rounded-lg bg-background p-2.5 ring-1 ring-border/60"
                            >
                              <div className="flex items-center justify-between text-[11px]">
                                <span className="inline-flex items-center gap-1.5 font-medium text-title">
                                  <MicIcon className="size-3.5 text-muted-foreground" />
                                  {aud.filename}
                                </span>
                                {aud.durationSec && (
                                  <span className="font-mono text-faint tabular-nums">
                                    {formatTimer(aud.durationSec)}
                                  </span>
                                )}
                              </div>
                              <audio controls src={aud.url} className="h-9 w-full" />
                              {aud.transcript && (
                                <p className="rounded-md bg-panel px-2.5 py-1.5 text-xs text-muted-foreground">
                                  <span className="font-semibold text-title">Transcript: </span>
                                  {aud.transcript}
                                </p>
                              )}
                            </div>
                          ))}

                        {/* Video proof clips */}
                        {item.attachments
                          .filter((a) => a.kind === "video")
                          .map((vid) => (
                            <div
                              key={vid.id}
                              className="space-y-1.5 overflow-hidden rounded-lg bg-background p-2 ring-1 ring-border/60"
                            >
                              <video
                                controls
                                playsInline
                                src={vid.url}
                                className="aspect-video w-full rounded-md bg-foreground/90 object-cover"
                              />
                              <p className="px-1 font-mono text-[11px] text-faint">
                                {vid.filename}
                                {vid.durationSec ? ` · ${formatTimer(vid.durationSec)}` : ""}
                              </p>
                            </div>
                          ))}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </section>

        {/* Simple inline full-photo lightbox preview */}
        {lightboxImage && (
          <div className="space-y-2 rounded-xl bg-panel p-3 ring-1 ring-border">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-xs font-semibold text-title">
                {lightboxImage.filename}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label="Close photo preview"
                onClick={() => setLightboxImage(null)}
              >
                <XIcon className="size-3.5" />
              </Button>
            </div>
            <img
              src={lightboxImage.url}
              alt={lightboxImage.filename}
              className="max-h-72 w-full rounded-lg object-contain bg-background"
            />
          </div>
        )}
      </div>
    </VendorBottomDrawer>
  )
}
