import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { useAudioVolume } from "@workspace/ui/components/bar-visualizer"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import {
  MicIcon,
  MicOffIcon,
  NumpadIcon,
  PhoneIcon,
  VolumeIcon,
  VolumeUpIcon,
  XIcon,
} from "@workspace/ui/components/icons"
import { LiveWaveform } from "@workspace/ui/components/live-waveform"
import { Logo } from "@workspace/ui/components/logo"
import { Shdr21 } from "@workspace/ui/components/shdr-21"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import type { ArbioUnit, CallKind, Reservation } from "@/data/types"
import { useLiveCall } from "@/hooks/use-live-call"
import type { CreateCallSessionResponse } from "@/lib/api-client"
import {
  ARBIO_ORB_COLORS,
  ARBIO_ORB_PARAMS,
  formatConfirmationCode,
  getHostInfo,
} from "./guest-helpers"

interface GuestCallModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  reservation: Reservation
  unit: ArbioUnit
  backendConnected?: boolean
  onStartSession?: (payload: {
    reservationId: string
    callKind: CallKind
    initiatedBy: "guest" | "operator"
    cameraEnabled?: boolean
    language?: string
  }) => Promise<CreateCallSessionResponse | null>
}

const KEYPAD_KEYS = [
  { digit: "1", hint: "Urgent" },
  { digit: "2", hint: "Access" },
  { digit: "3", hint: "Host" },
  { digit: "4", hint: "" },
  { digit: "5", hint: "" },
  { digit: "6", hint: "" },
  { digit: "7", hint: "" },
  { digit: "8", hint: "" },
  { digit: "9", hint: "" },
  { digit: "*", hint: "" },
  { digit: "0", hint: "+" },
  { digit: "#", hint: "" },
]

function formatDuration(seconds: number) {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
}

