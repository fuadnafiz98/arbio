import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { BarVisualizer, useAudioVolume, type AgentState } from "@workspace/ui/components/bar-visualizer"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import {
  ArrowUpIcon,
  BadgeCheckIcon,
  EyeIcon,
  HeadsetIcon,
  ImageIcon,
  MicIcon,
  MicOffIcon,
  PhoneIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { LiveWaveform } from "@workspace/ui/components/live-waveform"
import { Logo } from "@workspace/ui/components/logo"
import type { OrbState } from "@workspace/ui/components/orbkit-core"
import { Shdr21 } from "@workspace/ui/components/shdr-21"
import { cn } from "@workspace/ui/lib/utils"

import type { AccessCode, ArbioUnit, CallKind, Reservation } from "@/data/types"
import { useLiveCall } from "@/hooks/use-live-call"
import type { CreateCallSessionResponse } from "@/lib/api-client"
import { ARBIO_ORB_COLORS, ARBIO_ORB_PARAMS, VOICE_QUICK_PROMPTS } from "./guest-helpers"

interface GuestVoiceModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  reservation: Reservation
  unit: ArbioUnit
  accessCode?: AccessCode
  initialCallKind?: CallKind
  backendConnected?: boolean
  onStartSession?: (payload: {
    reservationId: string
    callKind: CallKind
    initiatedBy: "guest" | "operator"
    cameraEnabled?: boolean
    language?: string
  }) => Promise<CreateCallSessionResponse | null>
  onHandoffSession?: (
    sessionId: string,
    reason?: "guest_requested" | "operator_takeover"
  ) => Promise<void>
  onSwitchToCall: () => void
  onSyncTranscript: (reservationId: string, spokenText: string) => void
}

