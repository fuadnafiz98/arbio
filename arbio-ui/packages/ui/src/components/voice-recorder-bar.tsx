"use client"

import * as React from "react"
import { cn } from "cn"

import { ArrowUpIcon, PauseIcon, PlayIcon, XIcon } from "@workspace/ui/components/icons"
import { Spinner } from "@workspace/ui/components/spinner"

const BAR_WIDTH = 2.5
const BAR_GAP = 3
const BAR_STEP = BAR_WIDTH + BAR_GAP
const SAMPLE_INTERVAL_MS = 55

function formatTimer(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds))
  const mins = Math.floor(safe / 60)
  const secs = safe % 60
  return `${mins}:${String(secs).padStart(2, "0")}`
}

export interface VoiceRecorderBarProps {
  /** Active microphone MediaStream while recording; null when stopped for preview. */
  stream: MediaStream | null
  /** Whether recording is currently active. */
  recording: boolean
  /** Elapsed recording time in seconds. */
  elapsedSeconds: number
  /** Object URL of the recorded audio once stopped for preview. */
  previewUrl?: string | null
  /** Stop recording and stay in preview mode. */
  onStop: () => void
  /** Discard recording and return to text composer. */
  onCancel: () => void
  /** Send recording immediately (works while recording or from preview). */
  onSend: () => void
  /** True while the recorded audio is being uploaded/sent. */
  sending?: boolean
  className?: string
}

