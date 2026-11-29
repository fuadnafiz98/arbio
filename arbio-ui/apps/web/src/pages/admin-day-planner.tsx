import * as React from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  CalendarIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  ClockIcon,
  HouseIcon,
  Loader2Icon,
  RefreshIcon,
  SparklesIcon,
  TriangleAlertIcon,
  UserIcon,
} from "@workspace/ui/components/icons"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { toast } from "@workspace/ui/components/toast"
import { cn } from "@workspace/ui/lib/utils"

import { AdminHeader } from "@/components/admin/admin-header"
import { DayPlannerBuildingGrid } from "@/components/admin/day-planner-building-grid"
import { DayPlannerWorkerRail } from "@/components/admin/day-planner-worker-rail"
import { OperationalIntakePanel } from "@/components/admin/operational-intake-panel"
import { OperatingLessons } from "@/components/admin/operating-lessons"
import { ServerWorkInbox } from "@/components/admin/server-work-inbox"
import { TaskDetailSheet } from "@/components/admin/task-detail-sheet"
import { SegmentedFilter } from "@/components/segmented-filter"
import { useArbioStore } from "@/data/store"
import type { DevActorClaims, DevPersona } from "@/data/types"
import { buildDayPlannerModel } from "@/lib/day-planner-model"
import {
  fetchOperationsPlan,
  fetchServerEvents,
  fetchServerTickets,
  postConfirmCheckoutEvent,
  postOperationsReplan,
  postTicketDecision,
} from "@/lib/peak-season-api"
import type {
  OperationsPlanItem,
  OperationsPlanResponse,
  OperationsPlanRun,
  ServerEventRecord,
  ServerTicketRecord,
} from "@/lib/peak-season-types"

type PlannerTab = "planner" | "work" | "intake"
type CityFilter = "All" | "Berlin" | "Vienna"

const CITY_OPTIONS = [
  { value: "All", label: "All" },
  { value: "Berlin", label: "Berlin" },
  { value: "Vienna", label: "Vienna" },
] as const

function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim()) return err.message.trim()
  return fallback
}

function formatAsOfTime(iso: string | null | undefined, city?: string | null): string | null {
  if (!iso) return null
  const parsed = Date.parse(iso)
  if (Number.isNaN(parsed)) return iso
  const timeZone =
    city && /^(vienna|wien)$/i.test(city.trim()) ? "Europe/Vienna" : "Europe/Berlin"
  try {
    return new Intl.DateTimeFormat("en-GB", {
      timeZone,
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(new Date(parsed))
  } catch {
    return iso
  }
}

function pickDefaultAdminPersona(adminPersonas: DevPersona[]): DevPersona | null {
  if (adminPersonas.length === 0) return null
  return (
    adminPersonas.find((p) => p.claims.team === "central_ops") ??
    adminPersonas.find((p) => p.claims.team === "property_management") ??
    adminPersonas[0] ??
    null
  )
}

function mergeUnitScopedPlan(
  previous: OperationsPlanResponse | null,
  updated: OperationsPlanResponse,
  unitId: string
): OperationsPlanResponse {
  if (!previous) return updated
  const updatedHasOtherUnits = updated.items.some((item) => item.unit_id !== unitId)
  if (updatedHasOtherUnits) return updated
  const retainedItems = previous.items.filter((item) => item.unit_id !== unitId)
  return {
    as_of: updated.as_of,
    items: [...retainedItems, ...updated.items],
    runs: updated.runs.length > 0 ? updated.runs : previous.runs,
  }
}

interface KpiCardProps {
  label: string
  value: React.ReactNode
  hint?: string
  tone?: "default" | "success" | "warning" | "destructive"
}

function KpiCard({ label, value, hint, tone = "default" }: KpiCardProps) {
  const valueClass =
    tone === "destructive"
      ? "text-destructive"
      : tone === "warning"
        ? "text-warning"
        : tone === "success"
          ? "text-success"
          : "text-title"

  return (
    <div className="flex flex-col justify-between gap-1 rounded-xl bg-background px-3.5 py-2.5 ring-1 ring-border/65">
      <span className="text-[11px] font-medium text-muted-foreground">{label}</span>
      <div className={cn("font-mono text-lg font-semibold leading-tight tabular-nums", valueClass)}>
        {value}
      </div>
      {hint ? <span className="text-[11px] text-faint">{hint}</span> : null}
    </div>
  )
}

function getLatestPlanRun(runs: OperationsPlanRun[] | undefined): OperationsPlanRun | null {
  if (!runs || runs.length === 0) return null
  return (
    [...runs].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""))[0] ??
    null
  )
}

function collectConfirmedVacancyReservationIds(
  items: OperationsPlanItem[]
): Set<string> {
  const confirmed = new Set<string>()
  for (const item of items) {
    if (item.vacancy_confirmed === true || Boolean(item.checkout_confirmed_at)) {
      if (item.departure_reservation_id) confirmed.add(item.departure_reservation_id)
      if (item.reservation_id) confirmed.add(item.reservation_id)
    }
  }
  return confirmed
}

function mergeServerTickets(
  openTickets: ServerTicketRecord[],
  provenTickets: ServerTicketRecord[]
): ServerTicketRecord[] {
  const byId = new Map<number, ServerTicketRecord>()
  for (const ticket of openTickets) {
    byId.set(ticket.id, ticket)
  }
  for (const ticket of provenTickets) {
    if (!byId.has(ticket.id)) {
      byId.set(ticket.id, ticket)
    }
  }
  return Array.from(byId.values())
}

