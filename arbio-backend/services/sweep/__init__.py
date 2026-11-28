from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Protocol

from packages.domain.models import utc_now_iso

FindingSeverity = Literal["critical", "high", "medium", "low"]
FindingKind = Literal[
    "low_battery_lock",
    "reused_keybox_hash",
    "overlapping_reservations",
]


@dataclass(frozen=True)
class SweepFinding:
    """Single deterministic anomaly detected by Baton's Sweep engine."""

    finding_id: str
    rule_code: str
    kind: FindingKind
    severity: FindingSeverity
    title: str
    summary: str
    unit_resource_ids: list[str] = field(default_factory=list)
    reservation_resource_ids: list[str] = field(default_factory=list)
    resource_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    detected_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class SweepReport:
    """Summary report produced by a deterministic Sweep run."""

    ran_at: str
    findings: list[SweepFinding] = field(default_factory=list)
    counts_by_kind: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ranAt": self.ran_at,
            "totalFindings": len(self.findings),
            "countsByKind": dict(self.counts_by_kind),
            "findings": [
                {
                    "findingId": f.finding_id,
                    "ruleCode": f.rule_code,
                    "kind": f.kind,
                    "severity": f.severity,
                    "title": f.title,
                    "summary": f.summary,
                    "unitResourceIds": list(f.unit_resource_ids),
                    "reservationResourceIds": list(f.reservation_resource_ids),
                    "resourceIds": list(f.resource_ids),
                    "metadata": dict(f.metadata),
                    "detectedAt": f.detected_at,
                }
                for f in self.findings
            ],
        }


class SweepServicePort(Protocol):
    """Milestone 2 port for the full 16-Join Sweep (F01-F28) + Decision 1 triage."""

    async def run_full_sweep(self, repo: Any) -> SweepReport: ...


def _extract_collection(repo: Any, method_name: str, attr_name: str) -> list[Any]:
    import inspect

    # Prefer direct in-memory store on BatonRepository so synchronous run_quick_sweep(repo) works cleanly
    store = getattr(repo, "store", None)
    if store is not None:
        raw_store = getattr(store, attr_name, None)
        if isinstance(raw_store, dict):
            return list(raw_store.values())
        if isinstance(raw_store, (list, tuple)):
            return list(raw_store)

    fn = getattr(repo, method_name, None)
    if callable(fn) and not inspect.iscoroutinefunction(fn):
        res = fn()
        if not inspect.isawaitable(res):
            if isinstance(res, dict):
                return list(res.values())
            if isinstance(res, (list, tuple)):
                return list(res)

    raw = getattr(repo, attr_name, None)
    if isinstance(raw, dict):
        return list(raw.values())
    if isinstance(raw, (list, tuple)):
        return list(raw)
    return []


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _get_field(obj: Any, snake: str, camel: str | None = None, default: Any = None) -> Any:
    if isinstance(obj, dict):
        if snake in obj:
            return obj[snake]
        if camel and camel in obj:
            return obj[camel]
        return default
    if hasattr(obj, snake):
        return getattr(obj, snake)
    if camel and hasattr(obj, camel):
        return getattr(obj, camel)
    return default


