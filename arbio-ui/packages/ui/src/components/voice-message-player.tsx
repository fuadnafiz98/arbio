"use client"

import * as React from "react"
import { cn } from "cn"

import { PauseIcon, PlayIcon } from "@workspace/ui/components/icons"
import { Spinner } from "@workspace/ui/components/spinner"

const BAR_COUNT = 32
const PLAYBACK_RATES = [1, 1.5, 2] as const
const VOICE_PLAY_EVENT = "arbio:voice-message-play"

// Module-level peak cache so re-mounts don't re-fetch or re-decode the same WAV
const waveformCache = new Map<string, number[]>()

function generateFallbackBars(seedStr: string, count = BAR_COUNT): number[] {
  let hash = 2166136261
  for (let i = 0; i < seedStr.length; i++) {
    hash ^= seedStr.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }
  const bars: number[] = []
  for (let i = 0; i < count; i++) {
    hash ^= hash << 13
    hash ^= hash >>> 17
    hash ^= hash << 5
    const r = (Math.abs(hash) % 1000) / 1000
    // Natural speech-cadence envelope (tapered ends, organic syllabic peaks)
    const pos = i / (count - 1)
    const env = Math.sin(pos * Math.PI) * 0.65 + 0.35
    const cadence = 0.55 + 0.45 * Math.abs(Math.sin(i * 0.72 + (hash % 7)))
    const h = Math.max(0.16, Math.min(1, (0.22 + r * 0.78) * env * cadence))
    bars.push(Number(h.toFixed(3)))
  }
  return bars
}

async function decodeWaveformPeaks(src: string, count = BAR_COUNT): Promise<number[] | null> {
  if (waveformCache.has(src)) return waveformCache.get(src)!
  if (typeof window === "undefined") return null
  const AudioCtx =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!AudioCtx) return null

  let ctx: AudioContext | null = null
  try {
    const res = await fetch(src)
    if (!res.ok) return null
    const arrayBuf = await res.arrayBuffer()
    ctx = new AudioCtx()
    const audioBuf = await ctx.decodeAudioData(arrayBuf.slice(0))
    const channel = audioBuf.getChannelData(0)
    const blockSize = Math.max(1, Math.floor(channel.length / count))
    const rawPeaks: number[] = []
    let maxPeak = 0.001

    for (let i = 0; i < count; i++) {
      const start = i * blockSize
      const end = Math.min(channel.length, start + blockSize)
      let sumSq = 0
      for (let j = start; j < end; j++) {
        const s = channel[j] ?? 0
        sumSq += s * s
      }
      const rms = Math.sqrt(sumSq / Math.max(1, end - start))
      rawPeaks.push(rms)
      if (rms > maxPeak) maxPeak = rms
    }

    const normalized = rawPeaks.map((v) => {
      const n = Math.pow(v / maxPeak, 0.75)
      return Number(Math.max(0.14, Math.min(1, n)).toFixed(3))
    })
    waveformCache.set(src, normalized)
    return normalized
  } catch {
    return null
  } finally {
    if (ctx) {
      void ctx.close().catch(() => {})
    }
  }
}

function formatAudioTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00"
  const total = Math.floor(seconds)
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${String(secs).padStart(2, "0")}`
}

export interface VoiceMessagePlayerProps {
  src: string
  variant?: "muted" | "primary"
  durationHintSec?: number
  className?: string
}

export function VoiceMessagePlayer({
  src,
  variant = "muted",
  durationHintSec,
  className,
}: VoiceMessagePlayerProps) {
  const instanceId = React.useId()
  const audioRef = React.useRef<HTMLAudioElement | null>(null)
  const trackRef = React.useRef<HTMLDivElement | null>(null)
  const rafRef = React.useRef<number | null>(null)
  const draggingRef = React.useRef(false)

  const [decodedPeaks, setDecodedPeaks] = React.useState<{
    src: string
    bars: number[]
  } | null>(null)
  const [playing, setPlaying] = React.useState(false)
  const [loading, setLoading] = React.useState(false)
  const [duration, setDuration] = React.useState<number>(durationHintSec ?? 0)
  const [currentTime, setCurrentTime] = React.useState(0)
  const [rateIndex, setRateIndex] = React.useState(0)

  const bars = React.useMemo(() => {
    if (decodedPeaks && decodedPeaks.src === src) return decodedPeaks.bars
    return waveformCache.get(src) ?? generateFallbackBars(src)
  }, [decodedPeaks, src])

  const playbackRate = PLAYBACK_RATES[rateIndex] ?? 1
  const progress = duration > 0 ? Math.max(0, Math.min(1, currentTime / duration)) : 0
  const isPrimary = variant === "primary"

  // Decode real waveform peaks in the background
  React.useEffect(() => {
    if (waveformCache.has(src)) return
    let cancelled = false
    void decodeWaveformPeaks(src).then((decoded) => {
      if (!cancelled && decoded) {
        setDecodedPeaks({ src, bars: decoded })
      }
    })
    return () => {
      cancelled = true
    }
  }, [src])

  // Pause this player if another voice message starts playing
  React.useEffect(() => {
    const onOtherPlay = (ev: Event) => {
      const detail = (ev as CustomEvent<string>).detail
      if (detail !== instanceId && audioRef.current && !audioRef.current.paused) {
        audioRef.current.pause()
      }
    }
    window.addEventListener(VOICE_PLAY_EVENT, onOtherPlay)
    return () => window.removeEventListener(VOICE_PLAY_EVENT, onOtherPlay)
  }, [instanceId])

  // Smooth 60fps progress loop while playing
  React.useEffect(() => {
    if (!playing) {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
      return
    }
    const tick = () => {
      const el = audioRef.current
      if (el && !draggingRef.current) {
        setCurrentTime(el.currentTime)
        if (Number.isFinite(el.duration) && el.duration > 0) {
          setDuration(el.duration)
        }
      }
      rafRef.current = requestAnimationFrame(tick)
    }
    rafRef.current = requestAnimationFrame(tick)
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
    }
  }, [playing])

  const handleTogglePlay = async () => {
    const el = audioRef.current
    if (!el) return
    if (playing) {
      el.pause()
      return
    }
    window.dispatchEvent(new CustomEvent(VOICE_PLAY_EVENT, { detail: instanceId }))
    el.playbackRate = playbackRate
    setLoading(true)
    try {
      await el.play()
    } catch {
      setPlaying(false)
    } finally {
      setLoading(false)
    }
  }

  const seekToClientX = (clientX: number) => {
    const track = trackRef.current
    const el = audioRef.current
    if (!track || !el) return
    const rect = track.getBoundingClientRect()
    if (rect.width <= 0) return
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
    const total = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : duration
    if (total > 0) {
      const nextTime = ratio * total
      el.currentTime = nextTime
      setCurrentTime(nextTime)
    }
  }

  const handleCycleRate = () => {
    const nextIdx = (rateIndex + 1) % PLAYBACK_RATES.length
    setRateIndex(nextIdx)
    const nextRate = PLAYBACK_RATES[nextIdx] ?? 1
    if (audioRef.current) {
      audioRef.current.playbackRate = nextRate
    }
  }

  const handleSliderKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const el = audioRef.current
    if (!el || duration <= 0) return
    if (e.key === "ArrowRight" || e.key === "ArrowUp") {
      e.preventDefault()
      const next = Math.min(duration, el.currentTime + 2)
      el.currentTime = next
      setCurrentTime(next)
    } else if (e.key === "ArrowLeft" || e.key === "ArrowDown") {
      e.preventDefault()
      const next = Math.max(0, el.currentTime - 2)
      el.currentTime = next
      setCurrentTime(next)
    } else if (e.key === " ") {
      e.preventDefault()
      void handleTogglePlay()
    }
  }

  const displaySeconds = playing || currentTime > 0 ? currentTime : duration

  return (
    <div
      data-slot="voice-message-player"
      className={cn(
        "flex w-full max-w-[310px] min-w-[240px] items-center gap-2.5 rounded-2xl p-2 pr-3 select-none sm:w-[300px]",
        isPrimary
          ? "bg-primary text-primary-foreground"
          : "bg-muted text-foreground ring-1 ring-border/70 dark:bg-panel dark:ring-white/10",
        className
      )}
    >
      {/* Headless native audio element */}
      <audio
        ref={audioRef}
        src={src}
        preload="metadata"
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration
          if (Number.isFinite(d) && d > 0) setDuration(d)
        }}
        onDurationChange={(e) => {
          const d = e.currentTarget.duration
          if (Number.isFinite(d) && d > 0) setDuration(d)
        }}
        onPlay={() => {
          setLoading(false)
          setPlaying(true)
        }}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false)
          setCurrentTime(0)
        }}
        onWaiting={() => setLoading(true)}
        onCanPlay={() => setLoading(false)}
      />

      {/* Play / Pause circular tactile control */}
      <button
        type="button"
        onClick={() => void handleTogglePlay()}
        aria-label={playing ? "Pause voice message" : "Play voice message"}
        className={cn(
          "relative flex size-9 shrink-0 items-center justify-center rounded-full outline-none transition-transform duration-100 ease-out active:scale-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
          isPrimary
            ? "bg-primary-foreground text-primary hover:bg-primary-foreground/90"
            : "bg-foreground text-background hover:bg-foreground/90"
        )}
      >
        <span
          className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
          aria-hidden="true"
        />
        {loading ? (
          <Spinner className="size-4" />
        ) : playing ? (
          <PauseIcon className="size-4 shrink-0" />
        ) : (
          <PlayIcon className="size-4 shrink-0 translate-x-[0.5px]" />
        )}
      </button>

      {/* Interactive ElevenLabs-style waveform scrubber */}
      <div
        ref={trackRef}
        role="slider"
        tabIndex={0}
        aria-label="Seek voice message"
        aria-valuemin={0}
        aria-valuemax={Math.round(duration)}
        aria-valuenow={Math.round(currentTime)}
        aria-valuetext={`${formatAudioTime(currentTime)} of ${formatAudioTime(duration)}`}
        onKeyDown={handleSliderKeyDown}
        onPointerDown={(e) => {
          draggingRef.current = true
          e.currentTarget.setPointerCapture(e.pointerId)
          seekToClientX(e.clientX)
        }}
        onPointerMove={(e) => {
          if (!draggingRef.current) return
          seekToClientX(e.clientX)
        }}
        onPointerUp={(e) => {
          if (!draggingRef.current) return
          draggingRef.current = false
          if (e.currentTarget.hasPointerCapture(e.pointerId)) {
            e.currentTarget.releasePointerCapture(e.pointerId)
          }
        }}
        onPointerCancel={() => {
          draggingRef.current = false
        }}
        className="flex h-8 min-w-0 flex-1 cursor-pointer touch-none items-center gap-[2.5px] rounded-md px-0.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
      >
        {bars.map((amp, idx) => {
          const barFraction = (idx + 0.5) / bars.length
          const isPlayed = progress > 0 && barFraction <= progress
          const heightPct = Math.round(amp * 100)
          return (
            <span
              key={idx}
              aria-hidden="true"
              style={{ height: `${Math.max(18, heightPct)}%` }}
              className={cn(
                "min-w-[2px] flex-1 rounded-full",
                isPrimary
                  ? isPlayed
                    ? "bg-primary-foreground"
                    : "bg-primary-foreground/30"
                  : isPlayed
                    ? "bg-foreground"
                    : "bg-foreground/22"
              )}
            />
          )
        })}
      </div>

      {/* Elapsed / total duration + speed pill */}
      <div className="flex shrink-0 flex-col items-end gap-0.5">
        <span
          className={cn(
            "font-mono text-[0.6875rem] leading-none font-medium tabular-nums",
            isPrimary ? "text-primary-foreground/90" : "text-muted-foreground"
          )}
        >
          {formatAudioTime(displaySeconds)}
        </span>
        <button
          type="button"
          onClick={handleCycleRate}
          aria-label={`Playback speed ${playbackRate}x`}
          className={cn(
            "relative rounded px-1 py-0.5 font-mono text-[0.625rem] leading-none font-medium tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring/40",
            isPrimary
              ? "bg-primary-foreground/15 text-primary-foreground hover:bg-primary-foreground/25"
              : "bg-foreground/8 text-muted-foreground hover:bg-foreground/14 hover:text-foreground"
          )}
        >
          <span
            className="pointer-fine:hidden absolute top-1/2 left-1/2 size-[max(100%,3rem)] -translate-1/2"
            aria-hidden="true"
          />
          {playbackRate}×
        </button>
      </div>
    </div>
  )
}
