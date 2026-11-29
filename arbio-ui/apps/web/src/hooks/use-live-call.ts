import * as React from "react"

import type { CallKind, CallSession, CallStatus } from "@/data/types"
import { buildWsUrl } from "@/lib/api-client"

export interface LiveTranscriptItem {
  id: string
  speaker: "guest" | "ai" | "human_staff" | string
  text: string
  translatedText?: string | null
  isFinal: boolean
  updatedAtMs?: number
}

export interface LiveToolActivity {
  tool: string
  status: "running" | "done" | "refused" | string
  summary: string
}

export interface ChatDispatchedNotice {
  messageId: string
  note: string
}

interface UseLiveCallOptions {
  sessionId: string | null
  wsUrl?: string | null
  role: "guest" | "operator"
  initialCameraEnabled?: boolean
  onCallEnded?: (info: { summaryMessageId?: string; durationSec?: number }) => void
}

function downsampleTo16kPcm(input: Float32Array, inputSampleRate: number): Int16Array {
  if (inputSampleRate === 16000) {
    const out = new Int16Array(input.length)
    for (let i = 0; i < input.length; i++) {
      const s = Math.max(-1, Math.min(1, input[i] ?? 0))
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff
    }
    return out
  }
  const ratio = inputSampleRate / 16000
  const newLength = Math.max(1, Math.round(input.length / ratio))
  const out = new Int16Array(newLength)
  let offsetResult = 0
  let offsetBuffer = 0
  while (offsetResult < newLength) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio)
    let accum = 0
    let count = 0
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < input.length; i++) {
      accum += input[i] ?? 0
      count++
    }
    const sample = count > 0 ? Math.max(-1, Math.min(1, accum / count)) : 0
    out[offsetResult] = sample < 0 ? sample * 0x8000 : sample * 0x7fff
    offsetResult++
    offsetBuffer = nextOffsetBuffer
  }
  return out
}

/**
 * Design note: audio is sent as raw PCM behind a one-byte tag, which avoids base64
 * inside JSON and keeps frames small. Control messages stay JSON on the same socket.
 * The audio is uncompressed, so it uses more bandwidth than a codec such as Opus would.
 */
function buildTaggedFrame(tag: number, pcm16: Int16Array): ArrayBuffer {
  const buf = new ArrayBuffer(1 + pcm16.byteLength)
  const view = new Uint8Array(buf)
  view[0] = tag
  view.set(new Uint8Array(pcm16.buffer, pcm16.byteOffset, pcm16.byteLength), 1)
  return buf
}

