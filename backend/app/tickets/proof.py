"""When a ticket's proof is satisfied (plan section 5).

A ticket its owner marks done is ``done_claimed``. It becomes ``proven`` only on its
proof type: a device reading, a photo, a staff note or the guest's confirmation.
"""

from typing import Any

PROOF_KINDS = {"photo", "staff_note", "reading", "device_reading", "guest_confirms", "decided"}


def satisfies(proof_type: str | None, item: dict[str, Any]) -> bool:
    kind = item.get("kind")
    if proof_type in (None, "", "none"):
        return True
    if proof_type == "photo":
        return kind == "photo" and bool(item.get("url") or item.get("urls"))
    if proof_type == "staff_note":
        return (
            kind == "staff_note"
            and bool(item.get("note"))
            and item.get("by_role") in ("admin", "vendor")
        )
    if proof_type == "reading":
        return kind == "reading" and item.get("match") is True
    if proof_type == "device_reading":
        return kind == "device_reading" and bool(item.get("ok"))
    if proof_type == "guest_confirms":
        return kind == "guest_confirms"
    return False


def any_satisfies(proof_type: str | None, items: list[dict[str, Any]]) -> bool:
    return any(satisfies(proof_type, i) for i in items)
