"""Take credentials out of text before it is stored.

Door codes, key box codes, building codes and wifi passwords are replaced by a
handle such as ``{{cred:unt-04d1cfc2733a:backup_key}}``. The real value is kept only
in the ``credentials`` table, encrypted. Two passes find values: patterns that read
the words around a number ("code 1937", "Passwort: X"), and a list of values already
known from structured fields, so a known code is removed wherever it appears.

Design note: values are replaced before the text is stored, so prompts, logs and caches
downstream see the handle and not the code. A code written in a form neither pass
recognises would get through; the reply checks block credentials in outgoing text as a
second line.
"""

import base64
import hashlib
import hmac
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from cryptography.fernet import Fernet

HANDLE_RE = re.compile(r"\{\{cred:([a-z]{3}-[0-9a-f]{12}|[\w.-]+):([a-z_]+)\}\}")

# Kind of credential -> fact attribute that describes it.
ATTRIBUTES = {
    "door_code": "door_code",
    "backup_key": "backup_key_code",
    "key_box": "key_box_code",
    "building_code": "building_door_code",
    "wifi": "wifi_password",
    "pickup_code": "pickup_code",
    "garage": "garage_code",
}

DEV_KEY = "arbio-demo-pack-only-not-for-real-data"


class Vault:
    """Encrypts credential values and fingerprints them without revealing them."""

    def __init__(self, secret: str | None):
        material = hashlib.sha256((secret or DEV_KEY).encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(material))
        self._mac_key = hashlib.sha256(b"fingerprint:" + material).digest()

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, token: str) -> str:
        return self._fernet.decrypt(token.encode()).decode()

    def fingerprint(self, value: str) -> str:
        digest = hmac.new(self._mac_key, normalise(value).encode(), hashlib.sha256)
        return "fp:" + digest.hexdigest()[:16]


def normalise(value: str) -> str:
    return value.strip().strip("*").rstrip("#").strip()


def make_handle(scope_id: str, kind: str) -> str:
    return f"{{{{cred:{scope_id}:{kind}}}}}"


def parse_handle(handle: str) -> tuple[str, str] | None:
    m = HANDLE_RE.fullmatch(handle.strip())
    return (m.group(1), m.group(2)) if m else None


@dataclass
class Found:
    value: str
    kind: str
    handle: str
    scope_type: str
    scope_id: str
    valid_from: datetime | None = None


@dataclass
class Scope:
    """What a piece of text is about, used to place a credential it contains."""

    reservation_id: str | None = None
    unit_id: str | None = None
    property_id: str | None = None
    fallback_id: str | None = None

    def for_kind(self, kind: str) -> tuple[str, str] | None:
        if kind in ("door_code", "pickup_code") and self.reservation_id:
            return "reservation", self.reservation_id
        if kind == "building_code" and self.property_id:
            return "property", self.property_id
        if self.unit_id:
            return "unit", self.unit_id
        if self.property_id:
            return "property", self.property_id
        if self.reservation_id:
            return "reservation", self.reservation_id
        if self.fallback_id:
            return "event", self.fallback_id
        return None


# A number following a word that names a code, within a short distance.
_YEAR = r"(?:19|20)\d{2}"
_DATE_TOKEN = rf"(?:\b{_YEAR}-\d{{2}}-\d{{2}}\b|\b\d{{2}}\.\d{{2}}\.{_YEAR}\b|\b{_YEAR}\b)"
_CODE_RE = re.compile(
    r"(?<![a-zäöüß])"
    r"(?P<label>personal code|pickup code|door code|türcode|haustür\w*|code|pin|kennwort)\b"
    # The gap may name a date or month and year ("Code November 2026: 4471#", "code from 2026-12-01: 8492#").
    rf"(?P<gap>(?:[^\n\d{{}}]|{_DATE_TOKEN}){{0,30}}?)"
    # A year followed by -, :, or another number is part of a date/label, not the code.
    rf"(?P<value>(?!{_YEAR}[-:]|{_YEAR}\s+\d)\d{{3,8}}#?)(?!\d|[.,]\d)",
    re.IGNORECASE,
)
_PASSWORD_RE = re.compile(
    r"(?P<label>passwort|password|kennwort)\s*[:=]\s*\**(?P<value>[^\s*,;]+?)\**(?=[\s,;]|$)",
    re.IGNORECASE,
)
# "Wifi: <ssid> / <password>" as written in the check-in guide.
_WIFI_PAIR_RE = re.compile(
    r"(?P<label>wi-?fi|wlan)\s*:\s*(?P<ssid>[^\s/]+)\s*/\s*(?P<value>[^\s:]+)(?=\s|$)", re.I
)
_VALID_FROM_RE = re.compile(
    r"\bab (?:dem )?(\d{2})\.(\d{2})\.(\d{4})|\bfrom (\d{4}-\d{2}-\d{2})", re.I
)
# Words between the label and the number that mean the number is not a code.
_NOT_CODE_GAP = re.compile(r"eur|€|%|\bjob\b|\bno\.|number|nr\.|postcode|plz", re.I)