def run_quick_sweep(repo: Any, *, battery_threshold: int = 15) -> SweepReport:
    """Deterministic Milestone 1/2 quick sweep over current operational state.

    Detects:
      (a) Low-battery smart locks (``battery_level <= 15%``, e.g. Studio 11 ``sml-a8eb8ee4c426`` at 9%).
      (b) Reused keybox code hashes across multiple units (T08: ``unt-01c572fed84c`` & ``unt-467bd4d4d64f``).
          NEVER exposes raw credential values — inspects SHA-256 ``secret_hash`` only (Hard Rule 3).
      (c) Overlapping active reservations on the same unit using half-open ``[arrival, departure)``
          intervals (T02: ``rsv-e4c67947410e`` x ``rsv-35d51096e409``).
    """
    ran_at = utc_now_iso()
    findings: list[SweepFinding] = []

    # (a) Low-battery smart locks (F03 / J03)
    locks = _extract_collection(repo, "list_smart_locks", "smart_locks")
    for lock in locks:
        battery = _get_field(lock, "battery_level", "batteryLevel")
        if battery is not None and int(battery) <= battery_threshold:
            lock_id = str(_get_field(lock, "resource_id", "resourceId", ""))
            unit_id = _get_field(lock, "unit_resource_id", "unitResourceId")
            name = str(_get_field(lock, "name", default=lock_id))
            severity: FindingSeverity = "critical" if int(battery) <= 10 else "high"
            findings.append(
                SweepFinding(
                    finding_id=f"swp:low_battery:{lock_id}",
                    rule_code="J03",
                    kind="low_battery_lock",
                    severity=severity,
                    title=f"Low smart-lock battery on {name} ({battery}%)",
                    summary=(
                        f"Smart lock {name} ({lock_id}) is at {battery}% battery "
                        f"(threshold <= {battery_threshold}%). Risk of guest lockout; "
                        "verify vaulted backup keybox readiness and schedule battery replacement."
                    ),
                    unit_resource_ids=[str(unit_id)] if unit_id else [],
                    resource_ids=[lock_id],
                    metadata={
                        "batteryLevel": int(battery),
                        "lockStatus": _get_field(lock, "status", default="unknown"),
                        "provider": _get_field(lock, "provider", default="unknown"),
                    },
                    detected_at=ran_at,
                )
            )

    # (b) Reused keybox code hashes across multiple reservations or units (T08 / J09)
    vault_creds = _extract_collection(repo, "list_vault_credentials", "vault_credentials")
    by_hash: dict[str, list[Any]] = defaultdict(list)
    for cred in vault_creds:
        kind = str(_get_field(cred, "kind", default=""))
        status = str(_get_field(cred, "status", default="active")).lower()
        secret_hash = str(_get_field(cred, "secret_hash", "secretHash", "")).strip()
        if kind == "keybox" and status == "active" and secret_hash:
            by_hash[secret_hash].append(cred)

    for secret_hash, group in by_hash.items():
        distinct_units = sorted(
            {
                str(_get_field(c, "resource_id", "resourceId", ""))
                for c in group
                if _get_field(c, "resource_id", "resourceId")
            }
        )
        distinct_rsvs = sorted(
            {
                str(_get_field(c, "reservation_resource_id", "reservationResourceId", ""))
                for c in group
                if _get_field(c, "reservation_resource_id", "reservationResourceId")
            }
        )
        if len(distinct_units) > 1 or len(distinct_rsvs) > 1:
            handles = sorted(
                {str(_get_field(c, "vault_handle", "vaultHandle", "")) for c in group}
            )
            short_hash = secret_hash[:12]
            scope_desc = (
                f"{len(distinct_units)} units"
                if len(distinct_units) > 1
                else f"{len(distinct_rsvs)} reservations on {', '.join(distinct_units)}"
            )
            findings.append(
                SweepFinding(
                    finding_id=f"swp:reused_keybox:{short_hash}",
                    rule_code="J09",
                    kind="reused_keybox_hash",
                    severity="high",
                    title=f"Reused static keybox credential hash across {scope_desc}",
                    summary=(
                        f"Keybox hash ({short_hash}...) is reused across {scope_desc}. "
                        "Rotate the static keybox code between stays to prevent unauthorized "
                        "re-entry (Hard Rule 3 / T08)."
                    ),
                    unit_resource_ids=distinct_units,
                    reservation_resource_ids=distinct_rsvs,
                    resource_ids=handles,
                    metadata={
                        "secretHashPrefix": short_hash,
                        "vaultHandles": handles,
                        "unitCount": len(distinct_units),
                        "reservationCount": len(distinct_rsvs),
                    },
                    detected_at=ran_at,
                )
            )

    # (c) Overlapping active reservations on the same unit (T02 / J04)
    reservations = _extract_collection(repo, "list_reservations", "reservations")
    by_unit: dict[str, list[tuple[date, date, str, Any]]] = defaultdict(list)
    inactive_states = {"cancelled", "canceled", "declined", "expired", "void"}
    for rsv in reservations:
        state = str(_get_field(rsv, "lifecycle_state", "lifecycleState", "confirmed")).lower()
        if state in inactive_states:
            continue
        unit_id = str(_get_field(rsv, "unit_resource_id", "unitResourceId", ""))
        rsv_id = str(_get_field(rsv, "resource_id", "resourceId", ""))
        arr = _parse_iso_date(_get_field(rsv, "arrival_date", "arrivalDate"))
        dep = _parse_iso_date(_get_field(rsv, "departure_date", "departureDate"))
        if unit_id and rsv_id and arr and dep and dep > arr:
            by_unit[unit_id].append((arr, dep, rsv_id, rsv))

    for unit_id, stays in by_unit.items():
        stays.sort(key=lambda item: (item[0], item[1], item[2]))
        for idx in range(len(stays)):
            arr_a, dep_a, id_a, _ = stays[idx]
            for jdx in range(idx + 1, len(stays)):
                arr_b, dep_b, id_b, _ = stays[jdx]
                # Half-open [arr, dep) overlap check: arr_b < dep_a (since sorted by arr)
                if arr_b < dep_a:
                    overlap_start = max(arr_a, arr_b)
                    overlap_end = min(dep_a, dep_b)
                    pair = sorted([id_a, id_b])
                    findings.append(
                        SweepFinding(
                            finding_id=f"swp:overlap:{unit_id}:{pair[0]}:{pair[1]}",
                            rule_code="J04",
                            kind="overlapping_reservations",
                            severity="critical",
                            title=f"Double-booked unit {unit_id}: {pair[0]} x {pair[1]}",
                            summary=(
                                f"Reservations {pair[0]} ({arr_a.isoformat()}..{dep_a.isoformat()}) "
                                f"and {pair[1]} ({arr_b.isoformat()}..{dep_b.isoformat()}) overlap "
                                f"on {unit_id} from {overlap_start.isoformat()} to "
                                f"{overlap_end.isoformat()} (T02)."
                            ),
                            unit_resource_ids=[unit_id],
                            reservation_resource_ids=pair,
                            resource_ids=pair,
                            metadata={
                                "overlapStart": overlap_start.isoformat(),
                                "overlapEnd": overlap_end.isoformat(),
                                "overlapNights": (overlap_end - overlap_start).days,
                            },
                            detected_at=ran_at,
                        )
                    )
                else:
                    break

    counts: dict[str, int] = defaultdict(int)
    for f in findings:
        counts[f.kind] += 1

    return SweepReport(
        ran_at=ran_at,
        findings=findings,
        counts_by_kind=dict(counts),
    )


__all__ = [
    "FindingKind",
    "FindingSeverity",
    "SweepFinding",
    "SweepReport",
    "SweepServicePort",
    "run_quick_sweep",
]
