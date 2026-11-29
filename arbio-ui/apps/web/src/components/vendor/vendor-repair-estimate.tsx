import * as React from "react"
import { Button } from "@workspace/ui/components/button"
import { Input } from "@workspace/ui/components/input"
import { Textarea } from "@workspace/ui/components/textarea"

import { useArbioStore } from "@/data/store"
import type { DevActorClaims, FieldJob } from "@/data/types"

export function VendorRepairEstimate({
  job,
  actor,
  onSubmitted,
}: {
  job: FieldJob
  actor?: DevActorClaims
  onSubmitted: () => void
}) {
  const { submitVendorEstimate } = useArbioStore()
  const [amount, setAmount] = React.useState("")
  const [scope, setScope] = React.useState("")
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState("")
  const canSubmit =
    job.costEstimateEur == null &&
    job.rawStatus === "accepted" &&
    actor?.vendor_id === job.vendorId

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!actor || !canSubmit || busy || job.ticketId == null || job.costEstimateEur != null) return
    const parsedAmount = Number(amount)
    if (!amount.trim() || !Number.isFinite(parsedAmount) || parsedAmount < 0) {
      setError("Enter a valid estimated total in EUR.")
      return
    }
    if (!scope.trim()) {
      setError("Describe the repair work covered by this estimate.")
      return
    }
    setBusy(true)
    setError("")
    try {
      const res = await submitVendorEstimate(job.jobId, {
        amountEur: parsedAmount,
        scope: scope.trim(),
        actorOverride: actor,
      })
      if (!res.ok) {
        setError(res.error ?? "Could not send the estimate.")
      } else {
        onSubmitted()
      }
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not send the estimate."
      )
    } finally {
      setBusy(false)
    }
  }

  const price =
    job.costEstimateEur == null
      ? null
      : new Intl.NumberFormat("en", {
          style: "currency",
          currency: "EUR",
          maximumFractionDigits: 2,
        }).format(job.costEstimateEur)

  return (
    <section
      className="space-y-3 rounded-xl border p-4"
      aria-label="Repair estimate"
    >
      <h3 className="text-sm font-semibold">Technician’s estimate</h3>
      {price != null ? (
        <p className="text-sm" role="status">
          {price} ·{" "}
          {job.rawStatus === "cancelled"
            ? "Work cancelled"
            : job.rawStatus === "on_hold"
              ? "Waiting for approval"
              : (job.budgetCeilingEur ?? -1) >= (job.costEstimateEur ?? 0)
                ? "Work approved"
                : "Estimate submitted"}
        </p>
      ) : canSubmit ? (
        <form onSubmit={submit} className="space-y-3">
          <label className="block text-sm">
            Estimated total (€)
            <Input
              type="number"
              min="0"
              step="0.01"
              value={amount}
              disabled={busy}
              required
              onChange={(event) => {
                setAmount(event.target.value)
                if (error) setError("")
              }}
            />
          </label>
          <label className="block text-sm">
            What does this cover?
            <Textarea
              value={scope}
              disabled={busy}
              required
              maxLength={2000}
              onChange={(event) => {
                setScope(event.target.value)
                if (error) setError("")
              }}
            />
          </label>
          <Button type="submit" disabled={busy || !scope.trim() || !amount}>
            {busy ? "Sending…" : "Send estimate"}
          </Button>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
        </form>
      ) : (
        <p className="text-sm">
          The assigned technician can accept this request to quote the repair.
        </p>
      )}
    </section>
  )
}
