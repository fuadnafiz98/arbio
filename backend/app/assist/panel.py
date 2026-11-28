"""The assist panel: an assist turn per new event while a person is in charge (section 20).

An assist turn is read-only for the conversation: it stores ``assist_items`` beside it
(the next action, a suggested reply that already passed the code checks, warnings,
facts in conflict, linked items, look-ups) and sends nothing to the guest. Earlier
undismissed items of the same kind are superseded, so the panel shows the current set;
an item the person dismissed does not come back.
"""

import json
import re
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel

from app.assist import tips
from app.db.models import assist_items, cases, promises
from app.db.session import Tx
from app.events.stream import Audience
from app.llm.types import ModelOutput, Prompt, Turn
from app.replies.pipeline import run_pipeline

SUPERSEDED = ("superseded", "released")
ITEM_KINDS = (
    "next_action",
    "suggested_reply",
    "proposed_action",
    "warning",
    "fact",
    "linked_item",
    "lookup",
)


async def _insert(
    tx: Tx, case_id: int, kind: str, body: dict[str, Any], event_id: int | None, now: Any
) -> int:
    refs = body.pop("source_refs", [])
    row = await tx.insert(
        assist_items,
        {
            "case_id": case_id,
            "kind": kind,
            "body": json.loads(json.dumps(body, default=str)),
            "source_refs": json.loads(json.dumps(refs, default=str)),
            "event_id": event_id,
            "created_at": now,
        },
    )
    return int(row["id"])


def _event_id(event_rows: list[Any]) -> int | None:
    for ev in reversed(event_rows or []):
        if hasattr(ev, "get") and ev.get("id"):
            return int(ev["id"])
    return None


async def assist_turn(services: Any, case_id: int, event_rows: list[Any]) -> list[int]:
    """Run one assist turn for the case; returns the ids of the new items."""
    now = services.now()
    event_id = _event_id(event_rows)
    new_ids: list[int] = []
    async with services.db.tx() as tx:
        case = await tx.get(cases, case_id)
        if case is None:
            return []
        ctx = await tips.load_context(tx, services, case)
        dismissed = {
            (r["kind"], (r["body"] or {}).get("key"))
            for r in await tx.all(
                tx.select(
                    assist_items,
                    assist_items.c.case_id == case_id,
                    assist_items.c.dismissed_at.isnot(None),
                    sa.or_(
                        assist_items.c.dismiss_reason.is_(None),
                        assist_items.c.dismiss_reason.notin_(SUPERSEDED),
                    ),
                )
            )
        }
        new_ids.append(
            await _insert(tx, case_id, "next_action", tips.next_action(ctx), event_id, now)
        )

        brief = tips.compose_brief(ctx)
        last_message = ctx.thread[-1]["id"] if ctx.thread else None
        key = tips.digest([brief.model_dump(mode="json"), event_id, last_message, now.isoformat()])
        result = await run_pipeline(
            tx,
            services,
            case=case,
            brief=brief,
            mode="assist",
            idem_key=f"assist:{case_id}:{event_id or 0}:{key}",
            session_id=ctx.session_id,
        )
        produced = ["next_action", "warning", "fact", "linked_item", "lookup"]
        if result.get("assist_item_id"):
            await tx.execute(
                tx.update(assist_items, assist_items.c.id == result["assist_item_id"]).values(
                    event_id=event_id
                )
            )
            new_ids.append(int(result["assist_item_id"]))
            produced.append("suggested_reply")

        question = tips.last_question(ctx, event_rows)
        groups = (
            ("warning", tips.warnings(ctx)),
            ("fact", tips.fact_items(ctx)),
            ("linked_item", await tips.linked_items(tx, ctx)),
            ("lookup", await tips.lookups(tx, ctx, question)),
        )
        for kind, items in groups:
            for item in items:
                if (kind, item.get("key")) in dismissed:
                    continue
                new_ids.append(await _insert(tx, case_id, kind, item, event_id, now))

        await tx.execute(
            tx.update(
                assist_items,
                assist_items.c.case_id == case_id,
                assist_items.c.kind.in_(produced),
                assist_items.c.dismissed_at.is_(None),
                assist_items.c.id.notin_(new_ids),
            ).values(dismissed_at=now, dismiss_reason="superseded")
        )
    services.bus.publish(
        "assist.updated", case_id, f"{len(new_ids)} assist items", now, Audience(), case_id=case_id
    )
    return new_ids