export function AdminDayPlannerPage() {
  const store = useArbioStore()
  const {
    backendConnected,
    units,
    reservations,
    jobs,
    cases,
    smartLocks,
    personas,
    refreshBootstrap,
    completeHandoverTicket,
  } = store
  const sseStore = store as typeof store & {
    planningEventSeq?: number
    investigationEventSeq?: number
  }
  const planningEventSeq = sseStore.planningEventSeq ?? 0
  const investigationEventSeq = sseStore.investigationEventSeq ?? 0

  // Derived admin personas + default acting staff (React Compiler safe, no effect setState)
  const adminPersonas = React.useMemo(
    () => personas.filter((p) => p.claims.role === "admin"),
    [personas]
  )
  const [selectedActorSub, setSelectedActorSub] = React.useState<string>("")

  const selectedAdminPersona = React.useMemo<DevPersona | null>(() => {
    if (selectedActorSub) {
      const explicit = adminPersonas.find((p) => p.claims.sub === selectedActorSub)
      if (explicit) return explicit
    }
    return pickDefaultAdminPersona(adminPersonas)
  }, [adminPersonas, selectedActorSub])

  const selectedAdminActor: DevActorClaims | null = selectedAdminPersona?.claims ?? null

  // Navigation & filter state
  const [activeTab, setActiveTab] = React.useState<PlannerTab>("planner")
  const [cityFilter, setCityFilter] = React.useState<CityFilter>("All")
  const [buildingFilter, setBuildingFilter] = React.useState<string>("all")
  const [selectedCaseId, setSelectedCaseId] = React.useState<string | null>(null)

  // Authoritative server state (strictly live server, zero localStorage fallback)
  const [plan, setPlan] = React.useState<OperationsPlanResponse | null>(null)
  const [serverTickets, setServerTickets] = React.useState<ServerTicketRecord[]>([])
  const [serverEvents, setServerEvents] = React.useState<ServerEventRecord[]>([])

  const [planError, setPlanError] = React.useState<string | null>(null)
  const [ticketsError, setTicketsError] = React.useState<string | null>(null)
  const [eventsError, setEventsError] = React.useState<string | null>(null)

  const [refreshNonce, setRefreshNonce] = React.useState(0)
  const [loadedRequestKey, setLoadedRequestKey] = React.useState<string | null>(null)
  const [manualRefreshing, setManualRefreshing] = React.useState(false)

  // Replan state & duplicate-submit locks
  const [replanningDay, setReplanningDay] = React.useState(false)
  const [replanError, setReplanError] = React.useState<string | null>(null)
  const [replanReviewNotice, setReplanReviewNotice] = React.useState<string | null>(null)
  const replanDayInFlightRef = React.useRef(false)

  const [replanningUnitId, setReplanningUnitId] = React.useState<string | null>(null)
  const replanUnitInFlightRef = React.useRef(false)

  // Confirm departure state & duplicate-submit locks (202 queued -> authoritative confirmation)
  const [confirmingReservationId, setConfirmingReservationId] = React.useState<string | null>(null)
  const [confirmErrorByReservation, setConfirmErrorByReservation] = React.useState<
    Record<string, string | null>
  >({})
  const [queuedCheckoutReservationIds, setQueuedCheckoutReservationIds] = React.useState<
    Record<string, boolean>
  >({})
  const confirmInFlightRef = React.useRef(false)
  const checkoutFollowupTimersRef = React.useRef<number[]>([])

  React.useEffect(() => {
    return () => {
      for (const timerId of checkoutFollowupTimersRef.current) {
        window.clearTimeout(timerId)
      }
      checkoutFollowupTimersRef.current = []
    }
  }, [])

  const pruneConfirmedQueuedCheckouts = React.useCallback((items: OperationsPlanItem[]) => {
    const confirmedFromPlan = collectConfirmedVacancyReservationIds(items)
    if (confirmedFromPlan.size === 0) return
    setQueuedCheckoutReservationIds((prev) => {
      let changed = false
      const next: Record<string, boolean> = {}
      for (const [reservationId, isQueued] of Object.entries(prev)) {
        if (isQueued && confirmedFromPlan.has(reservationId)) {
          changed = true
        } else if (isQueued) {
          next[reservationId] = true
        }
      }
      return changed ? next : prev
    })
  }, [])

  const actorSub = selectedAdminActor?.sub ?? ""
  const requestKey = `${actorSub}:${jobs.length}:${cases.length}:${planningEventSeq}:${investigationEventSeq}:${refreshNonce}`

  // Live server data loader (async-only setState inside effect)
  React.useEffect(() => {
    if (!backendConnected || !selectedAdminActor) return
    const actor = selectedAdminActor
    const controller = new AbortController()
    let cancelled = false

    async function loadServerData() {
      const [planRes, ticketsRes, provenTicketsRes, eventsRes] = await Promise.allSettled([
        fetchOperationsPlan(actor, { signal: controller.signal }),
        fetchServerTickets(actor, {
          status: "open_any",
          limit: 200,
          signal: controller.signal,
        }),
        fetchServerTickets(actor, {
          status: "proven",
          limit: 50,
          signal: controller.signal,
        }),
        fetchServerEvents(actor, {
          limit: 100,
          signal: controller.signal,
        }),
      ])

      if (cancelled || controller.signal.aborted) return

      if (planRes.status === "fulfilled") {
        setPlan(planRes.value)
        setPlanError(null)
        pruneConfirmedQueuedCheckouts(planRes.value.items)
      } else {
        setPlanError(getErrorMessage(planRes.reason, "Failed to load day plan from server."))
      }

      if (ticketsRes.status === "fulfilled") {
        const provenItems =
          provenTicketsRes.status === "fulfilled" ? provenTicketsRes.value : []
        setServerTickets(mergeServerTickets(ticketsRes.value, provenItems))
        setTicketsError(null)
      } else {
        setTicketsError(
          getErrorMessage(ticketsRes.reason, "Failed to load server tickets.")
        )
      }

      if (eventsRes.status === "fulfilled") {
        setServerEvents(eventsRes.value)
        setEventsError(null)
      } else {
        setEventsError(
          getErrorMessage(eventsRes.reason, "Failed to load operational intake events.")
        )
      }

      setLoadedRequestKey(requestKey)
    }

    void loadServerData()

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [backendConnected, selectedAdminActor, requestKey, pruneConfirmedQueuedCheckouts])

  const isLoadingServerData = Boolean(
    backendConnected && selectedAdminActor && (loadedRequestKey !== requestKey || manualRefreshing)
  )

  const refreshLiveEndpoints = React.useCallback(
    async (actor: DevActorClaims) => {
      const [planRes, ticketsRes, provenTicketsRes, eventsRes] = await Promise.allSettled([
        fetchOperationsPlan(actor),
        fetchServerTickets(actor, { status: "open_any", limit: 200 }),
        fetchServerTickets(actor, { status: "proven", limit: 50 }),
        fetchServerEvents(actor, { limit: 100 }),
      ])

      if (planRes.status === "fulfilled") {
        setPlan(planRes.value)
        setPlanError(null)
        pruneConfirmedQueuedCheckouts(planRes.value.items)
      } else {
        setPlanError(getErrorMessage(planRes.reason, "Failed to refresh day plan."))
      }

      if (ticketsRes.status === "fulfilled") {
        const provenItems =
          provenTicketsRes.status === "fulfilled" ? provenTicketsRes.value : []
        setServerTickets(mergeServerTickets(ticketsRes.value, provenItems))
        setTicketsError(null)
      } else {
        setTicketsError(getErrorMessage(ticketsRes.reason, "Failed to refresh server tickets."))
      }

      if (eventsRes.status === "fulfilled") {
        setServerEvents(eventsRes.value)
        setEventsError(null)
      } else {
        setEventsError(getErrorMessage(eventsRes.reason, "Failed to refresh server events."))
      }
    },
    [pruneConfirmedQueuedCheckouts]
  )

  const handleRefreshAll = React.useCallback(async () => {
    if (manualRefreshing) return
    setManualRefreshing(true)
    try {
      await refreshBootstrap()
      if (selectedAdminActor) {
        await refreshLiveEndpoints(selectedAdminActor)
      }
      setRefreshNonce((n) => n + 1)
    } finally {
      setManualRefreshing(false)
    }
  }, [manualRefreshing, refreshBootstrap, refreshLiveEndpoints, selectedAdminActor])

  // Build unified day planner view model
  const plannerModel = React.useMemo(
    () =>
      buildDayPlannerModel({
        units,
        reservations,
        jobs,
        cases,
        smartLocks,
        personas,
        plan,
        serverTickets,
      }),
    [units, reservations, jobs, cases, smartLocks, personas, plan, serverTickets]
  )

  // Automatically clear queued checkout state once authoritative server data reports confirmed_vacant
  const effectiveQueuedCheckoutReservationIds = React.useMemo(() => {
    const confirmedIds = new Set<string>()
    for (const building of plannerModel.buildings) {
      for (const room of building.rooms) {
        if (room.vacancyState === "confirmed_vacant" && room.departure?.resourceId) {
          confirmedIds.add(room.departure.resourceId)
        }
      }
    }

    const activeQueued: Record<string, boolean> = {}
    for (const [reservationId, isQueued] of Object.entries(queuedCheckoutReservationIds)) {
      if (isQueued && !confirmedIds.has(reservationId)) {
        activeQueued[reservationId] = true
      }
    }
    return activeQueued
  }, [plannerModel.buildings, queuedCheckoutReservationIds])

  // Available buildings for the selected city
  const buildingsForCity = React.useMemo(() => {
    if (cityFilter === "All") return plannerModel.buildings
    return plannerModel.buildings.filter(
      (b) => b.city.toLowerCase() === cityFilter.toLowerCase()
    )
  }, [plannerModel.buildings, cityFilter])

  // Keep effective building filter valid when city changes (no effect needed)
  const effectiveBuildingFilter = React.useMemo(() => {
    if (buildingFilter === "all") return "all"
    return buildingsForCity.some((b) => b.buildingKey === buildingFilter)
      ? buildingFilter
      : "all"
  }, [buildingFilter, buildingsForCity])

  const filteredBuildings = React.useMemo(() => {
    if (effectiveBuildingFilter === "all") return buildingsForCity
    return buildingsForCity.filter((b) => b.buildingKey === effectiveBuildingFilter)
  }, [buildingsForCity, effectiveBuildingFilter])

  const filteredUnitIds = React.useMemo(() => {
    const ids = new Set<string>()
    for (const building of filteredBuildings) {
      for (const room of building.rooms) {
        ids.add(room.unit.resourceId)
      }
    }
    return ids
  }, [filteredBuildings])

  const filteredWorkers = React.useMemo(() => {
    if (cityFilter === "All" && effectiveBuildingFilter === "all") {
      return plannerModel.workers
    }
    return plannerModel.workers.filter((worker) => {
      const hasMatchingSlot = [...worker.assignedSlots, ...worker.plannedSlots].some((slot) =>
        filteredUnitIds.has(slot.unitId)
      )
      return hasMatchingSlot || Boolean(worker.unavailableReason)
    })
  }, [plannerModel.workers, cityFilter, effectiveBuildingFilter, filteredUnitIds])

  // Authoritative categorized server tickets from day planner model
  const { openServerTickets, teamDecisions, standaloneHandovers } = plannerModel

  const activeLockReviewCount = React.useMemo(
    () => openServerTickets.filter((t) => t.kind === "lock_work_review").length,
    [openServerTickets]
  )

  const openWorkBadgeCount = teamDecisions.length + standaloneHandovers.length

  const intakeEventCount = React.useMemo(
    () =>
      serverEvents.filter(
        (event) => event.investigation != null || event.kind === "operational_message"
      ).length,
    [serverEvents]
  )

  // Top KPI aggregates
  const kpis = React.useMemo(() => {
    let sameDayTurnovers = 0
    let confirmedVacant = 0
    let plannedSlots = 0
    let releasedOrAssigned = 0
    let blockedOrAtRisk = 0

    for (const building of filteredBuildings) {
      sameDayTurnovers += building.sameDayTurnovers
      confirmedVacant += building.confirmedVacantCount
      plannedSlots += building.plannedSlotCount
      releasedOrAssigned += building.releasedOrAssignedCount
      for (const room of building.rooms) {
        if (room.readiness === "blocked" || room.readiness === "at_risk") {
          blockedOrAtRisk += 1
        }
      }
    }

    return {
      buildings: filteredBuildings.length,
      sameDayTurnovers,
      confirmedVacant,
      plannedSlots,
      releasedOrAssigned,
      blockedOrAtRisk,
      openHandoversAndDecisions: openWorkBadgeCount,
    }
  }, [filteredBuildings, openWorkBadgeCount])

  const selectedCase = React.useMemo(
    () => (selectedCaseId ? cases.find((c) => c.id === selectedCaseId) ?? null : null),
    [cases, selectedCaseId]
  )

  const isScopedFilterActive = cityFilter !== "All" || effectiveBuildingFilter !== "all"
  const isEmptyScopedFilter = isScopedFilterActive && filteredUnitIds.size === 0

  // Authoritative Action 1: Replan Day
  const handleReplanDay = React.useCallback(async () => {
    if (replanDayInFlightRef.current || replanningDay) return
    if (!selectedAdminActor) {
      setReplanError("Select an acting staff persona before running a day replan.")
      return
    }

    const isScoped = cityFilter !== "All" || effectiveBuildingFilter !== "all"
    const unitIds = isScoped ? Array.from(filteredUnitIds) : undefined
    if (isScoped && (!unitIds || unitIds.length === 0)) {
      const msg =
        "No units match the current city/building filter. Clear or adjust the filter before replanning."
      setReplanError(msg)
      toast.add({
        title: "No units in selected filter",
        description: msg,
        type: "warning",
      })
      return
    }

    replanDayInFlightRef.current = true
    setReplanningDay(true)
    setReplanError(null)
    setReplanReviewNotice(null)

    try {
      const updatedPlan = await postOperationsReplan(selectedAdminActor, {
        ...(isScoped && unitIds ? { unit_ids: unitIds } : {}),
        reason: "Manual operator replan",
      })
      setPlan(updatedPlan)
      setPlanError(null)
      const latestRun = getLatestPlanRun(updatedPlan.runs)
      const runStatus = (latestRun?.status ?? "").trim().toLowerCase()
      await refreshBootstrap()
      await refreshLiveEndpoints(selectedAdminActor)
      if (runStatus === "needs_review") {
        const detail =
          latestRun?.summary?.trim() ||
          "Planner returned needs_review — plan was not applied automatically. Review blocked work or capacity handovers."
        setReplanReviewNotice(detail)
        toast.add({
          title: "Replan needs review",
          description: detail,
          type: "warning",
        })
      } else if (runStatus === "failed" || runStatus === "error") {
        const detail =
          latestRun?.summary?.trim() || "Planner run failed — plan was not applied."
        setReplanError(detail)
        toast.add({
          title: "Replan failed",
          description: detail,
          type: "error",
        })
      } else {
        toast.add({
          title: "Day plan updated",
          description: isScoped
            ? `Replanned ${unitIds?.length ?? 0} filtered units.`
            : `Replanned ${updatedPlan.items.length} work slots across the portfolio.`,
          type: "success",
        })
      }
    } catch (err) {
      setReplanError(getErrorMessage(err, "Day replan failed on the server."))
    } finally {
      replanDayInFlightRef.current = false
      setReplanningDay(false)
    }
  }, [
    cityFilter,
    effectiveBuildingFilter,
    filteredUnitIds,
    refreshBootstrap,
    refreshLiveEndpoints,
    replanningDay,
    selectedAdminActor,
  ])

  // Authoritative Action 2: Unit-scoped Replan
  const handleReplanUnit = React.useCallback(
    async (unitId: string) => {
      if (replanUnitInFlightRef.current || replanningUnitId !== null) return
      if (!selectedAdminActor) {
        setReplanError("Select an acting staff persona before replanning a unit.")
        return
      }

      replanUnitInFlightRef.current = true
      setReplanningUnitId(unitId)
      setReplanError(null)
      setReplanReviewNotice(null)

      try {
        const updated = await postOperationsReplan(selectedAdminActor, {
          unit_ids: [unitId],
          reason: "Unit-scoped replan",
        })
        setPlan((prev) => mergeUnitScopedPlan(prev, updated, unitId))
        setPlanError(null)
        const latestRun = getLatestPlanRun(updated.runs)
        const runStatus = (latestRun?.status ?? "").trim().toLowerCase()
        await refreshBootstrap()
        await refreshLiveEndpoints(selectedAdminActor)
        if (runStatus === "needs_review") {
          const detail =
            latestRun?.summary?.trim() ||
            `Replan for unit ${unitId} returned needs_review — plan was not applied.`
          setReplanReviewNotice(detail)
          toast.add({
            title: "Replan needs review",
            description: detail,
            type: "warning",
          })
        } else if (runStatus === "failed" || runStatus === "error") {
          const detail =
            latestRun?.summary?.trim() || `Unit replan failed for ${unitId}.`
          setReplanError(detail)
          toast.add({
            title: "Unit replan failed",
            description: detail,
            type: "error",
          })
        } else {
          toast.add({
            title: "Unit replanned",
            description: `Updated work slots for unit ${unitId}.`,
            type: "success",
          })
        }
      } catch (err) {
        setReplanError(getErrorMessage(err, `Unit replan failed for ${unitId}.`))
      } finally {
        replanUnitInFlightRef.current = false
        setReplanningUnitId(null)
      }
    },
    [refreshBootstrap, refreshLiveEndpoints, replanningUnitId, selectedAdminActor]
  )

  // Authoritative Action 3: Confirm Departure (202 Queued -> Server Vacancy Confirmation)
  const handleConfirmDeparture = React.useCallback(
    async (reservationId: string, unitId: string) => {
      if (confirmInFlightRef.current || confirmingReservationId !== null) return
      if (!selectedAdminActor) {
        setConfirmErrorByReservation((prev) => ({
          ...prev,
          [reservationId]: "Select an acting staff persona to confirm guest departure.",
        }))
        return
      }

      const actor = selectedAdminActor
      confirmInFlightRef.current = true
      setConfirmingReservationId(reservationId)
      setConfirmErrorByReservation((prev) => ({ ...prev, [reservationId]: null }))

      try {
        await postConfirmCheckoutEvent(actor, {
          reservation_id: reservationId,
          unit_id: unitId,
        })
        setQueuedCheckoutReservationIds((prev) => ({ ...prev, [reservationId]: true }))
        await Promise.allSettled([
          refreshBootstrap(),
          refreshLiveEndpoints(actor),
        ])
        const timerId = window.setTimeout(() => {
          checkoutFollowupTimersRef.current = checkoutFollowupTimersRef.current.filter(
            (id) => id !== timerId
          )
          void Promise.allSettled([
            refreshBootstrap(),
            refreshLiveEndpoints(actor),
          ])
        }, 1200)
        checkoutFollowupTimersRef.current.push(timerId)
        toast.add({
          title: "Departure queued",
          description:
            "Checkout event accepted by server — waiting for authoritative vacancy confirmation.",
          type: "info",
        })
      } catch (err) {
        setConfirmErrorByReservation((prev) => ({
          ...prev,
          [reservationId]: getErrorMessage(err, "Confirm departure failed on the server."),
        }))
      } finally {
        confirmInFlightRef.current = false
        setConfirmingReservationId(null)
      }
    },
    [
      confirmingReservationId,
      refreshBootstrap,
      refreshLiveEndpoints,
      selectedAdminActor,
    ]
  )

  // Authoritative Action 4: Complete Standalone Handover Ticket
  const handleCompleteStandaloneHandover = React.useCallback(
    async (
      ticketId: number,
      note: string,
      actor: DevActorClaims,
      expectedOwnerRef?: string | null
    ): Promise<{ ok: boolean; status?: string; error?: string }> => {
      const res = await completeHandoverTicket(ticketId, note, actor, {
        expectedOwnerRef,
      })
      if (res.ok) {
        const refreshActor = selectedAdminActor ?? actor
        await refreshLiveEndpoints(refreshActor)
        setRefreshNonce((n) => n + 1)
      }
      return res
    },
    [completeHandoverTicket, refreshLiveEndpoints, selectedAdminActor]
  )

  // Authoritative Action 5: Decide Team Ticket
  const handleDecideTicket = React.useCallback(
    async (
      ticketId: number,
      payload: { option_id?: string; answer?: string; note?: string },
      actor: DevActorClaims
    ): Promise<{ ok: boolean; status?: string; error?: string }> => {
      try {
        const result = await postTicketDecision(ticketId, actor, payload)
        await refreshBootstrap()
        const refreshActor = selectedAdminActor ?? actor
        await refreshLiveEndpoints(refreshActor)
        setRefreshNonce((n) => n + 1)
        return { ok: true, status: result.status }
      } catch (err) {
        return {
          ok: false,
          error: getErrorMessage(err, `Failed to record decision for ticket #${ticketId}.`),
        }
      }
    },
    [refreshBootstrap, refreshLiveEndpoints, selectedAdminActor]
  )

  const handleEventMutated = React.useCallback(async () => {
    await refreshBootstrap()
    if (selectedAdminActor) {
      await refreshLiveEndpoints(selectedAdminActor)
    }
    setRefreshNonce((n) => n + 1)
  }, [refreshBootstrap, refreshLiveEndpoints, selectedAdminActor])

  const tabOptions = React.useMemo(
    () =>
      [
        { value: "planner" as const, label: "Day Planner" },
        {
          value: "work" as const,
          label: `Open Work & Decisions (${openWorkBadgeCount})`,
        },
        {
          value: "intake" as const,
          label: `Operational Intake (${intakeEventCount})`,
        },
      ] as const,
    [intakeEventCount, openWorkBadgeCount]
  )

  const asOfLabel = formatAsOfTime(
    plan?.as_of ?? null,
    cityFilter === "Vienna" ? "Vienna" : "Berlin"
  )
  const planRuns = plan?.runs ?? []
  const latestPlanRun = React.useMemo(() => getLatestPlanRun(plan?.runs), [plan?.runs])
  const latestPlanNeedsReview =
    (latestPlanRun?.status ?? "").trim().toLowerCase() === "needs_review"
  const activeReviewNotice =
    replanReviewNotice ??
    (latestPlanNeedsReview
      ? latestPlanRun?.summary?.trim() ||
        "Latest planner run requires operator review — changes were not automatically applied."
      : null)

  const endpointErrors = React.useMemo(() => {
    const items: { source: string; message: string }[] = []
    if (planError) items.push({ source: "Operations Plan", message: planError })
    if (ticketsError) items.push({ source: "Server Tickets", message: ticketsError })
    if (eventsError) items.push({ source: "Operational Intake", message: eventsError })
    return items
  }, [planError, ticketsError, eventsError])

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <AdminHeader
        activeTab="planner"
        title="Day Planner"
        actions={
          <div className="flex items-center gap-2">
            {asOfLabel ? (
              <span className="hidden items-center gap-1 font-mono text-[11px] text-muted-foreground tabular-nums xl:inline-flex">
                <ClockIcon className="size-3" aria-hidden="true" />
                <span>As of {asOfLabel}</span>
              </span>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isLoadingServerData || !backendConnected}
              onClick={() => void handleRefreshAll()}
            >
              <RefreshIcon
                className={cn("size-3.5", isLoadingServerData && "animate-spin")}
                aria-hidden="true"
              />
              <span className="max-sm:hidden">
                {isLoadingServerData ? "Refreshing…" : "Refresh"}
              </span>
            </Button>
            <Button
              type="button"
              variant="brand"
              size="sm"
              disabled={
                replanningDay ||
                !backendConnected ||
                !selectedAdminActor ||
                isEmptyScopedFilter
              }
              title={
                isEmptyScopedFilter
                  ? "No units match the current city/building filter"
                  : undefined
              }
              onClick={() => void handleReplanDay()}
            >
              {replanningDay ? (
                <Loader2Icon className="size-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <SparklesIcon className="size-3.5" aria-hidden="true" />
              )}
              <span>{replanningDay ? "Replanning…" : "Replan Day"}</span>
            </Button>
          </div>
        }
      />

      <main className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col gap-5 px-4 py-5 md:px-6">
        {/* Offline notice when backend is disconnected */}
        {!backendConnected ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/40 bg-warning-muted/60 px-4 py-3 text-xs text-foreground"
          >
            <div className="flex items-start gap-2.5">
              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" />
              <div className="space-y-0.5">
                <p className="font-semibold text-title">
                  Live backend required for Day Planner
                </p>
                <p className="text-muted-foreground">
                  The operations planner, server tickets, and operational intake only display
                  authoritative live server state. Reconnect the backend to load today&apos;s plan.
                </p>
              </div>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={manualRefreshing}
              onClick={() => void handleRefreshAll()}
            >
              <RefreshIcon className={cn("size-3.5", manualRefreshing && "animate-spin")} />
              <span>Retry connection</span>
            </Button>
          </div>
        ) : null}

        {/* Top KPI / Status Bar */}
        <section
          aria-label="Day planner status summary"
          className="rounded-xl bg-panel p-3 ring-1 ring-border/60"
        >
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
            <KpiCard
              label="Buildings"
              value={kpis.buildings}
              hint={cityFilter === "All" ? "Berlin & Vienna" : cityFilter}
            />
            <KpiCard
              label="Same-Day Turnovers"
              value={kpis.sameDayTurnovers}
              hint="Checkout → Check-in"
            />
            <KpiCard
              label="Confirmed Vacant"
              value={kpis.confirmedVacant}
              tone={kpis.confirmedVacant > 0 ? "success" : "default"}
              hint="Ready for slot release"
            />
            <div className="flex flex-col justify-between gap-1 rounded-xl bg-background px-3.5 py-2.5 ring-1 ring-border/65">
              <span className="text-[11px] font-medium text-muted-foreground">
                Planned vs Released / Assigned
              </span>
              <div className="flex items-center gap-2 font-mono text-sm font-semibold tabular-nums">
                <span
                  className="inline-flex items-center gap-1.5 rounded-md border border-dashed border-border bg-panel/60 px-2 py-0.5 text-muted-foreground"
                  title="Planned slots (dashed): preplanned windows awaiting release/vacancy"
                >
                  <span>{kpis.plannedSlots}</span>
                  <span className="font-sans text-[10px] font-normal">planned</span>
                </span>
                <span className="text-faint">/</span>
                <span
                  className="inline-flex items-center gap-1.5 rounded-md border border-solid border-title/30 bg-chip px-2 py-0.5 text-title"
                  title="Released or assigned slots (solid): actively dispatched to workers"
                >
                  <span>{kpis.releasedOrAssigned}</span>
                  <span className="font-sans text-[10px] font-normal">active</span>
                </span>
              </div>
              <span className="text-[11px] text-faint">Dashed tentative · Solid live</span>
            </div>
            <KpiCard
              label="Blocked / At-Risk"
              value={kpis.blockedOrAtRisk}
              tone={kpis.blockedOrAtRisk > 0 ? "destructive" : "success"}
              hint={kpis.blockedOrAtRisk > 0 ? "Needs dispatch attention" : "All rooms on track"}
            />
            <KpiCard
              label="Open Handovers & Decisions"
              value={kpis.openHandoversAndDecisions}
              tone={kpis.openHandoversAndDecisions > 0 ? "warning" : "default"}
              hint={
                activeLockReviewCount > 0
                  ? `${teamDecisions.length} decisions · ${standaloneHandovers.length} handovers · ${activeLockReviewCount} lock review`
                  : `${teamDecisions.length} decisions · ${standaloneHandovers.length} handovers`
              }
            />
          </div>
        </section>

        {/* Top Filter + Action Bar */}
        <section
          aria-label="Planner filters and staff controls"
          className="flex flex-col gap-3 rounded-xl bg-panel/70 p-3 ring-1 ring-border/60"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Primary tab switcher with explicit ARIA tablist/tab semantics */}
            <div
              role="tablist"
              aria-label="Day planner view"
              className="flex max-w-full items-center gap-0.5 overflow-x-auto rounded-lg bg-panel p-1"
            >
              {tabOptions.map((tab) => {
                const isSelected = activeTab === tab.value
                return (
                  <button
                    key={tab.value}
                    id={`day-planner-tab-${tab.value}`}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    aria-controls={`day-planner-panel-${tab.value}`}
                    onClick={() => setActiveTab(tab.value)}
                    className={cn(
                      "shrink-0 rounded-[calc(var(--radius-lg)-3px)] px-2.5 py-1 text-xs font-medium whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-ring/25",
                      isSelected
                        ? "bg-background text-title ring-1 ring-border/70"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {tab.label}
                  </button>
                )
              })}
            </div>

            {/* Acting staff selector */}
            <div className="flex flex-wrap items-center gap-2">
              <label
                htmlFor="day-planner-acting-staff"
                className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground"
              >
                <UserIcon className="size-3.5 text-faint" aria-hidden="true" />
                <span>Acting Staff</span>
              </label>
              <NativeSelect
                id="day-planner-acting-staff"
                size="sm"
                aria-label="Acting Staff"
                value={selectedAdminPersona?.claims.sub ?? ""}
                disabled={adminPersonas.length === 0}
                onChange={(e) => {
                  setSelectedActorSub(e.target.value)
                  setReplanError(null)
                }}
                className="min-w-[210px] rounded-lg bg-background"
              >
                {adminPersonas.length === 0 ? (
                  <NativeSelectOption value="">No admin personas loaded</NativeSelectOption>
                ) : (
                  adminPersonas.map((persona) => (
                    <NativeSelectOption key={persona.claims.sub} value={persona.claims.sub}>
                      {persona.label}
                    </NativeSelectOption>
                  ))
                )}
              </NativeSelect>
            </div>
          </div>

          {/* Secondary row: City + Building filters + Replan / Refresh controls */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/50 pt-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <SegmentedFilter
                ariaLabel="Filter by city"
                value={cityFilter}
                onChange={(nextCity) => {
                  setCityFilter(nextCity)
                  setBuildingFilter("all")
                }}
                options={CITY_OPTIONS}
                compact
              />

              <div className="flex items-center gap-1.5">
                <label
                  htmlFor="day-planner-building-filter"
                  className="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground"
                >
                  <HouseIcon className="size-3.5 text-faint" aria-hidden="true" />
                  <span className="max-sm:hidden">Building</span>
                </label>
                <NativeSelect
                  id="day-planner-building-filter"
                  size="sm"
                  aria-label="Filter by building"
                  value={effectiveBuildingFilter}
                  onChange={(e) => setBuildingFilter(e.target.value)}
                  className="min-w-[180px] rounded-lg bg-background"
                >
                  <NativeSelectOption value="all">
                    All buildings ({buildingsForCity.length})
                  </NativeSelectOption>
                  {buildingsForCity.map((building) => (
                    <NativeSelectOption key={building.buildingKey} value={building.buildingKey}>
                      {building.buildingName} ({building.rooms.length})
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {selectedAdminPersona?.claims.team ? (
                <Badge variant="outline" className="hidden gap-1 font-mono text-[11px] sm:inline-flex">
                  <CalendarIcon className="size-3" aria-hidden="true" />
                  <span>{selectedAdminPersona.claims.team}</span>
                </Badge>
              ) : null}

              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isLoadingServerData || !backendConnected}
                onClick={() => void handleRefreshAll()}
              >
                <RefreshIcon
                  className={cn("size-3.5", isLoadingServerData && "animate-spin")}
                  aria-hidden="true"
                />
                <span>{isLoadingServerData ? "Refreshing…" : "Refresh"}</span>
              </Button>

              <Button
                type="button"
                variant="brand"
                size="sm"
                disabled={
                  replanningDay ||
                  !backendConnected ||
                  !selectedAdminActor ||
                  isEmptyScopedFilter
                }
                title={
                  isEmptyScopedFilter
                    ? "No units match the current city/building filter"
                    : undefined
                }
                onClick={() => void handleReplanDay()}
              >
                {replanningDay ? (
                  <Loader2Icon className="size-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <SparklesIcon className="size-3.5" aria-hidden="true" />
                )}
                <span>{replanningDay ? "Replanning…" : "Replan Day"}</span>
              </Button>
            </div>
          </div>
        </section>

        {/* Inline Replan Needs-Review Notice (HTTP 200 with needs_review run status) */}
        {activeReviewNotice ? (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/40 bg-warning-muted/70 px-4 py-3 text-xs text-foreground"
          >
            <div className="flex items-start gap-2">
              <TriangleAlertIcon
                className="mt-0.5 size-4 shrink-0 text-warning"
                aria-hidden="true"
              />
              <div>
                <p className="font-semibold text-title">
                  Replan needs review — plan not applied
                </p>
                <p className="mt-0.5 text-muted-foreground">{activeReviewNotice}</p>
              </div>
            </div>
            {replanReviewNotice ? (
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={() => setReplanReviewNotice(null)}
              >
                Dismiss
              </Button>
            ) : null}
          </div>
        ) : null}

        {/* Inline Replan Error Alert */}
        {replanError ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-destructive-muted px-4 py-3 text-xs text-destructive"
          >
            <div className="flex items-start gap-2">
              <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <div>
                <p className="font-semibold">Replan request failed</p>
                <p className="mt-0.5">{replanError}</p>
              </div>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => setReplanError(null)}
            >
              Dismiss
            </Button>
          </div>
        ) : null}

        {/* Graceful Server Endpoint Error Banners with Retry */}
        {backendConnected && endpointErrors.length > 0 ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive-muted px-4 py-3 text-xs text-destructive"
          >
            <div className="space-y-1">
              <div className="flex items-center gap-2 font-semibold">
                <TriangleAlertIcon className="size-4 shrink-0" aria-hidden="true" />
                <span>Some live server data could not be loaded</span>
              </div>
              <ul className="list-disc space-y-0.5 pl-5">
                {endpointErrors.map((err) => (
                  <li key={err.source}>
                    <span className="font-medium">{err.source}:</span> {err.message}
                  </li>
                ))}
              </ul>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isLoadingServerData}
              onClick={() => void handleRefreshAll()}
            >
              <RefreshIcon
                className={cn("size-3.5", isLoadingServerData && "animate-spin")}
                aria-hidden="true"
              />
              <span>Retry</span>
            </Button>
          </div>
        ) : null}

        {/* Active Tab Content */}
        {activeTab === "planner" ? (
          <div
            role="tabpanel"
            id="day-planner-panel-planner"
            aria-labelledby="day-planner-tab-planner"
            className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_360px]"
          >
            <div className="min-w-0 space-y-4">
              {backendConnected && isLoadingServerData && !plan ? (
                <div className="flex items-center gap-2 rounded-xl border border-dashed border-border bg-panel/40 px-4 py-4 text-xs text-muted-foreground">
                  <Loader2Icon className="size-4 animate-spin" aria-hidden="true" />
                  <span>Loading authoritative day plan from server…</span>
                </div>
              ) : null}

              <DayPlannerBuildingGrid
                buildings={filteredBuildings}
                asOfLabel={asOfLabel}
                confirmingReservationId={confirmingReservationId}
                confirmErrorByReservation={confirmErrorByReservation}
                queuedCheckoutReservationIds={effectiveQueuedCheckoutReservationIds}
                onConfirmDeparture={(reservationId, unitId) => {
                  void handleConfirmDeparture(reservationId, unitId)
                }}
                onSelectCase={(caseId) => setSelectedCaseId(caseId)}
                onSelectUnitReplan={(unitId) => {
                  void handleReplanUnit(unitId)
                }}
                replanningUnitId={replanningUnitId}
              />
            </div>

            <div className="min-w-0">
              <DayPlannerWorkerRail
                workers={filteredWorkers}
                runs={planRuns}
                asOf={plan?.as_of ?? null}
                loading={isLoadingServerData && !plan}
              />
            </div>
          </div>
        ) : null}

        {activeTab === "work" ? (
          <div
            role="tabpanel"
            id="day-planner-panel-work"
            aria-labelledby="day-planner-tab-work"
            className="space-y-4"
          >
            {selectedAdminActor ? (
              <div aria-label="Assignment review and operating lessons">
                <OperatingLessons
                  key={selectedAdminActor.sub}
                  actor={selectedAdminActor}
                  tickets={serverTickets}
                  onRefresh={() => {
                    void handleRefreshAll()
                  }}
                />
              </div>
            ) : null}
            <ServerWorkInbox
              adminPersonas={adminPersonas}
              standaloneHandovers={standaloneHandovers}
              teamDecisions={teamDecisions}
              openServerTickets={openServerTickets}
              loading={isLoadingServerData && serverTickets.length === 0}
              loadError={ticketsError}
              onRefresh={handleRefreshAll}
              onCompleteHandover={handleCompleteStandaloneHandover}
              onDecideTicket={handleDecideTicket}
            />
          </div>
        ) : null}

        {activeTab === "intake" ? (
          <div
            role="tabpanel"
            id="day-planner-panel-intake"
            aria-labelledby="day-planner-tab-intake"
          >
            <OperationalIntakePanel
              adminPersonas={adminPersonas}
              selectedActor={selectedAdminActor}
              events={serverEvents}
              loading={isLoadingServerData && serverEvents.length === 0}
              loadError={eventsError}
              onRefresh={handleRefreshAll}
              onEventMutated={handleEventMutated}
            />
          </div>
        ) : null}

        {/* Subtle footer status bar */}
        {backendConnected && selectedAdminPersona ? (
          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border/50 pt-3 text-[11px] text-faint">
            <span className="inline-flex items-center gap-1.5">
              <CircleCheckIcon className="size-3.5 text-success" aria-hidden="true" />
              <span>
                Connected to live operations server · Acting as{" "}
                <strong className="font-medium text-muted-foreground">
                  {selectedAdminPersona.label}
                </strong>
              </span>
            </span>
            <span className="font-mono tabular-nums">
              {plan?.items.length ?? 0} plan items · {openServerTickets.length} open tickets ·{" "}
              {intakeEventCount} intake events
            </span>
          </footer>
        ) : null}
      </main>

      <TaskDetailSheet
        activeCase={selectedCase}
        onOpenChange={(open) => {
          if (!open) setSelectedCaseId(null)
        }}
      />
    </div>
  )
}
