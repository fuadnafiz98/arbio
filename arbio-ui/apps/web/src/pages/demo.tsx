import { DeviceStage } from "@/components/device-stage"
import { useSearchParams } from "@/lib/router"

function safeInternalPath(raw: string | null, fallback: string) {
  if (!raw) return fallback
  const trimmed = raw.trim()
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) return trimmed
  return fallback
}

export function DemoStagePage() {
  const [searchParams] = useSearchParams()

  const leftSrc = safeInternalPath(searchParams.get("left"), "/guest/messages")
  const centerSrc = safeInternalPath(searchParams.get("center"), "/cases")
  const rightSrc = safeInternalPath(searchParams.get("right"), "/vendor/technician/pager")

  return <DeviceStage leftSrc={leftSrc} centerSrc={centerSrc} rightSrc={rightSrc} />
}