async def current_items(tx: Tx, case_id: int) -> dict[str, Any]:
    """The panel as ``GET /cases/{id}/assist`` shows it."""
    rows = await tx.all(
        tx.select(
            assist_items, assist_items.c.case_id == case_id, assist_items.c.dismissed_at.is_(None)
        ).order_by(assist_items.c.id)
    )
    out: dict[str, Any] = {
        "next_action": None,
        "suggested_reply": None,
        "proposed_actions": [],
        "warnings": [],
        "facts": [],
        "linked_items": [],
        "lookups": [],
    }
    plural = {
        "proposed_action": "proposed_actions",
        "warning": "warnings",
        "fact": "facts",
        "linked_item": "linked_items",
        "lookup": "lookups",
    }
    for r in rows:
        item = {
            "id": r["id"],
            **(r["body"] or {}),
            "source_refs": r["source_refs"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "used_at": r["used_at"].isoformat() if r["used_at"] else None,
        }
        if r["kind"] in ("next_action", "suggested_reply"):
            out[r["kind"]] = item  # the latest wins
        elif r["kind"] in plural:
            out[plural[r["kind"]]].append(item)
    return out


# ----------------------------------------------------------------------------- questions


class AnswerOut(BaseModel):
    answer: str
    source_refs: list[str] = []


async def answer_question(services: Any, case_id: int, question: str) -> dict[str, Any]:
    """Answer a person's question from records only, naming the sources (read-only)."""
    async with services.db.tx() as tx:
        case = await tx.get(cases, case_id)
        if case is None:
            return {"answer": "No such case.", "sources": []}
        ctx = await tips.load_context(tx, services, case)
        terms = tips.query_terms(question)
        found: list[dict[str, Any]] = []
        stay = await tips.stay_lookup(tx, ctx, question)
        if stay:
            found.append({"text": stay["text"], "source": stay["source_refs"][0]})
        for c in await tips.search_chunks(tx, ctx.scope_ids + tips.city_ids(ctx), question, 4):
            found.append(
                {
                    "text": tips.best_sentences(c["text"], terms),
                    "source": {
                        "type": c["source_type"],
                        "ref": c["source_ref"],
                        "title": c["title"],
                    },
                }
            )
        for f in ctx.facts:
            label = f["attribute"].replace("equipment:", "").replace("_", " ")
            if not any(t in label for t in terms):
                continue
            if f["is_credential"]:
                value = "on file (shown to verified guests only)"
            else:
                value = f["value"] if f["status"] == "confirmed" else f"{f['status']}"
            src = f["sources"][0] if f["sources"] else {"source_type": "fact", "source_ref": ""}
            found.append(
                {
                    "text": f"{label}: {value} ({f['status']}, {len(f['sources'])} source(s))",
                    "source": {"type": "fact", "ref": f["id"], "via": src["source_ref"]},
                }
            )
        for t in ctx.tickets:
            if any(t_ in (t["title"] or "").lower() for t_ in terms):
                found.append(
                    {
                        "text": f"Ticket '{t['title']}' is {t['status']}"
                        + (f", due {tips.when_text(t['due_at'], ctx.now)}" if t["due_at"] else ""),
                        "source": {"type": "ticket", "ref": t["id"]},
                    }
                )
        open_promises = await tx.all(
            tx.select(promises, promises.c.case_id == case_id, promises.c.status == "open")
        )
        for p in open_promises:
            if any(t in p["text"].lower() for t in terms):
                found.append(
                    {
                        "text": f"Open promise: {p['text']} by "
                        f"{tips.when_text(p['due_at'], ctx.now)}",
                        "source": {"type": "promise", "ref": p["id"]},
                    }
                )

    async def offline() -> ModelOutput:
        if not found:
            text = "Nothing on file answers this. Ask the team that owns the flat or the guest."
        else:
            text = " ".join(f["text"] for f in found[:2])
        data = AnswerOut(answer=text, source_refs=[str(f["source"].get("ref")) for f in found[:2]])
        return ModelOutput(
            text=data.model_dump_json(), tool_calls=[], model="offline-lookup", tier=0, data=data
        )

    context = [{"n": i, "text": f["text"], "source": f["source"]} for i, f in enumerate(found[:8])]
    prompt = Prompt(
        system=(
            "Answer the colleague's question about this guest case in one or two sentences, "
            "using only the records given. Say plainly when the records do not answer it. "
            "Return JSON: answer, source_refs (the refs you used)."
        ),
        turns=[
            Turn(
                role="user",
                text=json.dumps({"question": question, "records": context}, default=str),
            )
        ],
    )
    out = await services.llm.ask(
        1, prompt, schema=AnswerOut, offline=offline, case_id=case_id, purpose="assist_ask"
    )
    data = out.data or (await offline()).data
    used = set(data.source_refs)
    sources = [f["source"] for f in found if str(f["source"].get("ref")) in used] or [
        f["source"] for f in found[:2]
    ]
    answer = re.sub(r"\s+", " ", data.answer).strip()
    return {"answer": answer, "sources": sources}
