import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@workspace/ui/components/dialog"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Textarea } from "@workspace/ui/components/textarea"

import type { DevActorClaims } from "@/data/types"
import { operatorRequest } from "@/lib/operator-api"

type Topic = { id: number; summary: string }
type GuidanceChange = { path: string; old: unknown; new: unknown }
type FeedbackReceipt = {
  id: number
  note: string
  guidance: {
    version: number
    status: string
    title: string
    created_by_feedback: boolean
    changes: GuidanceChange[]
  } | null
}
type FeedbackSource = { topics: Topic[]; saved: FeedbackReceipt | null }

function GuidanceValue({ value }: { value: unknown }) {
  if (typeof value === "string") return <p className="whitespace-pre-wrap break-words">{value}</p>
  return <pre className="whitespace-pre-wrap break-words text-xs">{JSON.stringify(value, null, 2)}</pre>
}

function ChangedGuidance({ change }: { change: GuidanceChange }) {
  const label = change.path === "never"
    ? "What to avoid saying"
    : change.path === "guidance" ? "Playbook guidance" : change.path.replaceAll("_", " ")
  const additions = Array.isArray(change.new) && Array.isArray(change.old)
    && change.old.every((item) => typeof item === "string" && (change.new as unknown[]).includes(item))
    && change.new.every((item) => typeof item === "string")
    ? change.new.filter((item) => !(change.old as unknown[]).includes(item))
    : null
  return (
    <div className="space-y-1">
      <h4 className="font-medium">{label}</h4>
      {additions?.length ? (
        <ul className="list-disc space-y-1 pl-5">
          {additions.map((text, index) => <li key={index} className="break-words">{text}</li>)}
        </ul>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2">
          {change.old != null && (
            <div className="min-w-0 rounded bg-muted p-2">
              <p className="mb-1 text-xs font-medium">Previous</p>
              <GuidanceValue value={change.old} />
            </div>
          )}
          {change.new != null && (
            <div className="min-w-0 rounded bg-muted p-2">
              <p className="mb-1 text-xs font-medium">Proposed</p>
              <GuidanceValue value={change.new} />
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function ReplyFeedbackForm({ actor, messageId, text }: {
  actor: DevActorClaims
  messageId: string
  text: string
}) {
  const path = `/messages/${messageId}/reply-feedback`
  const [source, setSource] = React.useState<FeedbackSource | null>(null)
  const [receipt, setReceipt] = React.useState<FeedbackReceipt | null>(null)
  const [topicId, setTopicId] = React.useState("")
  const [note, setNote] = React.useState("")
  const [error, setError] = React.useState("")
  const [saving, setSaving] = React.useState(false)
  React.useEffect(() => {
    const controller = new AbortController()
    operatorRequest(actor, path, undefined, controller.signal)
      .then((response) => response.json() as Promise<FeedbackSource>)
      .then((data) => {
        setSource(data)
        setReceipt(data.saved)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Could not load this AI reply.")
        }
      })
    return () => controller.abort()
  }, [actor, path])

  const guidance = receipt?.guidance
  return (
    <>
      <DialogTitle>Flag AI reply</DialogTitle>
      <DialogDescription>Save a private correction for the team to review.</DialogDescription>
      <blockquote className="max-h-28 overflow-y-auto whitespace-pre-wrap break-words rounded-md border-l-2 bg-muted/50 p-3 text-sm">{text}</blockquote>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {!source && !error && <p role="status">Loading reply details…</p>}
      {source && !receipt && (
        <form className="space-y-3" onSubmit={async (event) => {
          event.preventDefault()
          if (saving || !note.trim()) return
          setSaving(true)
          setError("")
          try {
            const response = await operatorRequest(actor, path, {
              note: note.trim(),
              ...(topicId ? { need_id: Number(topicId) } : {}),
            })
            setReceipt(await response.json() as FeedbackReceipt)
          } catch (err) {
            setError(err instanceof Error ? err.message : "Could not save the correction.")
          } finally {
            setSaving(false)
          }
        }}>
          {source.topics.length > 1 && (
            <label className="block space-y-1">
              <span>Which issue does this correction apply to?</span>
              <NativeSelect className="w-full" required value={topicId} disabled={saving}
                onChange={(event) => setTopicId(event.target.value)}>
                <NativeSelectOption value="">Choose an issue</NativeSelectOption>
                {source.topics.map((topic) => (
                  <NativeSelectOption key={topic.id} value={String(topic.id)}>{topic.summary}</NativeSelectOption>
                ))}
              </NativeSelect>
            </label>
          )}
          <label className="block space-y-1">
            <span>What should Arbio avoid saying?</span>
            <Textarea value={note} onChange={(event) => setNote(event.target.value)}
              required maxLength={4000} rows={3} disabled={saving}
              placeholder="Example: A technician is booked for today." />
          </label>
          <Button type="submit" disabled={saving || !note.trim() || (source.topics.length > 1 && !topicId)}>
            {saving ? "Saving correction…" : "Submit correction"}
          </Button>
        </form>
      )}
      {receipt && (
        <section aria-label="Correction result" className="space-y-3">
          <p role="status" className="font-medium">Correction saved · #{receipt.id}</p>
          <p className="break-words text-muted-foreground">{receipt.note}</p>
          {guidance ? (
            <div className="space-y-3 rounded-lg border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-semibold">{guidance.created_by_feedback ? "Guidance from this correction" : "Existing playbook revision"}</h3>
                <Badge variant="outline" className="capitalize">{guidance.status}</Badge>
              </div>
              <p className="text-muted-foreground">{guidance.title} · Version {guidance.version}</p>
              {!guidance.created_by_feedback && <p>The correction was recorded while a revision was already pending.</p>}
              {guidance.changes.length
                ? guidance.changes.map((change) => <ChangedGuidance key={change.path} change={change} />)
                : <p>This revision contains no playbook changes.</p>}
            </div>
          ) : <p>The correction is saved. No playbook revision was created for this reply.</p>}
        </section>
      )}
    </>
  )
}

export function FlagAiReply({ actor, messageId, text }: {
  actor: DevActorClaims
  messageId: string
  text: string
}) {
  return (
    <Dialog>
      <DialogTrigger render={
        <Button type="button" variant="ghost" size="xs" className="self-end text-muted-foreground" />
      }>Flag AI reply</DialogTrigger>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
        <ReplyFeedbackForm key={`${actor.sub}:${messageId}`} actor={actor} messageId={messageId} text={text} />
      </DialogContent>
    </Dialog>
  )
}
