"""Proposing a new playbook version from feedback (plan section 15).

The large model writes the new version as a change to the old one, with a reason and
the decision ids as evidence. Without a model, a deterministic edit is proposed: the
correction becomes a ``never`` entry or a guidance line, which a person reviews. Either
way the version enters as ``draft`` and passes the same validation.
"""

from typing import Any

from pydantic import BaseModel

from app.db.session import Row, Tx
from app.llm.types import ModelOutput, Prompt, Turn
from app.playbooks import store


class Proposal(BaseModel):
    body: dict[str, Any]
    change_reason: str


REASON_EDITS = {
    "wrong_team": "Check which team owns this before handing over: {note}",
    "wrong_vendor": "Prefer a different vendor here: {note}",
    "wrong_message": "Never say: {note}",
    "wrong_timing": "Timing: {note}",
    "wrong_step": "Step order: {note}",
    "wrong_playbook": "This situation needs a different playbook: {note}",
    "wrong_source": "Do not rely on this source: {note}",
    "other": "{note}",
}


def offline_edit(body: dict[str, Any], reason: str, notes: list[str]) -> Proposal:
    new = {**body, "never": list(body.get("never", [])), "guidance": body.get("guidance", "")}
    lines = [
        REASON_EDITS.get(reason, "{note}").format(note=n.strip()) for n in notes if n and n.strip()
    ]
    for line in lines:
        if reason == "wrong_message" and line not in new["never"]:
            new["never"].append(line.removeprefix("Never say: "))
        elif line not in new["guidance"]:
            new["guidance"] = (new["guidance"] + " " + line).strip()
    return Proposal(
        body=new, change_reason=f"Feedback ({reason}): " + "; ".join(n for n in notes if n)
    )


async def propose_version(
    tx: Tx,
    services: Any,
    *,
    playbook_id: str,
    reason: str,
    notes: list[str],
    evidence_decision_ids: list[int],
    created_by: str = "agent",
) -> Row:
    got = await store.active(tx, playbook_id)
    if got is None:
        raise LookupError(playbook_id)
    current_row, body = got
    old = body.model_dump()

    async def offline() -> ModelOutput:
        prop = offline_edit(old, reason, notes)
        return ModelOutput(
            text=prop.model_dump_json(), tool_calls=[], model="offline-policy", tier=0, data=prop
        )

    prompt = Prompt(
        system=(
            "You improve an operations playbook. Return the full new playbook body as JSON "
            "and a one-line change_reason. Change only what the feedback asks for. Use only "
            "tools and terms already present in the body."
        ),
        turns=[Turn(role="user", text=f"Playbook: {old}\nFeedback ({reason}): {notes}")],
    )
    out = await services.llm.ask(
        3, prompt, schema=Proposal, offline=offline, purpose="playbook_proposal"
    )
    proposal: Proposal = (
        out.data if isinstance(out.data, Proposal) else offline_edit(old, reason, notes)
    )
    proposal.body["id"] = playbook_id
    try:
        return await store.add_version(
            tx,
            playbook_id,
            proposal.body,
            based_on=current_row["id"],
            change_reason=proposal.change_reason,
            created_by=created_by,
            evidence=evidence_decision_ids,
        )
    except store.PlaybookError:
        # A model's proposal that fails validation falls back to the deterministic edit.
        fallback = offline_edit(old, reason, notes)
        return await store.add_version(
            tx,
            playbook_id,
            fallback.body,
            based_on=current_row["id"],
            change_reason=fallback.change_reason,
            created_by=created_by,
            evidence=evidence_decision_ids,
        )


async def draft_from_session(tx: Tx, services: Any, need: Any, session_id: int) -> Row | None:
    """After an unknown problem is solved, a draft playbook from what was done (section 16)."""
    import re

    from app.db.models import session_messages
    from app.tools.names import CHANGE_TOOLS, READ_TOOLS

    rows = await tx.all(
        tx.select(
            session_messages,
            session_messages.c.session_id == session_id,
            session_messages.c.role == "tool_call",
        ).order_by(session_messages.c.seq)
    )
    used = list(dict.fromkeys(r["tool"] for r in rows if r["tool"]))
    gather = [t for t in used if t in READ_TOOLS][:5]
    changes = [t for t in used if t in CHANGE_TOOLS] or ["message_guest"]
    words = [
        w
        for w in re.findall(r"[a-zäöü]{4,}", (need["summary"] or "").lower())
        if w not in {"that", "with", "there", "have", "this", "from"}
    ][:4]
    pid = f"learned_{need['id']}"
    body = {
        "id": pid,
        "title": f"Learned: {(need['summary'] or 'new situation')[:60]}",
        "scope": "reservation",
        "owner_team": "guest_comm_de_at",
        "signals": words,
        "guidance": "Drafted from a solved case that no playbook covered. Review before use.",
        "gather": gather,
        "steps": [
            {
                "goal": "Do what solved it last time",
                "tools": changes,
                "why": "This is what the session did",
            }
        ],
        "proof": {"any_of": ["guest_confirms"]},
    }
    try:
        return await store.create_playbook(tx, body, created_by="agent")
    except store.PlaybookError:
        return None
