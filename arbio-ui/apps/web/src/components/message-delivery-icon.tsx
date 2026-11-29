import {
  CheckSeenIcon,
  CheckSentIcon,
  CircleAlertIcon,
  ClockIcon,
} from "@workspace/ui/components/icons"
import { cn } from "@workspace/ui/lib/utils"

const receipts = {
  queued: { label: "Sending", Icon: ClockIcon },
  submitted: { label: "Sent", Icon: CheckSentIcon },
  delivered: { label: "Delivered", Icon: CheckSeenIcon },
  guest_acknowledged: { label: "Acknowledged", Icon: CheckSeenIcon },
  failed: { label: "Delivery failed", Icon: CircleAlertIcon },
  delivery_unknown: { label: "Delivery unconfirmed", Icon: CircleAlertIcon },
}

export function MessageDeliveryIcon({ status }: { status?: string }) {
  const receipt = status && Object.hasOwn(receipts, status)
    ? receipts[status as keyof typeof receipts]
    : null
  if (!receipt) return null

  const { label, Icon } = receipt
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      className={cn(
        "inline-flex shrink-0 items-center text-muted-foreground",
        status === "failed" && "text-destructive"
      )}
    >
      <Icon aria-hidden="true" className="size-3.5 shrink-0" />
    </span>
  )
}