def _kind_from_context(label: str, before: str) -> str:
    window = f"{before} {label}".lower()
    if "pickup" in window:
        return "pickup_code"
    if re.search(r"wi-?fi|wlan|passw|kennwort", window):
        return "wifi"
    if re.search(r"personal code|all doors", window):
        return "door_code"
    if re.search(r"backup", window) and re.search(r"key ?box|keybox|schlüssel", window):
        return "backup_key"
    if re.search(r"key ?box|keybox|schlüsselbox|box \d", window):
        return "key_box"
    if re.search(r"building|haustür|house door|türcode|haus|siedle|bells", window):
        return "building_code"
    if "garage" in window:
        return "garage"
    return "door_code"


@dataclass
class Redactor:
    """Scrubs text. ``known`` maps normalised value -> handle for values seen elsewhere."""

    known: dict[str, str] = field(default_factory=dict)

    def remember(self, value: str, handle: str) -> None:
        if value and len(normalise(value)) >= 3:
            self.known.setdefault(normalise(value), handle)

    def scrub(self, text: str | None, scope: Scope | None = None) -> tuple[str | None, list[Found]]:
        if not text:
            return text, []
        scope = scope or Scope()
        found: list[Found] = []
        valid_from = _valid_from(text)

        def place(value: str, kind: str) -> str | None:
            if normalise(value) in self.known:
                handle = self.known[normalise(value)]
                parsed = parse_handle(handle)
                if parsed:
                    found.append(Found(value, parsed[1], handle, "", parsed[0], valid_from))
                return handle
            target = scope.for_kind(kind)
            if not target:
                return None
            handle = make_handle(target[1], kind)
            found.append(Found(value, kind, handle, target[0], target[1], valid_from))
            return handle

        def code_sub(m: re.Match) -> str:
            value = m.group("value")
            if _NOT_CODE_GAP.search(m.group("gap")):
                return m.group(0)
            before = text[max(0, m.start() - 60) : m.start()]
            handle = place(value, _kind_from_context(m.group("label"), before))
            return m.group(0) if handle is None else m.group(0)[: -len(value)] + handle

        def password_sub(m: re.Match) -> str:
            value = m.group("value")
            if value.startswith("{{cred:"):
                return m.group(0)
            handle = place(value, "wifi")
            return m.group(0) if handle is None else m.group(0).replace(value, handle, 1)

        def wifi_sub(m: re.Match) -> str:
            value = m.group("value")
            if value.startswith("{{cred:"):
                return m.group(0)
            handle = place(value, "wifi")
            if handle is None:
                return m.group(0)
            return m.group(0)[: m.start("value") - m.start()] + handle

        out = _WIFI_PAIR_RE.sub(wifi_sub, text)
        out = _PASSWORD_RE.sub(password_sub, out)
        out = _CODE_RE.sub(code_sub, out)
        out = self._replace_known(out)
        return out, found

    def _replace_known(self, text: str) -> str:
        for value in sorted(self.known, key=len, reverse=True):
            handle = self.known[value]
            pattern = re.compile(r"(?<![\w{:-])" + re.escape(value) + r"#?(?![\w}-])")
            text = pattern.sub(lambda _m, h=handle: h, text)
        return text

    def scrub_json(self, obj: Any, scope: Scope | None = None) -> tuple[Any, list[Found]]:
        """Scrub every string in a JSON document; credential fields become handles."""
        found: list[Found] = []

        def walk(node: Any, key: str = "") -> Any:
            if isinstance(node, dict):
                return {k: walk(v, k) for k, v in node.items()}
            if isinstance(node, list):
                return [walk(v, key) for v in node]
            if isinstance(node, str):
                if normalise(node) in self.known and key.lower() in _SECRET_KEYS:
                    return self.known[normalise(node)]
                text, more = self.scrub(node, scope)
                found.extend(more)
                return text
            return node

        return walk(obj), found


_SECRET_KEYS = {"password", "defaultcode", "code", "pin"}


def _valid_from(text: str, tz_name: str | None = None) -> datetime | None:
    from datetime import date, time

    from app.timeutil import combine_local

    m = _VALID_FROM_RE.search(text)
    if not m:
        return None
    try:
        if m.group(1):
            day = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        else:
            day = date.fromisoformat(m.group(4))
        return combine_local(day, time(0, 0), tz_name)
    except ValueError:
        return None


def contains_credential(text: str | None, known_values: set[str]) -> bool:
    """True when a real credential value is in the text (used by reply checks)."""
    if not text:
        return False
    for value in known_values:
        if re.search(r"(?<![\w])" + re.escape(value) + r"(?![\w])", text):
            return True
    return False