export function VoiceRecorderBar({
  stream,
  recording,
  elapsedSeconds,
  previewUrl,
  onStop,
  onCancel,
  onSend,
  sending = false,
  className,
}: VoiceRecorderBarProps) {
  const containerRef = React.useRef<HTMLDivElement | null>(null)
  const canvasRef = React.useRef<HTMLCanvasElement | null>(null)
  const previewAudioRef = React.useRef<HTMLAudioElement | null>(null)

  // Rolling amplitude history (0..1) shifted left-to-right so newest sits on the right
  const samplesRef = React.useRef<number[]>([])
  const lastSampleAtRef = React.useRef<number>(0)
  const smoothLevelRef = React.useRef<number>(0)

  const [previewPlaying, setPreviewPlaying] = React.useState(false)
  const [previewProgress, setPreviewProgress] = React.useState(0)
  const [previewTime, setPreviewTime] = React.useState(0)

  // Reset sample history when a fresh recording starts
  React.useEffect(() => {
    if (recording) {
      samplesRef.current = []
      smoothLevelRef.current = 0
      lastSampleAtRef.current = 0
    }
  }, [recording])

  const isPreviewPlaying = !recording && Boolean(previewUrl) && previewPlaying
  const activePreviewProgress = !recording && previewUrl ? previewProgress : 0

  // Keyboard shortcut: Escape cancels recording
  React.useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        onCancel()
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [onCancel])

  // Live microphone analyser + 60fps canvas waveform renderer
  React.useEffect(() => {
    const canvas = canvasRef.current
    const container = containerRef.current
    if (!canvas || !container) return

    let audioCtx: AudioContext | null = null
    let analyser: AnalyserNode | null = null
    let source: MediaStreamAudioSourceNode | null = null
    let timeData: Uint8Array<ArrayBuffer> | null = null

    if (recording && stream) {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      if (AudioCtx) {
        try {
          audioCtx = new AudioCtx()
          analyser = audioCtx.createAnalyser()
          analyser.fftSize = 256
          analyser.smoothingTimeConstant = 0.72
          source = audioCtx.createMediaStreamSource(stream)
          source.connect(analyser)
          timeData = new Uint8Array(new ArrayBuffer(analyser.fftSize))
        } catch {
          // Graceful fallback if AudioContext cannot attach
        }
      }
    }

    let rafId = 0

    const draw = (now: number) => {
      const rect = container.getBoundingClientRect()
      const cssW = Math.max(1, Math.floor(rect.width))
      const cssH = Math.max(1, Math.floor(rect.height))
      const dpr = Math.min(window.devicePixelRatio || 1, 2)

      if (canvas.width !== cssW * dpr || canvas.height !== cssH * dpr) {
        canvas.width = cssW * dpr
        canvas.height = cssH * dpr
      }

      const ctx = canvas.getContext("2d")
      if (!ctx) return

      const maxSlots = Math.max(8, Math.floor(cssW / BAR_STEP))

      // Push a new amplitude sample on interval while recording
      if (recording) {
        if (now - lastSampleAtRef.current >= SAMPLE_INTERVAL_MS) {
          lastSampleAtRef.current = now
          let level = 0
          if (analyser && timeData) {
            analyser.getByteTimeDomainData(timeData)
            let sumSq = 0
            for (let i = 0; i < timeData.length; i++) {
              const v = ((timeData[i] ?? 128) - 128) / 128
              sumSq += v * v
            }
            const rms = Math.sqrt(sumSq / timeData.length)
            // Boost speech range naturally while keeping room-noise floor at resting dots
            const gated = Math.max(0, rms - 0.012)
            level = Math.min(1, Math.pow(gated * 5.2, 0.8))
          }
          // Light attack/release smoothing
          smoothLevelRef.current =
            level > smoothLevelRef.current
              ? smoothLevelRef.current * 0.35 + level * 0.65
              : smoothLevelRef.current * 0.6 + level * 0.4

          samplesRef.current.push(smoothLevelRef.current)
          if (samplesRef.current.length > maxSlots) {
            samplesRef.current.splice(0, samplesRef.current.length - maxSlots)
          }
        }
      }

      ctx.save()
      ctx.scale(dpr, dpr)
      ctx.clearRect(0, 0, cssW, cssH)

      const computedColor = getComputedStyle(container).color || "rgb(161, 161, 170)"
      const centerY = cssH / 2
      const maxBarH = Math.max(12, cssH - 8)
      const samples = samplesRef.current
      const startSlot = maxSlots - samples.length

      for (let slot = 0; slot < maxSlots; slot++) {
        const x = slot * BAR_STEP + BAR_WIDTH / 2
        const sampleIdx = slot - startSlot
        const amp = sampleIdx >= 0 ? (samples[sampleIdx] ?? 0) : 0
        const hasAudio = amp > 0.04
        const barH = hasAudio ? Math.max(BAR_WIDTH + 1.5, amp * maxBarH) : BAR_WIDTH

        let alpha = hasAudio ? 0.45 + amp * 0.5 : 0.24
        if (!recording && previewUrl) {
          const frac = (slot + 0.5) / maxSlots
          if (activePreviewProgress > 0 && frac <= activePreviewProgress) {
            alpha = Math.min(1, alpha + 0.35)
          }
        }

        ctx.globalAlpha = alpha
        ctx.fillStyle = computedColor
        ctx.beginPath()
        const rx = x - BAR_WIDTH / 2
        const ry = centerY - barH / 2
        ctx.roundRect(rx, ry, BAR_WIDTH, barH, BAR_WIDTH / 2)
        ctx.fill()
      }

      ctx.restore()

      if (recording || isPreviewPlaying) {
        rafId = requestAnimationFrame(draw)
      }
    }

    rafId = requestAnimationFrame(draw)

    const resizeObserver = new ResizeObserver(() => {
      rafId = requestAnimationFrame(draw)
    })
    resizeObserver.observe(container)

    return () => {
      cancelAnimationFrame(rafId)
      resizeObserver.disconnect()
      if (source) {
        try {
          source.disconnect()
        } catch {
          // ignore
        }
      }
      if (audioCtx) {
        void audioCtx.close().catch(() => {})
      }
    }
  }, [recording, stream, previewUrl, isPreviewPlaying, activePreviewProgress])

  // Sync preview audio playback progress
  React.useEffect(() => {
    if (!isPreviewPlaying) return
    let raf = 0
    const tick = () => {
      const el = previewAudioRef.current
      if (el && Number.isFinite(el.duration) && el.duration > 0) {
        setPreviewTime(el.currentTime)
        setPreviewProgress(Math.max(0, Math.min(1, el.currentTime / el.duration)))
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [isPreviewPlaying])

  const handleTogglePreview = async () => {
    const el = previewAudioRef.current
    if (!el) return
    if (previewPlaying) {
      el.pause()
      return
    }
    try {
      await el.play()
    } catch {
      setPreviewPlaying(false)
    }
  }

  return (
    <div
      role="region"
      aria-label={recording ? "Recording voice message" : "Voice message preview"}
      className={cn(
        "arbio-typing-indicator flex min-h-13 w-full items-center gap-2.5 rounded-full border border-border bg-panel p-2 shadow-xs dark:border-white/12 dark:bg-panel",
        className
      )}
    >
      {previewUrl && (
        <audio
          ref={previewAudioRef}
          src={previewUrl}
          preload="metadata"
          onPlay={() => setPreviewPlaying(true)}
          onPause={() => setPreviewPlaying(false)}
          onEnded={() => {
            setPreviewPlaying(false)
            setPreviewProgress(0)
            setPreviewTime(0)
          }}
        />
      )}

      {/* Left: Discard / Cancel recording */}
      <button
        type="button"
        onClick={onCancel}
        disabled={sending}
        aria-label="Discard voice recording"
        className="relative flex size-9 shrink-0 items-center justify-center rounded-full border border-border/80 bg-background/70 text-muted-foreground outline-none transition-[transform,background-color,color] duration-100 ease-out hover:bg-secondary hover:text-title active:scale-95 disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-ring/30 dark:border-white/12 dark:bg-white/[0.05] dark:hover:bg-white/10"
      >
        <span
          className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
          aria-hidden="true"
        />
        <XIcon className="size-4 shrink-0" />
      </button>

      {/* Center: Live scrolling waveform with edge fade on both ends + compact timer */}
      <div className="flex min-w-0 flex-1 items-center gap-2.5 px-1">
        <div
          ref={containerRef}
          aria-hidden="true"
          className="relative h-8 min-w-0 flex-1 text-foreground [mask-image:linear-gradient(to_right,transparent,black_8%,black_92%,transparent)]"
        >
          <canvas ref={canvasRef} className="block size-full" />
        </div>
        <span className="shrink-0 font-mono text-xs font-medium text-muted-foreground tabular-nums">
          {formatTimer(previewPlaying ? previewTime : elapsedSeconds)}
        </span>
      </div>

      {/* Right: Stop / Preview toggle + Send button */}
      <div className="flex shrink-0 items-center gap-1.5">
        {recording ? (
          <button
            type="button"
            onClick={onStop}
            disabled={sending}
            aria-label="Stop recording"
            className="relative flex size-9 shrink-0 items-center justify-center rounded-full border border-border/80 bg-secondary text-foreground outline-none transition-[transform,background-color] duration-100 ease-out hover:bg-secondary/80 active:scale-95 disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-ring/30 dark:border-white/12 dark:bg-white/12 dark:hover:bg-white/18"
          >
            <span
              className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
              aria-hidden="true"
            />
            <span className="size-3 rounded-[2.5px] bg-current" aria-hidden="true" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => void handleTogglePreview()}
            disabled={!previewUrl || sending}
            aria-label={previewPlaying ? "Pause recording preview" : "Play recording preview"}
            className="relative flex size-9 shrink-0 items-center justify-center rounded-full border border-border/80 bg-secondary text-foreground outline-none transition-[transform,background-color] duration-100 ease-out hover:bg-secondary/80 active:scale-95 disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-ring/30 dark:border-white/12 dark:bg-white/12 dark:hover:bg-white/18"
          >
            <span
              className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
              aria-hidden="true"
            />
            {previewPlaying ? (
              <PauseIcon className="size-4 shrink-0" />
            ) : (
              <PlayIcon className="size-4 shrink-0 translate-x-[0.5px]" />
            )}
          </button>
        )}

        <button
          type="button"
          onClick={onSend}
          disabled={sending || (!recording && !previewUrl)}
          aria-label="Send voice message"
          className="relative flex size-9 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground outline-none transition-[transform,opacity] duration-100 ease-out hover:opacity-90 active:scale-95 disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-ring/30"
        >
          <span
            className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
            aria-hidden="true"
          />
          {sending ? <Spinner className="size-4" /> : <ArrowUpIcon className="size-4 shrink-0" />}
        </button>
      </div>
    </div>
  )
}