export function GuestVoiceModal({
  open,
  onOpenChange,
  reservation,
  unit,
  initialCallKind = "ai_voice",
  backendConnected = false,
  onStartSession,
  onHandoffSession,
  onSwitchToCall,
  onSyncTranscript,
}: GuestVoiceModalProps) {
  const [sessionInfo, setSessionInfo] = React.useState<{
    sessionId: string
    wsUrl: string
  } | null>(null)
  const [textDraft, setTextDraft] = React.useState("")
  const [snapFeedback, setSnapFeedback] = React.useState<string | null>(null)
  const videoPreviewRef = React.useRef<HTMLVideoElement>(null)
  const closingRef = React.useRef(false)

  // Reset closing guard whenever modal is freshly opened
  React.useEffect(() => {
    if (open) {
      closingRef.current = false
    }
  }, [open])

  const handleCallEnded = React.useCallback(() => {
    closingRef.current = true
    setSessionInfo(null)
    onOpenChange(false)
  }, [onOpenChange])

  const live = useLiveCall({
    sessionId: open ? (sessionInfo?.sessionId ?? null) : null,
    wsUrl: sessionInfo?.wsUrl ?? null,
    role: "guest",
    initialCameraEnabled: initialCallKind === "ai_video",
    onCallEnded: handleCallEnded,
  })

  const liveMicVolume = useAudioVolume(live.mediaStream)

  // Start real backend voice/video session when modal opens
  React.useEffect(() => {
    if (!open || closingRef.current || !backendConnected || !onStartSession || sessionInfo) return
    let cancelled = false
    onStartSession({
      reservationId: reservation.resourceId,
      callKind: initialCallKind,
      initiatedBy: "guest",
      cameraEnabled: initialCallKind === "ai_video",
      language: reservation.guest.preferredLanguage,
    }).then((res) => {
      if (!cancelled && !closingRef.current && res?.sessionId) {
        setSessionInfo({ sessionId: res.sessionId, wsUrl: res.wsUrl })
      }
    })
    return () => {
      cancelled = true
    }
  }, [
    open,
    backendConnected,
    onStartSession,
    sessionInfo,
    reservation.resourceId,
    reservation.guest.preferredLanguage,
    initialCallKind,
  ])

  // Bind local camera stream to preview video element
  React.useEffect(() => {
    if (videoPreviewRef.current) {
      videoPreviewRef.current.srcObject = live.videoStream
    }
  }, [live.videoStream])

  const handleOpenChange = React.useCallback(
    (nextOpen: boolean) => {
      if (!nextOpen) {
        closingRef.current = true
        // Close dialog immediately on first click, then tear down WS cleanly
        onOpenChange(false)
        try {
          if (sessionInfo) {
            live.endCall()
          }
          live.resetTranscripts()
        } catch {
          // Ensure UI stays closed even if WS is already closing
        }
        setSessionInfo(null)
        setTextDraft("")
        setSnapFeedback(null)
        return
      }
      closingRef.current = false
      onOpenChange(true)
    },
    [live, onOpenChange, sessionInfo]
  )

  const handleSendText = (e?: React.FormEvent) => {
    e?.preventDefault()
    const trimmed = textDraft.trim()
    if (!trimmed) return
    if (sessionInfo && live.connected) {
      live.sendTextInput(trimmed)
    } else {
      onSyncTranscript(reservation.resourceId, trimmed)
    }
    setTextDraft("")
  }

  const handleSpeakPrompt = (spokenText: string) => {
    if (sessionInfo && live.connected) {
      live.sendTextInput(spokenText)
    } else {
      onSyncTranscript(reservation.resourceId, spokenText)
    }
  }

  const handleSnapEvidence = () => {
    live.snapEvidence(`${unit.name} · ${reservation.guest.fullName}`)
    setSnapFeedback("Evidence frame snapped & sent for visual scoring.")
    window.setTimeout(() => setSnapFeedback(null), 3000)
  }

  const handleTransferToHuman = async () => {
    if (sessionInfo && live.connected) {
      live.requestHandoff("guest_requested")
    } else if (sessionInfo && onHandoffSession) {
      await onHandoffSession(sessionInfo.sessionId, "guest_requested")
    } else {
      handleOpenChange(false)
      onSwitchToCall()
    }
  }

  const agentState: AgentState = live.aiSpeaking
    ? "speaking"
    : live.interactionStatus === "IN_PROGRESS" || live.callStatus === "handoff_ringing"
      ? "thinking"
      : "listening"

  const orbState: OrbState =
    agentState === "speaking"
      ? "speaking"
      : agentState === "thinking"
        ? "thinking"
        : "idle"

  const statusLabel =
    live.callStatus === "active_human"
      ? `Live with ${live.operatorName ?? "Arbio Concierge"}`
      : live.callStatus === "handoff_ringing"
        ? live.handoffStatus === "acknowledged"
          ? "Staff accepted · Connecting…"
          : `Ringing ${live.operatorName ?? "the duty operator"}…`
        : live.guestSpeaking
          ? "Listening to you…"
          : live.interactionStatus === "IN_PROGRESS"
            ? "Checking apartment records…"
            : live.aiSpeaking
              ? "Arbio AI is speaking"
              : live.micMuted
                ? "Microphone muted"
                : live.connected
                  ? live.micDenied
                    ? "Live · Listening…"
                    : "Live · Listening to your microphone…"
                  : backendConnected
                    ? "Connecting to Gemini Live…"
                    : "Offline preview mode"

  const latestTurn = live.transcripts[live.transcripts.length - 1]
  const micActive = open && !live.micMuted && !live.micDenied && agentState === "listening"

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        showCloseButton={false}
        className="flex max-h-[calc(100dvh-1.5rem)] flex-col gap-0 overflow-hidden rounded-2xl p-0 sm:max-w-md dark:ring-white/10"
      >
        {/* Minimal header with Arbio A mark + live status badge */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/70 px-4 py-3.5 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-brand text-brand-foreground">
              <Logo className="size-3.5" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <DialogTitle className="truncate text-sm font-semibold text-title">
                  {live.callStatus === "active_human" ? "Arbio Human Concierge" : "Arbio Voice"}
                </DialogTitle>
                <Badge
                  variant={
                    live.callStatus === "active_human"
                      ? "success"
                      : live.connected
                        ? "brand"
                        : "secondary"
                  }
                  className="shrink-0 rounded-full font-mono text-[0.625rem]"
                >
                  {live.callStatus === "active_human"
                    ? "HUMAN"
                    : live.callStatus === "handoff_ringing"
                      ? "HANDOFF"
                      : live.connected
                        ? live.cameraEnabled
                          ? "AI VIDEO"
                          : "LIVE AI"
                        : "CONNECTING"}
                </Badge>
              </div>
              <DialogDescription
                title={`${unit.name} · ${unit.city}`}
                className="truncate text-xs text-muted-foreground"
              >
                {unit.name} · {unit.city}
              </DialogDescription>
            </div>
          </div>

          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Close voice concierge"
            onClick={() => handleOpenChange(false)}
            className="relative shrink-0 rounded-full transition-transform duration-100 ease-out active:scale-95"
          >
            <span
              className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
              aria-hidden="true"
            />
            <XIcon className="size-4 shrink-0" />
          </Button>
        </div>

        {/* Centerpiece: Camera preview (when active) or Borderless OrbKit Shdr-21 */}
        <div className="flex min-h-0 flex-1 flex-col items-center gap-3 overflow-y-auto overscroll-contain px-4 pt-4 pb-4 sm:gap-3.5 sm:px-6 sm:pt-5 sm:pb-5">
          {live.cameraEnabled ? (
            <div className="relative flex aspect-video w-full items-center justify-center overflow-hidden rounded-2xl bg-neutral-950 ring-1 ring-border/70">
              {live.videoStream ? (
                <video
                  ref={videoPreviewRef}
                  autoPlay
                  playsInline
                  muted
                  className="size-full object-cover"
                />
              ) : (
                <div className="flex flex-col items-center gap-2 text-center text-xs text-neutral-300">
                  <Shdr21
                    size={96}
                    state={orbState}
                    wrapper="none"
                    params={ARBIO_ORB_PARAMS}
                    stateColors={ARBIO_ORB_COLORS}
                  />
                  <p>AI Video inspection active (1 fps stream)</p>
                </div>
              )}
              <div className="absolute right-2.5 bottom-2.5 flex items-center gap-1.5">
                <Button
                  type="button"
                  variant="brand"
                  size="xs"
                  onClick={handleSnapEvidence}
                  className="rounded-full shadow-md"
                >
                  <ImageIcon className="size-3.5 shrink-0" />
                  Snap Evidence
                </Button>
              </div>
            </div>
          ) : (
            <div className="relative flex h-36 items-center justify-center sm:h-44">
              <Shdr21
                size={168}
                state={orbState}
                wrapper="none"
                params={ARBIO_ORB_PARAMS}
                stateColors={ARBIO_ORB_COLORS}
                volumes={
                  live.aiSpeaking
                    ? { output: Math.max(0.35, live.outputVolume) }
                    : live.guestSpeaking
                      ? { input: Math.max(0.35, live.inputVolume) }
                      : micActive && live.mediaStream
                        ? { input: Math.min(1, liveMicVolume * 2.4) }
                        : undefined
                }
                ariaLabel={`Arbio Voice status: ${statusLabel}`}
              />
            </div>
          )}

          {/* Hard Rule 3 vault code chat_dispatched banner */}
          {live.chatDispatched && (
            <div
              role="status"
              className="flex w-full items-start gap-2 rounded-xl bg-success-muted px-3.5 py-2.5 text-left text-xs text-success"
            >
              <BadgeCheckIcon className="mt-0.5 size-4 shrink-0" />
              <p className="text-pretty">{live.chatDispatched.note}</p>
            </div>
          )}

          {live.handoffNotice && (
            <p role="status" className="w-full rounded-xl bg-panel px-3.5 py-2.5 text-sm">
              {live.handoffNotice}
            </p>
          )}

          {/* Evidence snap or tool activity status */}
          {(snapFeedback || live.toolActivity) && (
            <div className="w-full rounded-xl bg-panel px-3 py-1.5 text-center font-mono text-[0.6875rem] text-muted-foreground">
              {snapFeedback ?? `${live.toolActivity?.tool}: ${live.toolActivity?.summary}`}
            </div>
          )}

          <div className="w-full space-y-2.5 text-center">
            <div className="flex h-5 items-center justify-center">
              <p className="truncate text-sm font-medium text-title">{statusLabel}</p>
            </div>

            {/* LiveWaveform (mic) or BarVisualizer (AI speaking / checking records) */}
            <div className="mx-auto w-full max-w-xs">
              {agentState === "listening" && !live.micMuted && !live.micDenied ? (
                <div className="flex h-11 items-center rounded-xl bg-panel px-4 dark:inset-ring dark:inset-ring-white/5">
                  <LiveWaveform
                    active={micActive}
                    processing={!live.mediaStream}
                    height={28}
                    barWidth={3}
                    barGap={2}
                    barRadius={2}
                    sensitivity={1.8}
                    mode="static"
                  />
                </div>
              ) : (
                <BarVisualizer
                  state={agentState}
                  barCount={13}
                  demo
                  centerAlign
                  minHeight={18}
                  maxHeight={90}
                  className="h-11 rounded-xl bg-panel px-6 py-2 dark:inset-ring dark:inset-ring-white/5"
                />
              )}
            </div>

            {/* Fixed-height live caption card — zero layout shift */}
            <div className="flex min-h-[76px] w-full items-center overflow-hidden rounded-xl bg-panel/70 px-4 py-2.5 text-left dark:inset-ring dark:inset-ring-white/5">
              {latestTurn ? (
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="font-mono text-[0.6875rem] uppercase tracking-wide text-faint">
                    {latestTurn.speaker === "guest"
                      ? "You"
                      : latestTurn.speaker === "human_staff"
                        ? (live.operatorName ?? "Concierge")
                        : "Arbio AI"}
                  </p>
                  <p className="line-clamp-3 text-sm text-pretty break-words text-foreground">
                    {latestTurn.text}
                  </p>
                </div>
              ) : (
                <p className="w-full text-center text-xs text-pretty text-muted-foreground">
                  Speak naturally, type below, or pick a topic. Sensitive codes are sent to written
                  chat only.
                </p>
              )}
            </div>

            {/* Mid-call text input (works seamlessly alongside mic & in silent environments) */}
            <form onSubmit={handleSendText} className="flex items-center gap-1.5">
              <input
                type="text"
                name="voice-text-input"
                aria-label="Send message during call"
                enterKeyHint="send"
                value={textDraft}
                onChange={(e) => setTextDraft(e.target.value)}
                placeholder="Type to Arbio mid-call…"
                className="min-w-0 flex-1 rounded-full border border-border bg-background px-3.5 py-1.5 text-base text-foreground placeholder:text-faint outline-none focus:border-ring sm:text-xs"
              />
              <Button
                type="submit"
                variant="default"
                size="icon-sm"
                disabled={!textDraft.trim()}
                aria-label="Send mid-call message"
                className="shrink-0 rounded-full"
              >
                <ArrowUpIcon className="size-3.5 shrink-0" />
              </Button>
            </form>

            {/* Quick voice phrases */}
            <div className="flex flex-wrap items-center justify-center gap-1.5">
              {VOICE_QUICK_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => handleSpeakPrompt(item.spoken)}
                  className="rounded-full bg-panel px-3 py-1.5 text-xs font-medium text-muted-foreground transition-[transform,background-color] duration-100 ease-out hover:bg-secondary hover:text-title active:scale-[0.97] sm:py-1"
                >
                  {item.label}
                </button>
              ))}
              {!live.cameraEnabled && (
                <button
                  type="button"
                  onClick={handleSnapEvidence}
                  className="rounded-full bg-panel px-3 py-1.5 text-xs font-medium text-muted-foreground transition-[transform,background-color] duration-100 ease-out hover:bg-secondary hover:text-title active:scale-[0.97] sm:py-1"
                >
                  Snap Evidence
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Bottom controls: Camera, Mute, Transfer to Human, End (always pinned visible) */}
        <div className="flex shrink-0 items-center justify-center gap-2.5 border-t border-border/70 bg-panel/50 px-4 pt-3.5 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6">
          <Button
            type="button"
            variant={live.cameraEnabled ? "secondary" : "tactile-soft"}
            size="icon-lg"
            aria-label={live.cameraEnabled ? "Turn camera off" : "Turn camera on"}
            onClick={live.toggleCamera}
            className="size-11 shrink-0 rounded-full transition-transform duration-100 ease-out active:scale-95"
          >
            <EyeIcon className="size-4 shrink-0" />
          </Button>

          <Button
            type="button"
            variant={live.micMuted ? "secondary" : "tactile-soft"}
            size="icon-lg"
            aria-label={live.micMuted ? "Unmute microphone" : "Mute microphone"}
            onClick={live.toggleMute}
            className="size-11 shrink-0 rounded-full transition-transform duration-100 ease-out active:scale-95"
          >
            {live.micMuted ? (
              <MicOffIcon className="size-4 shrink-0" />
            ) : (
              <MicIcon className="size-4 shrink-0" />
            )}
          </Button>

          <Button
            type="button"
            variant={live.callStatus === "active_human" ? "secondary" : "brand"}
            size="lg"
            disabled={
              live.callStatus === "handoff_ringing" || live.callStatus === "active_human"
            }
            onClick={() => void handleTransferToHuman()}
            className={cn(
              "h-11 gap-2 rounded-full px-4 text-xs font-medium transition-transform duration-100 ease-out active:scale-[0.97] sm:px-5"
            )}
          >
            <HeadsetIcon className="size-4 shrink-0" />
            {live.callStatus === "active_human"
              ? "Human connected"
              : live.callStatus === "handoff_ringing"
                ? "Ringing…"
                : "Transfer to Human"}
          </Button>

          <Button
            type="button"
            variant="destructive"
            size="icon-lg"
            aria-label="End voice session"
            onClick={() => handleOpenChange(false)}
            className="size-11 shrink-0 rounded-full bg-destructive text-white transition-transform duration-100 ease-out hover:bg-destructive/90 active:scale-95"
          >
            <PhoneIcon className="size-4 shrink-0 rotate-135" />
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