export function useLiveCall({
  sessionId,
  wsUrl,
  role,
  initialCameraEnabled = false,
  onCallEnded,
}: UseLiveCallOptions) {
  const [connected, setConnected] = React.useState(false)
  const [callStatus, setCallStatus] = React.useState<CallStatus>("connecting")
  const [callKind, setCallKind] = React.useState<CallKind>("ai_voice")
  const [interactionStatus, setInteractionStatus] = React.useState<"IDLE" | "IN_PROGRESS">("IDLE")
  const [operatorName, setOperatorName] = React.useState<string | null>(null)
  const [handoffStatus, setHandoffStatus] = React.useState<CallSession["handoffStatus"]>(null)
  const [handoffNotice, setHandoffNotice] = React.useState<string | null>(null)
  const [transcripts, setTranscripts] = React.useState<LiveTranscriptItem[]>([])
  const [toolActivity, setToolActivity] = React.useState<LiveToolActivity | null>(null)
  const [chatDispatched, setChatDispatched] = React.useState<ChatDispatchedNotice | null>(null)
  const [peerVideoFrame, setPeerVideoFrame] = React.useState<string | null>(null)
  const [micMuted, setMicMuted] = React.useState(false)
  const [micDenied, setMicDenied] = React.useState(false)
  const [cameraOverride, setCameraOverride] = React.useState<{
    sid: string | null
    enabled: boolean
  } | null>(null)
  const cameraEnabled =
    cameraOverride && cameraOverride.sid === sessionId
      ? cameraOverride.enabled
      : initialCameraEnabled
  const [mediaStream, setMediaStream] = React.useState<MediaStream | null>(null)
  const [videoStream, setVideoStream] = React.useState<MediaStream | null>(null)
  const [aiSpeaking, setAiSpeaking] = React.useState(false)
  const [guestSpeaking, setGuestSpeaking] = React.useState(false)
  const [inputVolume, setInputVolume] = React.useState(0)
  const [outputVolume, setOutputVolume] = React.useState(0)
  const [error, setError] = React.useState<string | null>(null)

  const wsRef = React.useRef<WebSocket | null>(null)
  const mutedRef = React.useRef(false)
  const playbackCtxRef = React.useRef<AudioContext | null>(null)
  const nextPlayTimeRef = React.useRef(0)
  const activeSourcesRef = React.useRef<Set<AudioBufferSourceNode>>(new Set())
  const speakingTimerRef = React.useRef<number | null>(null)
  const fallbackSpeechRef = React.useRef<SpeechSynthesisUtterance | null>(null)
  const videoElRef = React.useRef<HTMLVideoElement | null>(null)
  const onCallEndedRef = React.useRef(onCallEnded)

  React.useEffect(() => {
    onCallEndedRef.current = onCallEnded
  }, [onCallEnded])

  const recordAudioTrackChunk = React.useCallback(
    (tag: number, sampleRate: number, bytes: Uint8Array) => {
      if (!import.meta.env.DEV) return
      const w = window as unknown as {
        __arbioCaptureLiveAudio?: boolean
        __arbioLiveAudioTrack?: {
          tMs: number
          tag: number
          sampleRate: number
          bytes: number[]
        }[]
      }
      if (!w.__arbioCaptureLiveAudio) return
      if (!w.__arbioLiveAudioTrack) w.__arbioLiveAudioTrack = []
      if (w.__arbioLiveAudioTrack.length < 3000) {
        w.__arbioLiveAudioTrack.push({
          tMs: Math.round(performance.now()),
          tag,
          sampleRate,
          bytes: Array.from(bytes),
        })
      }
    },
    []
  )

  const flushPlaybackQueue = React.useCallback(() => {
    if (fallbackSpeechRef.current) {
      fallbackSpeechRef.current = null
      window.speechSynthesis.cancel()
    }
    if (speakingTimerRef.current) window.clearTimeout(speakingTimerRef.current)
    for (const src of activeSourcesRef.current) {
      try {
        src.stop()
      } catch {
        // Ignore already-stopped nodes
      }
    }
    activeSourcesRef.current.clear()
    nextPlayTimeRef.current = 0
    setAiSpeaking(false)
    setOutputVolume(0)
  }, [])

  const playPcmChunk = React.useCallback((buf: ArrayBuffer) => {
    if (buf.byteLength < 3) return
    const bytes = new Uint8Array(buf)
    const tag = bytes[0]
    if (tag !== 0x02 && tag !== 0x03) return
    const sampleRate = tag === 0x02 ? 24000 : 16000
    const alignedByteLen = Math.floor((buf.byteLength - 1) / 2) * 2
    if (alignedByteLen <= 0) return

    // Copy to aligned buffer before Int16Array view (offset 1 is odd!)
    const copy = new Uint8Array(alignedByteLen)
    copy.set(bytes.subarray(1, 1 + alignedByteLen))
    const pcm16 = new Int16Array(copy.buffer)

    // Compute RMS for reactive UI orb
    let sumSq = 0
    const float32 = new Float32Array(pcm16.length)
    for (let i = 0; i < pcm16.length; i++) {
      const f = (pcm16[i] ?? 0) / 32768
      float32[i] = f
      sumSq += f * f
    }
    const rms = Math.sqrt(sumSq / Math.max(1, pcm16.length))

    // Store time-stamped captured audio chunks on window for E2E video+audio muxing
    recordAudioTrackChunk(tag, sampleRate, copy)

    try {
      if (fallbackSpeechRef.current) flushPlaybackQueue()
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      if (!playbackCtxRef.current || playbackCtxRef.current.state === "closed") {
        playbackCtxRef.current = new AudioCtx()
      }
      const ctx = playbackCtxRef.current
      if (ctx.state === "suspended") {
        void ctx.resume()
      }
      const audioBuffer = ctx.createBuffer(1, float32.length, sampleRate)
      audioBuffer.copyToChannel(float32, 0)
      const source = ctx.createBufferSource()
      source.buffer = audioBuffer
      source.connect(ctx.destination)

      const startAt = Math.max(ctx.currentTime + 0.02, nextPlayTimeRef.current)
      source.start(startAt)
      nextPlayTimeRef.current = startAt + audioBuffer.duration
      activeSourcesRef.current.add(source)
      source.onended = () => {
        activeSourcesRef.current.delete(source)
      }

      setOutputVolume(Math.min(1, rms * 3.5))
      setAiSpeaking(true)
      if (speakingTimerRef.current) window.clearTimeout(speakingTimerRef.current)
      const playbackMs = Math.ceil((nextPlayTimeRef.current - ctx.currentTime) * 1000)
      speakingTimerRef.current = window.setTimeout(() => {
        setAiSpeaking(false)
        setOutputVolume(0)
      }, playbackMs)
    } catch {
      // Ignore browser autoplay restrictions in headless mode
    }
  }, [flushPlaybackQueue, recordAudioTrackChunk])

  const speakFallback = React.useCallback((text: string, language: string) => {
    if (!window.speechSynthesis || !text.trim()) return
    flushPlaybackQueue()
    const utterance = new SpeechSynthesisUtterance(text)
    utterance.lang = language
    fallbackSpeechRef.current = utterance
    setAiSpeaking(true)
    const stop = () => {
      if (fallbackSpeechRef.current !== utterance) return
      fallbackSpeechRef.current = null
      if (speakingTimerRef.current) window.clearTimeout(speakingTimerRef.current)
      setAiSpeaking(false)
    }
    utterance.onend = stop
    utterance.onerror = stop
    speakingTimerRef.current = window.setTimeout(() => {
      window.speechSynthesis.cancel()
      stop()
    }, 15000)
    window.speechSynthesis.speak(utterance)
  }, [flushPlaybackQueue])

  const sendJson = React.useCallback((payload: Record<string, unknown>) => {
    const ws = wsRef.current
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload))
    }
  }, [])

  // WebSocket lifecycle
  React.useEffect(() => {
    if (!sessionId) return
    let closed = false

    const targetPath = wsUrl
      ? wsUrl.includes("role=")
        ? wsUrl
        : `${wsUrl}${wsUrl.includes("?") ? "&" : "?"}role=${role}`
      : `/api/v1/voice/live/${encodeURIComponent(sessionId)}?role=${role}`

    const fullWsUrl = buildWsUrl(targetPath)
    const ws = new WebSocket(fullWsUrl)
    ws.binaryType = "arraybuffer"
    wsRef.current = ws

    ws.onopen = () => {
      if (closed) return
      setConnected(true)
      setError(null)
    }

    ws.onmessage = (event) => {
      if (closed) return
      if (event.data instanceof ArrayBuffer) {
        playPcmChunk(event.data)
        return
      }
      if (typeof event.data !== "string") return
      try {
        const msg = JSON.parse(event.data) as Record<string, unknown>
        const type = String(msg.type ?? "")
        if (type === "session_ready") {
          if (msg.callKind) setCallKind(msg.callKind as CallKind)
          if (msg.status) setCallStatus(msg.status as CallStatus)
          if (typeof msg.operatorId === "string") setOperatorName(msg.operatorId)
          if (typeof msg.handoffStatus === "string") {
            setHandoffStatus(msg.handoffStatus as CallSession["handoffStatus"])
          }
          if (typeof msg.cameraEnabled === "boolean") {
            setCameraOverride({ sid: sessionId, enabled: msg.cameraEnabled })
          }
        } else if (type === "call_state") {
          if (msg.status) setCallStatus(msg.status as CallStatus)
          setOperatorName(typeof msg.operatorName === "string" ? msg.operatorName : null)
          if (typeof msg.handoffStatus === "string") {
            setHandoffStatus(msg.handoffStatus as CallSession["handoffStatus"])
            if (msg.handoffStatus === "ringing" || msg.handoffStatus === "connected") {
              setHandoffNotice(null)
            }
          }
        } else if (type === "handoff_unavailable" && typeof msg.message === "string") {
          setHandoffNotice(msg.message)
        } else if (type === "speech_fallback" && typeof msg.text === "string") {
          speakFallback(msg.text, typeof msg.language === "string" ? msg.language : "en")
        } else if (type === "interaction_status") {
          setInteractionStatus(msg.status === "IN_PROGRESS" ? "IN_PROGRESS" : "IDLE")
        } else if (type === "transcript") {
          const text = String(msg.text ?? "").trim()
          if (text) {
            const speaker = String(msg.speaker ?? "ai")
            const isFinal = Boolean(msg.isFinal ?? true)
            const translatedText =
              typeof msg.translatedText === "string" ? msg.translatedText : null
            const nowMs = Date.now()
            setTranscripts((prev) => {
              const last = prev[prev.length - 1]
              if (last && last.speaker === speaker && !last.isFinal) {
                return [
                  ...prev.slice(0, -1),
                  { ...last, text, translatedText, isFinal, updatedAtMs: nowMs },
                ]
              }
              return [
                ...prev.slice(-30),
                {
                  id: `tr-${nowMs}-${Math.random().toString(36).slice(2, 6)}`,
                  speaker,
                  text,
                  translatedText,
                  isFinal,
                  updatedAtMs: nowMs,
                },
              ]
            })
          }
        } else if (type === "peer_video_frame" && typeof msg.dataBase64 === "string") {
          const mime = typeof msg.mimeType === "string" ? msg.mimeType : "image/jpeg"
          setPeerVideoFrame(`data:${mime};base64,${msg.dataBase64}`)
        } else if (type === "tool_activity") {
          setToolActivity({
            tool: String(msg.tool ?? "tool"),
            status: String(msg.status ?? "running"),
            summary: String(msg.summary ?? ""),
          })
        } else if (type === "interrupt") {
          flushPlaybackQueue()
        } else if (type === "chat_dispatched") {
          setChatDispatched({
            messageId: String(msg.messageId ?? ""),
            note: String(msg.note ?? "Secure instructions posted to your written chat."),
          })
        } else if (type === "handoff_active") {
          setCallStatus("active_human")
          if (typeof msg.operatorName === "string") setOperatorName(msg.operatorName)
        } else if (type === "call_ended") {
          setCallStatus("ended")
          flushPlaybackQueue()
          onCallEndedRef.current?.({
            summaryMessageId:
              typeof msg.summaryMessageId === "string" ? msg.summaryMessageId : undefined,
            durationSec: typeof msg.durationSec === "number" ? msg.durationSec : undefined,
          })
        }
      } catch {
        // Ignore non-JSON frames
      }
    }

    ws.onerror = () => {
      if (!closed) setError("Live audio connection interrupted")
    }

    ws.onclose = () => {
      if (!closed) {
        setConnected(false)
        flushPlaybackQueue()
      }
    }

    return () => {
      closed = true
      flushPlaybackQueue()
      if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
        ws.close()
      }
      if (wsRef.current === ws) wsRef.current = null
      if (playbackCtxRef.current && playbackCtxRef.current.state !== "closed") {
        void playbackCtxRef.current.close()
        playbackCtxRef.current = null
      }
    }
  }, [sessionId, wsUrl, role, playPcmChunk, flushPlaybackQueue, speakFallback])

  // Microphone capture -> 16kHz PCM binary frames tagged 0x01
  React.useEffect(() => {
    if (!sessionId) return
    let cancelled = false
    let localStream: MediaStream | null = null
    let captureCtx: AudioContext | null = null
    let processor: ScriptProcessorNode | null = null

    const startMic = async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) {
          setMicDenied(true)
          return
        }
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        })
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop())
          return
        }
        localStream = stream
        setMediaStream(stream)
        setMicDenied(false)

        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
        captureCtx = new AudioCtx()
        if (captureCtx.state === "suspended") {
          await captureCtx.resume()
        }
        const source = captureCtx.createMediaStreamSource(stream)
        // 2048 samples at 48 kHz give the interruption detector a frame every 43 ms.
        processor = captureCtx.createScriptProcessor(2048, 1, 1)
        const sampleRate = captureCtx.sampleRate
        processor.onaudioprocess = (ev) => {
          if (mutedRef.current) return
          const ws = wsRef.current
          if (!ws || ws.readyState !== WebSocket.OPEN) return
          if (ws.bufferedAmount > 16_000) return
          const channel = ev.inputBuffer.getChannelData(0)
          const pcm16 = downsampleTo16kPcm(channel, sampleRate)
          ws.send(buildTaggedFrame(0x01, pcm16))
        }
        source.connect(processor)
        processor.connect(captureCtx.destination)
      } catch {
        if (!cancelled) setMicDenied(true)
      }
    }

    void startMic()

    return () => {
      cancelled = true
      if (processor) {
        processor.disconnect()
        processor.onaudioprocess = null
      }
      if (captureCtx && captureCtx.state !== "closed") {
        void captureCtx.close()
      }
      if (localStream) {
        localStream.getTracks().forEach((t) => t.stop())
      }
      setMediaStream(null)
    }
  }, [sessionId])

  // Optional 1fps camera frame stream when cameraEnabled is true
  React.useEffect(() => {
    if (!sessionId || !cameraEnabled) {
      return
    }
    let cancelled = false
    let localVideoStream: MediaStream | null = null
    let intervalId: number | null = null

    const startCamera = async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) return
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 640 }, height: { ideal: 360 }, facingMode: "environment" },
        })
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop())
          return
        }
        localVideoStream = stream
        setVideoStream(stream)

        const video = document.createElement("video")
        video.srcObject = stream
        video.muted = true
        video.playsInline = true
        await video.play()
        videoElRef.current = video

        const canvas = document.createElement("canvas")
        canvas.width = 640
        canvas.height = 360
        const ctx = canvas.getContext("2d")

        intervalId = window.setInterval(() => {
          if (!ctx || !videoElRef.current) return
          const ws = wsRef.current
          if (!ws || ws.readyState !== WebSocket.OPEN) return
          ctx.drawImage(videoElRef.current, 0, 0, 640, 360)
          const base64 = canvas.toDataURL("image/jpeg", 0.7).split(",")[1]
          if (base64) {
            sendJson({
              type: "video_frame",
              mimeType: "image/jpeg",
              dataBase64: base64,
              isEvidenceSnap: false,
            })
          }
        }, 1000)
      } catch {
        // Camera unavailable (headless/denied) — Snap Evidence still works with synthetic/canvas frame
      }
    }

    void startCamera()

    return () => {
      cancelled = true
      if (intervalId) window.clearInterval(intervalId)
      if (localVideoStream) {
        localVideoStream.getTracks().forEach((t) => t.stop())
      }
      videoElRef.current = null
      setVideoStream(null)
    }
  }, [sessionId, cameraEnabled, sendJson])

  const toggleMute = React.useCallback(() => {
    setMicMuted((prev) => {
      const next = !prev
      mutedRef.current = next
      sendJson({ type: "mute_toggle", muted: next })
      if (next) {
        sendJson({ type: "audio_stream_end" })
      }
      return next
    })
  }, [sendJson])

  const toggleCamera = React.useCallback(() => {
    const next = !cameraEnabled
    setCameraOverride({ sid: sessionId, enabled: next })
    sendJson({ type: "camera_toggle", enabled: next })
  }, [cameraEnabled, sessionId, sendJson])

  const snapEvidence = React.useCallback(
    (fallbackCaption = "Apartment inspection evidence snap") => {
      const canvas = document.createElement("canvas")
      canvas.width = 640
      canvas.height = 360
      const ctx = canvas.getContext("2d")
      if (!ctx) return

      if (videoElRef.current && videoElRef.current.readyState >= 2) {
        ctx.drawImage(videoElRef.current, 0, 0, 640, 360)
      } else {
        // Fallback diagnostic snapshot frame if no hardware webcam is attached
        ctx.fillStyle = "#1c1f1c"
        ctx.fillRect(0, 0, 640, 360)
        ctx.fillStyle = "#ddf299"
        ctx.font = "600 22px system-ui, sans-serif"
        ctx.fillText("Arbio Live Inspection Evidence", 36, 150)
        ctx.fillStyle = "#e5e5e5"
        ctx.font = "16px monospace"
        ctx.fillText(fallbackCaption, 36, 190)
        ctx.fillText(new Date().toISOString(), 36, 224)
      }

      const dataBase64 = canvas.toDataURL("image/jpeg", 0.78).split(",")[1]
      if (dataBase64) {
        sendJson({
          type: "video_frame",
          mimeType: "image/jpeg",
          dataBase64,
          isEvidenceSnap: true,
        })
      }
    },
    [sendJson]
  )

  const sendTextInput = React.useCallback(
    (text: string) => {
      const trimmed = text.trim()
      if (!trimmed) return
      setTranscripts((prev) => [
        ...prev.slice(-30),
        {
          id: `tr-local-${Date.now()}`,
          speaker: role === "guest" ? "guest" : "human_staff",
          text: trimmed,
          isFinal: true,
        },
      ])
      sendJson({ type: "text_input", text: trimmed })
    },
    [role, sendJson]
  )

  const requestHandoff = React.useCallback(
    (reason = "guest_requested") => {
      sendJson({ type: "request_handoff", reason })
    },
    [sendJson]
  )

  const toggleLiveTranslate = React.useCallback(
    (targetLanguage: "en" | "de" | null) => {
      sendJson({ type: "toggle_live_translate", targetLanguage })
    },
    [sendJson]
  )

  const endCall = React.useCallback(() => {
    sendJson({ type: "end_call" })
    flushPlaybackQueue()
  }, [sendJson, flushPlaybackQueue])

  // Dev/E2E helper: allow streaming real Gemini-TTS human guest 16kHz PCM audio through the live WS
  React.useEffect(() => {
    if (!import.meta.env.DEV || !sessionId || typeof window === "undefined") return
    const w = window as unknown as {
      __arbioStreamGuestPcm?: (base64Pcm16k: string) => Promise<void>
    }
    w.__arbioStreamGuestPcm = async (base64Pcm16k: string) => {
      const ws = wsRef.current
      if (!ws || ws.readyState !== WebSocket.OPEN) return
      const binary = atob(base64Pcm16k)
      const totalBytes = new Uint8Array(binary.length)
      for (let i = 0; i < binary.length; i++) {
        totalBytes[i] = binary.charCodeAt(i)
      }
      // 16kHz * 2 bytes/sample * 0.1s = 3200 bytes per 100ms chunk
      const chunkBytes = 3200
      setGuestSpeaking(true)
      for (let offset = 0; offset < totalBytes.length; offset += chunkBytes) {
        if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) break
        const slice = totalBytes.subarray(offset, Math.min(totalBytes.length, offset + chunkBytes))
        const aligned = new Uint8Array(Math.floor(slice.length / 2) * 2)
        aligned.set(slice.subarray(0, aligned.length))
        const pcm16 = new Int16Array(aligned.buffer)
        let sumSq = 0
        for (let i = 0; i < pcm16.length; i++) {
          const f = (pcm16[i] ?? 0) / 32768
          sumSq += f * f
        }
        setInputVolume(Math.min(1, Math.sqrt(sumSq / Math.max(1, pcm16.length)) * 3.5))
        recordAudioTrackChunk(0x01, 16000, aligned)
        wsRef.current.send(buildTaggedFrame(0x01, pcm16))
        await new Promise((r) => window.setTimeout(r, 95))
      }
      setGuestSpeaking(false)
      setInputVolume(0)
      sendJson({ type: "audio_stream_end" })
    }
    return () => {
      delete w.__arbioStreamGuestPcm
    }
  }, [sessionId, recordAudioTrackChunk, sendJson])

  const resetTranscripts = React.useCallback(() => {
    setTranscripts([])
    setToolActivity(null)
    setChatDispatched(null)
    setPeerVideoFrame(null)
    setOperatorName(null)
    setHandoffStatus(null)
    setHandoffNotice(null)
    setError(null)
  }, [])

  return {
    connected,
    callStatus,
    callKind,
    interactionStatus,
    operatorName,
    handoffNotice,
    handoffStatus,
    transcripts,
    toolActivity,
    chatDispatched,
    peerVideoFrame,
    micMuted,
    micDenied,
    cameraEnabled,
    mediaStream,
    videoStream,
    aiSpeaking,
    guestSpeaking,
    inputVolume,
    outputVolume,
    error,
    toggleMute,
    toggleCamera,
    snapEvidence,
    sendTextInput,
    requestHandoff,
    toggleLiveTranslate,
    endCall,
    resetTranscripts,
  }
}
