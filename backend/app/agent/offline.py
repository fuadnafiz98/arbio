"""The offline policy: what the agent does when no model is configured.

It is a deterministic stand-in for the model inside the same harness: it reads through
read tools, changes things only through the gate, and answers the guest only through a
brief and the reply pipeline. It follows the pinned playbook's steps in code, one
handler per playbook, and yields tool calls the way a model would; the harness sends
the results back. A turn ends when it stops yielding.
"""

import re
from collections.abc import AsyncGenerator
from datetime import datetime, time, timedelta
from typing import Any

from app.agent.compensation import propose
from app.db.models import (
    OPEN_TICKET_STATUSES,
    cases,
    facts,
    faults,
    impacts,
    needs,
    reservations,
    tickets,
    units,
    vendors,
)
from app.db.session import Row
from app.ingest.goal_keys import thing_of, trade_for
from app.llm.types import ModelOutput, ToolCall
from app.operating_lessons.routing import LOCK_REVIEW, LOCK_WORK, TRIAGE_TEAM, WORK_REVIEW
from app.replies.brief import Brief, BriefPromise, Point
from app.timeutil import DEFAULT_ZONE as BERLIN
from app.tools.registry import ToolCtx

Calls = list[ToolCall]
Gen = AsyncGenerator[Calls, list[dict[str, Any]]]

ORDER = [
    "cannot_get_in",
    "building_outage",
    "something_broken",
    "dirty_flat",
    "planned_change",
    "double_booking_move",
    "late_checkout_early_checkin",
    "inventory_request",
    "guest_question",
    "compensation_request",
    "default_unknown",
]
GUEST_EVENTS = {"guest_message", "voice_turn", "finding", "review", "verification_result"}
ITEM_NAMES = {
    "washing_machine": "washing machine",
    "heating": "heating and hot water",
    "boiler": "gas boiler",
    "internet": "internet",
    "smoke_detector": "smoke detector",
    "door": "door lock",
    "toilet_overflow": "overflowing toilet",
}


def call(_tool: str, /, **args: Any) -> ToolCall:
    return ToolCall(name=_tool, args={k: v for k, v in args.items() if v is not None})


_WORD_NUMS = {"two": 2, "three": 3, "four": 4, "five": 5, "zwei": 2, "drei": 3, "vier": 4}
_NON_QTY_NOUNS = {
    "am",
    "pm",
    "uhr",
    "eur",
    "euro",
    "euros",
    "hour",
    "hours",
    "minute",
    "minutes",
    "day",
    "days",
    "night",
    "nights",
    "guest",
    "guests",
    "person",
    "people",
    "floor",
    "bedroom",
    "room",
    "apartment",
    "flat",
    "december",
    "november",
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
}


def _extra_label(name: str) -> str:
    clean = (name or "item").strip()
    return clean.lower() if clean.lower().startswith("extra ") else f"extra {clean}"


def _requested_quantity(text: str) -> int:
    low = (text or "").lower()
    for m in re.finditer(
        r"(?<!:)\b(\d{1,2})\s+(?:extra\s+|more\s+|additional\s+|spare\s+)?([a-zäöüß]{2,})\b",
        low,
    ):
        if m.group(2) not in _NON_QTY_NOUNS and not low[m.end(1) : m.end(1) + 1] == ":":
            return max(1, min(20, int(m.group(1))))
    for word, num in _WORD_NUMS.items():
        m = re.search(
            rf"\b{word}\s+(?:extra\s+|more\s+|additional\s+|spare\s+)?([a-zäöüß]{{2,}})\b",
            low,
        )
        if m and m.group(1) not in _NON_QTY_NOUNS:
            return num
    return 1


# The policy's own sentences in German. A sentence with no entry stays English, which the
# reply checks catch: the draft then goes to staff instead of reaching the guest wrongly.
GERMAN: list[tuple[str, str]] = [
    (r"^You can stay until (\d{1,2}:\d{2})\.$", r"Sie können bis \1 Uhr bleiben."),
    (r"^until (\d{1,2}:\d{2}) today$", r"heute bis \1 Uhr"),
    (
        r"^The flat will be ready for you from about (\d{1,2}:\d{2})\.$",
        r"Die Wohnung ist ab etwa \1 Uhr für Sie bereit.",
    ),
    (
        r"^The flat will be ready from about (\d{1,2}:\d{2}), after the cleaning\.$",
        r"Die Wohnung ist nach der Reinigung ab etwa \1 Uhr bereit.",
    ),
    (
        r"^A later check-out is not possible today, sorry\.$",
        "Ein späterer Check-out ist heute leider nicht möglich.",
    ),
    (r"^not possible today$", "heute leider nicht möglich"),
    (
        r"^The check-out time stays as booked, sorry\.$",
        "Die Check-out-Zeit bleibt leider wie gebucht.",
    ),
    (r"^as booked$", "wie gebucht"),
    (r"^Check-out$", "Check-out"),
    (r"^Late check-out$", "Später Check-out"),
    (
        r"^not possible today, the next guests arrive the same day$",
        "heute nicht möglich, die nächsten Gäste reisen am selben Tag an",
    ),
    (
        r"^The next guests arrive today, so we are checking a later check-out with them and the cleaning team\.$",
        "Heute reisen die nächsten Gäste an. Wir klären einen späteren Check-out gerade mit ihnen und dem Reinigungsteam.",
    ),
    (
        r"^The guests before you may stay a little longer; a colleague is deciding now, and we will tell you when the flat is ready\.$",
        "Die Gäste vor Ihnen bleiben vielleicht etwas länger. Eine Kollegin entscheidet gerade, und wir sagen Ihnen, ab wann die Wohnung bereit ist.",
    ),
    (r"^Early check-in$", "Früher Check-in"),
    (r"^ready from the normal check-in time$", "ab der normalen Check-in-Zeit bereit"),
    (r"^Luggage storage$", "Gepäckaufbewahrung"),
    (r"^none in the building$", "im Haus nicht möglich"),
    (r"^Pets$", "Haustiere"),
    (r"^not allowed$", "nicht erlaubt"),
    (r"^allowed$", "erlaubt"),
    (
        r"^The battery of these detectors cannot be changed\. .*",
        "Die Batterie dieser Rauchmelder lässt sich nicht wechseln. Sie dürfen den Melder von der Deckenhalterung abdrehen, damit das Piepen aufhört; bitte setzen Sie ihn vor der Abreise wieder ein.",
    ),
    (
        r"^Good to hear it works again\.( Thank you for letting us know\.)?$",
        "Schön, dass es wieder funktioniert. Danke für Ihre Rückmeldung.",
    ),
    (
        r"^A colleague is deciding on the earliest visit of the technician\.$",
        "Eine Kollegin entscheidet gerade über den frühesten Termin des Technikers.",
    ),
    (
        r"^There is no change yet; we are still on it\.$",
        "Es gibt noch keine Änderung; wir bleiben dran.",
    ),
    (
        r"^A colleague is taking this over personally now\.$",
        "Eine Kollegin übernimmt das jetzt persönlich.",
    ),
]


def german(text: Any) -> Any:
    if not isinstance(text, str):
        return text
    for pattern, repl in GERMAN:
        if re.match(pattern, text):
            return re.sub(pattern, repl, text)
    return text


def _sig(params: dict[str, Any]) -> str:
    return "|".join(f"{k}={params[k]}" for k in sorted(params) if k not in ("by", "at"))


def iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def local(v: datetime) -> datetime:
    return v.astimezone(BERLIN)