export function GuestCallModal({
  open,
  onOpenChange,
  reservation,
  unit,
  backendConnected = false,
  onStartSession,
}: GuestCallModalProps) {
  const [sessionInfo, setSessionInfo] = React.useState<{
    sessionId: string
    wsUrl: string
  } | null>(null)
  const [offlinePhase, setOfflinePhase] = React.useState<"ringing" | "connected">("ringing")
  const [elapsedSeconds, setElapsedSeconds] = React.useState(0)
  const [speaker, setSpeaker] = React.useState(true)
  const [showKeypad, setShowKeypad] = React.useState(false)
  const [dialedDigits, setDialedDigits] = React.useState("")

  const handleCallEnded = React.useCallback(() => {
    setSessionInfo(null)
  }, [])

  const live = useLiveCall({
    sessionId: open ? (sessionInfo?.sessionId ?? null) : null,
    wsUrl: sessionInfo?.wsUrl ?? null,
    role: "guest",
    onCallEnded: handleCallEnded,
  })

  const liveMicVolume = useAudioVolume(live.mediaStream)
  const host = getHostInfo(unit.city)

  // Start real backend human_audio session (rings /inbox via SSE call.incoming)
  React.useEffect(() => {
    if (!open) return
    if (backendConnected && onStartSession && !sessionInfo) {
      let cancelled = false
      onStartSession({
        reservationId: reservation.resourceId,
        callKind: "human_audio",
        initiatedBy: "guest",
        language: reservation.guest.preferredLanguage,
      }).then((res) => {
        if (!cancelled && res?.sessionId) {
          setSessionInfo({ sessionId: res.sessionId, wsUrl: res.wsUrl })
        }
      })
      return () => {
        cancelled = true
      }
    }

    if (!backendConnected) {
      const connectTimer = window.setTimeout(() => {
        setOfflinePhase("connected")
      }, 800)
      return () => window.clearTimeout(connectTimer)
    }
  }, [
    open,
    backendConnected,
    onStartSession,
    sessionInfo,
    reservation.resourceId,
    reservation.guest.preferredLanguage,
  ])

  const isConnected = backendConnected
    ? live.callStatus === "active_human" || live.callStatus === "active_ai"
    : offlinePhase === "connected"

  React.useEffect(() => {
    if (!open || !isConnected) return
    const interval = window.setInterval(() => {
      setElapsedSeconds((s) => s + 1)
    }, 1000)
    return () => window.clearInterval(interval)
  }, [open, isConnected])

  const resetCallState = () => {
    if (sessionInfo) {
      live.endCall()
    }
    live.resetTranscripts()
    setSessionInfo(null)
    setOfflinePhase("ringing")
    setElapsedSeconds(0)
    setSpeaker(true)
    setShowKeypad(false)
    setDialedDigits("")
  }

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen) resetCallState()
    onOpenChange(nextOpen)
  }

  const handleHangUp = () => {
    const duration = elapsedSeconds
    handleOpenChange(false)
    if (duration > 0) {
      toast.add({
        title: `Call ended (${formatDuration(duration)})`,
        description: `Connected with ${live.operatorName ?? host.shortHost} for ${unit.name}.`,
      })
    }
  }

  const micActive = open && !live.micMuted && !live.micDenied
  const latestCaption = live.transcripts[live.transcripts.length - 1]

  const statusLine = !isConnected
    ? backendConnected
      ? `Ringing ${host.shortHost} Support Inbox…`
      : `Connecting to ${host.shortHost}…`
    : live.micMuted
      ? "Microphone muted · Tap mic to unmute."
      : live.callStatus === "active_ai"
        ? "Connected to Arbio AI fallback concierge."
        : live.operatorName
          ? `Connected with ${live.operatorName} · Live audio`
          : live.micDenied
            ? "Connected · Allow mic access to speak."
            : "Connected · Stay details shared automatically."

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        showCloseButton={false}
        className="flex max-h-[calc(100dvh-1.5rem)] flex-col gap-0 overflow-y-auto overscroll-contain rounded-2xl p-0 sm:max-w-sm dark:ring-white/10"
      >
        {/* Top bar */}
        <div className="flex items-center justify-between gap-2 border-b border-border/70 px-4 py-3.5 sm:px-5">
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex size-6 shrink-0 items-center justify-center rounded-full bg-brand text-brand-foreground">
              <Logo className="size-3" />
            </div>
            <p className="truncate font-mono text-xs text-muted-foreground tabular-nums">
              {host.phoneNumber}
            </p>
          </div>
          <Badge
            variant={isConnected ? "success" : "secondary"}
            className="shrink-0 rounded-full font-mono text-[0.6875rem] tabular-nums"
          >
            {isConnected ? formatDuration(elapsedSeconds) : "Ringing…"}
          </Badge>
        </div>

        {/* Fixed-height body so ringing -> connected -> keypad never shifts layout */}
        <div className="flex flex-col items-center gap-4 px-4 pt-5 pb-4 text-center sm:px-6 sm:pt-6 sm:pb-5">
          <div className="w-full min-w-0 space-y-1">
            <DialogTitle className="truncate text-xl font-semibold tracking-tight text-title">
              {live.operatorName ?? host.shortHost}
            </DialogTitle>
            <DialogDescription
              title={`${unit.name} · Ref ${formatConfirmationCode(reservation.resourceId)}`}
              className="truncate text-xs text-muted-foreground"
            >
              {unit.name} · Ref {formatConfirmationCode(reservation.resourceId)}
            </DialogDescription>
          </div>

          <div className="flex h-[256px] w-full min-w-0 flex-col items-center justify-between">
            {showKeypad ? (
              <div className="flex w-full flex-1 flex-col justify-center gap-3">
                <div className="flex h-8 items-center justify-center rounded-xl bg-panel px-3 font-mono text-sm tracking-widest text-title tabular-nums">
                  {dialedDigits || "1 Urgent · 2 Access · 3 Host"}
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {KEYPAD_KEYS.map((k) => (
                    <button
                      key={k.digit}
                      type="button"
                      onClick={() => setDialedDigits((prev) => `${prev}${k.digit}`.slice(-10))}
                      className="flex h-12 flex-col items-center justify-center rounded-xl bg-panel transition-transform duration-100 ease-out hover:bg-secondary active:scale-95"
                    >
                      <p className="text-base font-semibold text-title tabular-nums">{k.digit}</p>
                      {k.hint && (
                        <p className="text-[0.625rem] text-muted-foreground">{k.hint}</p>
                      )}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <>
                {/* Borderless Shdr-21 volumetric cloud orb */}
                <div className="flex flex-1 items-center justify-center">
                  <Shdr21
                    size={164}
                    state={isConnected ? (live.micMuted ? "idle" : "speaking") : "thinking"}
                    wrapper="none"
                    params={ARBIO_ORB_PARAMS}
                    stateColors={ARBIO_ORB_COLORS}
                    volumes={
                      live.aiSpeaking
                        ? { output: Math.max(0.35, live.outputVolume) }
                        : micActive && live.mediaStream
                          ? { input: Math.min(1, liveMicVolume * 2.4) }
                          : undefined
                    }
                    ariaLabel={`Phone call with ${host.shortHost}`}
                  />
                </div>

                {/* Live mic waveform */}
                <div className="w-full rounded-xl bg-panel px-4 py-2 dark:inset-ring dark:inset-ring-white/5">
                  <LiveWaveform
                    active={micActive}
                    processing={!live.micMuted && !live.mediaStream}
                    height={30}
                    barWidth={3}
                    barGap={2}
                    barRadius={2}
                    sensitivity={1.6}
                    mode="static"
                  />
                </div>
              </>
            )}

            {/* Fixed-height single status / live caption line — zero layout shift */}
            <div className="flex h-8 w-full min-w-0 items-center justify-center">
              <p className="min-w-0 truncate text-xs text-muted-foreground">
                {latestCaption ? `${latestCaption.speaker}: ${latestCaption.text}` : statusLine}
              </p>
            </div>
          </div>
        </div>

        {/* Call controls */}
        <div className="flex items-center justify-center gap-3 border-t border-border/70 bg-panel/50 px-4 pt-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6">
          <Button
            type="button"
            variant={live.micMuted ? "secondary" : "tactile-soft"}
            size="icon-lg"
            aria-label={live.micMuted ? "Unmute microphone" : "Mute microphone"}
            onClick={live.toggleMute}
            className="size-11 rounded-full transition-transform duration-100 ease-out active:scale-95"
          >
            {live.micMuted ? (
              <MicOffIcon className="size-4 shrink-0" />
            ) : (
              <MicIcon className="size-4 shrink-0" />
            )}
          </Button>

          <Button
            type="button"
            variant={showKeypad ? "secondary" : "tactile-soft"}
            size="icon-lg"
            aria-label={showKeypad ? "Hide keypad" : "Show keypad"}
            onClick={() => setShowKeypad((k) => !k)}
            className="size-11 rounded-full transition-transform duration-100 ease-out active:scale-95"
          >
            <NumpadIcon className="size-4 shrink-0" />
          </Button>

          <Button
            type="button"
            variant={speaker ? "secondary" : "tactile-soft"}
            size="icon-lg"
            aria-label={speaker ? "Turn speaker off" : "Turn speaker on"}
            onClick={() => setSpeaker((s) => !s)}
            className="size-11 rounded-full transition-transform duration-100 ease-out active:scale-95"
          >
            {speaker ? (
              <VolumeUpIcon className="size-4 shrink-0" />
            ) : (
              <VolumeIcon className="size-4 shrink-0" />
            )}
          </Button>

          <Button
            type="button"
            variant="destructive"
            size="icon-lg"
            aria-label="End call"
            onClick={handleHangUp}
            className={cn(
              "size-11 rounded-full bg-destructive text-white transition-transform duration-100 ease-out hover:bg-destructive/90 active:scale-95"
            )}
          >
            <PhoneIcon className="size-4 shrink-0 rotate-135" />
          </Button>
        </div>

        <button
          type="button"
          onClick={handleHangUp}
          aria-label="Close call window"
          className="sr-only"
        >
          <XIcon className="size-4" />
        </button>
      </DialogContent>
    </Dialog>
  )
}
