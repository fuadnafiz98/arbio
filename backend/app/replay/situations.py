import argparse
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, ValidationError

from app.clock import SimulatedClock, as_utc
from app.settings import Settings
from app.tracing import langfuse_client, trace_operation

PackEventKind = Literal[
    "guest_message",
    "email",
    "phone_call",
    "device_event",
    "cleaning",
    "technician_note",
    "partner_update",
    "automation",
    "arrival",
    "checkout",
    "new_booking",
    "outside_world",
    "review",
]


class Snapshot(BaseModel):
    organisation_id: UUID = Field(alias="organisationId")
    snapshot_at: AwareDatetime = Field(alias="snapshotAt")
    timezone: ZoneInfo
    counts: dict[str, int | dict[str, int]]


class PackEvent(BaseModel):
    at: AwareDatetime
    kind: PackEventKind
    by: str
    text: str = Field(repr=False)
    refs: dict[str, str | list[str]]

    @property
    def conditional(self) -> bool:
        # The pack encodes conditions as an "If ..." prefix on the event's text.
        return self.text.lstrip().casefold().startswith("if ")


class Situation(BaseModel):
    id: str
    title: str
    what_is_going_on: str = Field(alias="whatIsGoingOn")
    refs: dict[str, str | list[str]]
    events: list[PackEvent] = Field(alias="whatCanStillHappen")


class ScheduledEvent(PackEvent):
    situation_id: str
    position: int

    @property
    def dedupe_key(self) -> str:
        return f"{self.situation_id}:{self.position}"


class Timeline(BaseModel):
    snapshot: Snapshot
    events: tuple[ScheduledEvent, ...]

    def between(self, after: datetime, through: datetime) -> tuple[ScheduledEvent, ...]:
        start, end = as_utc(after), as_utc(through)
        if end < start:
            raise ValueError("Replay window ends before it starts")
        return tuple(event for event in self.events if start < event.at <= end)


def read_situations(pack_dir: Path) -> list[Situation]:
    return TypeAdapter(list[Situation]).validate_json((pack_dir / "situations.json").read_bytes())


def read_timeline(pack_dir: Path) -> Timeline:
    snapshot = Snapshot.model_validate_json((pack_dir / "_meta.json").read_bytes())
    situations = read_situations(pack_dir)
    if len(situations) != snapshot.counts.get("situations.json"):
        raise ValueError("Situation count differs from _meta.json")
    if len({s.id for s in situations}) != len(situations):
        raise ValueError("Duplicate situation id in the pack")

    events = [
        ScheduledEvent(**event.model_dump(), situation_id=situation.id, position=position)
        for situation in situations
        for position, event in enumerate(situation.events, start=1)
    ]
    if any(event.at <= snapshot.snapshot_at for event in events):
        raise ValueError("Replay events must occur after the snapshot")
    events.sort(key=lambda event: (event.at, event.situation_id, event.position))
    return Timeline(snapshot=snapshot, events=tuple(events))


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview the pack's scheduled replay events.")
    parser.add_argument("pack_dir", type=Path, help="Directory containing _meta.json")
    parser.add_argument("--situation", help="Show one situation, for example S04")
    parser.add_argument("--until", type=datetime.fromisoformat, help="ISO timestamp with offset")
    args = parser.parse_args()
    try:
        with langfuse_client(Settings()) as tracer, trace_operation(tracer, "replay.load") as trace:
            timeline = read_timeline(args.pack_dir)
            trace.update(
                events=len(timeline.events), conditional=sum(e.conditional for e in timeline.events)
            )
        snapshot = timeline.snapshot
        clock = SimulatedClock(snapshot.snapshot_at)
        if args.situation and not any(e.situation_id == args.situation for e in timeline.events):
            parser.error("Unknown situation or situation without scheduled events")
        end = timeline.events[-1].at if timeline.events else snapshot.snapshot_at
        clock.advance(args.until or end)
        events = timeline.between(snapshot.snapshot_at, clock.now())
    except ValidationError as exc:
        problem = exc.errors(include_input=False, include_context=False)[0]
        field = ".".join(map(str, problem["loc"])) or "document"
        parser.error(f"Invalid pack field {field} ({problem['type']})")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    selected = [e for e in events if not args.situation or e.situation_id == args.situation]
    conditional = sum(event.conditional for event in selected)
    print(
        f"Snapshot {snapshot.snapshot_at.isoformat()} | {len(selected)} scheduled events "
        f"({conditional} conditional)"
    )
    for event in selected:
        at = event.at.astimezone(snapshot.timezone).isoformat()
        condition = " (conditional)" if event.conditional else ""
        print(f"{at}  {event.dedupe_key}  {event.kind}{condition}")


if __name__ == "__main__":
    main()