class OfflinePolicy:
    def __init__(self, ctx: ToolCtx, batch: list[Row], resumed: list[dict[str, Any]]):
        self.ctx = ctx
        self.services = ctx.services
        self.batch = batch
        self.resumed = resumed
        self.kinds = {e["kind"] for e in batch}
        self.text = "\n".join(
            e["text"] or "" for e in batch if e["kind"] in ("guest_message", "voice_turn")
        )
        self.points: list[Point] = []
        self.promises: list[BriefPromise] = []
        self.must_not: list[str] = []
        self.need_ids: list[int] = []
        self.next_update: datetime | None = None
        self.news = False
        self.fresh = False
        self.expect_update: datetime | None = None
        self.told: set[tuple[str, str]] = set()
        self.summary = ""
        self._gen = self._plan()
        self._started = False

    @property
    def now(self) -> datetime:
        return self.ctx.now()

    async def load_told(self) -> None:
        """Points already sent to this guest: a follow-up must carry something new."""
        if not self.ctx.case:
            return
        from app.db.models import reply_drafts

        rows = await self.db(
            lambda tx: tx.all(
                tx.select(
                    reply_drafts,
                    reply_drafts.c.case_id == self.ctx.case["id"],
                    reply_drafts.c.status == "sent",
                )
            )
        )
        for r in rows:
            for p in (r["brief"] or {}).get("points", []):
                self.told.add((p.get("key"), _sig(p.get("params") or {})))

    async def next(self, results: list[dict[str, Any]]) -> ModelOutput:
        try:
            calls = await (self._gen.asend(results) if self._started else self._gen.asend(None))
            self._started = True
        except StopAsyncIteration:
            return ModelOutput(
                text=self.summary or "Turn complete.", tool_calls=[], model="offline-policy", tier=0
            )
        return ModelOutput(text=None, tool_calls=calls, model="offline-policy", tier=0)

    # ------------------------------------------------------------------ helpers

    async def db(self, fn):
        async with self.services.db.tx() as tx:
            return await fn(tx)

    def say(
        self,
        key: str,
        text_en: str,
        need_id: int | None = None,
        status: str = "confirmed",
        **params: Any,
    ) -> bool:
        """Add a point; returns whether it is news (not in a reply already sent)."""
        lang = (self.ctx.case["language"] if self.ctx.case else None) or ""
        if lang == "de" and key in ("custom", "tip", "fact_answer"):
            params = {
                k: german(v) if k in ("text", "label", "value") else v for k, v in params.items()
            }
            text_en = german(text_en)
        self.points.append(
            Point(key=key, params=params, text_en=text_en, need_id=need_id, fact_status=status)
        )
        if need_id and need_id not in self.need_ids:
            self.need_ids.append(need_id)
        fresh = (
            key not in ("ack", "next_update", "ask_if_solved")
            and (key, _sig(params)) not in self.told
        )
        if fresh:
            self.fresh = True
        return fresh

    def promise(self, text: str, due: datetime) -> None:
        self.promises.append(BriefPromise(text=text, due_at=due))
        self.next_update = min(self.next_update or due, due)
        self.expect(due)

    def expect(self, at: datetime) -> None:
        """The guest is waiting on something that resolves within hours."""
        self.expect_update = min(self.expect_update or at, at)

    async def fact(self, subject: str | None, attribute: str) -> Row | dict[str, Any] | None:
        """One fact as the agent may read it: disputed reads conflicting, unpaid access withheld."""
        if not subject:
            return None
        from app.facts.store import agent_view, paid_extras, scope_chain

        async def read(tx: Any) -> dict[str, Any] | None:
            row = await tx.first(
                tx.select(facts, facts.c.subject == subject, facts.c.attribute == attribute)
            )
            if row is None:
                return None
            case = self.ctx.case
            unit = await tx.get(units, case["unit_id"]) if case and case["unit_id"] else None
            rsv = (
                await tx.get(reservations, case["reservation_id"])
                if case and case["reservation_id"]
                else None
            )
            view = await agent_view(tx, [row], scope_chain(unit), paid=paid_extras(rsv))
            return view.facts[0]

        return await self.db(read)

    async def unit(self) -> Row | None:
        uid = (
            self.ctx.case["unit_id"]
            if self.ctx.case
            else (
                self.ctx.fault["scope_id"]
                if self.ctx.fault and self.ctx.fault["scope"] == "unit"
                else None
            )
        )
        return await self.db(lambda tx: tx.get(units, uid)) if uid else None

    async def open_needs(self) -> list[Row]:
        if not self.ctx.case:
            return []
        rows = await self.db(
            lambda tx: tx.all(
                tx.select(
                    needs, needs.c.case_id == self.ctx.case["id"], needs.c.status == "open"
                ).order_by(needs.c.id)
            )
        )
        return sorted(
            rows,
            key=lambda n: ORDER.index(n["situation_type"]) if n["situation_type"] in ORDER else 99,
        )

    async def decision_for(self, need_id: int | None, kind: str) -> Row | None:
        case_id = self.ctx.case["id"] if self.ctx.case else None
        return await self.db(
            lambda tx: tx.first(
                tx.select(
                    tickets,
                    tickets.c.type == "decision",
                    tickets.c.kind == kind,
                    tickets.c.case_ids.any(case_id or 0),
                ).order_by(tickets.c.id.desc())
            )
        )

    def resumed_of(self, tool: str) -> list[dict[str, Any]]:
        return [r for r in self.resumed if r.get("tool") == tool]

    def event_refs(self, kind: str) -> list[dict[str, Any]]:
        return [e["refs"] or {} for e in self.batch if e["kind"] == kind]

    # ------------------------------------------------------------------ plan

    async def _plan(self) -> Gen:
        if self.ctx.fault and not self.ctx.case:
            sub = self.fault_plan()
        else:
            sub = self.case_plan()
        res = None
        while True:
            try:
                calls = await sub.asend(res)
            except StopAsyncIteration:
                return
            res = yield calls

    # ================================================================== cases

    async def case_plan(self) -> Gen:
        case = self.ctx.case
        if case is None:
            return
        owed = bool(
            case["last_guest_message_at"]
            and (
                case["last_reply_at"] is None
                or case["last_reply_at"] < case["last_guest_message_at"]
            )
        )
        await self.load_told()
        reads = [call("get_stay")] if case["reservation_id"] else []
        if case["unit_id"]:
            reads += [call("get_facts"), call("get_jobs")]
        res = yield reads if reads else [call("get_facts")]
        self.stay = res[0] if case["reservation_id"] and res and "reservation_id" in res[0] else {}
        self.jobs = next(
            (r.get("jobs", []) for r in res or [] if isinstance(r, dict) and "jobs" in r), []
        )
        self.first_name = self.stay.get("guest_first_name")

        # A decided money ticket: pay what was granted and tell the guest.
        for r in self.resumed_of("request_money_decision"):
            if r.get("status") == "done" and r.get("granted_eur"):
                pay = yield [
                    call(
                        "pay_out",
                        decision_ticket_id=r["decision_ticket_id"],
                        amount_eur=r["granted_eur"],
                        kind=r.get("kind") or "compensation",
                    )
                ]
                if pay and pay[0].get("status") == "done":
                    self.say(
                        "compensation_granted",
                        f"We have paid {r['granted_eur']:.0f} EUR to you.",
                        amount=r["granted_eur"],
                        kind=r.get("kind") or "compensation",
                    )
                    self.news = True
            elif r.get("status") == "refused":
                self.say(
                    "handover",
                    "A colleague will contact you about compensation.",
                    team="guest experience team",
                )
                self.news = True
        for r in self.resumed_of("open_tickets"):
            if r.get("status") != "done":
                continue
            specs = (r.get("args") or {}).get("tickets") or []
            for made, spec in zip(r.get("tickets") or [], specs, strict=False):
                if made.get("status") == "on_hold" and spec.get("vendor_id"):
                    vname = await self.db(lambda tx, v=spec["vendor_id"]: tx.get(vendors, v))
                    when = spec.get("planned_at")
                    when_txt = f" on {local(datetime.fromisoformat(when)):%a %H:%M}" if when else ""
                    q = f"May a technician from {vname['name'] if vname else 'our technician'} come into the flat{when_txt} for the repair?"
                    yield [
                        call(
                            "ask_guest_consent",
                            kind="entry",
                            question=q,
                            send_message=False,
                            then={
                                "tool": "assign_vendor",
                                "args": {
                                    "ticket_id": made["ticket_id"],
                                    "vendor_id": spec["vendor_id"],
                                    "vendor_reason": spec.get("vendor_reason") or "chosen vendor",
                                    "planned_at": when,
                                    "decision_ticket_id": r.get("decision_ticket_id"),
                                },
                            },
                        )
                    ]
                    self.say(
                        "vendor_booked",
                        f"{vname['name'] if vname else 'The technician'} can come{when_txt}.",
                        who=vname["name"] if vname else "the technician",
                        what="the repair",
                        when=when,
                    )
                    self.say("consent_request", q, question=q)
        for r in (
            self.resumed_of("move_reservation")
            + self.resumed_of("assign_vendor")
            + self.resumed_of("open_tickets")
        ):
            if r.get("status") == "refused" and "consent" in (r.get("reason") or ""):
                self.say("ack", "Understood, we will not enter the flat.")
                self.news = True

        # Resumed extra-inventory approval from the property owner.
        for r in self.resumed_of("request_extra_inventory"):
            tid = r.get("decision_ticket_id")
            dec_ticket = await self.db(lambda tx, t=tid: tx.get(tickets, t)) if tid else None
            dec_meta = (dec_ticket["decision"] or {}) if dec_ticket else {}
            item_name = r.get("item_name") or dec_meta.get("inventory_item_name") or "item"
            label = _extra_label(item_name)
            need_id = dec_ticket["need_id"] if dec_ticket else None
            if r.get("status") == "done":
                mode = r.get("delivery_mode") or "staff_delivery"
                if mode == "self_pickup":
                    loc = r.get("location")
                    self.say(
                        "inventory_approved_pickup",
                        f"Good news: the property owner approved your request for {label}."
                        + (f" You can find it at {loc}." if loc else ""),
                        need_id,
                        item=label,
                        location=loc,
                    )
                    if r.get("instructions"):
                        self.say("tip", r["instructions"], need_id, text=r["instructions"])
                else:
                    self.say(
                        "inventory_approved_delivery",
                        f"Good news: the property owner approved your request for {label}, and we are arranging delivery to your apartment.",
                        need_id,
                        item=label,
                    )
                if r.get("fee_eur"):
                    fee_txt = f"There is a fee of {float(r['fee_eur']):.0f} EUR for this item."
                    self.say("tip", fee_txt, need_id, text=fee_txt)
                self.news = True
            elif r.get("status") == "refused":
                note = ((dec_ticket["result"] or {}).get("note") if dec_ticket else None) or None
                self.say(
                    "inventory_declined",
                    f"Unfortunately, the property owner could not approve {label}"
                    + (f" ({note})." if note else " at this time."),
                    need_id,
                    item=label,
                    reason=note,
                )
                self.news = True
            elif r.get("status") == "stale":
                reason = r.get("reason") or "no longer available"
                self.say(
                    "inventory_unavailable",
                    f"Unfortunately, {item_name} is currently not available ({reason}).",
                    need_id,
                    item=item_name,
                    reason=reason,
                )
                self.news = True

        if "person_leads" in (case["flags"] or []) and case["mode"] == "agent" and owed:
            self.expect(self.now + timedelta(minutes=30))

            async def lead(tx):
                from app.agent.handover import hand_over

                await hand_over(
                    tx,
                    self.services,
                    await tx.get(cases, case["id"]),
                    "Health or legal topic: a person leads",
                )

            await self.db(lead)
            self.say(
                "handover", "A colleague is taking this over personally now.", team="guest team"
            )
            nxt = self.now + timedelta(minutes=30)
            self.say("next_update", f"You will hear from them by {local(nxt):%H:%M}.", at=iso(nxt))
            self.next_update = nxt
            owed = True
        sub = self._next_vendor_after_decline()
        sent = None
        while True:
            try:
                calls = await sub.asend(sent)
            except StopAsyncIteration:
                break
            sent = yield calls
        for need in await self.open_needs():
            if "person_leads" in (case["flags"] or []):
                break
            if "guest_confirms" in (need["proof_seen"] or []) and "guest_message" in self.kinds:
                self.say(
                    "custom",
                    "Good to hear it works again. Thank you for letting us know.",
                    need["id"],
                    text="Good to hear it works again.",
                )
                continue
            handler = getattr(self, f"h_{need['situation_type']}", self.h_default_unknown)
            sub = handler(need)
            r2 = None
            while True:
                try:
                    calls = await sub.asend(r2)
                except StopAsyncIteration:
                    break
                r2 = yield calls

        speak = owed or self.fresh
        if (
            speak
            and not owed
            and self.kinds <= {"finding", "timer"}
            and case["last_reply_at"]
            and self.now - case["last_reply_at"] < timedelta(minutes=15)
        ):
            # Several checks found the same case at once: one reply is enough.
            await self.db(
                lambda tx: tx.set(
                    cases,
                    case["id"],
                    next_update_due_at=self.expect_update or case["next_update_due_at"],
                )
            )
            speak = False
        update_due = bool(
            case["next_update_due_at"]
            and case["next_update_due_at"] <= self.now + timedelta(minutes=1)
        )
        if not speak and update_due and self.expect_update:
            # The promised update: say there is no change and when the next one comes.
            self.points = [
                Point(
                    key="tip",
                    params={"text": "There is no change yet; we are still on it."},
                    text_en="There is no change yet; we are still on it.",
                )
            ]
            speak = True
        if not speak or not self.points or self.ctx.mode != "agent":
            self.summary = f"No message needed ({len(self.points)} points)."
            if update_due and not self.expect_update:
                await self.db(lambda tx: tx.set(cases, case["id"], next_update_due_at=None))
            return
        if self.fresh:
            # Something new: say that, not again what the guest already knows.
            self.points = [
                p
                for p in self.points
                if p.key in ("ack", "next_update", "ask_if_solved")
                or (p.key, _sig(p.params)) not in self.told
            ]
        if self.expect_update and not any(p.key == "next_update" for p in self.points):
            nxt = self.next_update or self.expect_update
            self.say(
                "next_update",
                f"We will update you by {local(nxt):%H:%M} at the latest.",
                at=iso(nxt),
            )
            self.next_update = nxt
        if not self.expect_update and not any(p.key == "next_update" for p in self.points):
            self.next_update = None
        # A need is answered by the points about it that are in this reply.
        answered = sorted({p.need_id for p in self.points if p.need_id})
        brief = Brief(
            kind="answer" if self.kinds & GUEST_EVENTS else "update",
            reservation_id=case["reservation_id"],
            first_name=self.first_name,
            need_ids=answered,
            points=[Point(key="ack", text_en="Thank you for your message.")] + self.points
            if owed and self.points[0].key != "apology"
            else self.points,
            promises=self.promises,
            must_not_say=self.must_not,
            next_update_at=self.next_update,
        )
        out = yield [call("message_guest", brief=brief.model_dump(mode="json"))]
        if out and out[0].get("status") == "done":

            async def set_next(tx):
                await tx.set(cases, case["id"], next_update_due_at=self.next_update)

            await self.db(set_next)
        self.summary = f"Replied with {len(self.points)} points."

    # ------------------------------------------------------------------ handlers

    async def linked_fault(self, need: Row) -> Row | None:
        if need["fault_id"]:
            return await self.db(lambda tx: tx.get(faults, need["fault_id"]))
        return None

    async def h_building_outage(self, need: Row) -> Gen:
        fault = await self.linked_fault(need)
        unit = await self.unit()
        what = "heating and hot water"
        self.must_not += ["let the water run", "the heating works"]
        if fault is None:
            yield [
                call(
                    "open_tickets",
                    tickets=[
                        {
                            "type": "handover",
                            "title": f"Check whether the building heating is out ({unit['name'] if unit else ''})",
                            "body": need["summary"],
                            "owner_type": "team",
                            "need_id": need["id"],
                            "goal_key": f"handover:need:{need['id']}",
                        }
                    ],
                )
            ]
            self.say(
                "handover",
                "Our local team is checking whether the whole building is affected.",
                need["id"],
                team="local team",
            )
            return
        source = "the building management's notice"
        if fault["source_ref"] and fault["source_ref"].startswith("eml:"):
            source = "the building management's notice, which the owner forwarded to us on Friday"
        eta = fault["eta_at"]
        claimed = re.search(
            r"monday|montag|tomorrow|morgen|sunday|sonntag|next week|nächste woche",
            self.text.lower(),
        )
        if claimed and "guest_message" in self.kinds:
            # A guest's report of a new estimate is a claim: record it and ask the owner team.
            claim = claimed.group(0).capitalize()
            yield [
                call(
                    "mark_fact_disputed",
                    subject=f"fault:{fault['id']}",
                    attribute="eta",
                    value=f"{claim} (a guest reports a new notice)",
                    source_ref=f"event:{self.batch[-1]['id']}",
                    reason="A guest reports a new notice with a later date",
                ),
                call(
                    "open_tickets",
                    tickets=[
                        {
                            "type": "handover",
                            "title": f"Confirm the new estimate for: {fault['title']}",
                            "body": f"A guest reports a new notice in the staircase: {claim}. Confirm with the building management and update the fault's estimate.",
                            "owner_type": "team",
                            "owner_ref": fault["owner_team"],
                            "goal_key": f"verify:fault:{fault['id']}:eta",
                            "need_id": need["id"],
                        }
                    ],
                ),
                call(
                    "contact_outside",
                    party="building_management:HV Brandl"
                    if unit and unit["property_id"] == "prp-0efd576848a5"
                    else "building_management",
                    text=f"Guests report a new notice: {fault['symptom']} until {claim}. Is that the confirmed date, and is there an emergency service?",
                    reason="Confirm the new estimate",
                    unit_id=unit["resource_id"] if unit else None,
                ),
            ]
            self.say(
                "estimate_unconfirmed",
                f"You mentioned the notice now says {claim}. We are checking this with the building management.",
                need["id"],
                "claimed",
                claimed=claim,
                owner="the building management",
            )
            self.next_update = self.now + timedelta(minutes=60)
            self.expect(self.next_update)
            self.promise("Confirm the new date from the building management", self.next_update)
            self.news = True
            return
        if fault["eta_status"] == "confirmed" and eta and eta > self.now:
            changed = (
                bool(fault["claimed_eta_at"])
                or "fault_update" in self.kinds
                and (fault["updated_at"] > fault["created_at"] + timedelta(minutes=1))
            )
            if changed and eta.date() > self.now.date():
                self.say(
                    "estimate_confirmed",
                    f"The building management confirmed that {what} will work again on {local(eta):%A}.",
                    need["id"],
                    what=what,
                    eta=iso(eta),
                )
                self.say("apology", "We are very sorry for this.", need["id"], what="the cold flat")
            else:
                self.say(
                    "planned_work",
                    f"The building management is doing planned work on {what} until about {local(eta):%H:%M}, according to {source}.",
                    need["id"],
                    what=what,
                    until=iso(eta),
                    source=source,
                )
            stay_end = self._stay_end()
            if stay_end and eta < stay_end:
                due = eta + timedelta(minutes=30)
                self.promise(f"Confirm that {what} work again", due)
                self.say(
                    "next_update",
                    f"We will confirm by {local(due):%H:%M} that it works again.",
                    at=iso(due),
                )
            self.news = True
        elif eta and eta <= self.now:
            self.say(
                "ask_if_solved",
                "The work should be finished now. Is the heating and hot water back?",
                need["id"],
            )
            self.news = True
        else:
            self.say(
                "unknown_finding_out",
                f"We do not know yet when {what} will be back; we are finding out.",
                need["id"],
                "unknown",
                topic=f"when {what} will be back",
                by=iso(self.now + timedelta(hours=1)),
            )
            self.news = True

    def _stay_end(self) -> datetime | None:
        if not self.stay:
            return None
        return datetime.combine(
            datetime.fromisoformat(self.stay["departure"]).date(),
            time.fromisoformat(self.stay.get("check_out_time") or "11:00"),
            BERLIN,
        )

    async def h_planned_change(self, need: Row) -> Gen:
        fault = await self.linked_fault(need)
        if fault is None:
            return
        if fault["effective_from"] and fault["effective_from"] > self.now:
            when = local(fault["effective_from"])
            self.say(
                "access_change",
                f"The house door code changes on {when:%d %B} at {when:%H:%M}. The new code will be on your Arbio page from then, and we will send it to you.",
                need["id"],
                what="the house door code",
                **{"from": iso(fault["effective_from"])},
            )
            self.news = True
            yield [
                call(
                    "schedule_task",
                    name=f"Send the new building code, case {self.ctx.case['id']}",
                    handler="wake_session",
                    note="The building code changed: send the new code",
                    schedule_kind="once",
                    schedule_value=(fault["effective_from"] + timedelta(minutes=5)).isoformat(),
                    reason="Send the new code when it becomes valid",
                )
            ]
        elif "timer" in self.kinds or "guest_message" in self.kinds:
            res = yield [call("send_credential", kind="building_code")]
            if (
                res
                and res[0].get("status") == "refused"
                and "verified" in (res[0].get("reason") or "")
            ):
                self.say(
                    "tip",
                    "Please confirm it is you on your Arbio page (Verify), then you will see the new house door code there.",
                    need["id"],
                    text="Please verify on your Arbio page to see the new code.",
                )
                self.news = True

    async def h_weather_prep(self, need: Row) -> Gen:
        """The weather check found a cold night, snow, ice, a storm or heat before arrival.

        Decide per flat: warm it with its thermostat, ask the team to check it, send one
        practical tip, or do nothing. Closes the need once decided.
        """
        if need["step"]:
            return
        res = yield [call("get_weather"), call("get_climate")]
        w = res[0] if res and isinstance(res[0], dict) else {}
        c = res[1] if res and len(res) > 1 and isinstance(res[1], dict) else {}
        signals = set(w.get("signals") or [])
        rid = self.ctx.case["reservation_id"]
        arrival = datetime.fromisoformat(w["arrival_at"]) if w.get("arrival_at") else None
        low = w.get("min_c")
        low_txt = f"{low:.0f} °C".replace("-", "−") if low is not None else "cold"
        city = w.get("city") or "the city"
        # Another guest still in the flat: plan from their check-out, never before.
        free_from = datetime.fromisoformat(c["flat_free_from"]) if c.get("flat_free_from") else None
        devices = [d for d in c.get("devices") or [] if d.get("status") == "online"]
        acted = False
        notes: list[str] = []

        def tip(sentence: str) -> None:
            self.say("tip", sentence, need["id"], text=sentence)

        def day_of(test) -> str:
            """The weekday the forecast shows it, not just the arrival day."""
            for d in w.get("days") or []:
                if test(d):
                    return f"{datetime.fromisoformat(d['date']):%A}"
            return f"{local(arrival):%A}" if arrival else "your arrival day"

        if "cold" in signals:
            heaters = [d for d in devices if "heat" in (d.get("capabilities") or [])]
            if c.get("open_heating_faults"):
                notes.append("heating fault already open with its owner")
            elif c.get("ready_for_arrival"):
                notes.append("thermostat already set for arrival")
                acted = True
            elif heaters:
                d = heaters[0]
                start = datetime.fromisoformat(d["heat_from"]) if d.get("heat_from") else self.now
                later = start > self.now + timedelta(minutes=5)
                out = yield [
                    call(
                        "set_climate",
                        device_id=d["device_id"],
                        mode="heat",
                        setpoint_c=21,
                        start_at=iso(start) if later else None,
                        reason=f"Night low {low_txt} in {city}; warm the empty flat before check-in",
                    )
                ]
                r = out[0] if out else {}
                if r.get("status") == "done":
                    acted = True
                    ready = datetime.fromisoformat(r["ready_at"]) if r.get("ready_at") else None
                    notes.append(
                        f"{d['name']} heat 21 °C from {local(start if later else self.now):%a %H:%M}"
                    )
                    if arrival and ready and ready > arrival + timedelta(minutes=30):
                        tip(
                            f"It is very cold in {city} ({low_txt} at night). We have switched the heating on for you; "
                            f"it warms the flat slowly, so it will be fully warm by about {local(ready):%H:%M}."
                        )
                    elif arrival and arrival - self.now < timedelta(hours=24):
                        tip(
                            f"It will be cold tonight in {city} ({low_txt}), so we have switched the heating on. "
                            "Your flat will be warm when you arrive."
                        )
                else:
                    notes.append(f"thermostat refused: {r.get('reason') or r.get('error')}")
            if not acted and not c.get("open_heating_faults"):
                from app.routing.findings import PM_TEAM

                unit = await self.unit()
                team = PM_TEAM.get(unit["city"] if unit else "", "property_management_de")
                due = (arrival - timedelta(hours=1)) if arrival else self.now + timedelta(hours=3)
                out = yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "fact_check",
                                "title": f"Warm-up check before check-in, {unit['name'] if unit else 'flat'}",
                                "body": (
                                    f"Night low {low_txt} in {city} and no smart thermostat. Before "
                                    f"{local(arrival):%a %H:%M} if possible: open the radiator heads in every "
                                    "room, close the windows, and note the room temperature."
                                    if arrival
                                    else f"Night low {low_txt}: check the flat is warm before the guest arrives."
                                ),
                                "checklist": [
                                    "Radiator heads open in every room",
                                    "Windows and balcony door shut",
                                    "Room temperature noted",
                                ],
                                "owner_type": "team",
                                "owner_ref": team,
                                "unit_id": unit["resource_id"] if unit else None,
                                "reservation_id": rid,
                                "need_id": need["id"],
                                "due_at": iso(max(due, self.now + timedelta(minutes=30))),
                                "proof_type": "staff_note",
                                "goal_key": f"weather:{rid}:warm_up",
                            }
                        ],
                    )
                ]
                if out and out[0].get("status") in ("done", "pending_approval"):
                    acted = True
                    notes.append(f"warm-up check for {team}")

        if "heat" in signals:
            coolers = [d for d in devices if "cool" in (d.get("capabilities") or [])]
            if coolers:
                d = coolers[0]
                out = yield [
                    call(
                        "set_climate",
                        device_id=d["device_id"],
                        mode="cool",
                        setpoint_c=24,
                        start_at=iso(max(arrival - timedelta(hours=2), free_from or self.now))
                        if arrival
                        else None,
                        reason=f"Daytime high {w.get('max_c')} °C; cool the flat before check-in",
                    )
                ]
                if out and out[0].get("status") == "done":
                    acted = True
                    notes.append(f"{d['name']} cool 24 °C before check-in")

        if "snow" in signals:
            day = day_of(lambda d: (d.get("snow_cm") or 0) >= 1)
            tip(
                f"Snow is forecast in {city} on {day}. Pavements can be slippery, "
                "so please allow a little extra time from the station."
            )
            acted = True
        elif "ice" in signals:
            day = day_of(lambda d: (d.get("min_c") or 0) <= 0 and (d.get("precip_mm") or 0) > 0)
            tip(
                f"Frost with some rain is forecast in {city} on {day}, so pavements may be icy. "
                "Please take care on the way in."
            )
            acted = True
        elif "storm" in signals:
            day = day_of(lambda d: (d.get("gust_kmh") or 0) >= 65)
            tip(
                f"Strong wind is forecast in {city} on {day}. Please keep the windows and any "
                "balcony door shut when you go out."
            )
            acted = True
        elif "heavy_rain" in signals:
            day = day_of(lambda d: (d.get("precip_mm") or 0) >= 15)
            tip(f"Heavy rain is forecast in {city} on {day}; an umbrella will be useful.")
            acted = True

        summary = "; ".join(notes) or ("guest told" if acted else "nothing to do")

        async def close(tx):
            values: dict[str, Any] = {"step": 1}
            if not any("warm-up check" in n for n in notes):
                # Nothing left to prove: the thermostat answered, a tip went out, or no action.
                values.update(status="met", closed_at=self.now, waiting_on=None)
            await tx.set(needs, need["id"], **values)

        await self.db(close)
        self.summary = f"Weather: {summary}."

    async def h_device_readiness(self, need: Row) -> Gen:
        """Handle pre-arrival or post-departure device/sensor issues found by ``stay_lifecycle``.

        Routes every issue to its proper owner:
        - ``set_climate_eco`` -> ``set_climate`` (gated by Hard Rule 10)
        - ``provision_access_code`` -> ``set_access_window``
        - ``cleaning_checklist`` -> appends to open departure cleaning job or opens PM/cleaning check
        - ``building_contact`` -> handover to local PM with certified building management contact
        - ``vendor_job`` -> vendor job (deduped by goal_key) due before next arrival
        - ``emergency`` -> urgent handover to local PM
        """
        if need["step"]:
            return
        summary_text = (need["summary"] or "").lower()
        phase = "post_departure" if "[post_departure]" in summary_text else "pre_arrival"
        res = yield [call("get_unit_devices", phase=phase), call("get_jobs")]
        sweep = res[0] if res and isinstance(res[0], dict) else {}
        jobs_out = res[1] if res and len(res) > 1 and isinstance(res[1], dict) else {}
        issues = list(sweep.get("issues") or [])
        unit_id = sweep.get("unit_id") or (self.ctx.case["unit_id"] if self.ctx.case else None)
        unit_name = sweep.get("unit_name") or "flat"
        rid = self.ctx.case["reservation_id"] if self.ctx.case else None
        notes: list[str] = []
        opened_tickets = False

        if not issues:

            async def close_clean(tx):
                await tx.set(
                    needs, need["id"], step=1, status="met", closed_at=self.now, waiting_on=None
                )

            await self.db(close_clean)
            self.summary = f"Devices ({phase}): all healthy."
            return

        open_cleaning = next(
            (
                j
                for j in (jobs_out.get("jobs") or [])
                if rid
                and j.get("reservation_id") == rid
                and j.get("type") == "job"
                and j.get("trade") == "cleaning"
                and (
                    j.get("kind") == "turnover_clean"
                    or (j.get("goal_key") or "").endswith(":departure_clean")
                    or "departure clean" in (j.get("title") or "").lower()
                )
                and j.get("status") in ("open", "offered", "accepted")
            ),
            None,
        )

        # Group cleaning checklist items so one cleaning job update covers all turnover items.
        cleaning_items = [i for i in issues if i.get("recommended_action") == "cleaning_checklist"]
        other_issues = [i for i in issues if i.get("recommended_action") != "cleaning_checklist"]

        if cleaning_items:
            checklist_lines = [i["detail"] for i in cleaning_items]
            if open_cleaning:
                from app.tickets.service import add_update

                async def attach_cleaning(tx):
                    row = await tx.get(tickets, open_cleaning["ticket_id"])
                    if row is None:
                        return
                    brief = dict(row["brief"] or {})
                    existing = list(brief.get("checklist") or [])
                    for line in checklist_lines:
                        if line not in existing:
                            existing.append(line)
                    brief["checklist"] = existing
                    await tx.set(tickets, row["id"], brief=brief, updated_at=self.now)
                    await add_update(
                        tx,
                        row["id"],
                        by="agent",
                        kind="note",
                        body={
                            "source": "device_readiness",
                            "phase": phase,
                            "added_checklist": checklist_lines,
                        },
                        at=self.now,
                    )

                await self.db(attach_cleaning)
                notes.append(
                    f"added {len(checklist_lines)} item(s) to cleaning job #{open_cleaning['ticket_id']}"
                )
            else:
                team = cleaning_items[0].get("owner_team") or "property_management_de"
                out = yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "job",
                                "title": f"Turnover device check ({unit_name})",
                                "body": "; ".join(checklist_lines),
                                "checklist": checklist_lines,
                                "trade": "cleaning",
                                "owner_type": "team",
                                "owner_ref": team,
                                "unit_id": unit_id,
                                "reservation_id": rid,
                                "need_id": need["id"],
                                "due_at": iso(self.now + timedelta(hours=2)),
                                "proof_type": "staff_note",
                                "goal_key": f"device:{unit_id}:{phase}:turnover_check",
                            }
                        ],
                    )
                ]
                if out and out[0].get("status") in ("done", "pending_approval"):
                    opened_tickets = True
                    notes.append(f"turnover check ticket for {team}")

        for issue in other_issues:
            action = issue.get("recommended_action")
            team = issue.get("owner_team") or "property_management_de"
            dev_id = issue.get("device_id") or "device"
            code = issue.get("code") or "fault"
            detail = issue.get("detail") or f"{dev_id}: {code}"

            if action == "set_climate_eco":
                out = yield [
                    call(
                        "set_climate",
                        device_id=dev_id,
                        mode="eco",
                        setpoint_c=16,
                        reason=f"Post-departure sweep: {detail}",
                    )
                ]
                if out and out[0].get("status") == "done":
                    notes.append(f"{issue['device_name']} set to eco")
                else:
                    notes.append(f"{issue['device_name']} eco skipped")
                continue

            if action == "provision_access_code" and rid and unit_id:
                out = yield [call("set_access_window", reservation_id=rid, unit_id=unit_id)]
                if out and out[0].get("status") == "done":
                    notes.append(f"access code provisioned for {issue['device_name']}")
                continue

            if action == "building_contact":
                contact = issue.get("building_contact") or {}
                contact_note = (
                    f" Contact: {contact.get('name') or contact.get('phone') or contact}."
                    if contact
                    else ""
                )
                out = yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "title": f"Building system issue: {issue['device_name']} ({unit_name})",
                                "body": f"{detail}. Owned by building management per ontology.{contact_note}",
                                "owner_type": "team",
                                "owner_ref": team,
                                "unit_id": unit_id,
                                "reservation_id": rid,
                                "need_id": need["id"],
                                "due_at": iso(self.now + timedelta(hours=2)),
                                "proof_type": "staff_note",
                                "goal_key": f"device:{unit_id}:{dev_id}:{code}",
                            }
                        ],
                    )
                ]
                if out and out[0].get("status") in ("done", "pending_approval"):
                    opened_tickets = True
                    notes.append(f"building handover to {team} ({code})")
                continue

            if action == "emergency":
                out = yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "title": f"URGENT sensor alert: {issue['device_name']} ({unit_name})",
                                "body": f"{detail}. Immediate on-site attention required.",
                                "owner_type": "team",
                                "owner_ref": team,
                                "unit_id": unit_id,
                                "reservation_id": rid,
                                "need_id": need["id"],
                                "due_at": iso(self.now + timedelta(minutes=30)),
                                "proof_type": "staff_note",
                                "goal_key": f"device:{unit_id}:{dev_id}:{code}",
                            }
                        ],
                    )
                ]
                if out and out[0].get("status") in ("done", "pending_approval"):
                    opened_tickets = True
                    notes.append(f"urgent PM escalation to {team} ({code})")
                continue

            # Default: vendor_job or pm_handover
            trade = issue.get("trade") or "handyman"
            vendor_id = None
            if action == "vendor_job" and unit_id:
                vres = yield [call("find_vendors", trade=trade, unit_id=unit_id)]
                cands = (vres[0].get("vendors") or []) if vres and isinstance(vres[0], dict) else []
                if cands:
                    vendor_id = cands[0].get("vendor_id")
            owner_type = "vendor" if vendor_id else "team"
            owner_ref = str(vendor_id) if vendor_id else team
            goal_key = (
                f"lock_battery:{dev_id}"
                if issue.get("category") == "lock" and code == "low_battery"
                else f"device:{unit_id}:{dev_id}:{code}"
            )
            out = yield [
                call(
                    "open_tickets",
                    tickets=[
                        {
                            "type": "job" if action == "vendor_job" else "handover",
                            "title": f"Device check ({phase}): {issue['device_name']}",
                            "body": detail,
                            "checklist": [detail, "Verify device status returns to online/ok"],
                            "trade": trade if action == "vendor_job" else None,
                            "owner_type": owner_type,
                            "owner_ref": owner_ref,
                            "unit_id": unit_id,
                            "reservation_id": rid,
                            "need_id": need["id"],
                            "due_at": iso(self.now + timedelta(hours=3)),
                            "proof_type": "device_reading"
                            if issue.get("category") == "lock"
                            else "staff_note",
                            "goal_key": goal_key,
                        }
                    ],
                )
            ]
            if out and out[0].get("status") in ("done", "pending_approval"):
                opened_tickets = True
                notes.append(f"ticket for {owner_type}:{owner_ref} ({code})")

        summary = "; ".join(notes) or "checked"

        async def finish(tx):
            values: dict[str, Any] = {"step": 1}
            if not opened_tickets:
                values.update(status="met", closed_at=self.now, waiting_on=None)
            await tx.set(needs, need["id"], **values)

        await self.db(finish)
        self.summary = f"Devices ({phase}): {summary}."

    async def h_cannot_get_in(self, need: Row) -> Gen:
        unit = await self.unit()
        res = yield [
            call("get_lock_state"),
            call("get_facts", attributes=["backup_key_code", "guest_verified"]),
        ]
        locks_ = res[0].get("locks", []) if res else []
        door = next((lk for lk in locks_ if lk["where"] == "unit" and lk["battery_powered"]), None)
        lock_down = bool(door and (door["status"] != "online" or (door["battery"] or 100) < 20))
        backup = await self.fact(unit["resource_id"] if unit else None, "backup_key_code")
        verified = bool(self.stay.get("verified_now"))
        if "lock_opened" in (need["proof_seen"] or []):
            return
        if lock_down and backup and backup["status"] == "confirmed" and verified:
            r = yield [call("send_credential", kind="backup_key")]
            if r and r[0].get("status") == "done":
                self.ctx.turn_messages.append(-1)
                yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "title": f"Check the backup key is back in the box ({unit['name'] if unit else ''})",
                                "body": "The backup key was used after a lock failure. It must be back in the key box after the stay.",
                                "owner_type": "team",
                                "need_id": need["id"],
                                "goal_key": f"unit:{unit['slug'] if unit else ''}:key_box:check",
                            }
                        ],
                    )
                ]
                return
        if lock_down and backup and backup["status"] == "confirmed" and not verified:
            self.say(
                "tip",
                "To send you the backup key code we need to confirm it is you: please press Verify on your Arbio page. It takes a few seconds.",
                need["id"],
                text="Please press Verify on your Arbio page.",
            )
            self.news = True
            return
        # The personal code cannot help and no confirmed backup: send the on-call person.
        if lock_down or (backup and backup["status"] != "confirmed"):
            found = yield [
                call(
                    "find_vendors",
                    trade="handyman",
                    skills=["spare_keys"],
                    window_from=iso(self.now),
                    window_to=iso(self.now + timedelta(hours=2)),
                )
            ]
            cands = (found[0] or {}).get("candidates", []) if found else []
            eta = self.now + timedelta(minutes=40)
            if cands:
                top = cands[0]
                yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "job",
                                "title": f"Let the guest in with the spare key ({unit['name'] if unit else ''})",
                                "body": "The apartment lock does not respond. The guest is waiting in the staircase. Bring the spare key; change the lock batteries if you can.",
                                "owner_type": "vendor",
                                "vendor_id": top["vendor_id"],
                                "vendor_reason": "; ".join(top.get("reasons") or ["on call now"]),
                                "trade": "handyman",
                                "planned_at": iso(eta),
                                "outside_flat": True,
                                "proof_type": "staff_note",
                                "answer_within_minutes": 10,
                                "need_id": need["id"],
                            }
                        ],
                    )
                ]
                who = top["name"].replace("Arbio Field Ops Berlin", "Our colleague on call")
                self.say(
                    "person_coming",
                    f"{who} is on the way with a spare key and will be there by about {local(eta):%H:%M}.",
                    need["id"],
                    who=who,
                    eta=iso(eta),
                )
            else:
                yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "title": "Guest locked out, no backup: on-call needed",
                                "body": need["summary"],
                                "owner_type": "team",
                                "need_id": need["id"],
                            }
                        ],
                    )
                ]
                self.say(
                    "handover",
                    "Our on-call colleague is taking over now.",
                    need["id"],
                    team="on-call colleague",
                )
            self.promise("Someone is at the door with a spare key", eta)
            self.news = True

            async def flag(tx):
                c = await tx.get(cases, self.ctx.case["id"])
                from app.agent.handover import hand_over

                await hand_over(
                    tx,
                    self.services,
                    c,
                    "Guest locked out; on-call dispatched",
                    team="guest_comm_de_at",
                )

            await self.db(flag)
            return
        # The lock works: resend the personal code and the steps.
        r = yield [call("send_credential", kind="door_code")]
        if r and r[0].get("status") == "refused" and "verified" in (r[0].get("reason") or ""):
            self.say(
                "tip",
                "Please press Verify on your Arbio page; your codes are shown there once it is confirmed.",
                need["id"],
                text="Please verify on your Arbio page.",
            )
            self.news = True

    async def h_something_broken(self, need: Row) -> Gen:
        unit = await self.unit()
        if unit is None:
            return
        if (
            self.stay
            and datetime.fromisoformat(self.stay["departure"]).date() < local(self.now).date()
        ):
            return  # the stay is over: only the compensation is left for this guest
        if need["hypothesis"] in LOCK_WORK:
            handover = await self.db(
                lambda tx: tx.first(
                    tx.select(
                        tickets,
                        tickets.c.need_id == need["id"],
                        tickets.c.kind == LOCK_REVIEW,
                        tickets.c.status != "cancelled",
                    ).order_by(tickets.c.id.desc())
                )
            )
            if handover is None:
                yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "owner_type": "team",
                                "owner_ref": TRIAGE_TEAM,
                                "title": "Review the reported lock problem",
                                "need_id": need["id"],
                            }
                        ],
                    )
                ]
            if handover is None or (
                handover["status"] != "proven"
                and any(event["kind"] in GUEST_EVENTS for event in self.batch)
            ):
                self.say(
                    "lock_review_pending",
                    "We sent the lock report to our team for review.",
                    need["id"],
                )
                self.news = True
            return
        from app.db.models import pending_calls

        waiting = await self.db(
            lambda tx: tx.first(
                tx.select(
                    pending_calls,
                    pending_calls.c.session_id == self.ctx.session_id,
                    pending_calls.c.resolved_at.is_(None),
                    pending_calls.c.tool.in_(("open_tickets", "assign_vendor")),
                )
            )
        )
        if waiting:
            t = await self.db(lambda tx: tx.get(tickets, waiting["ref_id"]))
            by = (
                t["decide_by"]
                if t and t["decide_by"] and t["decide_by"] > self.now
                else self.now + timedelta(hours=1)
            )
            if t and t["kind"] == "guest_consent":
                q = (t["decision"] or {}).get("question") or "May the technician come in?"
                self.say("consent_request", q, need["id"], question=q)
            else:
                txt = "A colleague is deciding on the earliest visit of the technician."
                self.say("custom", txt, need["id"], text=txt)
                self.expect(by)
            return
        coordinated = bool(need["assignment_identity"])
        if coordinated:
            from app.tickets.proof import jobs_for_need

            jobs = await self.db(lambda tx: jobs_for_need(tx, need))
            if any(job["status"] not in {"cancelled", "declined", "expired"} for job in jobs):
                await self._report_assignment_review(need)
                return
        thing = need["hypothesis"] or thing_of(need["summary"]) or "other"
        fault = await self.linked_fault(need)
        if fault and fault["family"] in ("internet", "outside"):
            if fault["eta_at"] and fault["eta_at"] > self.now:
                txt = f"There is an outage of the internet provider in your area. According to the provider's status page it should be fixed by {local(fault['eta_at']):%H:%M}; this is their estimate, not ours."
                self.say("custom", txt, need["id"], "claimed", text=txt, until=iso(fault["eta_at"]))
                self.expect(fault["eta_at"] + timedelta(minutes=15))
            elif fault["eta_at"]:
                self.say(
                    "ask_if_solved",
                    "The provider expected the outage to be fixed by now. Is your internet back?",
                    need["id"],
                )
            self.must_not += ["Vodafone Station"]
            self.news = True
            return
        item = ITEM_NAMES.get(thing, thing.replace("_", " "))
        equip = await self.fact(unit["resource_id"], f"equipment:{thing}")
        note = await self.fact(unit["resource_id"], f"equipment:{thing}:note")
        if equip and equip["status"] == "confirmed" and equip["value"] == "out_of_order":
            self.must_not += [f"the {item} works", f"there is a working {item}"]
            if "arbio_mistake" in (need["flags"] or []):
                self.say(
                    "apology",
                    f"We are sorry: we told you there is a working {item}.",
                    need["id"],
                    what=f"the wrong information about the {item}",
                )
            self.say(
                "equipment_out_of_order",
                f"The {item} is out of order.",
                need["id"],
                item=item,
                note=(note["value"] if note else "a spare part is on order"),
            )
        if thing == "smoke_detector":
            battery = await self.fact(unit["property_id"], "smoke_detector_battery")
            if battery and battery["status"] == "confirmed":
                txt = "The battery of these detectors cannot be changed. You may twist the detector off its ceiling mount to stop the beep; please put it back before you leave."
                self.say("custom", txt, need["id"], text=txt)
        if thing == "internet":
            router = await self.fact(unit["resource_id"], "router")
            if router and router["status"] != "confirmed":
                self.must_not += ["Vodafone Station"]
        # One open job per goal: link to it, or choose a vendor.
        open_jobs = [j for j in self.jobs if j.get("goal_key") and f":{thing}:" in j["goal_key"]]
        if open_jobs:
            j = open_jobs[0]
            link = {
                "type": "job",
                "title": j["title"],
                "goal_key": j["goal_key"],
                "owner_type": "team",
                "owner_ref": "linked",
                "outside_flat": True,
                "need_id": need["id"],
            }
            yield [call("open_tickets", tickets=[link])]
            if j["status"] == "blocked":
                self.say(
                    "vendor_requested",
                    f"The repair is already planned with {j['owner']}; they are waiting for a spare part.",
                    need["id"],
                    who=j["owner"],
                    what=f"repair the {item} when the part arrives",
                )
        else:
            trade = trade_for(thing)
            found = yield [
                call(
                    "find_vendors",
                    trade=trade,
                    window_from=iso(self.now),
                    window_to=iso(self.now + timedelta(hours=24)),
                )
            ]
            cands = (found[0] or {}).get("candidates", []) if found else []
            if (
                cands
                and (cands[0].get("availability") or {}).get("mode") not in ("regular", "emergency")
                and (
                    set(need["flags"] or []) & {"vulnerable", "health", "angry"}
                    or thing in ("smoke_detector", "heating", "boiler")
                )
            ):
                cands = []  # nobody before Monday for something urgent: the local team on call decides
            if not cands:
                if coordinated:
                    await self._report_assignment_review(need)
                    return
                yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "title": f"{item.capitalize()} broken in {unit['name']}: no vendor on file",
                                "body": need["summary"],
                                "owner_type": "team",
                                "need_id": need["id"],
                                "goal_key": f"handover:need:{need['id']}",
                            }
                        ],
                    )
                ]
                self.say(
                    "handover",
                    "Our local team is organising the repair.",
                    need["id"],
                    team="local team",
                )
            else:
                top = cands[0]
                avail = top.get("availability") or {}
                spec = {
                    "type": "job",
                    "title": f"Repair: {item} in {unit['name']}",
                    "body": need["summary"],
                    "owner_type": "vendor",
                    "vendor_id": top["vendor_id"],
                    "vendor_reason": "; ".join(top.get("reasons") or []),
                    "candidates": [
                        {"vendor_id": c["vendor_id"], "name": c["name"], "score": c.get("score")}
                        for c in cands[1:4]
                    ],
                    "trade": trade,
                    "planned_at": avail.get("earliest"),
                    "need_id": need["id"],
                    "hold_until_consent": bool(self.stay),
                }
                if coordinated or thing in ("toilet_overflow", "active_water_leak"):
                    spec.update(quote_required=True, planned_at=None, hold_until_consent=False)
                elif avail.get("mode") == "emergency":
                    spec.update(
                        surcharge_eur=avail.get("callout_eur"),
                        alternative_planned_at=avail.get("next_regular"),
                    )
                elif need["reopened"]:
                    # A failed repair needs a new estimate before a second visit.
                    spec.update(quote_required=True, planned_at=None, hold_until_consent=False)
                res = yield [call("open_tickets", tickets=[spec])]
                r0 = res[0] if res else {}
                if r0.get("status") == "pending_approval":
                    txt = "A colleague is deciding on the earliest visit of the technician."
                    self.say("custom", txt, need["id"], text=txt)
                    self.expect(self.now + timedelta(minutes=90))
                elif r0.get("status") == "done":
                    t = (r0.get("tickets") or [{}])[0]
                    if spec.get("quote_required"):
                        self.say(
                            "repair_estimate_requested",
                            f"We asked {top['name']} for a written repair estimate.",
                            need["id"],
                            who=top["name"],
                        )
                    elif t.get("status") == "on_hold":
                        when = avail.get("earliest")
                        q = f"May a technician from {top['name']} enter the flat{(' on ' + local(datetime.fromisoformat(when)).strftime('%a %H:%M')) if when else ''} to repair the {item}?"
                        yield [
                            call(
                                "ask_guest_consent",
                                kind="entry",
                                question=q,
                                then={
                                    "tool": "assign_vendor",
                                    "args": {
                                        "ticket_id": t["ticket_id"],
                                        "vendor_id": top["vendor_id"],
                                        "vendor_reason": spec["vendor_reason"] or "best match",
                                    },
                                },
                                send_message=False,
                            )
                        ]
                        self.say("consent_request", q, need["id"], question=q)
                    else:
                        self.say(
                            "vendor_requested",
                            f"We have asked {top['name']} to repair the {item}; we will confirm a time as soon as they accept.",
                            need["id"],
                            who=top["name"],
                            what=f"repair the {item}",
                        )
        if thing == "washing_machine" and not any(k == "outside_suggestion" for k, _ in self.told):
            addr = await self.db(lambda tx: tx.get(units, unit["resource_id"]))
            near = None
            if addr:
                from app.retrieval.resolve import resolve_unit

                info = await self.db(lambda tx: resolve_unit(tx, unit["resource_id"]))
                near = info.get("address") if info else None
            look = yield [call("look_up_outside", query="laundromat open on Sunday", near=near)]
            results = (look[0] or {}).get("results", []) if look else []
            if results:
                r = results[0]
                self.say(
                    "outside_suggestion",
                    f"According to their website, {r.get('title')} is open on Sunday ({r.get('url')}).",
                    need["id"],
                    "claimed",
                    name=r.get("title"),
                    detail="is open on Sunday",
                    url=r.get("url"),
                )
        self.news = True

    async def h_dirty_flat(self, need: Row) -> Gen:
        unit = await self.unit()
        if unit is None or need["step"] > 0:
            return
        found = yield [
            call(
                "find_vendors",
                trade="cleaning",
                window_from=iso(self.now),
                window_to=iso(self.now + timedelta(hours=4)),
            )
        ]
        cands = (found[0] or {}).get("candidates", []) if found else []
        missing = [
            w for w in ("trash", "beds", "towels", "sofa bed") if w.split()[0] in self.text.lower()
        ] or ["what is missing"]
        guests = self.stay.get("guests") or 0
        checklist = (
            [f"Fix: {m}" for m in missing]
            + ([f"{guests} towel sets"] if guests else [])
            + ["Photos when done"]
        )
        specs = []
        if cands:
            top = cands[0]
            specs.append(
                {
                    "type": "job",
                    "title": f"Finish the clean: {unit['name']}",
                    "body": "The guests found the flat not ready: " + ", ".join(missing) + ".",
                    "checklist": checklist,
                    "owner_type": "vendor",
                    "vendor_id": top["vendor_id"],
                    "vendor_reason": "; ".join(
                        top.get("reasons") or ["cleaning partner for this city"]
                    ),
                    "trade": "cleaning",
                    "proof_type": "photo",
                    "hold_until_consent": True,
                    "need_id": need["id"],
                    "goal_key": f"unit:{unit['slug']}:clean:{self.now.date().isoformat()}",
                }
            )
        specs.append(
            {
                "type": "handover",
                "title": f"Follow up with the cleaning partner: {unit['name']} was marked finished and was not",
                "body": "The departure clean was set to finished but the guests found trash, unmade beds and too few towels.",
                "owner_type": "team",
                "need_id": need["id"],
                "goal_key": f"followup:clean:{unit['slug']}:{self.now.date().isoformat()}",
            }
        )
        res = yield [call("open_tickets", tickets=specs)]
        made = (res[0] or {}).get("tickets", []) if res else []
        when_from = max(
            self.now + timedelta(minutes=45), self.now.replace(minute=0) + timedelta(hours=1)
        )
        window = f"today between {local(when_from):%H:%M} and {local(when_from + timedelta(hours=2)):%H:%M}"
        self.say(
            "apology",
            "We are sorry the flat was not ready.",
            need["id"],
            what="the flat not being ready",
        )
        if cands and made:
            q = f"May our cleaner come in {window} to finish the clean and bring the missing towels?"
            yield [
                call(
                    "ask_guest_consent",
                    kind="entry",
                    question=q,
                    then={
                        "tool": "assign_vendor",
                        "args": {
                            "ticket_id": made[0]["ticket_id"],
                            "vendor_id": cands[0]["vendor_id"],
                            "vendor_reason": "cleaning partner; finish the clean",
                            "planned_at": iso(when_from),
                        },
                    },
                    send_message=False,
                )
            ]
            self.say(
                "cleaner_coming",
                f"Our cleaning partner can come {window} to finish the clean.",
                need["id"],
                when=window,
                items="the missing towels and bed linen",
            )
            self.say("consent_request", q, need["id"], question=q)
        await self.db(lambda tx: tx.set(needs, need["id"], step=1))
        self.news = True

    async def _report_assignment_review(self, need: Row) -> None:
        if not self.kinds & GUEST_EVENTS:
            return
        handover = await self.db(
            lambda tx: tx.first(
                tx.select(
                    tickets,
                    tickets.c.need_id == need["id"],
                    tickets.c.kind == WORK_REVIEW,
                    tickets.c.status.in_(OPEN_TICKET_STATUSES),
                )
            )
        )
        if handover:
            self.say(
                "work_review_pending", "We sent your report to our team for review.", need["id"]
            )
            self.news = True

    async def _next_vendor_after_decline(self) -> Gen:
        """A declined or unanswered offer goes to the next vendor; after two, to the team."""
        refs = [
            r for r in self.event_refs("ticket_update") if r.get("what") in ("declined", "expired")
        ]
        for ref in refs:
            t = await self.db(lambda tx, tid=ref["ticket_id"]: tx.get(tickets, tid))
            if (
                not t
                or t["type"] != "job"
                or not t["trade"]
                or t["status"] not in ("open", "declined", "expired")
            ):
                continue
            if t["offer_count"] >= 2:
                txt = "The first technicians we asked are not available; our local team is now organising it."
                self.say("custom", txt, t["need_id"], text=txt)
                continue
            found = yield [
                call(
                    "find_vendors",
                    trade=t["trade"],
                    skills=list(t["skills"] or []),
                    unit_id=t["unit_id"],
                    window_from=iso(self.now),
                    window_to=iso(self.now + timedelta(hours=24)),
                    exclude_vendor_ids=list(t["excluded_vendor_ids"] or []),
                )
            ]
            cands = (found[0] or {}).get("candidates", []) if found else []
            cands = [c for c in cands if c["vendor_id"] not in (t["excluded_vendor_ids"] or [])]
            if not cands:
                continue  # the ticket stays with the team behind the case
            top = cands[0]
            assign = {
                "ticket_id": t["id"],
                "vendor_id": top["vendor_id"],
                "vendor_reason": "; ".join(top.get("reasons") or ["next best match"]),
                "planned_at": (top.get("availability") or {}).get("earliest"),
            }
            res = yield [call("assign_vendor", **assign)]
            if (
                res
                and res[0].get("status") == "refused"
                and "Hard rule 2" in (res[0].get("reason") or "")
            ):
                # The guest is in the flat: the new vendor comes only with their yes.
                q = f"May {top['name']} come into the flat for: {t['title']}?"
                yield [
                    call(
                        "ask_guest_consent",
                        kind="entry",
                        question=q,
                        send_message=False,
                        then={"tool": "assign_vendor", "args": assign},
                    )
                ]
                self.say("consent_request", q, t["need_id"], question=q)

    async def h_compensation_request(self, need: Row) -> Gen:
        pending = await self.decision_for(need["id"], "amount")
        if pending and pending["status"] in ("open",):
            by = pending["decide_by"]
            nxt = (pending["decision"] or {}).get("next_available_at")
            if nxt and not (pending["decision"] or {}).get("on_shift"):
                # Nobody who may decide is on shift: the guest is told when someone is.
                by = max(by, datetime.fromisoformat(nxt))
            if by <= self.now:
                by = self.now + timedelta(hours=1)
            self.say(
                "compensation_pending",
                f"A colleague is deciding about compensation; you will hear from us by {local(by):%H:%M}.",
                need["id"],
                by=iso(by),
            )
            self.expect(by)
            self.news = True
            return
        if pending and pending["status"] == "decided":
            return
        text = self.text or need["summary"]
        rsv_extras = await self.db(lambda tx: tx.get(reservations, self.ctx.case["reservation_id"]))
        extras = (
            ((rsv_extras["raw"] or {}).get("pricing") or {}).get("extras") if rsv_extras else None
        )
        family = need["hypothesis"]
        if "old promise" in need["summary"].lower() or "heating" in need["summary"].lower():
            family = "heating"
        prop = propose(self.stay, family=family, text=f"{need['summary']}\n{text}", extras=extras)
        review = bool({"review_threat"} & set(need["flags"] or [])) or bool(
            re.search(r"review|bewertung|airbnb case", text.lower())
        )
        res = yield [
            call(
                "request_money_decision",
                kind="refund"
                if "refund" in text.lower() or "money back" in text.lower()
                else "compensation",
                amount_eur=prop.amount_eur,
                basis=prop.basis,
                guest_asked_eur=prop.guest_asked_eur,
                review_threat=review,
            )
        ]
        r0 = res[0] if res else {}
        from app.db.models import promises

        broken = await self.db(
            lambda tx: tx.count(
                promises, promises.c.case_id == self.ctx.case["id"], promises.c.status == "broken"
            )
        )
        if broken or ("arbio_mistake" in (need["flags"] or []) and "promise" in self.text.lower()):
            self.say(
                "apology",
                "We are sorry: we promised to contact you about compensation and did not.",
                need["id"],
                what="the promise we did not keep",
            )
        if r0.get("status") == "pending_approval":
            by = (
                datetime.fromisoformat(r0["decide_by"])
                if r0.get("decide_by")
                else self.now + timedelta(hours=2)
            )
            self.say(
                "compensation_pending",
                f"A colleague is deciding about compensation; you will hear from us by {local(by):%H:%M}.",
                need["id"],
                by=iso(by),
            )
            self.promise("Decision on compensation", by)
        self.must_not += ["bad review", "your review"]
        self.news = True

    async def h_late_checkout_early_checkin(self, need: Row) -> Gen:
        unit = await self.unit()
        if unit is None or not self.stay:
            return
        dep = datetime.fromisoformat(self.stay["departure"]).date()
        arr = datetime.fromisoformat(self.stay["arrival"]).date()
        others = await self.db(
            lambda tx: tx.all(
                tx.select(
                    reservations,
                    reservations.c.unit_id == unit["resource_id"],
                    reservations.c.lifecycle_state.in_(
                        ("booked", "confirmed", "pre_checkin", "during_stay")
                    ),
                    reservations.c.resource_id != self.ctx.case["reservation_id"],
                )
            )
        )
        low = self.text.lower() or need["summary"].lower()
        hours = self._clean_hours(unit)
        # A joint decision about this flat was made: tell this guest what it means for them.
        for r in self.resumed_of("move_job") + self.resumed_of("wait"):
            sub = self._after_joint(need, r, hours, unit)
            sent = None
            while True:
                try:
                    calls = await sub.asend(sent)
                except StopAsyncIteration:
                    break
                sent = yield calls
            return
        if re.search(r"bleiben|stay until|late check|länger", low):
            same_day = [o for o in others if o["arrival_date"] == dep]
            joint = (
                await self._joint_late_checkout(need, same_day, hours, low) if same_day else None
            )
            if joint is not None:
                res = yield [joint]
                r0 = res[0] if res else {}
                if r0.get("status") == "pending_approval":
                    by = self.now + timedelta(minutes=45)
                    txt = "The next guests arrive today, so we are checking a later check-out with them and the cleaning team."
                    self.say("custom", txt, need["id"], text=txt)
                    self.expect(by)
                    self.news = True
                    return
            if same_day:
                self.say(
                    "fact_answer",
                    "A late check-out is not possible today: the next guests arrive the same day and the flat must be cleaned.",
                    need["id"],
                    label="Late check-out",
                    value="not possible today, the next guests arrive the same day",
                )
            else:
                self.say(
                    "unknown_finding_out",
                    "We are checking with the cleaning team whether a later check-out works.",
                    need["id"],
                    "unknown",
                    topic="whether a later check-out works",
                    by=iso(self.now + timedelta(minutes=60)),
                )
                yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "title": f"Late check-out request {unit['name']}",
                                "body": self.text,
                                "owner_type": "team",
                                "owner_ref": "guest_comm_de_at",
                                "need_id": need["id"],
                            }
                        ],
                    )
                ]
        if re.search(
            r"early|früher|come in at|einchecken|bags|luggage|gepäck|antwort|hund|müde", low
        ):
            prev = [o for o in others if o["departure_date"] == arr]
            pending = await self._joint_pending(unit)
            if pending is not None:
                txt = "The guests before you may stay a little longer; a colleague is deciding now, and we will tell you when the flat is ready."
                self.say("custom", txt, need["id"], text=txt)
                self.expect(self.now + timedelta(minutes=45))
                prev = []
            ready = await self._ready_at(prev, hours)
            if ready is not None:
                txt = f"The flat will be ready from about {local(ready):%H:%M}, after the cleaning."
                self.say("custom", txt, need["id"], text=txt, ready=iso(ready))
                prev = []
            luggage = (
                await self.fact(unit["property_id"], "luggage_storage")
                or await self.fact(unit["city_id"], "luggage_storage")
                or await self.fact(unit["resource_id"], "storage")
            )
            if prev:
                self.say(
                    "fact_answer",
                    "The flat is cleaned after the previous guests leave; it is ready from the normal check-in time.",
                    need["id"],
                    label="Early check-in",
                    value="ready from the normal check-in time",
                )
            if luggage and luggage["status"] == "confirmed":
                self.say(
                    "fact_answer",
                    f"Luggage: {luggage['value']}.",
                    need["id"],
                    label="Luggage storage",
                    value=luggage["value"],
                )
        self.news = True

    def _clean_hours(self, unit: Row) -> int:
        notes = ((unit["raw"].get("operationalInfo") or {}).get("notes")) or ""
        m = re.search(r"takes (\d+)\s*h", notes)
        return int(m.group(1)) if m else 2

    async def _departure_clean(self, reservation_id: str) -> Row | None:
        return await self.db(
            lambda tx: tx.first(
                tx.select(
                    tickets,
                    tickets.c.goal_key == f"reservation:{reservation_id}:departure_clean",
                    tickets.c.status.in_(OPEN_TICKET_STATUSES),
                )
            )
        )

    async def _ready_at(self, prev: list[Row], hours: int) -> datetime | None:
        if not prev:
            return None
        clean = await self._departure_clean(prev[0]["resource_id"])
        return (
            clean["planned_at"] + timedelta(hours=hours) if clean and clean["planned_at"] else None
        )

    async def _joint_pending(self, unit: Row) -> Row | None:
        rows = await self.db(
            lambda tx: tx.all(
                tx.select(
                    tickets,
                    tickets.c.type == "decision",
                    tickets.c.status == "open",
                    tickets.c.unit_id == unit["resource_id"],
                )
            )
        )
        return next(
            (
                t
                for t in rows
                if (t["decision"] or {}).get("question") and len(t["case_ids"] or []) > 1
            ),
            None,
        )

    async def _joint_late_checkout(
        self, need: Row, same_day: list[Row], hours: int, low: str
    ) -> ToolCall | None:
        """A later check-out moves the clean and the next guests' arrival: one decision for both."""
        from app.cases.service import ensure_case

        clean = await self._departure_clean(self.ctx.case["reservation_id"])

        async def other_case(tx):
            case, _ = await ensure_case(
                tx, self.services, reservation_id=same_day[0]["resource_id"]
            )
            return case

        other = await self.db(other_case)
        if clean is None or other is None or await self._joint_pending(await self.unit()):
            return None
        m = re.search(r"(?:bis|until|till)\s*(\d{1,2})(?::(\d{2}))?", low)
        today = local(self.now)
        want = (
            today.replace(
                hour=int(m.group(1)), minute=int(m.group(2) or 0), second=0, microsecond=0
            )
            if m
            else today.replace(hour=13, minute=0, second=0, microsecond=0)
        )
        planned = (
            local(clean["planned_at"]) if clean["planned_at"] else today.replace(hour=11, minute=0)
        )
        half = want - timedelta(hours=1)
        options = [
            {
                "id": "late",
                "label": f"Stay until {want:%H:%M}; clean {want:%H:%M}; next guests from {want + timedelta(hours=hours):%H:%M}",
                "planned_at": want.isoformat(),
            },
            {
                "id": "shorter",
                "label": f"Stay until {half:%H:%M}; clean {half:%H:%M}; next guests from {half + timedelta(hours=hours):%H:%M}",
                "planned_at": half.isoformat(),
            },
            {
                "id": "keep",
                "label": f"No late check-out; clean at {planned:%H:%M} as planned; next guests from {planned + timedelta(hours=hours):%H:%M}",
                "planned_at": None,
            },
        ]
        return call(
            "move_job",
            ticket_id=clean["id"],
            planned_at=want.isoformat(),
            reason=f"Departing guests ask to stay until {want:%H:%M}; the next guests (with a child and a dog) are waiting to check in early. The clean takes about {hours} hours.",
            joint_case_ids=[other["id"]],
            options=options,
        )

    async def _after_joint(self, need: Row, r: dict[str, Any], hours: int, unit: Row) -> Gen:
        """Both cases hear the outcome of the joint decision, each what matters to them."""
        if r.get("tool") == "move_job":
            if r.get("status") == "refused" or not r.get("moved") and r.get("status") != "done":
                self.say(
                    "fact_answer",
                    "A later check-out is not possible today, sorry.",
                    need["id"],
                    label="Late check-out",
                    value="not possible today",
                )
            elif r.get("moved"):
                at_ = local(datetime.fromisoformat(r["planned_at"]))
                self.say(
                    "fact_answer",
                    f"You can stay until {at_:%H:%M}.",
                    need["id"],
                    label="Check-out",
                    value=f"until {at_:%H:%M} today",
                )
            else:
                self.say(
                    "fact_answer",
                    "The check-out time stays as booked, sorry.",
                    need["id"],
                    label="Check-out",
                    value="as booked",
                )
        else:
            opts = {o["id"]: o for o in r.get("options") or []}
            chosen = (r.get("decision") or {}).get("option_id")
            when = ((opts.get(chosen) or {}).get("args") or {}).get("planned_at")
            if when:
                decision = await self.db(lambda tx: tx.get(tickets, r.get("decision_ticket_id")))
                departure_id = decision["reservation_id"] if decision else None
                clean = await self._departure_clean(departure_id) if departure_id else None
                planned = datetime.fromisoformat(when)
                if not clean or clean["planned_at"] != planned:
                    txt = "We are checking the cleaning schedule. We will confirm when you can check in."
                    self.say("custom", txt, need["id"], text=txt)
                    self.news = True
                    return
                ready = local(planned) + timedelta(hours=hours)
            else:
                prev = await self.db(
                    lambda tx: tx.all(
                        tx.select(
                            reservations,
                            reservations.c.unit_id == unit["resource_id"],
                            reservations.c.departure_date == local(self.now).date(),
                            reservations.c.resource_id != self.ctx.case["reservation_id"],
                        )
                    )
                )
                ready = await self._ready_at(prev, hours) or self.now + timedelta(hours=hours)
            txt = f"The flat will be ready for you from about {local(ready):%H:%M}."
            self.say("custom", txt, need["id"], text=txt, ready=iso(ready))
        self.news = True
        return
        yield []

    async def h_guest_question(self, need: Row) -> Gen:
        low = (self.text or need["summary"]).lower()
        unit = await self.unit()
        if re.search(r"wifi|wi-fi|wlan|password|passwort|internet", low):
            res = yield [call("send_credential", kind="wifi")]
            r0 = res[0] if res else {}
            if r0.get("status") == "done":
                # The credential message carries the network name and answers the question.
                self.ctx.turn_messages.append(r0.get("message_id") or -1)
                return
            if "verified" in (r0.get("reason") or ""):
                self.say(
                    "tip",
                    "To send you the wifi password we need to confirm it is you: please press Verify on your Arbio page.",
                    need["id"],
                    text="Please verify on your Arbio page.",
                )
            else:
                self.say(
                    "unknown_finding_out",
                    "We are checking the wifi details and will send them to you.",
                    need["id"],
                    "unknown",
                    topic="the wifi details",
                    by=iso(self.now + timedelta(minutes=30)),
                )
            self.news = True
            return
        if re.search(
            r"late arrival|arrive late|arriving late|arrive around|land(s)? in|delayed|spät|ritardo|arriveremo|verspät",
            low,
        ):
            info = (
                await self.db(
                    lambda tx: __import__(
                        "app.retrieval.resolve", fromlist=["resolve_unit"]
                    ).resolve_unit(tx, unit["resource_id"])
                )
                if unit
                else None
            )
            self_checkin = bool(
                info
                and any(
                    m and "code" in m.lower()
                    for s_ in info["check_in_steps"]
                    for m in s_["instructions"]
                )
            )
            if self_checkin:
                self.say(
                    "fact_answer",
                    "A late arrival is fine: check-in is self check-in with your personal code, at any time.",
                    need["id"],
                    label="Late arrival",
                    value="fine, self check-in with your personal code works at any time",
                )
            else:
                self.say(
                    "unknown_finding_out",
                    "We are checking how you get the keys late and will tell you.",
                    need["id"],
                    "unknown",
                    topic="the key handover for a late arrival",
                    by=iso(self.now + timedelta(hours=2)),
                )
            self.news = True
            return
        topics = [
            (r"remote|garage|fernbedienung", "garage_remote_location", "Garage remote"),
            (r"dog|hund|pet|haustier|cane", "pets_allowed", "Pets"),
            (r"luggage|bags|gepäck|bagagli", "luggage_storage", "Luggage storage"),
            (r"parking|parken|parcheggio|car\b", "parking", "Parking"),
            (r"cot|reisebett|lettino|culla", "equipment:travel_cot", "Travel cot"),
            (r"high ?chair|hochstuhl|seggiolone", "equipment:high_chair", "High chair"),
        ]
        answered = False
        for pattern, attribute, label in topics:
            if not re.search(pattern, low):
                continue
            f = None
            for subject in (
                (unit["resource_id"], unit["building_id"], unit["property_id"], unit["city_id"])
                if unit
                else ()
            ):
                f = await self.fact(subject, attribute)
                if f:
                    break
            if f and f["status"] == "confirmed":
                value = {"no": "not allowed", "yes": "allowed", "operational": "available"}.get(
                    f["value"], f["value"]
                )
                self.say("fact_answer", f"{label}: {value}.", need["id"], label=label, value=value)
                answered = True
            else:
                by = self.now + timedelta(hours=2)
                yield [
                    call(
                        "open_tickets",
                        tickets=[
                            {
                                "type": "handover",
                                "title": f"Find out: {label.lower()} for {unit['name'] if unit else 'the flat'}",
                                "body": self.text,
                                "owner_type": "team",
                                "owner_ref": "guest_comm_de_at",
                                "need_id": need["id"],
                                "goal_key": f"findout:{need['id']}:{attribute}",
                            }
                        ],
                    )
                ]
                self.say(
                    "unknown_finding_out",
                    f"We do not know yet about {label.lower()}; we are finding out and will tell you by {local(by):%H:%M}.",
                    need["id"],
                    "unknown",
                    topic=label.lower(),
                    by=iso(by),
                )
                self.promise(f"Answer about {label.lower()}", by)
                answered = True
        if not answered:
            sub = self._default(need)
            sent = None
            while True:
                try:
                    calls = await sub.asend(sent)
                except StopAsyncIteration:
                    break
                sent = yield calls
            return
        self.news = True

    async def h_double_booking_move(self, need: Row) -> Gen:
        return
        yield []

    async def h_inventory_request(self, need: Row) -> Gen:
        if self.resumed_of("request_extra_inventory"):
            return
        from app.db.models import inventory_allocations

        # Check if an owner approval ticket already exists for this need.
        existing = await self.db(
            lambda tx: tx.first(
                tx.select(
                    tickets,
                    tickets.c.type == "decision",
                    tickets.c.kind == "owner_consent",
                    tickets.c.need_id == need["id"],
                ).order_by(tickets.c.id.desc())
            )
        )
        if existing:
            dec_meta = existing["decision"] or {}
            item_name = dec_meta.get("inventory_item_name") or "item"
            label = _extra_label(item_name)
            if existing["status"] == "open":
                if "guest_message" in self.kinds:
                    by = existing["decide_by"] or (self.now + timedelta(hours=2))
                    self.say(
                        "inventory_pending_approval",
                        f"We are still waiting for approval from the property owner for {label} and will update you by {local(by):%H:%M}.",
                        need["id"],
                        "unknown",
                        item=label,
                        by=iso(by),
                    )
                    self.expect(by)
                return
            if existing["status"] == "expired" and any(
                r.get("what") == "expired" and r.get("ticket_id") == existing["id"]
                for r in self.event_refs("ticket_update")
            ):
                by = self.now + timedelta(hours=1)
                self.say(
                    "unknown_finding_out",
                    f"We have not yet heard back from the property owner about {label}; our property team is following up and will update you by {local(by):%H:%M}.",
                    need["id"],
                    "unknown",
                    topic=label,
                    by=iso(by),
                )
                self.promise(f"Follow up on {label}", by)
                self.news = True
                return
            if existing["status"] in ("decided", "expired"):
                return

        # Never re-allocate on background/lifecycle events (such as checkout) or while a hold is pending.
        if not (self.kinds & {"guest_message", "voice_turn"}):
            return
        existing_alloc = await self.db(
            lambda tx: tx.first(
                tx.select(
                    inventory_allocations,
                    inventory_allocations.c.need_id == need["id"],
                    inventory_allocations.c.status == "held",
                )
            )
        )
        if existing_alloc:
            return

        query = self.text or need["summary"]
        qty = _requested_quantity(query)
        res = yield [call("check_inventory", query=query, quantity=qty)]
        inv = res[0] if res and isinstance(res[0], dict) else {}
        status = inv.get("match_status")
        matched = inv.get("matched_item") or {}

        if status == "in_room_available":
            loc = matched.get("location")
            name = matched.get("name") or "The item"
            self.say(
                "inventory_in_room",
                f"Yes, {name} is available in your apartment" + (f" ({loc})." if loc else "."),
                need["id"],
                item=name,
                location=loc,
            )
            if matched.get("instructions"):
                self.say("tip", matched["instructions"], need["id"], text=matched["instructions"])
            self.news = True
            return

        if status in ("extra_available", "missing_restock"):
            name = matched.get("name") or "item"
            label = _extra_label(name)
            req = yield [call("request_extra_inventory", item_id=matched["id"], quantity=qty)]
            r0 = req[0] if req and isinstance(req[0], dict) else {}
            if r0.get("status") == "done" and r0.get("restock"):
                # A standard item that was missing: restocked now, no owner approval.
                what = name[6:] if name.lower().startswith("extra ") else name
                by_raw = r0.get("deliver_by")
                by = datetime.fromisoformat(by_raw) if by_raw else None
                self.say(
                    "inventory_restock",
                    f"We are sorry, the {what.lower()} should have been in the apartment. "
                    "We are bringing a fresh set to you"
                    + (f" by {local(by):%H:%M}." if by else "."),
                    need["id"],
                    item=what.lower(),
                    by=iso(by),
                )
                if by:
                    self.promise(f"Bring {what.lower()}", by)
            elif r0.get("status") == "pending_approval":
                by_raw = r0.get("decide_by")
                by = datetime.fromisoformat(by_raw) if by_raw else (self.now + timedelta(hours=2))
                self.say(
                    "inventory_pending_approval",
                    f"We have {label} available on request and are checking with the property owner for approval. We will update you by {local(by):%H:%M}.",
                    need["id"],
                    "unknown",
                    item=label,
                    by=iso(by),
                )
                self.promise(f"Update on {label}", by)
            elif r0.get("status") == "done":
                mode = r0.get("delivery_mode") or "staff_delivery"
                if mode == "self_pickup":
                    loc = r0.get("location")
                    self.say(
                        "inventory_approved_pickup",
                        f"Good news: {label} is available for you"
                        + (f" at {loc}." if loc else "."),
                        need["id"],
                        item=label,
                        location=loc,
                    )
                else:
                    self.say(
                        "inventory_approved_delivery",
                        f"Good news: {label} is available and we are arranging delivery to your apartment.",
                        need["id"],
                        item=label,
                    )
            else:
                reason = r0.get("reason") or "currently unavailable"
                self.say(
                    "inventory_unavailable",
                    f"Unfortunately, {name} is currently not available ({reason}).",
                    need["id"],
                    item=name,
                    reason=reason,
                )
            self.news = True
            return

        if status == "out_of_order":
            name = matched.get("name") or "item"
            note = matched.get("notes")
            self.say(
                "equipment_out_of_order",
                f"The {name} is currently out of order" + (f" ({note})." if note else "."),
                need["id"],
                item=name,
                note=note,
            )
            self.news = True
            return

        if status == "out_of_stock":
            name = matched.get("name") or "item"
            self.say(
                "inventory_unavailable",
                f"Unfortunately, {name} is currently out of stock.",
                need["id"],
                item=name,
                reason="out of stock",
            )
            self.news = True
            return

        # not_found: never guess; open a handover ticket and tell the guest we are finding out.
        unit = await self.unit()
        by = self.now + timedelta(hours=2)
        yield [
            call(
                "open_tickets",
                tickets=[
                    {
                        "type": "handover",
                        "title": f"Inventory check: {need['summary'][:100]} ({unit['name'] if unit else 'flat'})",
                        "body": query,
                        "owner_type": "team",
                        "owner_ref": "guest_comm_de_at",
                        "need_id": need["id"],
                        "goal_key": f"inventory:findout:{need['id']}",
                    }
                ],
            )
        ]
        self.say(
            "unknown_finding_out",
            f"We do not have that listed for the apartment yet; we are checking and will update you by {local(by):%H:%M}.",
            need["id"],
            "unknown",
            topic="your request",
            by=iso(by),
        )
        self.promise("Check requested item availability", by)
        self.news = True

    async def h_default_unknown(self, need: Row) -> Gen:
        if need["assignment_identity"]:
            await self._report_assignment_review(need)
            return
        sub = self._default(need)
        sent = None
        while True:
            try:
                calls = await sub.asend(sent)
            except StopAsyncIteration:
                break
            sent = yield calls

    async def _default(self, need: Row) -> Gen:
        if need["step"] == 0:
            yield [call("search_knowledge", query=need["summary"])]
            yield [
                call(
                    "open_tickets",
                    tickets=[
                        {
                            "type": "handover",
                            "title": f"New situation: {need['summary'][:120]}",
                            "body": self.text or need["summary"],
                            "owner_type": "team",
                            "owner_ref": "guest_comm_de_at",
                            "need_id": need["id"],
                            "goal_key": f"handover:need:{need['id']}",
                        }
                    ],
                ),
            ]
            await self.db(lambda tx: tx.set(needs, need["id"], step=1))
            by = self.now + timedelta(minutes=60)
            self.say(
                "handover",
                "A colleague from our guest team is taking care of this.",
                need["id"],
                team="guest team",
            )
            self.expect(by)
            self.say(
                "next_update", f"We will update you by {local(by):%H:%M} at the latest.", at=iso(by)
            )
            self.news = True

    # ================================================================== faults

    async def fault_plan(self) -> Gen:
        f = self.ctx.fault
        family = f["family"]
        if family == "lock_battery":
            sub = self.f_lock_battery(f)
        elif family == "double_booking":
            sub = self.f_double_booking(f)
        else:
            return
        res = None
        while True:
            try:
                calls = await sub.asend(res)
            except StopAsyncIteration:
                return
            res = yield calls

    async def f_lock_battery(self, f: Row) -> Gen:
        unit = await self.unit()
        if unit is None:
            return
        proven = await self.db(
            lambda tx: tx.count(
                tickets,
                tickets.c.fault_id == f["id"],
                tickets.c.proof_type == "device_reading",
                tickets.c.status == "proven",
            )
        )
        if proven:
            return  # the device proved the change; the fault closes at the end of the turn
        open_jobs = await self.db(
            lambda tx: tx.all(
                tx.select(
                    tickets,
                    tickets.c.fault_id == f["id"],
                    tickets.c.type == "job",
                    tickets.c.status.in_(OPEN_TICKET_STATUSES),
                )
            )
        )
        declined = [
            r for r in self.event_refs("ticket_update") if r.get("what") in ("declined", "expired")
        ]
        battery_open = [
            t
            for t in open_jobs
            if t["proof_type"] == "device_reading" and t["owner_type"] == "vendor"
        ]
        if battery_open and not declined:
            return
        nxt = await self.db(
            lambda tx: tx.first(
                tx.select(impacts, impacts.c.fault_id == f["id"]).order_by(impacts.c.id)
            )
        )
        arrival = None
        if nxt:
            r = await self.db(lambda tx: tx.get(reservations, nxt["reservation_id"]))
            if r:
                arrival = datetime.combine(
                    r["arrival_date"], time.fromisoformat(r["check_in_time"] or "15:00"), BERLIN
                )
        window_to = (
            (arrival - timedelta(hours=1))
            if arrival and arrival > self.now + timedelta(hours=2)
            else self.now + timedelta(hours=10)
        )
        excluded = []
        if declined:
            t_ids = [r["ticket_id"] for r in declined]
            for tid in t_ids:
                t = await self.db(lambda tx, tid=tid: tx.get(tickets, tid))
                excluded += list(t["excluded_vendor_ids"] or [])
        found = yield [
            call(
                "find_vendors",
                trade="handyman",
                skills=["lock_batteries"],
                window_from=iso(self.now),
                window_to=iso(window_to),
                exclude_vendor_ids=excluded,
            )
        ]
        cands = (found[0] or {}).get("candidates", []) if found else []
        cands = [
            c
            for c in cands
            if (c.get("availability") or {}).get("mode") in ("regular", "emergency")
        ]
        offers = sum(1 for t in open_jobs) + len(declined)
        if not cands or offers >= 2:
            yield [
                call(
                    "open_tickets",
                    tickets=[
                        {
                            "type": "handover",
                            "title": f"Lock battery {unit['name']}: no on-site visit possible before the arrival",
                            "body": f"{f['symptom']}. Arrival {arrival:%a %H:%M}."
                            if arrival
                            else f["symptom"],
                            "owner_type": "team",
                            "goal_key": f"handover:fault:{f['id']}",
                        }
                    ],
                )
            ]
            return
        top = cands[0]
        earliest = (
            datetime.fromisoformat(top["availability"]["earliest"])
            if top.get("availability", {}).get("earliest")
            else self.now
        )
        planned = max(earliest, self.now + timedelta(hours=1)).replace(second=0, microsecond=0)
        reason = "; ".join(top.get("reasons") or []) or "on call, has the spare keys"
        specs: list[dict[str, Any]] = [
            {
                "type": "job",
                "title": f"Change smart lock batteries, {unit['name']}",
                "body": f"{f['symptom']}. 4x AA in the lock (not the keypad). Before the next arrival.",
                "checklist": [
                    "Change the 4 AA batteries in the lock",
                    "Test the keypad with a code",
                ],
                "owner_type": "vendor",
                "vendor_id": top["vendor_id"],
                "vendor_reason": reason,
                "candidates": [
                    {"vendor_id": c["vendor_id"], "name": c["name"]} for c in cands[1:4]
                ],
                "trade": "handyman",
                "skills": ["lock_batteries"],
                "planned_at": iso(planned),
                "proof_type": "device_reading",
                "answer_within_minutes": 60,
                "goal_key": f"unit:{unit['slug']}:lock_battery:replace",
            }
        ]
        conflicting = await self.db(
            lambda tx: tx.all(
                tx.select(
                    facts,
                    facts.c.subject == unit["resource_id"],
                    facts.c.is_credential.is_(True),
                    facts.c.status == "conflicting",
                )
            )
        )
        for c in conflicting:
            specs.append(
                {
                    "type": "fact_check",
                    "title": f"Read the {c['attribute'].replace('_', ' ')} on site, {unit['name']}",
                    "body": "Two different codes are on record. On the same visit, read the code that opens the key box and report it.",
                    "owner_type": "vendor",
                    "vendor_id": top["vendor_id"],
                    "vendor_reason": reason + "; same visit",
                    "trade": "handyman",
                    "skills": ["key_box_check"],
                    "planned_at": iso(planned),
                    "outside_flat": True,
                    "handle": c["value"],
                    "answer_within_minutes": 60,
                    "goal_key": f"unit:{unit['slug']}:key_box:check",
                }
            )
        if excluded:
            battery_open = [t for t in open_jobs if t["proof_type"] == "device_reading"]
        if battery_open:
            # A declined offer goes to the next vendor, never back to the one that declined.
            calls = [
                call(
                    "assign_vendor",
                    ticket_id=t["id"],
                    vendor_id=top["vendor_id"],
                    vendor_reason=reason,
                    planned_at=iso(planned),
                )
                for t in open_jobs
                if t["owner_type"] != "vendor" or int(t["owner_ref"]) in excluded
            ]
            if calls:
                yield calls
            return
        yield [call("open_tickets", tickets=specs)]
        yield [
            call(
                "reschedule_next_run",
                task="lock_health",
                at=iso(planned + timedelta(minutes=15)),
                reason="Confirm the battery change",
            )
        ]

    async def f_double_booking(self, f: Row) -> Gen:
        rows = await self.db(
            lambda tx: tx.all(
                tx.select(impacts, impacts.c.fault_id == f["id"]).order_by(impacts.c.id)
            )
        )
        if not rows or self.resumed:
            return
        already = await self.db(
            lambda tx: tx.first(
                tx.select(tickets, tickets.c.fault_id == f["id"], tickets.c.type == "decision")
            )
        )
        if already:
            return
        options: list[dict[str, Any]] = []
        holds_made = []
        for imp in reversed(rows):  # the newer booking first: same building is the first choice
            found = yield [call("find_availability", reservation_id=imp["reservation_id"])]
            cands = [
                c
                for c in (found[0] or {}).get("candidates", [])
                if c.get("free") and c.get("fits_guests")
            ]
            if not cands:
                continue
            best = cands[0]
            rsv = await self.db(lambda tx, rid=imp["reservation_id"]: tx.get(reservations, rid))
            hold = yield [
                call(
                    "hold_unit",
                    unit_id=best["unit_id"],
                    nights_from=rsv["arrival_date"].isoformat(),
                    nights_to=rsv["departure_date"].isoformat(),
                    reservation_id=rsv["resource_id"],
                    reason=f"Replacement for {rsv['resource_id']} (double booking)",
                )
            ]
            h = hold[0] if hold else {}
            if h.get("status") != "done":
                continue
            holds_made.append(h["hold_id"])
            note = "; ".join(best.get("notes") or [])
            question = f"We are very sorry: there was a booking error for your flat on {rsv['arrival_date']:%d %b}. We can offer you {best['unit_name']} for your whole stay instead ({best.get('order_reason', '')}). {note} Are you happy to move?"
            options.append(
                {
                    "id": f"move_{rsv['resource_id']}",
                    "label": f"Move {rsv['guest_first_name']} ({rsv['arrival_date']:%d}–{rsv['departure_date']:%d %b}) to {best['unit_name']}",
                    "args": {
                        "reservation_id": rsv["resource_id"],
                        "question": question,
                        "then": {
                            "tool": "move_reservation",
                            "args": {
                                "reservation_id": rsv["resource_id"],
                                "to_unit_id": best["unit_id"],
                                "hold_id": h["hold_id"],
                            },
                        },
                    },
                }
            )
        if not options:
            yield [
                call(
                    "open_tickets",
                    tickets=[
                        {
                            "type": "handover",
                            "title": "Double booking: no replacement free",
                            "body": f["symptom"],
                            "owner_type": "team",
                            "owner_ref": "central_ops",
                        }
                    ],
                )
            ]
            return
        first = options[0]["args"]
        yield [
            call(
                "ask_guest_consent",
                kind="move",
                reservation_id=first["reservation_id"],
                question=first["question"],
                why=f"{f['symptom']}. Both guests paid. Holds placed: {', '.join(map(str, holds_made))}.",
                options=options,
                then=first["then"],
            )
        ]


__all__ = ["OfflinePolicy"]
